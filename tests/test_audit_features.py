"""Security and complaint-lifecycle regressions introduced by the UI/UX audit."""
import json
import os
import secrets
import tempfile
import unittest
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import database
from app.main import app
from app.schemas import ComplaintExtract
from app.rules import fault_states
from app.security import require_security_configuration

STAFF_TOKEN = "Z9rQ2_xLm7Vd4Np8Hs1Wk6Cy0Bg5Tf3J"
ADMIN_TOKEN = "R4vM8q_X2Ld7Hs0Kc5Wp9By1Gn6Tf3Ja"


class AuditFeatureTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(database, "DB_PATH", Path(folder) / "audit.db"))
        self.enterContext(patch.dict(os.environ, {
            "SHIFTMEMORY_ENV": "production", "SHIFTMEMORY_STAFF_TOKEN": STAFF_TOKEN,
            "SHIFTMEMORY_ADMIN_TOKEN": ADMIN_TOKEN, "SHIFTMEMORY_DEMO_MODE": "false",
        }, clear=False))
        self.client = self.enterContext(TestClient(app))
        self.staff = {"Authorization": f"Bearer {STAFF_TOKEN}"}

    def test_sensitive_routes_require_authentication_and_reset_requires_demo_admin(self):
        self.assertEqual(self.client.get("/guests", params={"q": "Rao"}).status_code, 401)
        self.assertEqual(self.client.post("/reset", json={"confirm": True}, headers=self.staff).status_code, 403)
        self.assertEqual(self.client.post("/reset", json={"confirm": True}, headers={"Authorization": f"Bearer {ADMIN_TOKEN}"}).status_code, 403)

    def test_production_rejects_missing_or_equal_tokens(self):
        with patch.dict(os.environ, {"SHIFTMEMORY_ENV": "production", "SHIFTMEMORY_STAFF_TOKEN": "", "SHIFTMEMORY_ADMIN_TOKEN": ""}, clear=False):
            with self.assertRaises(RuntimeError):
                require_security_configuration()
        with patch.dict(os.environ, {"SHIFTMEMORY_ENV": "production", "SHIFTMEMORY_STAFF_TOKEN": STAFF_TOKEN, "SHIFTMEMORY_ADMIN_TOKEN": STAFF_TOKEN}, clear=False):
            with self.assertRaises(RuntimeError):
                require_security_configuration()
        for weak in ("short", "a" * 32, "password-password-password-password", "abcdefghijklmnopqrstuvwxyzABCDEF"):
            with self.subTest(weak=weak), patch.dict(os.environ, {
                "SHIFTMEMORY_ENV": "production", "SHIFTMEMORY_STAFF_TOKEN": weak,
                "SHIFTMEMORY_ADMIN_TOKEN": ADMIN_TOKEN,
            }, clear=False):
                with self.assertRaises(RuntimeError):
                    require_security_configuration()
        with patch.dict(os.environ, {
            "SHIFTMEMORY_ENV": "production", "SHIFTMEMORY_STAFF_TOKEN": secrets.token_urlsafe(32),
            "SHIFTMEMORY_ADMIN_TOKEN": secrets.token_urlsafe(32),
        }, clear=False):
            require_security_configuration()
        # Render's CSPRNG-generated secret values are standard padded base64.
        with patch.dict(os.environ, {
            "SHIFTMEMORY_ENV": "production",
            "SHIFTMEMORY_STAFF_TOKEN": "pN4x+Vp3/9M0Kf2ZpR7qLs8TnY1bCd4EwG6hJi0=",
            "SHIFTMEMORY_ADMIN_TOKEN": "zW8r/Qm5+Xs2vN7LpC1dHg9TaE4kBj6YuF0oRi3=",
        }, clear=False):
            require_security_configuration()

    def test_only_authenticated_protected_demo_can_reset(self):
        with patch.dict(os.environ, {"SHIFTMEMORY_ENV": "production", "SHIFTMEMORY_DEMO_MODE": "true"}, clear=False):
            self.assertEqual(self.client.post("/reset", json={"confirm": True}, headers={"Authorization": f"Bearer {ADMIN_TOKEN}"}).status_code, 403)
        with patch.dict(os.environ, {"SHIFTMEMORY_ENV": "protected_demo", "SHIFTMEMORY_DEMO_MODE": "true"}, clear=False):
            self.assertEqual(self.client.post("/reset", json={"confirm": True}, headers=self.staff).status_code, 403)
            self.assertEqual(self.client.post("/reset", json={"confirm": False}, headers={"Authorization": f"Bearer {ADMIN_TOKEN}"}).status_code, 400)

    def test_idempotent_lifecycle_cancel_and_memory_off_guest_history(self):
        extracted = ComplaintExtract(room=204, category="ac", description="AC not cooling")
        with patch("app.main.extract_complaint", return_value=extracted), patch("app.main.store_event", return_value={}):
            payload = {"text": "Room 204 AC not cooling", "idempotency_key": "audit-idempotency-key", "memory_on": False}
            first = self.client.post("/complaint", json=payload, headers=self.staff).json()
            second = self.client.post("/complaint", json=payload, headers=self.staff).json()
            self.assertTrue(second["duplicate"])
            complaint_id = first["complaint_id"]
            cancelled = self.client.post(f"/complaint/{complaint_id}/cancel", json={"reason": "Logged in error"}, headers=self.staff)
            self.assertEqual(cancelled.json()["status"], "cancelled")
            self.assertEqual(self.client.get("/briefing", headers=self.staff).status_code, 200)
            reopened = self.client.post(f"/complaint/{complaint_id}/reopen", json={}, headers=self.staff)
            self.assertEqual(reopened.json()["status"], "open")
            guests = self.client.get("/guests", params={"q": "Rao", "memory_on": False}, headers=self.staff).json()
            self.assertTrue(guests["guests"])

    def test_concurrent_idempotency_returns_one_existing_complaint(self):
        extracted = ComplaintExtract(room=204, category="ac", description="AC not cooling")
        payload = {"text": "Room 204 AC not cooling", "idempotency_key": "concurrent-request-key", "memory_on": False}
        with patch("app.main.extract_complaint", return_value=extracted), patch("app.main.store_event", return_value={}):
            def submit():
                return self.client.post("/complaint", json=payload, headers=self.staff)
            with ThreadPoolExecutor(max_workers=4) as pool:
                responses = list(pool.map(lambda _: submit(), range(4)))
        self.assertTrue(all(response.status_code == 200 for response in responses))
        ids = {response.json()["complaint_id"] for response in responses}
        self.assertEqual(len(ids), 1)
        self.assertEqual(sum(bool(response.json().get("duplicate")) for response in responses), 3)

    def test_invalid_or_missing_extracted_room_stays_draft_and_valid_completion_requires_inventory_room(self):
        for extracted in (
            ComplaintExtract(room=None, category="ac", description="AC not cooling"),
            ComplaintExtract(room=999, category="ac", description="AC not cooling"),
        ):
            with self.subTest(room=extracted.room), patch("app.main.extract_complaint", return_value=extracted):
                draft = self.client.post("/complaint", json={"text": "Room issue", "memory_on": False}, headers=self.staff).json()
                self.assertEqual(draft["status"], "draft")
                invalid = self.client.patch(f"/complaint/{draft['complaint_id']}", json={
                    "room": 999, "category": "ac", "description": "AC not cooling", "memory_on": False,
                }, headers=self.staff)
                self.assertEqual(invalid.status_code, 422)
                completed = self.client.patch(f"/complaint/{draft['complaint_id']}", json={
                    "room": 204, "category": "ac", "description": "AC not cooling", "memory_on": False,
                }, headers=self.staff)
                self.assertEqual(completed.status_code, 200)

    def test_shift_context_filters_active_briefing_and_pending_question(self):
        extracted = ComplaintExtract(room=204, category="ac", description="AC not cooling")
        created = {}
        with patch("app.main.extract_complaint", return_value=extracted), patch("app.main.store_event", return_value={}):
            for shift in ("Morning", "Evening", "Night"):
                created[shift] = self.client.post("/complaint", json={
                    "text": f"{shift} complaint", "shift": shift, "memory_on": False,
                }, headers=self.staff).json()["complaint_id"]
        for shift, complaint_id in created.items():
            with self.subTest(shift=shift):
                briefing = self.client.get("/briefing", params={"shift": shift}, headers=self.staff).json()
                active_ids = {item["id"] for items in briefing.values() for item in items if item["kind"] == "complaint"}
                self.assertIn(complaint_id, active_ids)
                self.assertTrue(all(other not in active_ids for name, other in created.items() if name != shift))
                pending = self.client.post("/ask", json={"intent": "pending", "text": "", "shift": shift, "memory_on": False}, headers=self.staff).json()
                pending_ids = {item["id"] for items in pending["briefing"].values() for item in items if item["kind"] == "complaint"}
                self.assertIn(complaint_id, pending_ids)

    def test_operational_recall_suppresses_obsolete_and_unprovenanced_evidence(self):
        from app.memory import recall_evidence, store_event
        now = datetime.now(timezone.utc).isoformat()
        with closing(database.connect()) as conn, conn:
            cancelled_id = conn.execute("INSERT INTO complaints(room,category,description,status,updated_at) VALUES (204,'ac','Cancelled','cancelled',?)", (now,)).lastrowid
            amended_id = conn.execute("INSERT INTO complaints(room,category,description,status,updated_at) VALUES (204,'ac','Amended','open',?)", (now,)).lastrowid
            superseded_id = conn.execute("INSERT INTO complaints(room,category,description,status,updated_at) VALUES (204,'ac','Superseded','open',?)", (now,)).lastrowid
            current_id = conn.execute("INSERT INTO complaints(room,category,description,status,updated_at) VALUES (204,'ac','Current','open',?)", (now,)).lastrowid
            conn.execute("INSERT INTO complaints(room,category,description,status,updated_at,supersedes_id) VALUES (204,'ac','Replacement','open',?,?)", (now, superseded_id))
        with patch("app.memory.retain", return_value=None):
            store_event("Room 204; complaint ac: cancelled source.", event_key="1" * 32,
                        provenance={"kind": "complaint", "complaint_id": cancelled_id, "revision": now})
            store_event("Room 204; complaint ac: amended source.", event_key="2" * 32,
                        provenance={"kind": "complaint", "complaint_id": amended_id, "revision": now})
            store_event("Room 204; complaint ac: superseded source.", event_key="3" * 32,
                        provenance={"kind": "complaint", "complaint_id": superseded_id, "revision": now})
            store_event("Room 204; complaint ac: current source.", event_key="4" * 32,
                        provenance={"kind": "complaint", "complaint_id": current_id, "revision": now})
            store_event("Room 204; complaint ac: correction source.", event_key="5" * 32,
                        provenance={"kind": "correction", "complaint_id": current_id, "revision": now})
        with closing(database.connect()) as conn, conn:
            conn.execute("UPDATE complaints SET updated_at=? WHERE id=?", (datetime.now(timezone.utc).isoformat(), amended_id))
            rows = [row["content"] for row in conn.execute("SELECT content FROM memory_outbox ORDER BY event_key")]
        rows.append("Room 204; complaint ac: unprovenanced cloud source.")

        class FakeSDK:
            def __enter__(self): return self
            def __exit__(self, *_): return False
            def recall(self, **_):
                return SimpleNamespace(chunks={}, results=[SimpleNamespace(chunk_id=str(index), text=text) for index, text in enumerate(rows)])

        with patch("app.memory.client_settings", return_value=(FakeSDK(), "isolated")):
            recalled = recall_evidence("Room 204 AC history", rooms=(204,), category="ac")
        self.assertEqual(len(recalled["memories"]), 1)
        self.assertIn("current source", recalled["memories"][0])
        self.assertEqual(recalled["historical_memories"], [])
        self.assertNotIn("cancelled source", str(recalled))
        self.assertNotIn("amended source", str(recalled))
        self.assertNotIn("superseded source", str(recalled))
        self.assertNotIn("correction source", str(recalled))
        self.assertNotIn("unprovenanced cloud source", str(recalled))

    def test_operational_routes_drop_suppressed_memory_before_answers_or_reflection(self):
        obsolete = {"memories": [], "historical_memories": ["cancelled room history"], "memory_status": "suppressed"}
        with patch("app.intelligence.recall_evidence", return_value=obsolete), \
             patch("app.intelligence.reflect_pattern") as reflect:
            recommendation = self.client.post("/recommend-room", json={"text": "quiet", "memory_on": True}, headers=self.staff).json()
            answer = self.client.post("/ask", json={"text": "Why does room 204 AC keep failing?", "memory_on": True}, headers=self.staff).json()
        self.assertEqual(recommendation["historical_memories"], [])
        self.assertNotIn("cancelled room history", str(recommendation))
        self.assertEqual(answer["historical_memories"], [])
        self.assertNotIn("cancelled room history", str(answer))
        reflect.assert_not_called()

    def test_result_codes_and_verification_drive_fault_rules(self):
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc).isoformat()
        complaint = {"id": 1, "room": 204, "category": "ac", "status": "open", "created_at": now}
        failed = {"complaint_id": 1, "created_at": now, "action_type": "repair", "result": "did_not_last", "action": "Drain"}
        self.assertEqual(len(fault_states([complaint], [failed])[0]["failed_attempts"]), 1)
        unverified = {**failed, "result": "worked_not_verified"}
        self.assertIsNone(fault_states([complaint], [unverified])[0]["resolution"])
        self.assertTrue(fault_states([complaint], [unverified])[0]["unresolved"])
        workaround = {**failed, "action_type": "workaround", "result": "worked"}
        self.assertIsNone(fault_states([complaint], [workaround])[0]["resolution"])
        self.assertTrue(fault_states([complaint], [workaround])[0]["unresolved"])
        service = {**failed, "action_type": "service", "result": "worked"}
        self.assertIsNone(fault_states([complaint], [service])[0]["resolution"])
        self.assertTrue(fault_states([complaint], [service])[0]["unresolved"])
        verified = {**failed, "result": "worked"}
        closed = {**complaint, "status": "resolved"}
        self.assertIsNotNone(fault_states([closed], [verified])[0]["resolution"])

    def test_worked_outcome_is_verified_before_it_can_clear_a_fault(self):
        extracted = ComplaintExtract(room=204, category="ac", description="AC not cooling")
        with patch("app.main.extract_complaint", return_value=extracted), patch("app.main.store_event", return_value={}):
            complaint = self.client.post("/complaint", json={"text": "Room 204 AC not cooling", "memory_on": False}, headers=self.staff).json()
            outcome = self.client.post("/outcome", json={
                "complaint_id": complaint["complaint_id"], "action": "Cleared drain", "action_type": "repair",
                "result": "worked", "result_note": "Guest asked us to verify", "memory_on": False,
            }, headers=self.staff)
            self.assertEqual(outcome.status_code, 200)
            detail = self.client.get(f"/complaint/{complaint['complaint_id']}", headers=self.staff).json()
            self.assertEqual(detail["complaint"]["status"], "awaiting_verification")
            self.assertIn("worked_not_verified", [row["result"] for row in detail["timeline"] if row["event_type"] == "outcome"])
            verified = self.client.post(f"/complaint/{complaint['complaint_id']}/verify", json={"verified": True}, headers=self.staff)
            self.assertEqual(verified.json()["status"], "resolved")
            detail = self.client.get(f"/complaint/{complaint['complaint_id']}", headers=self.staff).json()
            self.assertIn("worked", [row["result"] for row in detail["timeline"] if row["event_type"] == "outcome"])

    def test_failed_verification_marks_the_repair_as_did_not_last(self):
        extracted = ComplaintExtract(room=204, category="ac", description="AC not cooling")
        with patch("app.main.extract_complaint", return_value=extracted), patch("app.main.store_event", return_value={}):
            complaint = self.client.post("/complaint", json={"text": "Room 204 AC not cooling", "memory_on": False}, headers=self.staff).json()
            self.client.post("/outcome", json={
                "complaint_id": complaint["complaint_id"], "action": "Cleared drain", "action_type": "repair",
                "result": "worked", "result_note": "Awaiting guest confirmation", "memory_on": False,
            }, headers=self.staff)
            verified = self.client.post(f"/complaint/{complaint['complaint_id']}/verify", json={"verified": False, "memory_on": False}, headers=self.staff)
        self.assertEqual(verified.json()["status"], "open")
        detail = self.client.get(f"/complaint/{complaint['complaint_id']}", headers=self.staff).json()
        self.assertIn("did_not_last", [row["result"] for row in detail["timeline"] if row["event_type"] == "outcome"])

    def test_verified_repair_creates_current_provenanced_memory(self):
        from app.memory import _current_provenance

        extracted = ComplaintExtract(room=204, category="ac", description="AC not cooling")
        with patch("app.main.extract_complaint", return_value=extracted), patch("app.memory.retain", return_value=None):
            complaint = self.client.post("/complaint", json={"text": "Room 204 AC not cooling"}, headers=self.staff).json()
            self.client.post("/outcome", json={
                "complaint_id": complaint["complaint_id"], "action": "Cleared drain", "action_type": "repair",
                "result": "worked", "result_note": "Awaiting guest confirmation",
            }, headers=self.staff)
            verified = self.client.post(f"/complaint/{complaint['complaint_id']}/verify", json={"verified": True}, headers=self.staff)
        self.assertEqual(verified.json()["status"], "resolved")
        outcome_id = verified.json()["outcome_id"]
        with closing(database.connect()) as conn:
            event_key = conn.execute(
                "SELECT event_key FROM memory_outbox WHERE event_key=?",
                (f"{(1 << 122) + outcome_id:032x}",),
            ).fetchone()
        self.assertIsNotNone(event_key)
        self.assertTrue(_current_provenance(event_key["event_key"]))

    def test_workaround_and_service_outcomes_cannot_use_repair_verification(self):
        extracted = ComplaintExtract(room=204, category="ac", description="AC not cooling")
        with patch("app.main.extract_complaint", return_value=extracted), patch("app.main.store_event", return_value={}):
            for action_type in ("workaround", "service"):
                with self.subTest(action_type=action_type):
                    complaint = self.client.post("/complaint", json={"text": "Room 204 AC not cooling", "memory_on": False}, headers=self.staff).json()
                    outcome = self.client.post("/outcome", json={
                        "complaint_id": complaint["complaint_id"], "action": "Provided temporary help", "action_type": action_type,
                        "result": "worked", "result_note": "Not a lasting repair", "memory_on": False,
                    }, headers=self.staff)
                    self.assertEqual(outcome.status_code, 200)
                    self.assertEqual(self.client.get(f"/complaint/{complaint['complaint_id']}", headers=self.staff).json()["complaint"]["status"], "in_progress")
                    self.assertEqual(self.client.post(f"/complaint/{complaint['complaint_id']}/verify", json={"verified": True}, headers=self.staff).status_code, 409)

    def test_reopening_a_resolved_complaint_reopens_its_fault_state(self):
        from datetime import datetime, timedelta, timezone
        now = datetime.now(timezone.utc)
        complaint = {"id": 1, "room": 207, "category": "water", "status": "resolved",
                     "created_at": (now - timedelta(days=4)).isoformat()}
        outcome = {"complaint_id": 1, "created_at": (now - timedelta(days=3)).isoformat(),
                   "action_type": "repair", "result": "worked", "action": "Repaired pipe"}
        self.assertIsNotNone(fault_states([complaint], [outcome])[0]["resolution"])
        reopened = {**complaint, "status": "open"}
        state = fault_states([reopened], [outcome])[0]
        self.assertIsNone(state["resolution"])
        self.assertTrue(state["unresolved"])

    def test_task_creation_and_completion_are_authenticated(self):
        task = self.client.post("/task", json={"room": 204, "description": "Check AC", "deadline": "in 2 hours"}, headers=self.staff)
        self.assertEqual(task.status_code, 200)
        done = self.client.patch(f"/task/{task.json()['task_id']}", json={"status": "completed"}, headers=self.staff)
        self.assertEqual(done.json()["status"], "completed")
        self.assertEqual([event["event_type"] for event in self.client.get(f"/task/{task.json()['task_id']}", headers=self.staff).json()["history"]], ["created", "completed"])
        tasks = self.client.get("/tasks", headers=self.staff).json()["tasks"]
        self.assertEqual(next(row for row in tasks if row["id"] == task.json()["task_id"])["assigned_to"], "Staff")

    def test_cancelling_complaint_cancels_its_active_tasks_and_task_links_are_consistent(self):
        extracted = ComplaintExtract(room=204, category="ac", description="AC not cooling")
        with patch("app.main.extract_complaint", return_value=extracted), patch("app.main.store_event", return_value={}):
            complaint = self.client.post("/complaint", json={"text": "Room 204 AC not cooling", "memory_on": False}, headers=self.staff).json()
            task = self.client.post("/task", json={"complaint_id": complaint["complaint_id"], "description": "Inspect unit"}, headers=self.staff)
            self.assertEqual(task.status_code, 200)
            detail = self.client.get(f"/complaint/{complaint['complaint_id']}", headers=self.staff).json()
            self.assertIn("task_created", [entry["event_type"] for entry in detail["timeline"]])
            mismatch = self.client.post("/task", json={"complaint_id": complaint["complaint_id"], "room": 205, "description": "Wrong room"}, headers=self.staff)
            self.assertEqual(mismatch.status_code, 422)
            cancelled = self.client.post(f"/complaint/{complaint['complaint_id']}/cancel", json={"reason": "Duplicate report", "memory_on": False}, headers=self.staff)
            self.assertEqual(cancelled.status_code, 200)
            tasks = self.client.get("/tasks", headers=self.staff).json()["tasks"]
            self.assertEqual(next(row for row in tasks if row["id"] == task.json()["task_id"])["status"], "cancelled")
            briefing = self.client.get("/briefing", headers=self.staff).json()
            self.assertNotIn(task.json()["task_id"], [row["id"] for group in briefing.values() for row in group])

    def test_amendment_records_before_and_after_values_and_authenticated_assignment(self):
        extracted = ComplaintExtract(room=204, category="ac", description="AC warm")
        with patch("app.main.extract_complaint", return_value=extracted), patch("app.main.store_event", return_value={}) as memory:
            complaint = self.client.post("/complaint", json={"text": "Room 204 AC warm", "memory_on": False}, headers=self.staff).json()
            amended = self.client.put(f"/complaint/{complaint['complaint_id']}", json={
                "description": "AC still warm after reset", "assigned_to": "Pretend staff", "memory_on": True,
            }, headers=self.staff).json()
        entry = next(row for row in amended["timeline"] if row["event_type"] == "amended")
        self.assertEqual(entry["detail"]["before"]["description"], "AC warm")
        self.assertEqual(entry["detail"]["after"]["description"], "AC still warm after reset")
        self.assertEqual(amended["complaint"]["assigned_to"], "Staff")
        self.assertIn("Room 204", memory.call_args.args[0])

    def test_outbox_retry_is_stable_and_bounded(self):
        from datetime import datetime, timedelta, timezone
        from app.memory import retry_pending_memories, store_event
        with patch("app.memory.retain") as retain:
            unprovenanced = store_event("Room 204; unprovenanced event.", event_key="c" * 32)
        self.assertEqual(unprovenanced["memory_status"], "suppressed")
        retain.assert_not_called()
        revision = datetime.now(timezone.utc).isoformat()
        with closing(database.connect()) as conn, conn:
            complaint_id = conn.execute(
                "INSERT INTO complaints(room,category,description,status,updated_at) VALUES (204,'ac','Retry source','open',?)",
                (revision,),
            ).lastrowid
        provenance = {"kind": "complaint", "complaint_id": complaint_id, "revision": revision}
        with patch("app.memory.retain", return_value="Memory save failed: TimeoutError. The record is saved in SQLite."):
            failed = store_event("Room 204; complaint ac: still warm.", event_key="f" * 32, provenance=provenance)
        self.assertEqual(failed["memory_status"], "failed")
        with closing(database.connect()) as conn, conn:
            conn.execute("UPDATE memory_outbox SET updated_at=? WHERE event_key=?", ((datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat(), "f" * 32))
        with patch("app.memory.retain", return_value=None) as retain:
            retried = retry_pending_memories()
            self.assertEqual(len(retried), 1)
            self.assertEqual(retried[0]["memory_status"], "ready")
            self.assertEqual(retain.call_count, 1)
            self.assertEqual(retry_pending_memories(), [])
        with closing(database.connect()) as conn, conn:
            conn.execute("INSERT INTO memory_outbox(event_key,content,provenance,status,updated_at) VALUES (?,?,?,?,?)",
                         ("e" * 32, "[ShiftMemory event " + "e" * 32 + "] Room 204; delayed event.",
                          json.dumps(provenance), "sending", datetime.now(timezone.utc).isoformat()))
        with patch("app.memory.retain", return_value=None) as retain:
            in_flight = store_event("Room 204; delayed event.", event_key="e" * 32)
            self.assertEqual(in_flight["memory_status"], "saving")
            retain.assert_not_called()
        with closing(database.connect()) as conn, conn:
            conn.execute("UPDATE memory_outbox SET updated_at=? WHERE event_key=?", ((datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat(), "e" * 32))
        with patch("app.memory.retain", return_value=None) as retain:
            self.assertEqual(len(retry_pending_memories()), 1)
            self.assertEqual(retain.call_count, 1)
        stale_revision = datetime.now(timezone.utc).isoformat()
        with closing(database.connect()) as conn, conn:
            stale_id = conn.execute(
                "INSERT INTO complaints(room,category,description,status,updated_at) VALUES (204,'ac','Stale retry source','open',?)",
                (stale_revision,),
            ).lastrowid
        with patch("app.memory.retain", return_value="Memory save failed."):
            store_event("Room 204; complaint ac: stale retry.", event_key="d" * 32,
                        provenance={"kind": "complaint", "complaint_id": stale_id, "revision": stale_revision})
        with closing(database.connect()) as conn, conn:
            conn.execute("UPDATE complaints SET status='cancelled',updated_at=? WHERE id=?",
                         (datetime.now(timezone.utc).isoformat(), stale_id))
            conn.execute("UPDATE memory_outbox SET updated_at=? WHERE event_key=?",
                         ((datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat(), "d" * 32))
        with patch("app.memory.retain", return_value=None) as retain:
            self.assertEqual(retry_pending_memories(), [])
            retain.assert_not_called()
        with closing(database.connect()) as conn:
            self.assertEqual(conn.execute("SELECT status FROM memory_outbox WHERE event_key=?", ("d" * 32,)).fetchone()[0], "suppressed")
