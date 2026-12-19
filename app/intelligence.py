"""Stage 3 read and note routes built on the existing SQLite and Hindsight data."""
from contextlib import closing
from datetime import datetime
import re

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, StringConstraints
from typing import Annotated, Literal

from .briefing import group_briefing
from .database import connect
from .memory import recall_evidence, reflect_pattern, store_event
from .recommendations import rank_rooms
from .rules import CONFIRMED, fault_states
from .security import Principal, current_principal

router = APIRouter()
OFF = {"memory_status": "off", "memories": [], "historical_memories": []}
SHIFTS = ("Morning", "Evening", "Night")
ISSUES = {
    "ac": r"\bac\b|air condition|cooling|dripping",
    "wifi": r"wi[- ]?fi|internet|router",
    "water": r"water|geyser|shower",
    "cleaning": r"cleaning|towels|bedsheet",
    "noise": r"noise|loud",
}
QUESTION_OPTIONS = (
    {"id": "pending", "label": "Pending tasks", "description": "Open complaints and tasks for the selected shift."},
    {"id": "room", "label": "Room history", "description": "Previous complaints, repairs, and conflict warnings for one room."},
    {"id": "guest", "label": "Guest preferences", "description": "Saved preferences, notes, and local complaint history for the selected guest."},
    {"id": "repeat", "label": "Repeat faults", "description": "Faults that have returned or need extra attention."},
    {"id": "recommend", "label": "Recommend a room", "description": "Available rooms ranked against the request and known faults."},
    {"id": "why", "label": "Why this room?", "description": "The evidence behind a room recommendation."},
    {"id": "handover", "label": "Shift handover", "description": "A concise handover of active work, repairs to verify, and repeat faults."},
    {"id": "overdue", "label": "Urgent work", "description": "Only overdue and due-soon tasks and complaints."},
    {"id": "verification", "label": "Verify repairs", "description": "Repairs waiting for a lasting-result check."},
    {"id": "promises", "label": "Guest promises", "description": "Active guest commitments and their deadlines."},
    {"id": "availability", "label": "Room availability", "description": "Current room availability, or a selected room's current condition."},
    {"id": "snapshot", "label": "Operations snapshot", "description": "A factual count of active work, rooms, and repeat-fault warnings."},
)
LOCAL_ONLY = {"memory_status": "local_only", "memories": [], "historical_memories": []}

class RoomRequest(BaseModel):
    text: str = Field(default="", max_length=600)
    guest_id: int | None = None
    memory_on: bool = True
    shift: Literal["Morning", "Evening", "Night"] | None = None

class AskRequest(RoomRequest):
    intent: Literal[
        "pending", "room", "guest", "repeat", "recommend", "why",
        "handover", "overdue", "verification", "promises", "availability", "snapshot",
    ] | None = None
    room: int | None = Field(default=None, gt=0)

class NoteRequest(BaseModel):
    guest_id: int
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=1000)]
    staff_name: str = Field(default="Reception", max_length=120)
    memory_on: bool = True


def load_history(room=None, guest_id=None, category=None):
    conditions = ["status <> 'draft' AND status <> 'cancelled'"]
    params = []
    for field, value in (("room", room), ("guest_id", guest_id), ("category", category)):
        if value is not None:
            conditions.append(f"{field}=?")
            params.append(value)
    filters = " AND ".join(conditions)
    with closing(connect()) as conn:
        complaints = [dict(row) for row in conn.execute(
            f"SELECT * FROM complaints WHERE {filters} ORDER BY created_at DESC,id DESC", params
        )]
        outcomes = [dict(row) for row in conn.execute(
            f"""SELECT o.* FROM outcomes o JOIN (
                    SELECT id FROM complaints WHERE {filters}
                 ) c ON c.id=o.complaint_id ORDER BY o.created_at DESC,o.id DESC""", params
        )]
    return complaints, outcomes


def recorded_faults():
    return fault_states(*load_history())


def local_result(memory_on: bool) -> dict:
    """Mark responses that deliberately use authoritative SQLite facts only."""
    return LOCAL_ONLY.copy() if memory_on else OFF.copy()


