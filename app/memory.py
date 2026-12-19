"""The Hindsight SDK boundary for ShiftMemory writes and reads."""
from __future__ import annotations
from contextlib import closing
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
import re
from uuid import uuid4

from hindsight_client import Hindsight
from dotenv import load_dotenv

from .database import connect
from .privacy import redact_outbound

EVENT_MARKER = re.compile(r"\[ShiftMemory event ([0-9a-f]{32})\]", re.I)
MEMORY_DISABLED = object()


class MemoryNotConfigured(RuntimeError):
    """Raised internally when a deployment intentionally has no memory provider."""


def memory_configured() -> bool:
    """Return whether this process can safely contact an isolated Hindsight bank.

    A missing configuration is an expected state for the public/free demo.  Callers
    use this capability flag to keep Memory OFF, while ``retain`` also refuses to
    construct an SDK client if a malformed request still asks for memory.
    """
    load_dotenv()
    return all(os.getenv(name) for name in (
        "HINDSIGHT_BASE_URL", "HINDSIGHT_API_KEY", "BANK_ID",
    ))


def provenance_fingerprint(*values) -> str:
    """Stable, non-secret fingerprint for locally authoritative source fields."""
    payload = json.dumps(values, ensure_ascii=False, separators=(",", ":"), default=str)
    return sha256(payload.encode("utf-8")).hexdigest()


def client_settings():
    load_dotenv()
    if not memory_configured():
        raise MemoryNotConfigured("Hindsight is not configured for this environment.")
    return Hindsight(base_url=os.environ["HINDSIGHT_BASE_URL"],
                     api_key=os.environ["HINDSIGHT_API_KEY"], timeout=25), os.environ["BANK_ID"]


def private_text(content: str, guest_name: str | None = None) -> str:
    """Replace guest names with IDs and remove phones from external text."""
    with closing(connect()) as conn:
        guests = {row["name"].casefold(): row["id"]
                  for row in conn.execute("SELECT id,name FROM guests")}
    if guest_name:
        guests.setdefault(guest_name.casefold(), "unknown")
    if guests:
        names = "|".join(map(re.escape, sorted(guests, key=len, reverse=True)))
        content = re.sub(
            rf"(?<!\w)(?:{names})(?!\w)",
            lambda match: f"guest ID {guests[match[0].casefold()]}",
            content, flags=re.I,
        )
    content = re.sub(r"\b(?:Mr|Ms|Mrs|Miss|Dr)\.?\s+[A-Z][\w'-]+", "guest ID unknown", content)
    return redact_outbound(content)


def retain(content: str, receipt: str | None = None) -> str | None | object:
    if not memory_configured():
        return MEMORY_DISABLED
    try:
        sdk, bank = client_settings()
        options = {"tags": [f"shiftmemory-event-{receipt}"]} if receipt else {}
        with sdk as client:
            result = client.retain(bank_id=bank, content=redact_outbound(content),
                                timestamp=datetime.now(timezone.utc), retain_async=False, **options)
        if not result.success:
            return "Memory save failed. The record is saved in SQLite."
    except Exception as error:
        return f"Memory save failed: {type(error).__name__}. The record is saved in SQLite."
    return None


def store_event(content: str, guest_name: str | None = None, event_key: str | None = None,
                *, retrying: bool = False, provenance: dict | None = None) -> dict:
    """Persist a retryable local outbox record before retaining an external memory.

    A stable receipt is also the Hindsight tag, so retrying an interrupted request does
    not mint a second logical event. New operational writes require local provenance.
    """
    receipt = event_key or uuid4().hex
    safe_content = private_text(content, guest_name)
    if not EVENT_MARKER.search(safe_content):
        safe_content = f"[ShiftMemory event {receipt}] {safe_content}"
    provenance_json = json.dumps(provenance or {}, sort_keys=True)
    with closing(connect()) as conn, conn:
        # Serialize event-key claim so concurrent retries cannot both retain it.
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute("SELECT status,receipt,error,content,provenance FROM memory_outbox WHERE event_key=?", (receipt,)).fetchone()
        if existing and existing["status"] == "ready":
            return {"memory_message": None, "memory_receipt": existing["receipt"] or receipt, "memory_status": "ready"}
        if existing and existing["status"] == "sending" and not retrying:
            return {"memory_message": None, "memory_receipt": existing["receipt"] or receipt, "memory_status": "saving"}
        if existing:
            safe_content = existing["content"]
            conn.execute("UPDATE memory_outbox SET status='sending',updated_at=? WHERE event_key=?",
                         (datetime.now(timezone.utc).isoformat(), receipt))
        elif not provenance:
            conn.execute(
                """INSERT INTO memory_outbox(event_key,content,guest_name,provenance,receipt,status,error,updated_at)
                   VALUES (?,?,?,?,?,'suppressed',?,?)""",
                (receipt, safe_content, guest_name, provenance_json, receipt,
                 "Memory save skipped because local provenance is required.",
                 datetime.now(timezone.utc).isoformat()),
            )
            return {"memory_message": "Memory save skipped because local provenance is required.",
                    "memory_receipt": None, "memory_status": "suppressed"}
        else:
            conn.execute("INSERT INTO memory_outbox(event_key,content,guest_name,provenance,receipt,status,updated_at) VALUES (?,?,?,?,?,'sending',?)",
                         (receipt, safe_content, guest_name, provenance_json, receipt, datetime.now(timezone.utc).isoformat()))
    warning = retain(safe_content, receipt)
    if warning is MEMORY_DISABLED:
        message = "Hindsight is unavailable in this environment. The record is saved in SQLite only."
        with closing(connect()) as conn, conn:
            conn.execute("UPDATE memory_outbox SET status='suppressed',error=?,updated_at=? WHERE event_key=?",
                         (message, datetime.now(timezone.utc).isoformat(), receipt))
        return {"memory_message": message, "memory_receipt": None, "memory_status": "off"}
    with closing(connect()) as conn, conn:
        conn.execute("UPDATE memory_outbox SET status=?,error=?,attempts=attempts+1,updated_at=? WHERE event_key=?",
                     ("failed" if warning else "ready", warning, datetime.now(timezone.utc).isoformat(), receipt))
    return {"memory_message": warning, "memory_receipt": None if warning else receipt,
            "memory_status": "failed" if warning else "ready"}


