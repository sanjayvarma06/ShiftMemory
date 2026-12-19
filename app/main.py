"""FastAPI entry point for the ShiftMemory handover workflow."""

from pathlib import Path
from contextlib import closing
from datetime import datetime

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel


APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"

app = FastAPI(title="ShiftMemory", version="0.1.0")

from .briefing import group_briefing, parse_deadline
from .database import connect, database_is_temporary
from .schemas import (CancelInput, ComplaintDetails, ComplaintInput, ComplaintUpdate,
                      OutcomeInput, TaskInput, TaskUpdate, VerifyInput)
from .llm import extract_complaint, groq_configured
from .memory import current_complaint_evidence, memory_configured, retry_pending_memories, store_event
from .intelligence import recorded_faults, room_history, router
from .rate_limit import RateLimit
from .complaints import event, timeline
from .security import Principal, current_principal, demo_mode, require_admin, require_security_configuration
from seed import seed_sqlite

SHIFTS = ("Morning", "Evening", "Night")

app.include_router(router)
rate_limit = RateLimit()
METERED = {"/complaint", "/outcome", "/note", "/ask", "/recommend-room", "/reset"}


@app.middleware("http")
async def limit_api_requests(request: Request, call_next):
    path = request.url.path
    metered = (path in METERED or path.startswith(("/complaint/", "/memory-status/"))
               or (path == "/guests" and "guest_id" in request.query_params))
    if metered and not rate_limit.allow(request.client.host if request.client else "unknown"):
        return JSONResponse({"detail": "Too many requests. Wait a minute and try again."},
                            status_code=429, headers={"Retry-After": "60"})
    return await call_next(request)


@app.on_event("startup")
def startup() -> None:
    require_security_configuration()
    # The limiter is process-local; a fresh application lifespan starts with no
    # inherited client history (important for restart recovery and isolated tests).
    rate_limit.calls.clear()
    seed_sqlite(only_if_empty=True)


class ResetRequest(BaseModel):
    confirm: bool = False


@app.post("/reset")
def reset_demo(item: ResetRequest, _: Principal = Depends(require_admin)) -> dict:
    if not demo_mode():
        raise HTTPException(403, "Reset Demo is available only when SHIFTMEMORY_DEMO_MODE=true.")
    if not item.confirm:
        raise HTTPException(400, "Confirm that the SQLite demo data may be reset.")
    seed_sqlite(reset=True)
    return {"reset": True, "memory_changed": False}


@app.post("/memory/retry")
def retry_memory(_: Principal = Depends(require_admin)) -> dict:
    """Admin-triggered, bounded outbox retry; no bank is ever cleared or rewritten."""
    results = retry_pending_memories()
    return {"retried": len(results), "ready": sum(not row.get("memory_message") for row in results)}


def retain_complaint(row, staff_name, guest_name=None):
    return store_event(
        f"Room {row['room']}; guest ID {row['guest_id'] or 'unknown'}; "
        f"complaint {row['category']}: {row['description']}; "
        f"promise {row['promise'] or 'none'}; staff {staff_name}.",
        guest_name,
    )


def room_exists(conn, room: int | None) -> bool:
    return bool(room and conn.execute("SELECT 1 FROM rooms WHERE number=?", (room,)).fetchone())