def active_commitments(shift: str | None = None) -> list[dict]:
    """Return still-active promises without treating historic text as current work."""
    if shift is not None and shift not in SHIFTS:
        raise HTTPException(422, "Unknown shift.")
    with closing(connect()) as conn:
        rows = conn.execute(
            """SELECT id,room,guest_id,category,description,promise,deadline,status,shift,assigned_to
               FROM complaints
               WHERE status IN ('open','in_progress','awaiting_verification')
                 AND trim(COALESCE(promise,'')) <> ''
                 AND (? IS NULL OR shift IS NULL OR shift=?)
               ORDER BY deadline IS NULL, deadline, id DESC""",
            (shift, shift),
        )
        return [dict(row) for row in rows]


def availability_summary(room: int | None = None) -> dict:
    """Expose current inventory facts only; callers may request a single room."""
    with closing(connect()) as conn:
        if room is not None:
            row = conn.execute("SELECT * FROM rooms WHERE number=?", (room,)).fetchone()
            if not row:
                raise HTTPException(404, "Room not found")
            return {"room_details": dict(row)}
        rooms_by_status = [dict(row) for row in conn.execute(
            "SELECT status,COUNT(*) AS count FROM rooms GROUP BY status ORDER BY status"
        )]
        rooms = [dict(row) for row in conn.execute(
            "SELECT number,floor,room_type,view,noise,status,description FROM rooms ORDER BY number"
        )]
    return {"availability": rooms, "availability_counts": rooms_by_status}


def operations_snapshot(shift: str | None = None) -> dict:
    """Provide a deterministic current-state summary for a front desk handover."""
    briefing = pending(shift)
    commitments = active_commitments(shift)
    faults = [state for state in recorded_faults() if state["warning"]]
    availability = availability_summary()["availability_counts"]
    counts = {
        "overdue": len(briefing["overdue"]),
        "due_soon": len(briefing["due_soon"]),
        "open": len(briefing["open"]),
        "awaiting_verification": len(briefing["awaiting_check"]),
        "repeat_faults": len(faults),
        "active_promises": len(commitments),
    }
    return {"briefing": briefing, "commitments": commitments, "faults": faults,
            "availability_counts": availability, "counts": counts}


def operational_recall(*args, **kwargs):
    """Defence in depth: never return non-current recall content from this router."""
    result = recall_evidence(*args, **kwargs)
    # recall_evidence already fails closed.  Keep this boundary in case an SDK
    # adapter or test double returns a legacy historical payload.
    result["historical_memories"] = []
    return result


