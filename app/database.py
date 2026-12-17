"""SQLite storage for exact ShiftMemory operational facts."""
from __future__ import annotations
import sqlite3
import os
from contextlib import closing
from pathlib import Path

DB_PATH = Path(os.environ.get("SHIFTMEMORY_DB_PATH", Path(__file__).resolve().parents[1] / "shiftmemory.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS guests(id INTEGER PRIMARY KEY, name TEXT UNIQUE, phone TEXT UNIQUE, preferences TEXT DEFAULT '', needs TEXT DEFAULT '', note TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS rooms(number INTEGER PRIMARY KEY, floor INTEGER, room_type TEXT, view TEXT, near_lift INTEGER, noise TEXT, status TEXT, description TEXT);
CREATE TABLE IF NOT EXISTS complaints(id INTEGER PRIMARY KEY, room INTEGER, guest_id INTEGER, category TEXT, description TEXT, promise TEXT, deadline TEXT, status TEXT DEFAULT 'open', created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS outcomes(id INTEGER PRIMARY KEY, complaint_id INTEGER, action TEXT, action_type TEXT, result TEXT, staff_name TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY, room INTEGER, guest_id INTEGER, description TEXT, deadline TEXT, status TEXT DEFAULT 'open');
CREATE TABLE IF NOT EXISTS staff_notes(
    id INTEGER PRIMARY KEY,
    guest_id INTEGER NOT NULL REFERENCES guests(id),
    text TEXT NOT NULL,
    staff_name TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn

def initialise() -> None:
    with closing(connect()) as conn, conn:
        conn.executescript(SCHEMA)
