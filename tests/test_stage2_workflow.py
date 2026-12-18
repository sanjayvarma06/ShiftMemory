"""Focused Stage 2 complaint, privacy, and briefing regressions."""
import json
import os
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import database
from app.main import app
from app.privacy import redact_phones


LANDLINES = ("020-7946-0958", "020 7946 0958", "(020) 7946 0958", "(020)7946-0958")


class ComplaintWorkflowTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(database, "DB_PATH", Path(temp) / "test.db"))
        self.enterContext(patch.dict(os.environ, {
            "GROQ_API_KEY": "isolated", "HINDSIGHT_API_KEY": "isolated",
            "HINDSIGHT_BASE_URL": "https://example.invalid", "BANK_ID": "isolated",
        }))
        self.groq = self.enterContext(patch("app.llm.Groq")).return_value.chat.completions.create
        self.retain = self.enterContext(patch("app.memory.Hindsight")).return_value.__enter__.return_value.retain
        self.retain.return_value = SimpleNamespace(success=True)
        database.initialise()
        with closing(database.connect()) as conn, conn:
            conn.execute("INSERT INTO guests(id,name) VALUES (17,'Mr. Rao')")
            conn.executemany(
                "INSERT INTO rooms(number,floor,room_type,view,near_lift,noise,status,description) VALUES (?,?,?,?,?,?,?,?)",
                [(204, 2, "standard", "city", 0, "low", "occupied", "Test room"),
                 (207, 2, "standard", "city", 0, "low", "vacant", "Test room")],
            )
        self.client = self.enterContext(TestClient(app))

    def groq_reply(self, **fields):
        self.groq.return_value = SimpleNamespace(choices=[
            SimpleNamespace(message=SimpleNamespace(content=json.dumps(fields)))
        ])

    def test_landline_redaction_preserves_other_numbers(self):
        details = "Room 204 on 2026-12-17 at 14:30, ticket SM-12345, 2 towels, £123.4567."
        self.assertEqual(redact_phones(details), details)
        for number in LANDLINES:
            with self.subTest(number=number):
                self.assertEqual(redact_phones(f"{details} Call {number}."),
                                 f"{details} Call [phone removed].")

    def test_landlines_never_reach_groq_or_hindsight_payloads(self):
        details = "Room 204 needs 2 towels on 2026-12-17."
        for number in LANDLINES:
            with self.subTest(number=number):
                original = f"{details} Call {number}."
                # Also exercise Hindsight's own redaction if the extractor returns a number.
                self.groq_reply(room=204, category="cleaning", description=original)
                response = self.client.post("/complaint", json={"text": original})
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.json()["saved"])
                self.assertIsNone(response.json()["memory_message"])
                groq_text = self.groq.call_args.kwargs["messages"][-1]["content"]
                hindsight_text = self.retain.call_args.kwargs["content"]
                for payload in (groq_text, hindsight_text):
                    self.assertNotIn(number, payload)
                    self.assertIn(f"{details} Call [phone removed].", payload)

    def test_configured_keys_do_not_reach_outgoing_message_content(self):
        values = {"GROQ_API_KEY": "synthetic-groq-credential", "HINDSIGHT_API_KEY": "synthetic-hindsight-credential"}
        text = "Room 204 needs towels. " + " ".join(values.values())
        self.groq_reply(room=204, category="cleaning", description=text)
        with patch.dict(os.environ, values):
            response = self.client.post("/complaint", json={"text": text})
        self.assertEqual(response.status_code, 200)
        for payload in (self.groq.call_args.kwargs["messages"][-1]["content"],
                        self.retain.call_args.kwargs["content"]):
            for secret in values.values():
                self.assertNotIn(secret, payload)
            self.assertIn("Room 204 needs towels.", payload)

    def test_partial_extraction_preserves_id_and_redacts_both_api_requests(self):
        for fields in ({"room": None, "category": "water", "description": "Cold water"},
                       {"room": 207, "category": "water", "description": None}):
            with self.subTest(fields=fields):
                self.groq_reply(guest_name="Mr. Rao", **fields)
                original = "Mr. Rao: water is cold. Call (212) 555-0100."
                draft = self.client.post("/complaint", json={"text": original}).json()
                self.assertTrue(draft["needs_fallback_form"])
                self.assertTrue(draft["needs_details"])
                sent = self.groq.call_args.kwargs["messages"][-1]["content"]
                self.assertNotIn("(212) 555-0100", sent)
                self.assertIn("[phone removed]", sent)
                self.retain.reset_mock()
                final = self.client.patch(f"/complaint/{draft['complaint_id']}", json={
                    "room": 207, "category": "water", "description": original,
                })
                self.assertEqual(final.status_code, 200)
                self.assertEqual(final.json()["complaint_id"], draft["complaint_id"])
                self.retain.assert_called_once()
                memory = self.retain.call_args.kwargs["content"]
                self.assertNotIn("(212) 555-0100", memory)
                self.assertNotIn("Mr. Rao", memory)
                self.assertIn("guest ID 17", memory)
                with closing(database.connect()) as conn:
                    rows = conn.execute("SELECT * FROM complaints WHERE id=?", (draft["complaint_id"],)).fetchall()
                    self.assertEqual(len(rows), 1)
                    self.assertEqual(rows[0]["description"], original)
                self.assertEqual(self.client.patch(f"/complaint/{draft['complaint_id']}", json={
                    "room": 207, "category": "water", "description": original,
                }).status_code, 409)
                self.retain.assert_called_once()

    def test_groq_retries_then_hindsight_failure_preserves_finalized_row(self):
        def unavailable(**_):
            with closing(database.connect()) as conn:
                self.assertEqual(conn.execute("SELECT status FROM complaints").fetchone()[0], "needs_details")
            raise ValueError("unavailable")
        self.groq.side_effect = unavailable
        response = self.client.post("/complaint", json={"text": "No hot water"}).json()
        self.assertEqual(self.groq.call_count, 2)
        self.assertTrue(response["needs_fallback_form"])
        self.retain.assert_not_called()
        self.retain.side_effect = OSError
        final = self.client.patch(f"/complaint/{response['complaint_id']}", json={
            "room": 207, "category": "water", "description": "No hot water",
        }).json()
        self.assertTrue(final["saved"])
        self.assertIn("Memory save failed", final["memory_message"])
        with closing(database.connect()) as conn:
            self.assertEqual([tuple(row) for row in conn.execute("SELECT id,room,status FROM complaints")],
                             [(response["complaint_id"], 207, "open")])

    def test_complaint_briefing_outcome_and_health(self):
        now = datetime.now(timezone.utc)
        self.groq_reply(room=207, category="water", description="No hot water",
                        deadline=(now - timedelta(hours=2)).isoformat())
        complaint = self.client.post("/complaint", json={"text": "Room 207 has no hot water"}).json()
        self.assertTrue(complaint["saved"])
        with closing(database.connect()) as conn, conn:
            conn.executemany("INSERT INTO tasks(description,deadline) VALUES (?,?)", [
                ("Later overdue task", (now - timedelta(hours=1)).isoformat()),
                ("Due soon", (now + timedelta(hours=1)).isoformat()),
                ("Open", "at check-in"),
            ])
        result = self.client.get("/briefing").json()
        self.assertEqual(list(result), ["overdue", "due_soon", "open", "awaiting_check"])
        self.assertEqual([row["description"] for row in result["overdue"]], ["No hot water", "Later overdue task"])
        self.assertEqual([row["description"] for row in result["due_soon"]], ["Due soon"])
        self.assertEqual([row["description"] for row in result["open"]], ["Open"])
        outcome = self.client.post("/outcome", json={
            "complaint_id": complaint["complaint_id"], "action": "Reset geyser",
            "action_type": "repair", "result": "Awaiting check",
        })
        self.assertEqual(outcome.status_code, 200)
        self.assertEqual(self.retain.call_count, 2)
        result = self.client.get("/briefing").json()
        self.assertEqual([row["description"] for row in result["overdue"]], ["Later overdue task"])
        self.assertEqual([row["id"] for row in result["awaiting_check"]], [complaint["complaint_id"]])
        self.assertEqual(self.client.get("/health").json(), {"status": "ok"})

    def test_ui_uses_text_for_stored_descriptions(self):
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn("n.textContent=text", page.text)
        self.assertIn("c.description", page.text)
        self.assertNotRegex(page.text, r"innerHTML|outerHTML|insertAdjacentHTML")
        self.assertIn('needs_fallback_form', page.text)
        self.assertIn("complaintForm", page.text)
        self.assertIn("aria-describedby", page.text)
        self.assertIn("aria-invalid", page.text)
        self.assertIn("$('shift').onchange", page.text)