@app.post("/complaint")
def complaint(item: ComplaintInput, _: Principal = Depends(current_principal)) -> dict:
    staff_name = _.name
    now = datetime.now()
    with closing(connect()) as conn, conn:
        # Claim the idempotency key before extraction so concurrent duplicate
        # submissions return the existing record rather than a unique-index 500.
        conn.execute("BEGIN IMMEDIATE")
        if item.idempotency_key:
            existing = conn.execute("SELECT id,status FROM complaints WHERE idempotency_key=?", (item.idempotency_key,)).fetchone()
            if existing:
                return {"saved": True, "duplicate": True, "complaint_id": existing["id"], "status": existing["status"]}
        complaint_id = conn.execute(
            """INSERT INTO complaints(category,description,status,shift,created_at,updated_at,idempotency_key)
               VALUES ('other',?,'draft',?,?,?,?)""", (item.text, item.shift, now.isoformat(), now.isoformat(), item.idempotency_key)
        ).lastrowid
        event(conn, complaint_id, "draft_created", staff_name, {"source": "free_text"})
    try:
        extracted = extract_complaint(item.text)
    except RuntimeError:
        return {"saved": True, "complaint_id": complaint_id, "status": "draft", "needs_fallback_form": True,
                "message": "Draft saved locally. Complete required details before submitting."}

    missing = []
    if not extracted.room or extracted.room < 1:
        missing.append("room")
    if not extracted.category or not (extracted.description or "").strip():
        missing.append("issue")
    parsed = parse_deadline(extracted.deadline, now)
    deadline = parsed.isoformat() if parsed else extracted.deadline
    with closing(connect()) as conn, conn:
        if extracted.room and not room_exists(conn, extracted.room):
            missing.append("valid room")
        guest = conn.execute(
            "SELECT id FROM guests WHERE name=? COLLATE NOCASE", (extracted.guest_name,)
        ).fetchone()
        conn.execute(
            """UPDATE complaints SET room=?,guest_id=?,category=?,description=?,promise=?,
               deadline=?,status=?,updated_at=? WHERE id=?""",
            (extracted.room, guest["id"] if guest else None, extracted.category or "other",
             (extracted.description or "").strip() or item.text, extracted.promise, deadline,
             "draft" if missing else "open", now.isoformat(), complaint_id),
        )
        event(conn, complaint_id, "submitted" if not missing else "details_required", staff_name,
              {"missing": missing})
        row = conn.execute("SELECT * FROM complaints WHERE id=?", (complaint_id,)).fetchone()
    if missing:
        return {"saved": True, "complaint_id": complaint_id, "status": "draft", "needs_fallback_form": True,
                "needs_details": missing, "extracted": extracted.model_dump()}
    advice = room_history(row["room"], row["category"], row["guest_id"], current_id=complaint_id) if item.memory_on else None
    memory = store_event(
        f"Room {row['room']}; guest ID {row['guest_id'] or 'unknown'}; complaint {row['category']}: {row['description']}; staff {staff_name}.",
        extracted.guest_name, f"{complaint_id:032x}", provenance={"kind": "complaint", "complaint_id": complaint_id, "revision": row["updated_at"]}) if item.memory_on else {}
    return {"saved": True, "complaint_id": complaint_id, "status": "open", "memory_message": None,
            "extracted": extracted.model_dump(), "advice": advice, **memory}


@app.patch("/complaint/{complaint_id}")
def complete_fallback(complaint_id: int, details: ComplaintDetails, _: Principal = Depends(current_principal)) -> dict:
    staff_name = _.name
    with closing(connect()) as conn, conn:
        previous = conn.execute("SELECT description FROM complaints WHERE id=?", (complaint_id,)).fetchone()
        if previous is None:
            raise HTTPException(404, "Complaint not found")
        if not room_exists(conn, details.room):
            raise HTTPException(422, "Room not found. Keep this complaint as a draft and correct the room number.")
        cursor = conn.execute(
            """UPDATE complaints SET room=?,category=?,description=?,promise=COALESCE(?,promise),
               deadline=COALESCE(?,deadline),shift=COALESCE(?,shift),status='open',updated_at=? WHERE id=? AND status='draft'""",
            (details.room, details.category, details.description, details.promise, details.deadline, details.shift, datetime.now().isoformat(), complaint_id),
        )
        if not cursor.rowcount:
            raise HTTPException(409, "This complaint has already been completed.")
        row = conn.execute("SELECT * FROM complaints WHERE id=?", (complaint_id,)).fetchone()
        event(conn, complaint_id, "submitted", staff_name,
              {"from": "draft", "previous_description": previous["description"]})
    memory = store_event(f"Room {row['room']}; complaint {row['category']}: {row['description']}; staff {staff_name}.",
                         event_key=f"{complaint_id:032x}", provenance={"kind": "complaint", "complaint_id": complaint_id, "revision": row["updated_at"]}) if details.memory_on else {}
    return {"saved": True, "complaint_id": complaint_id, "memory_message": None, **memory}