def retry_pending_memories(limit: int = 20) -> list[dict]:
    """Retry pending/failed events with bounded exponential backoff.

    The outbox is deliberately retried by an authenticated operation rather than a
    startup side effect, so an unavailable provider cannot block local operations.
    """
    with closing(connect()) as conn:
        rows = [dict(row) for row in conn.execute(
            "SELECT event_key,content,guest_name,provenance,attempts,updated_at,status FROM memory_outbox WHERE status IN ('pending','failed','sending') AND attempts < 5 ORDER BY updated_at,id LIMIT ?", (limit,)
        )]
    now = datetime.now(timezone.utc)
    eligible = []
    for row in rows:
        try:
            updated = datetime.fromisoformat(row["updated_at"]).astimezone(timezone.utc)
        except (TypeError, ValueError):
            updated = datetime.min.replace(tzinfo=timezone.utc)
        # A retained-but-unrecorded crash can leave a sending row. Leave it for a
        # minute before reclaiming; ordinary failures use 2, 4, 8, 16, 32 seconds,
        # which avoids hammering the provider while keeping manual retries practical.
        wait_seconds = 60 if row["status"] == "sending" else 2 ** max(1, row["attempts"])
        if now - updated >= timedelta(seconds=wait_seconds):
            eligible.append(row)
    retried = []
    for row in eligible:
        if not retryable_provenance(row["provenance"]):
            with closing(connect()) as conn, conn:
                conn.execute(
                    "UPDATE memory_outbox SET status='suppressed',error=?,updated_at=? WHERE event_key=?",
                    ("Source is no longer current; provider retry suppressed.", now.isoformat(), row["event_key"]),
                )
            continue
        retried.append(store_event(row["content"], row["guest_name"], row["event_key"], retrying=True))
    return retried


def load_provenance(value) -> dict | None:
    try:
        provenance = json.loads(value or "{}") if isinstance(value, str) else value
    except (TypeError, json.JSONDecodeError):
        return None
    return provenance if isinstance(provenance, dict) else None


def source_is_current(conn, provenance: dict) -> bool:
    """Evaluate provenance against exact local state without trusting cloud text."""
    kind = provenance.get("kind")
    if kind == "complaint":
        complaint_id = provenance.get("complaint_id")
        row = conn.execute("SELECT status,updated_at FROM complaints WHERE id=?", (complaint_id,)).fetchone()
        superseded = conn.execute(
            "SELECT 1 FROM complaints WHERE supersedes_id=? LIMIT 1", (complaint_id,)
        ).fetchone()
        return bool(row and not superseded and row["status"] != "cancelled"
                    and row["updated_at"] == provenance.get("revision"))
    if kind == "outcome":
        row = conn.execute(
            """SELECT c.status,c.updated_at FROM outcomes o JOIN complaints c ON c.id=o.complaint_id
               WHERE o.id=? AND o.complaint_id=?""",
            (provenance.get("outcome_id"), provenance.get("complaint_id")),
        ).fetchone()
        superseded = conn.execute(
            "SELECT 1 FROM complaints WHERE supersedes_id=? LIMIT 1", (provenance.get("complaint_id"),)
        ).fetchone()
        return bool(row and not superseded and row["status"] != "cancelled"
                    and row["updated_at"] == provenance.get("revision"))
    if kind == "note":
        return bool(conn.execute("SELECT 1 FROM staff_notes WHERE id=? AND guest_id=?",
                                 (provenance.get("note_id"), provenance.get("guest_id"))).fetchone())
    if kind == "guest":
        row = conn.execute("SELECT preferences,needs,note FROM guests WHERE id=?",
                           (provenance.get("guest_id"),)).fetchone()
        return bool(row and provenance_fingerprint(row["preferences"], row["needs"], row["note"])
                    == provenance.get("fingerprint"))
    if kind == "task":
        row = conn.execute("SELECT room,guest_id,description,deadline,status FROM tasks WHERE id=?",
                           (provenance.get("task_id"),)).fetchone()
        return bool(row and row["status"] in ("open", "awaiting_check")
                    and provenance_fingerprint(row["room"], row["guest_id"], row["description"],
                                                row["deadline"], row["status"])
                    == provenance.get("fingerprint"))
    return False


