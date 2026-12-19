"""Regression tests for the expanded, SQLite-first Knowledge question options."""
from pathlib import Path
import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import database
from app.main import app


class KnowledgeOptionsTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(database, "DB_PATH", Path(temp) / "knowledge.db"))
        self.client = self.enterContext(TestClient(app))

    def test_question_catalog_exposes_existing_and_new_safe_choices(self):
        response = self.client.get("/knowledge/options")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        choices = {option["id"] for option in data["questions"]}
        self.assertTrue({"pending", "room", "guest", "repeat", "recommend", "why"}.issubset(choices))
        self.assertTrue({"handover", "overdue", "verification", "promises", "availability", "snapshot"}.issubset(choices))
        self.assertEqual(data["shifts"], ["Morning", "Evening", "Night"])
        self.assertIn("ac", data["categories"])
        self.assertTrue(data["rooms"])
        self.assertTrue(data["availability_counts"])

    def test_expanded_questions_use_current_sqlite_data_with_memory_off(self):
        for intent, expected_key in (
            ("handover", "counts"),
            ("snapshot", "counts"),
            ("overdue", "briefing"),
            ("verification", "awaiting_verification"),
            ("promises", "commitments"),
            ("availability", "availability"),
        ):
            with self.subTest(intent=intent):
                response = self.client.post("/ask", json={
                    "intent": intent, "text": "", "shift": "Morning", "memory_on": False,
                })
                self.assertEqual(response.status_code, 200)
                data = response.json()
                self.assertIn(expected_key, data)
                self.assertEqual(data["memory_status"], "off")

    def test_selected_room_availability_has_inventory_and_local_history(self):
        response = self.client.post("/ask", json={
            "intent": "availability", "text": "", "room": 207, "memory_on": False,
        })
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["room_details"]["number"], 207)
        self.assertIn("Current room status", data["answer"])
        self.assertIn("complaints", data)
        self.assertEqual(data["memory_status"], "off")

    def test_new_questions_do_not_recall_memory_when_memory_is_enabled(self):
        with patch("app.intelligence.recall_evidence") as recall:
            response = self.client.post("/ask", json={
                "intent": "handover", "text": "", "memory_on": True,
            })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["memory_status"], "local_only")
        recall.assert_not_called()

    def test_natural_language_routes_to_expanded_operational_questions(self):
        response = self.client.post("/ask", json={
            "text": "Give me an operations overview for this shift", "memory_on": False,
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn("Operations snapshot", response.json()["answer"])

    def test_workspace_retains_all_question_controls(self):
        page = (Path(__file__).resolve().parents[1] / "app" / "static" / "index.html").read_text(encoding="utf-8")
        for intent in ("pending", "room", "guest", "repeat", "recommend", "why",
                       "handover", "overdue", "verification", "promises", "availability", "snapshot"):
            self.assertIn(f'data-intent="{intent}"', page)
        self.assertIn('id="askIntent"', page)

    def test_question_catalog_is_not_public_in_a_protected_demo(self):
        staff = "Z9rQ2_xLm7Vd4Np8Hs1Wk6Cy0Bg5Tf3J"
        admin = "R4vM8q_X2Ld7Hs0Kc5Wp9By1Gn6Tf3Ja"
        with patch.dict(os.environ, {
            "SHIFTMEMORY_ENV": "protected_demo",
            "SHIFTMEMORY_DEMO_MODE": "true",
            "SHIFTMEMORY_STAFF_TOKEN": staff,
            "SHIFTMEMORY_ADMIN_TOKEN": admin,
        }, clear=False), TestClient(app) as protected:
            self.assertEqual(protected.get("/knowledge/options").status_code, 401)
            self.assertEqual(protected.get(
                "/knowledge/options", headers={"Authorization": f"Bearer {staff}"},
            ).status_code, 200)