@app.post("/outcome")
def outcome(item: OutcomeInput, _: Principal = Depends(current_principal)) -> dict:
    staff_name = _.name
    with closing(connect()) as conn, conn:
        complaint = conn.execute("SELECT * FROM complaints WHERE id=?", (item.complaint_id,)).fetchone()
        if not complaint:
            raise HTTPException(404, "Complaint not found")
        if complaint["status"] == "draft" or complaint["room"] is None:
            raise HTTPException(409, "Complete the complaint details before recording an outcome.")
        if complaint["status"] in ("cancelled", "resolved"):
            raise HTTPException(409, "Reopen this complaint before recording an outcome.")
        result = "worked_not_verified" if item.result in ("worked", "Awaiting check") else item.result
        revision = datetime.now().isoformat()
        cursor = conn.execute(
            """INSERT INTO outcomes(complaint_id,action,action_type,result,result_note,staff_name)
               VALUES (?,?,?,?,?,?)""",
            (item.complaint_id, item.action, item.action_type, result, item.result_note, staff_name),
        )
        eligible_for_repair_verification = item.action_type == "repair" and result == "worked_not_verified"
        next_status = "awaiting_verification" if eligible_for_repair_verification else "in_progress"
        conn.execute("UPDATE complaints SET status=?,updated_at=? WHERE id=?", (next_status, revision, item.complaint_id))
        event(conn, item.complaint_id, "outcome_recorded", staff_name, {"result": result, "next_status": next_status})
    memory = {}
    if item.memory_on:
        memory = store_event(
            f"Room {complaint['room']}; guest ID {complaint['guest_id'] or 'unknown'}; "
            f"{complaint['category']} action {item.action}; type {item.action_type}; "
            f"result {result}; staff {staff_name}.", event_key=f"{(1 << 127) + cursor.lastrowid:032x}",
            provenance={"kind": "outcome", "complaint_id": item.complaint_id, "outcome_id": cursor.lastrowid, "revision": revision}
        )
    return {"saved": True, "outcome_id": cursor.lastrowid, "memory_message": None, **memory}


@app.get("/complaints")
def list_complaints(q: str = "", status: str | None = None, room: int | None = None,
                    sort: str = "newest", _: Principal = Depends(current_principal)) -> dict:
    clauses, params = ["1=1"], []
    if status: clauses.append("status=?"); params.append(status)
    if room: clauses.append("room=?"); params.append(room)
    if q.strip(): clauses.append("(description LIKE ? OR category LIKE ? OR CAST(id AS TEXT)=?)"); params.extend([f"%{q.strip()}%", f"%{q.strip()}%", q.strip()])
    order = "deadline ASC, id DESC" if sort == "deadline" else "id DESC"
    with closing(connect()) as conn:
        rows = [dict(row) for row in conn.execute(f"SELECT * FROM complaints WHERE {' AND '.join(clauses)} ORDER BY {order} LIMIT 200", params)]
    return {"complaints": rows}


@app.get("/complaint/{complaint_id}")
def complaint_detail(complaint_id: int, _: Principal = Depends(current_principal)) -> dict:
    with closing(connect()) as conn:
        row = conn.execute("SELECT * FROM complaints WHERE id=?", (complaint_id,)).fetchone()
        if not row: raise HTTPException(404, "Complaint not found")
        return {"complaint": dict(row), "timeline": timeline(conn, complaint_id)}


@app.get("/complaint/{complaint_id}/evidence")
def complaint_evidence(complaint_id: int, _: Principal = Depends(current_principal)) -> dict:
    """Show only evidence that remains current in the local provenance ledger."""
    with closing(connect()) as conn:
        if not conn.execute("SELECT 1 FROM complaints WHERE id=?", (complaint_id,)).fetchone():
            raise HTTPException(404, "Complaint not found")
    return {
        "complaint_id": complaint_id,
        "memory_configured": memory_configured(),
        **current_complaint_evidence(complaint_id),
    }