def retryable_provenance(value) -> bool:
    """Do not send a stale or unprovenanced operational event during retry."""
    provenance = load_provenance(value)
    if not provenance:
        return False
    # Corrections are intentionally retained only as audit context and are never
    # returned as operational evidence.
    if provenance.get("kind") == "correction":
        return True
    with closing(connect()) as conn:
        return source_is_current(conn, provenance)


def _current_provenance(event_key: str) -> bool:
    """Check whether a recalled, locally-tagged event remains an operational fact."""
    with closing(connect()) as conn:
        source = conn.execute(
            "SELECT status,provenance FROM memory_outbox WHERE event_key=?", (event_key,)
        ).fetchone()
        if not source or source["status"] != "ready":
            return False
        provenance = load_provenance(source["provenance"])
        if provenance is None:
            return False
        return source_is_current(conn, provenance)


def current_complaint_evidence(complaint_id: int) -> dict:
    """Return the current local provenance ledger for a complaint.

    This is deliberately not a cloud-history browser.  It exposes only ready
    events whose local SQLite source still matches their recorded revision, so a
    cancellation, amendment, supersession, missing provenance row, or correction
    event cannot be mistaken for current operational evidence.
    """
    operational: list[dict] = []
    suppressed = 0
    with closing(connect()) as conn:
        rows = conn.execute(
            "SELECT event_key,content,provenance,status,updated_at FROM memory_outbox ORDER BY id",
        )
        for row in rows:
            provenance = load_provenance(row["provenance"])
            if not provenance or provenance.get("complaint_id") != complaint_id:
                continue
            if row["status"] == "ready" and source_is_current(conn, provenance):
                summary = EVENT_MARKER.sub("", row["content"]).strip()
                operational.append({
                    "event_key": row["event_key"],
                    "kind": provenance.get("kind"),
                    "saved_at": row["updated_at"],
                    "summary": summary,
                })
            else:
                suppressed += 1
    return {"operational": operational, "suppressed_count": suppressed}


def recall_evidence(query, *, rooms=(), guest_id=None, category=None, receipt=None):
    """Return only current, locally-provenanced evidence for operational use.

    Cloud records cannot be deleted retrospectively.  A recalled record without a
    ready local provenance row, or whose source is no longer current, is therefore
    deliberately discarded rather than passed to an operational response.
    """
    try:
        sdk, bank = client_settings()
        options = {"tags": [f"shiftmemory-event-{receipt}"], "tags_match": "any_strict"} if receipt else {}
        with sdk as client:
            response = client.recall(bank_id=bank, query=private_text(query), include_chunks=True,
                                  budget="mid", max_tokens=1400, **options)
    except MemoryNotConfigured:
        return {"memories": [], "historical_memories": [], "memory_status": "off"}
    except Exception as error:
        return {"memories": [], "historical_memories": [], "memory_status": "failed",
                "memory_error": f"Hindsight recall failed: {type(error).__name__}."}
    chunks = response.chunks or {}
    found, suppressed = [], 0
    for result in response.results:
        source = chunks.get(result.chunk_id)
        evidence = source.text if source else result.text
        if rooms and not any(re.search(rf"\broom\s+{room}\b", evidence, re.I) for room in rooms):
            continue
        if guest_id is not None and not re.search(rf"\bguest\s+id\s+{guest_id}\b", evidence, re.I):
            continue
        if category and not re.search(rf"\b{re.escape(category)}\b", evidence, re.I):
            continue
        marker = EVENT_MARKER.search(evidence)
        if marker and _current_provenance(marker.group(1).lower()):
            if evidence not in found:
                found.append(evidence)
        else:
            # Do not expose untagged, cancelled, amended, superseded, or correction
            # content to operational routes.  SQLite remains the auditable source.
            suppressed += 1
    return {"memories": found, "historical_memories": [],
            "memory_status": "ready" if found else ("suppressed" if suppressed else "no_history")}


def reflect_pattern(query, evidence):
    try:
        sdk, bank = client_settings()
        with sdk as client:
            response = client.reflect(
                bank_id=bank, query=private_text(query), include_facts=True, max_tokens=450,
                context="Explain only patterns supported by the following evidence. "
                        "If evidence conflicts, show both accounts and ask staff to verify.\n"
                        + private_text("\n".join(evidence)),
            )
        if not response.based_on:
            return {"reflection_notice": "Hindsight returned no supporting facts for a reflection."}
        return {"reflection": response.text}
    except MemoryNotConfigured:
        return {"reflection_notice": "Hindsight memory is unavailable in this environment."}
    except Exception as error:
        return {"reflection_error": f"Hindsight reflect failed: {type(error).__name__}."}
