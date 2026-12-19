"""Public-showcase, provider-fallback, and provenance-ledger regressions."""
import json
import os
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import database
from app.main import app
from app.memory import current_complaint_evidence, store_event


STAFF_TOKEN = "Z9rQ2_xLm7Vd4Np8Hs1Wk6Cy0Bg5Tf3J"
ADMIN_TOKEN = "R4vM8q_X2Ld7Hs0Kc5Wp9By1Gn6Tf3Ja"


class ShowcaseAndEvidenceTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(database, "DB_PATH", Path(folder) / "showcase.db"))
        self.enterContext(patch.dict(os.environ, {
            "SHIFTMEMORY_ENV": "protected_demo",
            "SHIFTMEMORY_STAFF_TOKEN": STAFF_TOKEN,
            "SHIFTMEMORY_ADMIN_TOKEN": ADMIN_TOKEN,
            "SHIFTMEMORY_DEMO_MODE": "true",
            "GROQ_API_KEY": "",
            "HINDSIGHT_API_KEY": "",
            "HINDSIGHT_BASE_URL": "",
            "BANK_ID": "",
        }, clear=False))
        self.client = self.enterContext(TestClient(app))
        self.staff = {"Authorization": f"Bearer {STAFF_TOKEN}"}

    def test_public_showcase_is_read_only_and_capabilities_do_not_leak_configuration(self):
        response = self.client.get("/showcase")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Shift Rescue", response.text)
        self.assertIn("Open protected workspace", response.text)
        self.assertIn("n.textContent=text", self.client.get("/").text)
        workspace = self.client.get("/operations")
        self.assertEqual(workspace.status_code, 200)
        self.assertIn('src="/operations-enhancements.js"', workspace.text)
        self.assertEqual(self.client.get("/operations-enhancements.js").status_code, 200)
        self.assertEqual(self.client.get("/complaints").status_code, 401)

        capabilities = self.client.get("/demo-capabilities").json()
        self.assertEqual(capabilities, {
            "groq_configured": False,
            "memory_configured": False,
            "operations_require_authentication": True,
            "demo_data_is_temporary": True,
        })
        self.assertNotIn("BANK_ID", str(capabilities))
        self.assertNotIn("TOKEN", str(capabilities))

    def test_unconfigured_memory_never_constructs_the_sdk(self):
        with patch("app.memory.Hindsight") as sdk:
            result = store_event(
                "Room 204; complaint ac: isolated fallback test.",
                event_key="a" * 32,
                provenance={"kind": "complaint", "complaint_id": 999, "revision": "missing"},
            )
        self.assertEqual(result["memory_status"], "off")
        self.assertIn("unavailable", result["memory_message"])
        sdk.assert_not_called()
        with closing(database.connect()) as conn:
            self.assertEqual(conn.execute(
                "SELECT status FROM memory_outbox WHERE event_key=?", ("a" * 32,)
            ).fetchone()[0], "suppressed")

    def test_capability_uses_the_database_location_without_exposing_it(self):
        self.assertTrue(database.database_is_temporary())
        with patch.object(database, "DB_PATH", Path("C:/service/data/shiftmemory.db")):
            self.assertFalse(database.database_is_temporary())

    def test_evidence_endpoint_exposes_only_current_provenance(self):
        with closing(database.connect()) as conn, conn:
            revision = "2026-12-19T09:00:00"
            complaint_id = conn.execute(
                "INSERT INTO complaints(room,category,description,status,updated_at) VALUES (204,'ac','Current record','open',?)",
                (revision,),
            ).lastrowid
            provenance = json.dumps({
                "kind": "complaint", "complaint_id": complaint_id, "revision": revision,
            })
            conn.execute(
                "INSERT INTO memory_outbox(event_key,content,provenance,status,updated_at) VALUES (?,?,?,?,?)",
                ("b" * 32, "[ShiftMemory event " + "b" * 32 + "] Room 204 current AC evidence.", provenance, "ready", revision),
            )
            conn.execute(
                "INSERT INTO memory_outbox(event_key,content,provenance,status,updated_at) VALUES (?,?,?,?,?)",
                ("c" * 32, "[ShiftMemory event " + "c" * 32 + "] Correction must not be current.",
                 json.dumps({"kind": "correction", "complaint_id": complaint_id}), "ready", revision),
            )

        endpoint = self.client.get(f"/complaint/{complaint_id}/evidence", headers=self.staff)
        self.assertEqual(endpoint.status_code, 200)
        data = endpoint.json()
        self.assertEqual(len(data["operational"]), 1)
        self.assertIn("current AC evidence", data["operational"][0]["summary"])
        self.assertEqual(data["suppressed_count"], 1)

        cancelled = self.client.post(
            f"/complaint/{complaint_id}/cancel",
            json={"reason": "Fictional correction", "memory_on": False}, headers=self.staff,
        )
        self.assertEqual(cancelled.status_code, 200)
        ledger = current_complaint_evidence(complaint_id)
        self.assertEqual(ledger["operational"], [])
        self.assertGreaterEqual(ledger["suppressed_count"], 2)