@app.put("/complaint/{complaint_id}")
def amend_complaint(complaint_id: int, item: ComplaintUpdate, _: Principal = Depends(current_principal)) -> dict:
    values = item.model_dump(exclude_none=True, exclude={"staff_name", "memory_on", "assigned_to"})
    if item.assigned_to is not None:
        # There is no staff directory in this demo; assignment can only be an
        # authenticated self-assignment, never a client-supplied identity.
        values["assigned_to"] = _.name
    if not values: raise HTTPException(422, "Provide at least one field to amend.")
    with closing(connect()) as conn, conn:
        row = conn.execute("SELECT * FROM complaints WHERE id=?", (complaint_id,)).fetchone()
        if not row: raise HTTPException(404, "Complaint not found")
        if row["status"] == "cancelled": raise HTTPException(409, "Cancelled complaints cannot be amended; reopen first.")
        if "room" in values and not room_exists(conn, values["room"]):
            raise HTTPException(422, "Room not found.")
        sets = ",".join(f"{key}=?" for key in values) + ",updated_at=?"
        conn.execute(f"UPDATE complaints SET {sets} WHERE id=?", (*values.values(), datetime.now().isoformat(), complaint_id))
        correction_event = event(conn, complaint_id, "amended", _.name,
                                 {"before": {name: row[name] for name in values}, "after": values})
    result = complaint_detail(complaint_id, _)
    if item.memory_on:
        current = result["complaint"]
        result.update(store_event(
            f"Room {current['room']}; complaint {current['category']}; correction for complaint {complaint_id}: "
            f"authoritative SQLite details were amended; do not treat earlier recalled wording as current. Staff {_.name}.",
            event_key=f"{(1 << 124) + correction_event:032x}",
            provenance={"kind": "correction", "complaint_id": complaint_id, "revision": current["updated_at"]},
        ))
    return result


@app.post("/complaint/{complaint_id}/cancel")
def cancel_complaint(complaint_id: int, item: CancelInput, _: Principal = Depends(current_principal)) -> dict:
    with closing(connect()) as conn, conn:
        row = conn.execute("SELECT status,room,category FROM complaints WHERE id=?", (complaint_id,)).fetchone()
        if not row: raise HTTPException(404, "Complaint not found")
        if row["status"] == "cancelled": raise HTTPException(409, "Complaint is already cancelled.")
        now = datetime.now().isoformat()
        conn.execute("UPDATE complaints SET status='cancelled',cancellation_reason=?,cancelled_by=?,cancelled_at=?,updated_at=? WHERE id=?", (item.reason,_.name,now,now,complaint_id))
        correction_event = event(conn, complaint_id, "cancelled", _.name, {"reason": item.reason, "supersedes_memory": True})
        task_ids = [row["id"] for row in conn.execute(
            "SELECT id FROM tasks WHERE complaint_id=? AND status IN ('open','awaiting_check')", (complaint_id,)
        )]
        if task_ids:
            conn.execute("UPDATE tasks SET status='cancelled',cancelled_at=? WHERE complaint_id=? AND status IN ('open','awaiting_check')",
                         (now, complaint_id))
            conn.executemany(
                "INSERT INTO task_events(task_id,event_type,staff_name,detail,created_at) VALUES (?,'cancelled',?,?,?)",
                [(task_id, _.name, '{\"reason\": \"linked complaint cancelled\"}', now) for task_id in task_ids],
            )
    memory = store_event(
        f"Room {row['room']}; complaint {row['category']}; cancellation for complaint {complaint_id}: "
        f"cancelled in authoritative SQLite; do not present earlier complaint evidence as current. Staff {_.name}.",
        event_key=f"{(1 << 125) + correction_event:032x}",
        provenance={"kind": "correction", "complaint_id": complaint_id},
    ) if item.memory_on else {}
    return {"saved": True, "complaint_id": complaint_id, "status": "cancelled", **memory}


@app.post("/complaint/{complaint_id}/reopen")
def reopen_complaint(complaint_id: int, item: VerifyInput, _: Principal = Depends(current_principal)) -> dict:
    with closing(connect()) as conn, conn:
        row = conn.execute("SELECT status FROM complaints WHERE id=?", (complaint_id,)).fetchone()
        if not row: raise HTTPException(404, "Complaint not found")
        if row["status"] not in ("cancelled", "resolved"): raise HTTPException(409, "Only cancelled or resolved complaints can be reopened.")
        conn.execute("UPDATE complaints SET status='open',updated_at=? WHERE id=?", (datetime.now().isoformat(), complaint_id))
        event(conn, complaint_id, "reopened", _.name)
    return {"saved": True, "complaint_id": complaint_id, "status": "open"}