def guest_by_id(guest_id):
    with closing(connect()) as conn:
        row = conn.execute("SELECT id,name,preferences,needs,note FROM guests WHERE id=?", (guest_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Guest not found")
    return dict(row)


def guest_history(guest_id, memory_on=True):
    guest = guest_by_id(guest_id)
    complaints, outcomes = load_history(guest_id=guest_id)
    with closing(connect()) as conn:
        notes = [dict(row) for row in conn.execute(
            "SELECT text,staff_name,created_at FROM staff_notes WHERE guest_id=? ORDER BY id DESC",
            (guest_id,),
        )]
    memory = operational_recall(f"Guest ID {guest_id}: previous complaints, preferences and staff notes.", guest_id=guest_id) if memory_on else OFF
    return {"guest": guest, "complaints": complaints, "outcomes": outcomes, "notes": notes, **memory}


@router.get("/guests")
def guests(q: str = Query(default="", max_length=120), guest_id: int | None = None, memory_on: bool = True,
           _: Principal = Depends(current_principal)):
    if guest_id is not None:
        return guest_history(guest_id, memory_on)
    if not q.strip():
        return {"guests": []}
    with closing(connect()) as conn:
        rows = conn.execute(
            """SELECT id,name FROM guests WHERE instr(lower(name),lower(?)) > 0
               OR instr(replace(phone,' ',''),replace(?,' ','')) > 0 ORDER BY name LIMIT 30""",
            (q.strip(), q.strip()),
        )
        return {"guests": [dict(row) for row in rows]}


@router.post("/note")
def add_note(item: NoteRequest, _: Principal = Depends(current_principal)):
    guest_by_id(item.guest_id)
    with closing(connect()) as conn, conn:
        note_id = conn.execute(
            "INSERT INTO staff_notes(guest_id,text,staff_name) VALUES (?,?,?)",
            (item.guest_id, item.text, _.name),
        ).lastrowid
    memory = store_event(
        f"Guest ID {item.guest_id}: staff note by {_.name}: {item.text}",
        event_key=f"{(1 << 126) + note_id:032x}",
        provenance={"kind": "note", "guest_id": item.guest_id, "note_id": note_id},
    ) if item.memory_on else {}
    return {"saved": True, "note_id": note_id, **memory}


@router.get("/rooms")
def rooms(_: Principal = Depends(current_principal)):
    with closing(connect()) as conn:
        return [dict(row) for row in conn.execute("SELECT * FROM rooms ORDER BY number")]


@router.get("/knowledge/options")
def knowledge_options(_: Principal = Depends(current_principal)) -> dict:
    """Describe supported Ask questions and safe, current SQLite selection data.

    This is intentionally authenticated: room availability and operational
    question choices are for staff, not the public showcase.
    """
    inventory = availability_summary()
    return {
        "questions": list(QUESTION_OPTIONS),
        "shifts": list(SHIFTS),
        "categories": list(ISSUES),
        "rooms": inventory["availability"],
        "availability_counts": inventory["availability_counts"],
    }


@router.get("/memory-status/{receipt}")
def memory_status(receipt: str, memory_on: bool = True, _: Principal = Depends(current_principal)):
    if not memory_on:
        return OFF
    if not re.fullmatch(r"[0-9a-f]{32}", receipt):
        raise HTTPException(404, "Unknown memory receipt")
    result = recall_evidence("Hotel complaint, repair attempt and outcome, or guest staff note.",
                             receipt=receipt)
    return {"memory_status": "saving" if result["memory_status"] == "no_history" else result["memory_status"],
            "memory_error": result.get("memory_error")}


@router.post("/recommend-room")
def recommend(item: RoomRequest, _: Principal = Depends(current_principal)):
    # Guest preferences are SQLite facts, not Hindsight-only context.
    guest = guest_by_id(item.guest_id) if item.guest_id is not None else None
    request = item.text
    if guest:
        request += f" {guest['preferences']} {guest['needs']}"
    states = recorded_faults() if item.memory_on else []
    result = rank_rooms(rooms(), request, states)
    if not item.memory_on:
        return {**result, **OFF}
    candidates = [row["room"] for row in result["recommendations"]]
    excluded = [row["room"] for row in result["rejected"] if row["evidence"]]
    relevant = tuple(dict.fromkeys(candidates + excluded))
    scope = ", ".join(f"room {room}" for room in relevant)
    query = f"Room recommendations for {request}. Recent hotel faults and repairs for {scope}."
    if guest:
        query += f" Guest ID {guest['id']} preferences."
    memory = operational_recall(query, rooms=relevant) if relevant else {"memories": [], "historical_memories": [], "memory_status": "no_history"}
    if guest:
        preferences = operational_recall(
            f"Guest ID {guest['id']} preferences, accessibility and past room experiences.",
            guest_id=guest["id"],
        )
        memory["memories"] += preferences["memories"]
        if preferences["memory_status"] == "failed":
            memory.update(memory_status="failed", memory_error=preferences["memory_error"])
        elif memory["memories"] and memory["memory_status"] != "failed":
            memory["memory_status"] = "ready"
    return {**result, **memory}


def room_history(room, category=None, guest_id=None, current_id=None, memory_on=True):
    complaints, outcomes = load_history(room=room, category=category)
    states = fault_states(complaints, outcomes)
    if current_id is not None:
        complaints = [row for row in complaints if row["id"] != current_id]
        for state in states:
            state["complaints"] = [row for row in state["complaints"] if row["id"] != current_id]
    conflicting = [row for row in outcomes if row["result"].casefold() == "conflicting"]
    # Keep each conflicting source record verbatim, including both accounts in a combined note.
    attempts = [row for row in outcomes if row["result"].casefold() != "conflicting"]
    resolution = next((state["resolution"] for state in states if state["resolution"]), None)
    returned = next((attempt for state in states for attempt in reversed(state["failed_attempts"])
                     if attempt["assessment"] == "did not last"), None)
    candidates = [row for row in attempts if row["result"].casefold() in CONFIRMED]
    if conflicting:
        answer = "The records conflict. Read both accounts and verify the current condition with staff."
    elif resolution:
        answer = f"Confirmed repair: {resolution['action']}. No return of the fault is recorded."
    elif returned:
        answer = f"The fault returned after this repair: {returned['action']}. Verify the current condition."
    elif candidates:
        answer = f"An earlier action was recorded as worked: {candidates[0]['action']}. Verify whether it lasted."
    elif attempts:
        unsuccessful = next((row for row in attempts if row["result"].casefold() in {
            "failed", "worked, did not last", "did not last",
        }), None)
        answer = (f"Avoid repeating this unsuccessful action on its own: {unsuccessful['action']}."
                  if unsuccessful else "Review the latest attempt and verify the outcome with staff.")
    else:
        answer = "No previous action is recorded. Check the current condition and record any work performed."
    if not conflicting and not resolution and any(
        state["warning"] and any(attempt["action_type"] == "repair" for attempt in state["failed_attempts"])
        for state in states
    ):
        answer += " Call a technician and share the unsuccessful repair attempts below."
    query = f"Room {room} {category or ''} complaints, what repair actions were tried and how did they turn out?"
    memory = operational_recall(query, rooms=(room,), category=category) if memory_on else OFF
    if not attempts and not conflicting and memory["memories"]:
        answer = "SQLite has no previous action for this issue. Check the recalled Hindsight records below."
    if guest_id is not None and memory_on:
        guest_memory = operational_recall(f"Guest ID {guest_id}: room {room} {category or ''} complaint history.",
                                       guest_id=guest_id)
        memory["memories"] += guest_memory["memories"]
        if guest_memory["memory_status"] == "failed":
            memory.update(memory_status="failed", memory_error=guest_memory["memory_error"])
        elif memory["memories"] and memory["memory_status"] != "failed":
            memory["memory_status"] = "ready"
    return {"answer": answer, "room": room, "complaints": complaints, "outcomes": outcomes,
            "faults": states, "conflicts": conflicting, **memory}


def pending(shift=None):
    if shift is not None and shift not in SHIFTS:
        raise HTTPException(422, "Unknown shift.")
    with closing(connect()) as conn:
        items = [dict(row) for row in conn.execute(
            "SELECT *, 'task' kind FROM tasks WHERE ? IS NULL OR shift IS NULL OR shift=?", (shift, shift)
        )]
        items.extend(dict(row) for row in conn.execute(
            "SELECT *, 'complaint' kind FROM complaints WHERE ? IS NULL OR shift IS NULL OR shift=?", (shift, shift)
        ))
    return group_briefing(items, datetime.now())


@router.post("/ask")
def ask(item: AskRequest, _: Principal = Depends(current_principal)):
    text = item.text.casefold()
    room_match = re.search(r"\b(?:room\s*)?(\d{3})\b", text)
    room = item.room or (int(room_match[1]) if room_match else None)
    category = next((key for key, pattern in ISSUES.items() if re.search(pattern, text)), None)
    pattern = any(word in text for word in ("recurr", "repeat", "pattern", "why"))
    intent = item.intent
    if intent is None:
        if any(word in text for word in ("handover", "hand over", "shift plan")):
            intent = "handover"
        elif any(word in text for word in ("overdue", "urgent", "due soon")):
            intent = "overdue"
        elif any(word in text for word in ("awaiting verification", "verify repair", "check repair")):
            intent = "verification"
        elif any(word in text for word in ("promise", "commitment", "promised")):
            intent = "promises"
        elif any(word in text for word in ("availability", "available rooms", "vacant rooms", "occupancy")):
            intent = "availability"
        elif any(word in text for word in ("snapshot", "overview", "summary")):
            intent = "snapshot"
        elif any(word in text for word in ("recommend", "suggest", "wheelchair", "quiet room")):
            intent = "recommend"
        elif room is not None:
            intent = "room"
        elif any(word in text for word in ("pending", "overdue", "brief")):
            intent = "pending"
        elif pattern:
            intent = "repeat"
        elif item.guest_id is not None:
            intent = "guest"
    # These expanded questions deliberately read only the authoritative SQLite
    # operational data. They work with Memory OFF and do not let historical
    # recall influence an urgent operational queue.
    if intent in ("handover", "snapshot"):
        result = operations_snapshot(item.shift)
        counts = result["counts"]
        prefix = "Shift handover" if intent == "handover" else "Operations snapshot"
        return {
            "answer": (f"{prefix}: {counts['overdue']} overdue, {counts['due_soon']} due soon, "
                       f"{counts['awaiting_verification']} awaiting verification, "
                       f"{counts['repeat_faults']} repeat-fault warnings, and "
                       f"{counts['active_promises']} active guest promises."),
            **result,
            **local_result(item.memory_on),
        }
    if intent == "overdue":
        briefing = pending(item.shift)
        urgent = {"overdue": briefing["overdue"], "due_soon": briefing["due_soon"]}
        return {
            "answer": f"There are {len(urgent['overdue'])} overdue and {len(urgent['due_soon'])} due-soon items for this shift.",
            "briefing": urgent,
            **local_result(item.memory_on),
        }
    if intent == "verification":
        awaiting = pending(item.shift)["awaiting_check"]
        return {
            "answer": (f"{len(awaiting)} repair item{' is' if len(awaiting) == 1 else 's are'} awaiting verification. "
                       "Only a confirmed lasting repair can resolve a fault."),
            "awaiting_verification": awaiting,
            **local_result(item.memory_on),
        }
    if intent == "promises":
        commitments = active_commitments(item.shift)
        return {
            "answer": f"{len(commitments)} active guest promise{' is' if len(commitments) == 1 else 's are'} recorded for this shift.",
            "commitments": commitments,
            **local_result(item.memory_on),
        }
    if intent == "availability":
        if room is None:
            result = availability_summary()
            vacant = next((row["count"] for row in result["availability_counts"] if row["status"] == "vacant"), 0)
            return {
                "answer": f"There are {vacant} vacant rooms in the current inventory.",
                **result,
                **local_result(item.memory_on),
            }
        history = room_history(room, category, item.guest_id, memory_on=False)
        history.update(availability_summary(room))
        history.update(local_result(item.memory_on))
        history["answer"] = f"Current room status: {history['room_details']['status']}. {history['answer']}"
        return history
    if intent in ("recommend", "why"):
        result = recommend(item, _)
        return {"answer": "The evidence and reasons for each room are listed below.", **result}
    if not item.memory_on:
        if intent == "guest":
            if item.guest_id is None:
                return {"answer": "Choose a guest in Guest history first.", **OFF}
            return {"answer": "Saved preferences, notes, and complaint history are shown below.",
                    **guest_history(item.guest_id, memory_on=False)}
        if intent == "room" and room is not None:
            return room_history(room, category, item.guest_id, memory_on=False)
        if intent in ("pending", "repeat"):
            warnings = [state for state in recorded_faults() if state["warning"]]
            result = {"answer": "Current work and repeat-fault warnings are shown below." if intent == "pending"
                      else ("Repeat-fault warnings are shown below." if warnings
                            else "No repeat faults meet the threshold."),
                      "faults": warnings, **OFF}
            if intent == "pending":
                result["briefing"] = pending(item.shift)
            return result
        room_details = next((row for row in rooms() if row["number"] == room), None) if room else None
        return {"answer": "Memory is off. Only current room details are shown.", "room_details": room_details, **OFF}
    if intent == "guest":
        if item.guest_id is None:
            return {"answer": "Choose a guest in Guest history first."}
        return {"answer": "Saved preferences, notes, and complaint history are shown below.",
                **guest_history(item.guest_id, item.memory_on)}
    if intent == "room" and room is not None:
        result = room_history(room, category, item.guest_id)
        if pattern and result["memories"] and not result["conflicts"]:
            result.update(reflect_pattern(f"Explain the pattern of {category or 'faults'} in room {room}.",
                                          result["memories"]))
        return result
    if intent in ("pending", "repeat"):
        warnings = [state for state in recorded_faults() if state["warning"]]
        scope = tuple(sorted({state["room"] for state in warnings}))
        query = "Recurring hotel faults and failed repairs in " + ", ".join(f"room {n}" for n in scope)
        memory = operational_recall(query, rooms=scope) if scope else {"memories": [], "historical_memories": [], "memory_status": "no_history"}
        result = {"answer": "Current work and repeat-fault warnings are shown below." if intent == "pending"
                  else ("Repeat-fault warnings and their evidence are shown below." if warnings
                        else "No repeat faults meet the threshold."), "faults": warnings, **memory}
        if intent == "pending":
            result["briefing"] = pending(item.shift)
        elif memory["memories"]:
            result.update(reflect_pattern(query, memory["memories"]))
        return result
    return {"answer": "Enter a room number, select a guest, or use a quick question."}
