"""Stage 4 delivery checks for reset, API quotas and outbound keys."""
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import database
from app.main import app
from app.privacy import redact_outbound
from app.rate_limit import RateLimit
import seed


STAFF_TOKEN = "Z9rQ2_xLm7Vd4Np8Hs1Wk6Cy0Bg5Tf3J"
ADMIN_TOKEN = "R4vM8q_X2Ld7Hs0Kc5Wp9By1Gn6Tf3Ja"


class DeliveryTests(unittest.TestCase):
    def test_reset_restores_fixture_without_cloud_calls(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(database, "DB_PATH", Path(temp) / "reset.db"))
        sdk = self.enterContext(patch("app.memory.Hindsight"))
        seeding_sdk = self.enterContext(patch("seed.Hindsight"))
        auth = {"Authorization": f"Bearer {ADMIN_TOKEN}"}
        with patch.dict(os.environ, {"SHIFTMEMORY_ENV": "protected_demo", "SHIFTMEMORY_DEMO_MODE": "true",
                                     "SHIFTMEMORY_STAFF_TOKEN": STAFF_TOKEN, "SHIFTMEMORY_ADMIN_TOKEN": ADMIN_TOKEN}), TestClient(app) as client:
            with closing(database.connect()) as conn, conn:
                guest = conn.execute("SELECT id FROM guests WHERE name='Mr. Rao'").fetchone()[0]
                conn.execute("INSERT INTO staff_notes(guest_id,text,staff_name) VALUES (?, 'local note', 'Test')", (guest,))
                complaint_id = conn.execute("INSERT INTO complaints(room,category,description) VALUES (304,'ac','local complaint')").lastrowid
                conn.execute("INSERT INTO outcomes(complaint_id,action,action_type,result) VALUES (?, 'Checked unit', 'repair', 'failed')", (complaint_id,))
                conn.execute("INSERT INTO complaint_events(complaint_id,event_type,staff_name) VALUES (?, 'created', 'Test')", (complaint_id,))
                task_id = conn.execute("INSERT INTO tasks(complaint_id,room,description) VALUES (?,304,'local task')", (complaint_id,)).lastrowid
                conn.execute("INSERT INTO task_events(task_id,event_type,staff_name) VALUES (?, 'created', 'Test')", (task_id,))
                conn.execute("UPDATE rooms SET status='occupied' WHERE number=308")
                conn.execute("INSERT INTO memory_seed VALUES ('retained-bank','stage2-v1')")
            self.assertEqual(client.post("/reset", json={"confirm": False}, headers=auth).status_code, 400)
            with closing(database.connect()) as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM complaints").fetchone()[0], 39)
            self.assertEqual(client.post("/reset", json={"confirm": True}, headers=auth).json(),
                             {"reset": True, "memory_changed": False})
            with closing(database.connect()) as conn:
                counts = {table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                          for table in ("rooms", "guests", "complaints", "outcomes", "tasks", "staff_notes")}
                self.assertEqual(counts, {"rooms": 20, "guests": 40, "complaints": 38,
                                          "outcomes": 38, "tasks": 5, "staff_notes": 0})
                self.assertEqual(conn.execute("SELECT id FROM guests WHERE name='Mr. Rao'").fetchone()[0], guest)
                self.assertEqual(conn.execute("SELECT status FROM rooms WHERE number=308").fetchone()[0], "vacant")
                self.assertEqual(conn.execute("SELECT bank_id FROM memory_seed").fetchone()[0], "retained-bank")
        sdk.assert_not_called()
        seeding_sdk.assert_not_called()

    def test_reset_rolls_back_when_fixture_recreation_fails(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(database, "DB_PATH", Path(temp) / "reset-rollback.db"))
        auth = {"Authorization": f"Bearer {ADMIN_TOKEN}"}
        with patch.dict(os.environ, {"SHIFTMEMORY_ENV": "protected_demo", "SHIFTMEMORY_DEMO_MODE": "true",
                                     "SHIFTMEMORY_STAFF_TOKEN": STAFF_TOKEN, "SHIFTMEMORY_ADMIN_TOKEN": ADMIN_TOKEN}), TestClient(app) as client:
            with closing(database.connect()) as conn, conn:
                complaint_id = conn.execute("INSERT INTO complaints(room,category,description) VALUES (304,'ac','retain me')").lastrowid
                conn.execute("INSERT INTO outcomes(complaint_id,action,action_type,result) VALUES (?, 'Checked unit', 'repair', 'failed')", (complaint_id,))
                conn.execute("INSERT INTO complaint_events(complaint_id,event_type,staff_name) VALUES (?, 'created', 'Test')", (complaint_id,))
                task_id = conn.execute("INSERT INTO tasks(complaint_id,room,description) VALUES (?,304,'retain task')", (complaint_id,)).lastrowid
                conn.execute("INSERT INTO task_events(task_id,event_type,staff_name) VALUES (?, 'created', 'Test')", (task_id,))
                before = {table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                          for table in ("complaints", "outcomes", "tasks", "complaint_events", "task_events")}
            malformed_rooms = list(seed.ROOMS) + [(999, 9, "broken")]
            with patch.object(seed, "ROOMS", malformed_rooms), self.assertRaises(sqlite3.ProgrammingError):
                client.post("/reset", json={"confirm": True}, headers=auth)
            with closing(database.connect()) as conn:
                after = {table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                         for table in before}
                self.assertEqual(after, before)
                self.assertEqual(conn.execute("SELECT description FROM complaints WHERE id=?", (complaint_id,)).fetchone()[0], "retain me")
                self.assertEqual(conn.execute("SELECT description FROM tasks WHERE id=?", (task_id,)).fetchone()[0], "retain task")

    def test_api_rate_limit_expires_and_returns_retry_after(self):
        limiter = RateLimit(limit=2)
        self.assertTrue(limiter.allow("a", 0))
        self.assertTrue(limiter.allow("a", 1))
        self.assertFalse(limiter.allow("a", 2))
        self.assertTrue(limiter.allow("b", 2))
        self.assertTrue(limiter.allow("a", 60))
        with patch("app.main.rate_limit") as counter:
            counter.allow.return_value = False
            client = TestClient(app)
            metered = client.post("/ask", json={"text": "Room 204"})
            self.assertEqual(metered.status_code, 429)
            self.assertEqual(metered.headers["Retry-After"], "60")
            self.assertEqual(client.get("/health").json(), {"status": "ok"})

    def test_outbound_key_and_phone_redaction_preserves_hotel_facts(self):
        with patch.dict(os.environ, {"GROQ_API_KEY": "sample-key-groq", "HINDSIGHT_API_KEY": "sample-key-hindsight"}):
            text = "Room 204. sample-key-groq sample-key-hindsight. Call (020) 7946 0958."
            self.assertEqual(redact_outbound(text),
                             "Room 204. [secret removed] [secret removed]. Call [phone removed].")