@app.post("/complaint/{complaint_id}/verify")
def verify_complaint(complaint_id: int, item: VerifyInput, _: Principal = Depends(current_principal)) -> dict:
    with closing(connect()) as conn, conn:
        row = conn.execute("SELECT * FROM complaints WHERE id=?", (complaint_id,)).fetchone()
        if not row: raise HTTPException(404, "Complaint not found")
        if row["status"] != "awaiting_verification": raise HTTPException(409, "Complaint is not awaiting repair verification.")
        eligible = conn.execute(
            "SELECT * FROM outcomes WHERE complaint_id=? AND action_type='repair' AND result='worked_not_verified' ORDER BY id DESC LIMIT 1",
            (complaint_id,),
        ).fetchone()
        if not eligible:
            raise HTTPException(409, "No repair outcome is awaiting verification.")
        status = "resolved" if item.verified else "open"
        result = "worked" if item.verified else "did_not_last"
        revision = datetime.now().isoformat()
        conn.execute("UPDATE outcomes SET result=? WHERE id=?", (result, eligible["id"]))
        conn.execute("UPDATE complaints SET status=?,updated_at=? WHERE id=?", (status, revision, complaint_id))
        event(conn, complaint_id, "verified" if item.verified else "verification_failed", _.name)
    memory = {}
    if item.memory_on:
        memory = store_event(
            f"Room {row['room']}; guest ID {row['guest_id'] or 'unknown'}; "
            f"{row['category']} action {eligible['action']}; type repair; "
            f"result {result}; staff {_.name}.",
            event_key=f"{(1 << 122) + eligible['id']:032x}",
            provenance={"kind": "outcome", "complaint_id": complaint_id,
                        "outcome_id": eligible["id"], "revision": revision},
        )
    return {"saved": True, "complaint_id": complaint_id, "outcome_id": eligible["id"], "status": status, **memory}


@app.post("/task")
def create_task(item: TaskInput, _: Principal = Depends(current_principal)) -> dict:
    with closing(connect()) as conn, conn:
        complaint = None
        if item.complaint_id:
            complaint = conn.execute("SELECT room,guest_id,status,shift FROM complaints WHERE id=?", (item.complaint_id,)).fetchone()
            if not complaint:
                raise HTTPException(404, "Complaint not found")
            if complaint["status"] in ("cancelled", "resolved"):
                raise HTTPException(409, "Reopen the complaint before creating a linked task.")
            if item.room is not None and item.room != complaint["room"]:
                raise HTTPException(422, "A linked task must use the complaint room.")
            if item.guest_id is not None and item.guest_id != complaint["guest_id"]:
                raise HTTPException(422, "A linked task must use the complaint guest.")
            if item.shift is not None and item.shift != complaint["shift"]:
                raise HTTPException(422, "A linked task must use the complaint shift.")
        room = complaint["room"] if complaint else item.room
        guest_id = complaint["guest_id"] if complaint else item.guest_id
        shift = complaint["shift"] if complaint else item.shift
        if room is not None and not conn.execute("SELECT 1 FROM rooms WHERE number=?", (room,)).fetchone():
            raise HTTPException(422, "Room not found.")
        if guest_id is not None and not conn.execute("SELECT 1 FROM guests WHERE id=?", (guest_id,)).fetchone():
            raise HTTPException(422, "Guest not found.")
        task_id = conn.execute(
            "INSERT INTO tasks(complaint_id,room,guest_id,description,deadline,status,shift,assigned_to,created_at) VALUES (?,?,?,?,?,'open',?,?,?)",
            (item.complaint_id, room, guest_id, item.description, item.deadline, shift, _.name, datetime.now().isoformat()),
        ).lastrowid
        conn.execute("INSERT INTO task_events(task_id,event_type,staff_name,detail,created_at) VALUES (?,?,?,?,?)",
                     (task_id, "created", _.name, "{}", datetime.now().isoformat()))
    return {"saved": True, "task_id": task_id, "assigned_to": _.name}


