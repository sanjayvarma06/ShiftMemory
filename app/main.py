"""FastAPI entry point for the ShiftMemory handover workflow."""

from pathlib import Path
from contextlib import closing
from datetime import datetime

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel


APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"

app = FastAPI(title="ShiftMemory", version="0.1.0")

from .briefing import group_briefing, parse_deadline
from .database import connect
from .schemas import ComplaintDetails, ComplaintInput, OutcomeInput
from .llm import extract_complaint
from .memory import store_event
from .intelligence import recorded_faults, room_history, router
from .rate_limit import RateLimit
from seed import seed_sqlite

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
    seed_sqlite(only_if_empty=True)


class ResetRequest(BaseModel):
    confirm: bool = False


@app.post("/reset")
def reset_demo(item: ResetRequest) -> dict:
    if not item.confirm:
        raise HTTPException(400, "Confirm that the SQLite demo data may be reset.")
    seed_sqlite(reset=True)
    return {"reset": True, "memory_changed": False}


def retain_complaint(row, staff_name, guest_name=None):
    return store_event(
        f"Room {row['room']}; guest ID {row['guest_id'] or 'unknown'}; "
        f"complaint {row['category']}: {row['description']}; "
        f"promise {row['promise'] or 'none'}; staff {staff_name}.",
        guest_name,
    )


@app.post("/complaint")
def complaint(item: ComplaintInput) -> dict:
    now = datetime.now()
    with closing(connect()) as conn, conn:
        complaint_id = conn.execute(
            """INSERT INTO complaints(category,description,status,created_at)
               VALUES ('other',?,'needs_details',?)""", (item.text, now.isoformat())
        ).lastrowid
    try:
        extracted = extract_complaint(item.text)
    except RuntimeError:
        return {"saved": True, "complaint_id": complaint_id, "needs_fallback_form": True,
                "message": "Complaint saved in SQLite. Complete its details below."}

    missing = []
    if not extracted.room or extracted.room < 1:
        missing.append("room")
    if not extracted.category or not (extracted.description or "").strip():
        missing.append("issue")
    parsed = parse_deadline(extracted.deadline, now)
    deadline = parsed.isoformat() if parsed else extracted.deadline
    with closing(connect()) as conn, conn:
        guest = conn.execute(
            "SELECT id FROM guests WHERE name=? COLLATE NOCASE", (extracted.guest_name,)
        ).fetchone()
        conn.execute(
            """UPDATE complaints SET room=?,guest_id=?,category=?,description=?,promise=?,
               deadline=?,status=? WHERE id=?""",
            (extracted.room, guest["id"] if guest else None, extracted.category or "other",
             (extracted.description or "").strip() or item.text, extracted.promise, deadline,
             "needs_details" if missing else "open", complaint_id),
        )
        row = conn.execute("SELECT * FROM complaints WHERE id=?", (complaint_id,)).fetchone()
    if missing:
        return {"saved": True, "complaint_id": complaint_id, "needs_fallback_form": True,
                "needs_details": missing, "extracted": extracted.model_dump()}
    advice = room_history(row["room"], row["category"], row["guest_id"], current_id=complaint_id) if item.memory_on else None
    memory = retain_complaint(row, item.staff_name, extracted.guest_name) if item.memory_on else {}
    return {"saved": True, "complaint_id": complaint_id, "memory_message": None,
            "extracted": extracted.model_dump(), "advice": advice, **memory}


@app.patch("/complaint/{complaint_id}")
def complete_fallback(complaint_id: int, details: ComplaintDetails) -> dict:
    with closing(connect()) as conn, conn:
        cursor = conn.execute(
            """UPDATE complaints SET room=?,category=?,description=?,status='open'
               WHERE id=? AND (status='needs_details' OR (status='open' AND room IS NULL))""",
            (details.room, details.category, details.description, complaint_id),
        )
        row = conn.execute("SELECT * FROM complaints WHERE id=?", (complaint_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Complaint not found")
        if not cursor.rowcount:
            raise HTTPException(409, "This complaint has already been completed.")
    memory = retain_complaint(row, details.staff_name) if details.memory_on else {}
    return {"saved": True, "complaint_id": complaint_id, "memory_message": None, **memory}


@app.post("/outcome")
def outcome(item: OutcomeInput) -> dict:
    with closing(connect()) as conn, conn:
        complaint = conn.execute("SELECT * FROM complaints WHERE id=?", (item.complaint_id,)).fetchone()
        if not complaint:
            raise HTTPException(404, "Complaint not found")
        if complaint["status"] == "needs_details" or complaint["room"] is None:
            raise HTTPException(409, "Complete the complaint details before recording an outcome.")
        cursor = conn.execute(
            """INSERT INTO outcomes(complaint_id,action,action_type,result,staff_name)
               VALUES (?,?,?,?,?)""",
            (item.complaint_id, item.action, item.action_type, item.result, item.staff_name),
        )
        conn.execute("UPDATE complaints SET status='awaiting_check' WHERE id=?", (item.complaint_id,))
    memory = {}
    if item.memory_on:
        memory = store_event(
            f"Room {complaint['room']}; guest ID {complaint['guest_id'] or 'unknown'}; "
            f"{complaint['category']} action {item.action}; type {item.action_type}; "
            f"result {item.result}; staff {item.staff_name}."
        )
    return {"saved": True, "outcome_id": cursor.lastrowid, "memory_message": None, **memory}


@app.get("/briefing")
def briefing(include_faults: bool = False, memory_on: bool = True) -> dict:
    with closing(connect()) as conn:
        tasks = conn.execute(
            """SELECT t.*,g.name guest_name,'task' kind FROM tasks t
               LEFT JOIN guests g ON g.id=t.guest_id WHERE t.status IN ('open','awaiting_check')"""
        )
        complaints = conn.execute(
            """SELECT *, 'complaint' kind FROM complaints
               WHERE status IN ('open','awaiting_check')"""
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


@app.get("/")
def home() -> FileResponse:
    """Serve the Stage 1 hello page."""
    return FileResponse(STATIC_DIR / "index.html")
