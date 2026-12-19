"""SQLite storage for exact ShiftMemory operational facts."""
from __future__ import annotations
import sqlite3
import os
import tempfile
from contextlib import closing
from pathlib import Path

DB_PATH = Path(os.environ.get("SHIFTMEMORY_DB_PATH", Path(__file__).resolve().parents[1] / "shiftmemory.db"))


def database_is_temporary() -> bool:
    """Identify an intentionally disposable database location without exposing it."""
    try:
        DB_PATH.resolve().relative_to(Path(tempfile.gettempdir()).resolve())
        return True
    except ValueError:
        return False

SCHEMA = """
CREATE TABLE IF NOT EXISTS guests(id INTEGER PRIMARY KEY, name TEXT UNIQUE, phone TEXT UNIQUE, preferences TEXT DEFAULT '', needs TEXT DEFAULT '', note TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS rooms(number INTEGER PRIMARY KEY, floor INTEGER, room_type TEXT, view TEXT, near_lift INTEGER, noise TEXT, status TEXT, description TEXT);
CREATE TABLE IF NOT EXISTS complaints(id INTEGER PRIMARY KEY, room INTEGER, guest_id INTEGER REFERENCES guests(id), category TEXT, description TEXT, promise TEXT, deadline TEXT, status TEXT DEFAULT 'open', shift TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT, assigned_to TEXT, cancellation_reason TEXT, cancelled_by TEXT, cancelled_at TEXT, supersedes_id INTEGER REFERENCES complaints(id), idempotency_key TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS outcomes(id INTEGER PRIMARY KEY, complaint_id INTEGER REFERENCES complaints(id) ON DELETE RESTRICT, action TEXT, action_type TEXT, result TEXT, result_note TEXT DEFAULT '', staff_name TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY, complaint_id INTEGER REFERENCES complaints(id) ON DELETE RESTRICT, room INTEGER, guest_id INTEGER, description TEXT, deadline TEXT, status TEXT DEFAULT 'open', shift TEXT, assigned_to TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP, completed_at TEXT, cancelled_at TEXT);
CREATE TABLE IF NOT EXISTS staff_notes(
    id INTEGER PRIMARY KEY,
    guest_id INTEGER NOT NULL REFERENCES guests(id),
    text TEXT NOT NULL,
    staff_name TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS complaint_events(id INTEGER PRIMARY KEY, complaint_id INTEGER NOT NULL REFERENCES complaints(id) ON DELETE RESTRICT, event_type TEXT NOT NULL, staff_name TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS memory_outbox(id INTEGER PRIMARY KEY, event_key TEXT NOT NULL UNIQUE, content TEXT NOT NULL, guest_name TEXT, provenance TEXT NOT NULL DEFAULT '{}', status TEXT NOT NULL DEFAULT 'pending', receipt TEXT, error TEXT, attempts INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS task_events(id INTEGER PRIMARY KEY, task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT, event_type TEXT NOT NULL, staff_name TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS idx_complaints_active ON complaints(status, shift, deadline, created_at);
CREATE INDEX IF NOT EXISTS idx_complaints_room_category ON complaints(room, category, created_at);
CREATE INDEX IF NOT EXISTS idx_complaints_guest ON complaints(guest_id, created_at);
CREATE INDEX IF NOT EXISTS idx_outcomes_complaint ON outcomes(complaint_id, created_at);
CREATE INDEX IF NOT EXISTS idx_events_complaint ON complaint_events(complaint_id, created_at);
"""

def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 10000")
    return conn

def initialise() -> None:
    with closing(connect()) as conn, conn:
        # Establish WAL only during controlled initialization, not on every request.
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        # Additive migrations preserve existing sample/demo databases without rewriting them.
        columns = {row[1] for row in conn.execute("PRAGMA table_info(complaints)")}
        for name, definition in {
            "updated_at": "TEXT", "shift": "TEXT", "assigned_to": "TEXT", "cancellation_reason": "TEXT",
            "cancelled_by": "TEXT", "cancelled_at": "TEXT", "supersedes_id": "INTEGER",
            "idempotency_key": "TEXT",
        }.items():
            if name not in columns:
                conn.execute(f"ALTER TABLE complaints ADD COLUMN {name} {definition}")
        outcome_columns = {row[1] for row in conn.execute("PRAGMA table_info(outcomes)")}
        if "result_note" not in outcome_columns:
            conn.execute("ALTER TABLE outcomes ADD COLUMN result_note TEXT DEFAULT ''")
        task_columns = {row[1] for row in conn.execute("PRAGMA table_info(tasks)")}
        for name, definition in {"complaint_id": "INTEGER", "shift": "TEXT", "assigned_to": "TEXT", "created_at": "TEXT", "completed_at": "TEXT", "cancelled_at": "TEXT"}.items():
            if name not in task_columns:
                conn.execute(f"ALTER TABLE tasks ADD COLUMN {name} {definition}")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_active ON tasks(status, deadline, assigned_to)")
        outbox_columns = {row[1] for row in conn.execute("PRAGMA table_info(memory_outbox)")}
        if "provenance" not in outbox_columns:
            conn.execute("ALTER TABLE memory_outbox ADD COLUMN provenance TEXT NOT NULL DEFAULT '{}'")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_complaint_idempotency ON complaints(idempotency_key) WHERE idempotency_key IS NOT NULL")