@app.patch("/task/{task_id}")
def update_task(task_id: int, item: TaskUpdate, _: Principal = Depends(current_principal)) -> dict:
    values = item.model_dump(exclude_none=True)
    if not values:
        raise HTTPException(422, "Provide a task status.")
    with closing(connect()) as conn, conn:
        row = conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Task not found")
        if item.status in ("completed", "cancelled"):
            values["completed_at" if item.status == "completed" else "cancelled_at"] = datetime.now().isoformat()
        sets = ",".join(f"{name}=?" for name in values)
        conn.execute(f"UPDATE tasks SET {sets} WHERE id=?", (*values.values(), task_id))
        conn.execute("INSERT INTO task_events(task_id,event_type,staff_name,detail,created_at) VALUES (?,?,?,?,?)",
                     (task_id, item.status or "assigned", _.name, "{}", datetime.now().isoformat()))
    return {"saved": True, "task_id": task_id, "status": values.get("status", row["status"])}


@app.get("/task/{task_id}")
def task_detail(task_id: int, _: Principal = Depends(current_principal)) -> dict:
    with closing(connect()) as conn:
        task = conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        if not task:
            raise HTTPException(404, "Task not found")
        history = [dict(row) for row in conn.execute(
            "SELECT event_type,staff_name,detail,created_at FROM task_events WHERE task_id=? ORDER BY id", (task_id,)
        )]
    return {"task": dict(task), "history": history}


@app.get("/tasks")
def list_tasks(status: str | None = None, _: Principal = Depends(current_principal)) -> dict:
    """Return local operational tasks; the authenticated actor owns new assignments."""
    allowed = {"open", "awaiting_check", "completed", "cancelled"}
    if status and status not in allowed:
        raise HTTPException(422, "Unknown task status.")
    with closing(connect()) as conn:
        query = "SELECT t.*, c.description AS complaint_description FROM tasks t LEFT JOIN complaints c ON c.id=t.complaint_id"
        values: tuple[str, ...] = ()
        if status:
            query += " WHERE t.status=?"
            values = (status,)
        query += " ORDER BY CASE t.status WHEN 'open' THEN 0 WHEN 'awaiting_check' THEN 1 ELSE 2 END, t.deadline, t.id DESC"
        tasks = [dict(row) for row in conn.execute(query, values)]
    return {"tasks": tasks}


@app.get("/briefing")
def briefing(include_faults: bool = False, memory_on: bool = True, shift: str | None = None,
             _: Principal = Depends(current_principal)) -> dict:
    if shift is not None and shift not in SHIFTS:
        raise HTTPException(422, "Unknown shift.")
    with closing(connect()) as conn:
        tasks = conn.execute(
            """SELECT t.*,g.name guest_name,'task' kind FROM tasks t
               LEFT JOIN guests g ON g.id=t.guest_id WHERE t.status IN ('open','awaiting_check')
               AND (? IS NULL OR t.shift IS NULL OR t.shift=?)""", (shift, shift)
        )
        complaints = conn.execute(
            """SELECT *, 'complaint' kind FROM complaints
               WHERE status IN ('open','in_progress','awaiting_verification','awaiting_check')
               AND (? IS NULL OR shift IS NULL OR shift=?)""", (shift, shift)
        )
        items = [dict(row) for row in (*tasks, *complaints)]
    result = group_briefing(items, datetime.now())
    if include_faults and memory_on:
        result["repeat_faults"] = [state for state in recorded_faults() if state["warning"]]
    return result


@app.get("/health")
def health() -> dict[str, str]:
    """Return a small deployment health check."""
    return {"status": "ok"}


@app.get("/demo-capabilities")
def demo_capabilities() -> dict[str, bool]:
    """Return non-secret capability flags for the public demo shell."""
    return {
        "groq_configured": groq_configured(),
        "memory_configured": memory_configured(),
        "operations_require_authentication": True,
        "demo_data_is_temporary": database_is_temporary(),
    }


@app.get("/showcase")
def showcase() -> FileResponse:
    """Serve the public, read-only Shift Rescue walkthrough."""
    return FileResponse(STATIC_DIR / "showcase.html")


@app.get("/operations")
def operations() -> FileResponse:
    """Serve the authenticated operational workspace without exposing its data."""
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/")
def home() -> FileResponse:
    """Preserve the original protected-workspace entry point."""
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/operations-enhancements.js")
def operations_enhancements() -> FileResponse:
    """Serve progressive UI improvements without opening protected API routes."""
    return FileResponse(STATIC_DIR / "operations-enhancements.js", media_type="text/javascript")
