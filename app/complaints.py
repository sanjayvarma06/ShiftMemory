"""Complaint lifecycle and immutable timeline helpers."""
from __future__ import annotations

import json
from datetime import datetime

ACTIVE = ("draft", "open", "in_progress", "awaiting_verification")
TERMINAL = ("resolved", "cancelled")


def event(conn, complaint_id: int, event_type: str, staff_name: str, detail: dict | None = None) -> int:
    return conn.execute(
        "INSERT INTO complaint_events(complaint_id,event_type,staff_name,detail,created_at) VALUES (?,?,?,?,?)",
        (complaint_id, event_type, staff_name, json.dumps(detail or {}, ensure_ascii=False), datetime.now().isoformat()),
    ).lastrowid


def timeline(conn, complaint_id: int) -> list[dict]:
    events = [dict(row) for row in conn.execute(
        "SELECT id,event_type,staff_name,detail,created_at FROM complaint_events WHERE complaint_id=? ORDER BY id",
        (complaint_id,),
    )]
    for row in events:
        row["detail"] = json.loads(row["detail"] or "{}")
    outcomes = [dict(row) for row in conn.execute(
        "SELECT id,action,action_type,result,result_note,staff_name,created_at FROM outcomes WHERE complaint_id=? ORDER BY id",
        (complaint_id,),
    )]
    task_events = [dict(row) for row in conn.execute(
        """SELECT te.id,te.event_type,te.staff_name,te.detail,te.created_at,t.description
           FROM task_events te JOIN tasks t ON t.id=te.task_id
           WHERE t.complaint_id=? ORDER BY te.id""",
        (complaint_id,),
    )]
    for row in task_events:
        row["detail"] = json.loads(row["detail"] or "{}")
        row["event_type"] = f"task_{row['event_type']}"
        row["action"] = row.pop("description")
    entries = events + [{"event_type": "outcome", **row} for row in outcomes] + task_events
    return sorted(entries, key=lambda row: (row.get("created_at") or "", row["id"]))
