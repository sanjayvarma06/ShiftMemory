"""Security and complaint-lifecycle regressions introduced by the UI/UX audit."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import database
from app.main import app
from app.schemas import ComplaintExtract


class AuditFeatureTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(database, "DB_PATH", Path(folder) / "audit.db"))
        self.enterContext(patch.dict(os.environ, {
            "SHIFTMEMORY_ENV": "production", "SHIFTMEMORY_STAFF_TOKEN": "staff-test-token",
            "SHIFTMEMORY_ADMIN_TOKEN": "admin-test-token", "SHIFTMEMORY_DEMO_MODE": "false",
        }, clear=False))
        self.client = self.enterContext(TestClient(app))
        self.staff = {"Authorization": "Bearer staff-test-token"}

    def test_sensitive_routes_require_authentication_and_reset_requires_demo_admin(self):
        self.assertEqual(self.client.get("/guests", params={"q": "Rao"}).status_code, 401)
        self.assertEqual(self.client.post("/reset", json={"confirm": True}, headers=self.staff).status_code, 403)
        self.assertEqual(self.client.post("/reset", json={"confirm": True}, headers={"Authorization": "Bearer admin-test-token"}).status_code, 403)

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
