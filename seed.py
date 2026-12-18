"""Seed SQLite and optionally publish the fictional experience to Hindsight."""
import argparse
import json
import os
from contextlib import closing
from datetime import datetime, timedelta

from dotenv import load_dotenv
from hindsight_client import Hindsight

from app.database import connect, initialise
from app.memory import provenance_fingerprint
from app.privacy import redact_phones
from app.sample_data import GUEST_DETAILS, HISTORY, OPEN_TASKS, ROOMS

SEED_VERSION = "stage2-v1"


def seed_event_key(index: int) -> str:
    """Reserve a stable event-key range for provenance-verified seed history."""
    return f"{(1 << 121) + index:032x}"


def seed_sqlite(*, only_if_empty: bool = False, reset: bool = False):
    """Add the complete fixture once, filling gaps in the earlier partial seed."""
    initialise()
    with closing(connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        if only_if_empty and conn.execute("""
            SELECT EXISTS(SELECT 1 FROM rooms)
                OR EXISTS(SELECT 1 FROM guests)
                OR EXISTS(SELECT 1 FROM complaints)
                OR EXISTS(SELECT 1 FROM outcomes)
                OR EXISTS(SELECT 1 FROM tasks)
        """).fetchone()[0]:
            return None
        conn.execute("""CREATE TABLE IF NOT EXISTS sample_seed (
            version TEXT PRIMARY KEY, seeded_at TEXT NOT NULL
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS memory_seed (
            bank_id TEXT NOT NULL, version TEXT NOT NULL,
            PRIMARY KEY (bank_id, version)
        )""")
        names = sorted({row[2] for row in HISTORY} | {row[1] for row in OPEN_TASKS})
        if reset:
            # Preserve IDs for fixture guests already referenced by cloud memories.
            # Event tables reference their parent operational rows with RESTRICT.
            # Delete dependants first while the enclosing IMMEDIATE transaction still
            # guarantees all-or-nothing reset semantics.
            for table in ("task_events", "complaint_events", "staff_notes", "outcomes",
                          "tasks", "complaints", "rooms", "sample_seed"):
                conn.execute(f"DELETE FROM {table}")
            guest_slots = ",".join("?" for _ in names)
            conn.execute(f"DELETE FROM guests WHERE name NOT IN ({guest_slots})", names)
        previous = conn.execute(
            "SELECT seeded_at FROM sample_seed WHERE version=?", (SEED_VERSION,)
        ).fetchone()
        if previous:
            return datetime.fromisoformat(previous["seeded_at"])

        now = datetime.now().replace(microsecond=0)
        conn.executemany("INSERT OR IGNORE INTO rooms VALUES (?,?,?,?,?,?,?,?)", ROOMS)
        details = {name: (pref, needs, note) for name, pref, needs, note in GUEST_DETAILS}
        used_phones = {row["phone"] for row in conn.execute("SELECT phone FROM guests")}
        phone_number = 1
        guest_ids = {}
        for name in names:
            row = conn.execute("SELECT id FROM guests WHERE name=?", (name,)).fetchone()
            if row:
                guest_ids[name] = row["id"]
                if reset or name in details:
                    conn.execute(
                        "UPDATE guests SET preferences=?,needs=?,note=? WHERE id=?",
                        (*details.get(name, ("", "", "")), row["id"]),
                    )
                continue
            while f"90000{phone_number:05d}" in used_phones:
                phone_number += 1
            phone = f"90000{phone_number:05d}"
            used_phones.add(phone)
            guest_ids[name] = conn.execute(
                "INSERT INTO guests(name,phone,preferences,needs,note) VALUES (?,?,?,?,?)",
                (name, phone, *details.get(name, ("", "", ""))),
            ).lastrowid

        for days, room, name, category, issue, action, kind, result in HISTORY:
            when = (now - timedelta(days=days)).isoformat()
            status = "awaiting_check" if result == "conflicting" else "closed"
            complaint_id = conn.execute(
                """INSERT INTO complaints(room,guest_id,category,description,status,created_at,updated_at)
                   VALUES (?,?,?,?,?,?,?)""",
                (room, guest_ids[name], category, issue, status, when, when),
            ).lastrowid
            conn.execute(
                """INSERT INTO outcomes(complaint_id,action,action_type,result,staff_name,created_at)
                   VALUES (?,?,?,?,?,?)""",
                (complaint_id, action, kind, result, "Demo reception", when),
            )

        for room, name, description, minutes in OPEN_TASKS:
            guest_id = guest_ids[name]
            deadline = (
                "at check-in" if minutes is None else
                (now + timedelta(minutes=minutes)).isoformat()
            )
            existing = conn.execute(
                """SELECT id,guest_id FROM tasks WHERE room IS ? AND description=?
                   AND (guest_id=? OR (guest_id IS NULL AND status='open'))
                   ORDER BY guest_id IS NULL, id LIMIT 1""",
                (room, description, guest_id),
            ).fetchone()
            if existing is None:
                conn.execute(
                    "INSERT INTO tasks(room,guest_id,description,deadline) VALUES (?,?,?,?)",
                    (room, guest_id, description, deadline),
                )
            elif existing["guest_id"] is None:
                conn.execute(
                    "UPDATE tasks SET guest_id=?,deadline=? WHERE id=?",
                    (guest_id, deadline, existing["id"]),
                )
        conn.execute("INSERT INTO sample_seed VALUES (?,?)", (SEED_VERSION, now.isoformat()))
        return now


def experience(guest_ids, now):
    """Use the same fictional history and IDs as SQLite."""
    items = []

    def add(content, when, receipt=None):
        if receipt:
            content = f"[ShiftMemory event {receipt}] {content}"
        items.append({
            "content": redact_phones(content),
            "timestamp": when.astimezone().isoformat(),
            "document_id": f"shiftmemory-{SEED_VERSION}-{len(items) + 1:03d}",
            "update_mode": "replace",
        })

    for index, (days, room, name, category, issue, action, kind, result) in enumerate(HISTORY):
        when = now - timedelta(days=days)
        subject = f"In room {room}, guest ID {guest_ids[name]}"
        add(f"{subject} reported {category}: {issue}. Demo reception logged the complaint.",
            when, seed_event_key(index * 2))
        add(f"For room {room}, guest ID {guest_ids[name]}, Demo reception recorded "
            f"the {kind} action '{action}' for {category}. The result was '{result}'.",
            when, seed_event_key(index * 2 + 1))
    history_count = len(HISTORY) * 2
    for index, (name, preferences, needs, note) in enumerate(GUEST_DETAILS):
        add(f"Demo reception recorded that guest ID {guest_ids[name]} prefers "
            f"{preferences}, has needs listed as {needs}, and has this staff note: {note}",
            now, seed_event_key(history_count + index))
    for index, (room, name, description, minutes) in enumerate(OPEN_TASKS):
        place = f"room {room}" if room is not None else "an unassigned room"
        deadline = "at check-in" if minutes is None else (now + timedelta(minutes=minutes)).isoformat()
        add(f"Demo reception recorded an open task for guest ID {guest_ids[name]} in "
            f"{place}: {description}. Deadline: {deadline}.",
            now, seed_event_key(history_count + len(GUEST_DETAILS) + index))
    return items


def record_seed_provenance(conn, now, guest_ids, items):
    """Link retained seed complaint/outcome sentences to authoritative SQLite rows.

    Existing cloud records have no reliable provenance and therefore remain
    suppressed.  New, freshly seeded rehearsal banks carry stable markers and
    local outbox rows so their fictional repair history can be recalled safely.
    """
    saved_at = datetime.now().astimezone().isoformat()
    for index, (days, room, name, category, issue, action, kind, _result) in enumerate(HISTORY):
        when = (now - timedelta(days=days)).isoformat()
        source = conn.execute(
            """SELECT c.id complaint_id,c.updated_at,o.id outcome_id
               FROM complaints c JOIN outcomes o ON o.complaint_id=c.id
               WHERE c.room=? AND c.guest_id=? AND c.category=? AND c.description=?
                 AND c.created_at=? AND o.action=? AND o.action_type=? AND o.created_at=?
               ORDER BY c.id DESC,o.id DESC LIMIT 1""",
            (room, guest_ids[name], category, issue, when, action, kind, when),
        ).fetchone()
        if source is None:
            raise RuntimeError("Seed provenance source was not found in SQLite.")
        entries = (
            (seed_event_key(index * 2), items[index * 2]["content"], {
                "kind": "complaint", "complaint_id": source["complaint_id"],
                "revision": source["updated_at"],
            }),
            (seed_event_key(index * 2 + 1), items[index * 2 + 1]["content"], {
                "kind": "outcome", "complaint_id": source["complaint_id"],
                "outcome_id": source["outcome_id"], "revision": source["updated_at"],
            }),
        )
        for event_key, content, provenance in entries:
            conn.execute(
                """INSERT OR IGNORE INTO memory_outbox(event_key,content,provenance,receipt,status,attempts,updated_at)
                   VALUES (?,?,?,?, 'ready', 1, ?)""",
                (event_key, content, json.dumps(provenance, sort_keys=True), event_key, saved_at),
            )
    history_count = len(HISTORY) * 2
    for index, (name, _preferences, _needs, _note) in enumerate(GUEST_DETAILS):
        guest = conn.execute("SELECT id,preferences,needs,note FROM guests WHERE id=?", (guest_ids[name],)).fetchone()
        if guest is None:
            raise RuntimeError("Seed guest provenance source was not found in SQLite.")
        provenance = {
            "kind": "guest", "guest_id": guest["id"],
            "fingerprint": provenance_fingerprint(guest["preferences"], guest["needs"], guest["note"]),
        }
        event_key = seed_event_key(history_count + index)
        conn.execute(
            """INSERT OR IGNORE INTO memory_outbox(event_key,content,provenance,receipt,status,attempts,updated_at)
               VALUES (?,?,?,?, 'ready', 1, ?)""",
            (event_key, items[history_count + index]["content"], json.dumps(provenance, sort_keys=True), event_key, saved_at),
        )
    task_offset = history_count + len(GUEST_DETAILS)
    for index, (room, name, description, minutes) in enumerate(OPEN_TASKS):
        deadline = "at check-in" if minutes is None else (now + timedelta(minutes=minutes)).isoformat()
        task = conn.execute(
            """SELECT id,room,guest_id,description,deadline,status FROM tasks
               WHERE room IS ? AND guest_id=? AND description=? AND deadline=?
               ORDER BY id DESC LIMIT 1""",
            (room, guest_ids[name], description, deadline),
        ).fetchone()
        if task is None:
            raise RuntimeError("Seed task provenance source was not found in SQLite.")
        provenance = {
            "kind": "task", "task_id": task["id"],
            "fingerprint": provenance_fingerprint(task["room"], task["guest_id"], task["description"],
                                                    task["deadline"], task["status"]),
        }
        event_key = seed_event_key(task_offset + index)
        conn.execute(
            """INSERT OR IGNORE INTO memory_outbox(event_key,content,provenance,receipt,status,attempts,updated_at)
               VALUES (?,?,?,?, 'ready', 1, ?)""",
            (event_key, items[task_offset + index]["content"], json.dumps(provenance, sort_keys=True), event_key, saved_at),
        )


def seed_memory(now):
    """Mark this bank/version complete only after a successful synchronous batch."""
    load_dotenv()
    bank_id = os.environ["BANK_ID"]
    with closing(connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        key = (bank_id, SEED_VERSION)
        if conn.execute("SELECT 1 FROM memory_seed WHERE bank_id=? AND version=?", key).fetchone():
            return False
        guest_ids = {row["name"]: row["id"] for row in conn.execute("SELECT id,name FROM guests")}
        items = experience(guest_ids, now)
        with Hindsight(
            base_url=os.environ["HINDSIGHT_BASE_URL"],
            api_key=os.environ["HINDSIGHT_API_KEY"],
        ) as client:
            result = client.retain_batch(bank_id=bank_id, items=items, retain_async=False)
        if not result.success or result.items_count != len(items):
            raise RuntimeError("Hindsight did not confirm the complete sample batch.")
        record_seed_provenance(conn, now, guest_ids, items)
        conn.execute("INSERT INTO memory_seed VALUES (?,?)", key)
        return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--memory", action="store_true")
    args = parser.parse_args()
    now = seed_sqlite()
    print("SQLite sample data ready.")
    if args.memory:
        print("Hindsight sample data seeded." if seed_memory(now) else "Hindsight sample data already seeded.")


if __name__ == "__main__":
    main()
