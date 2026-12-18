"""Stage 3 deterministic rules and isolated API behavior."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import database
from app.main import app
from app.rules import fault_states
from app.schemas import ComplaintExtract


class FaultTests(unittest.TestCase):
    def test_confirmed_repair_resets_failures_but_recurrence_invalidates_it(self):
        now = datetime(2026, 12, 17, tzinfo=timezone.utc)

        def complaint(index, days):
            return {"id": index, "room": 207, "category": "water", "status": "closed",
                    "created_at": (now - timedelta(days=days)).isoformat()}

        reports = [complaint(1, 25), complaint(2, 22), complaint(3, 19),
                   complaint(4, 40), complaint(5, 1)]
        attempts = [
            {"complaint_id": row["id"], "created_at": row["created_at"],
             "action_type": kind, "result": result, "action": action}
            for row, kind, result, action in (
                (reports[0], "repair", "failed", "Reset heater"),
                (reports[1], "workaround", "failed", "Offered another shower"),
                (reports[2], "repair", "worked", "Repaired pipe"),
                (reports[3], "repair", "failed", "Older attempt"),
            )
        ]
        fixed = fault_states(reports[:-1], attempts, now)[0]
        self.assertFalse(fixed["warning"])
        self.assertEqual(fixed["resolution"]["action"], "Repaired pipe")
        returned = fault_states(reports, attempts, now)[0]
        self.assertTrue(returned["warning"])
        self.assertIsNone(returned["resolution"])
        self.assertEqual(len(returned["failed_attempts"]), 3)
        self.assertEqual(returned["failed_attempts"][-1]["assessment"], "did not last")


class IntelligenceTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(database, "DB_PATH", Path(temp) / "stage3.db"))
        self.recall = self.enterContext(patch("app.intelligence.recall_evidence"))
        self.recall.return_value = {"memory_status": "no_history", "memories": []}
        self.reflect = self.enterContext(patch("app.intelligence.reflect_pattern"))
        self.reflect.return_value = {"reflection": "A test response from the SDK boundary."}
        self.client = self.enterContext(TestClient(app))

    def test_logging_recurrence_reopens_fault_without_showing_current_report_as_history(self):
        extracted = ComplaintExtract(room=207, category="water", description="No hot water again")
        with patch("app.main.extract_complaint", return_value=extracted), \
             patch("app.main.store_event", return_value={}):
            response = self.client.post("/complaint", json={"text": "Room 207 has no hot water again."})
        self.assertEqual(response.status_code, 200)
        saved = response.json()
        advice = saved["advice"]
        fault = advice["faults"][0]
        self.assertIsNone(fault["resolution"])
        self.assertTrue(fault["warning"])
        self.assertEqual(fault["complaint_count"], 4)
        self.assertEqual(len(fault["complaints"]), 3)
        self.assertNotIn(saved["complaint_id"], [row["id"] for row in advice["complaints"]])
        self.assertNotIn(saved["complaint_id"], [row["id"] for row in fault["complaints"]])
        self.assertIn("The fault returned", advice["answer"])
        self.assertIn("Plumber repaired pipe joint", advice["answer"])

    def test_both_room_modes_and_wheelchair_ranking(self):
        text = "Quiet, high-floor, away from lift"
        off = self.client.post("/recommend-room", json={"text": text, "memory_on": False}).json()
        self.assertEqual(off["recommendations"][0]["room"], 307)
        self.assertEqual(self.client.post("/ask", json={
            "text": "Why does room 204 keep failing?", "memory_on": False,
        }).json()["memory_status"], "off")
        self.recall.assert_not_called()
        self.reflect.assert_not_called()
        on = self.client.post("/recommend-room", json={"text": text}).json()
        self.assertEqual(on["recommendations"][0]["room"], 308)
        rejected = next(room for room in on["rejected"] if room["room"] == 307)
        self.assertIn("Repeat fault", rejected["reason"])
        self.assertEqual(len(rejected["evidence"][0]["failed_attempts"]), 2)
        access = self.client.post("/recommend-room", json={"text": "Wheelchair access"}).json()
        self.assertEqual([row["room"] for row in access["recommendations"]], [301, 201])

    def test_memory_off_keeps_local_history_briefing_and_guest_facts_available(self):
        room = self.client.post("/ask", json={
            "text": "Room 208 water history", "memory_on": False,
        }).json()
        self.assertEqual(room["memory_status"], "off")
        self.assertTrue(room["conflicts"])
        pending = self.client.post("/ask", json={"text": "pending tasks", "memory_on": False}).json()
        self.assertEqual(pending["memory_status"], "off")
        self.assertIn("briefing", pending)
        guest_id = self.client.get("/guests", params={"q": "Gupta"}).json()["guests"][0]["id"]
        guest = self.client.post("/ask", json={"text": "", "intent": "guest", "guest_id": guest_id, "memory_on": False}).json()
        self.assertEqual(guest["memory_status"], "off")
        self.assertEqual(guest["guest"]["id"], guest_id)
        self.recall.assert_not_called()

    def test_history_warnings_conflicts_and_reflect(self):
        self.recall.return_value = {"memory_status": "ready", "memories": ["A test SDK source."]}
        answer = self.client.post("/ask", json={"text": "Why does room 204 AC keep failing?"}).json()
        self.assertTrue(answer["faults"][0]["warning"])
        self.assertTrue(answer["reflection"])
        self.assertIn("Room 204", self.recall.call_args.args[0])
        self.assertEqual(self.recall.call_args.kwargs["category"], "ac")
        self.reflect.assert_called_once()
        conflicting = self.client.post("/ask", json={"text": "Room 208 water history"}).json()
        self.assertIn("verify", conflicting["answer"])
        self.assertIn("says fixed", conflicting["conflicts"][0]["action"])
        self.assertIn("still cold", conflicting["conflicts"][0]["action"])
        resolved = self.client.post("/ask", json={"text": "Room 207 water history"}).json()
        self.assertIn("Plumber repaired pipe joint", resolved["answer"])
        self.assertFalse(resolved["faults"][0]["warning"])

    def test_guest_search_note_and_recall_error(self):
        guests = self.client.get("/guests", params={"q": "Gupta"}).json()["guests"]
        self.assertEqual(len(guests), 1)
        guest_id = guests[0]["id"]
        with closing(database.connect()) as conn:
            phone = conn.execute("SELECT phone FROM guests WHERE id=?", (guest_id,)).fetchone()[0]
        self.assertEqual(self.client.get("/guests", params={"q": phone}).json()["guests"], guests)
        self.recall.return_value = {"memory_status": "failed", "memory_error": "Unable to recall", "memories": []}
        with patch("app.memory.retain", return_value="Memory save failed.") as retain:
            note = self.client.post("/note", json={
                "guest_id": guest_id, "text": "Mr. Gupta likes room 301. Callback (020) 7946 0958.",
            }).json()
        self.assertTrue(note["saved"])
        self.assertIn("failed", note["memory_message"])
        self.assertNotIn("Mr. Gupta", retain.call_args.args[0])
        self.assertNotIn("7946", retain.call_args.args[0])
        history = self.client.get("/guests", params={"guest_id": guest_id}).json()
        self.assertEqual(history["memory_status"], "failed")
        self.assertIn("room 301", history["notes"][0]["text"])
        self.assertIn("wheelchair", history["guest"]["needs"])
        self.assertEqual(self.recall.call_args.kwargs["guest_id"], guest_id)

    def test_memory_status_is_scoped_and_disabled_in_off_mode(self):
        receipt = "a" * 32
        path = f"/memory-status/{receipt}"
        self.assertEqual(self.client.get(path, params={"memory_on": False}).json()["memory_status"], "off")
        self.recall.assert_not_called()
        self.assertEqual(self.client.get(path).json()["memory_status"], "saving")
        self.assertEqual(self.recall.call_args.kwargs["receipt"], receipt)
