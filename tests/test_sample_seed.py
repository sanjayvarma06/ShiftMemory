"""Focused tests for the Stage 2 seed and legacy deadline compatibility."""
import os
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import database
from app.main import app
import seed


class SampleSeedTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(database, "DB_PATH", Path(directory) / "test.db"))
        database.initialise()

    def test_complete_seed_repairs_partial_seed_and_preserves_local_data(self):
        with closing(database.connect()) as conn, conn:
            conn.execute("INSERT INTO rooms VALUES (?,?,?,?,?,?,?,?)", seed.ROOMS[0])
            conn.execute("INSERT INTO guests(id,name,phone) VALUES (91,'Mr. Rao','9000000001')")
            conn.execute("INSERT INTO tasks(room,description,deadline) VALUES (205,'Extra pillow','-1 hour')")
            conn.execute("INSERT INTO complaints(description) VALUES ('An unrelated local report')")
        now = seed.seed_sqlite()
        self.assertEqual(now, seed.seed_sqlite())
        with closing(database.connect()) as conn:
            counts = [conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                      for table in ("rooms", "guests", "tasks", "complaints", "outcomes")]
            self.assertEqual(counts, [20, 40, 5, 39, 38])
            self.assertEqual(conn.execute(
                "SELECT COUNT(*) FROM guests WHERE preferences <> '' AND note <> ''"
            ).fetchone()[0], 4)
            for table in ("tasks", "complaints"):
                self.assertEqual(conn.execute(f"""
                    SELECT COUNT(*) FROM {table} t
                    LEFT JOIN rooms r ON r.number=t.room
                    LEFT JOIN guests g ON g.id=t.guest_id
                    WHERE t.description <> 'An unrelated local report'
                      AND (g.id IS NULL OR (t.room IS NOT NULL AND r.number IS NULL))
                """).fetchone()[0], 0)
            self.assertEqual(tuple(conn.execute("""
                SELECT room,guest_id,deadline FROM tasks WHERE room IS NULL
            """).fetchone()), (None, 91, "at check-in"))
            self.assertEqual(conn.execute("SELECT COUNT(DISTINCT phone) FROM guests").fetchone()[0], 40)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM complaints WHERE room=204 AND status='open'").fetchone()[0], 0)
            for room, result, action in (
                (207, "worked", "Plumber repaired pipe joint"),
                (208, "conflicting", "One note says fixed, a later note says still cold"),
            ):
                self.assertIsNotNone(conn.execute("""
                    SELECT 1 FROM outcomes o JOIN complaints c ON c.id=o.complaint_id
                    WHERE c.room=? AND o.result=? AND o.action=?
                """, (room, result, action)).fetchone())
            self.assertEqual(conn.execute("""
                SELECT COUNT(*) FROM outcomes o LEFT JOIN complaints c ON c.id=o.complaint_id
                WHERE c.id IS NULL
            """).fetchone()[0], 0)
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_memory_batch_and_bank_version_marker(self):
        now = seed.seed_sqlite()
        with patch.dict(os.environ, {
            "BANK_ID": "isolated-test", "HINDSIGHT_API_KEY": "test",
            "HINDSIGHT_BASE_URL": "https://example.invalid",
        }), patch.object(seed, "Hindsight") as sdk:
            retain = sdk.return_value.__enter__.return_value.retain_batch
            retain.side_effect = [SimpleNamespace(success=False, items_count=0),
                                  SimpleNamespace(success=True, items_count=85)]
            with self.assertRaises(RuntimeError):
                seed.seed_memory(now)
            with closing(database.connect()) as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM memory_seed").fetchone()[0], 0)
            self.assertTrue(seed.seed_memory(now))
            self.assertFalse(seed.seed_memory(now))
            self.assertEqual(retain.call_count, 2)
            args = retain.call_args.kwargs
            self.assertEqual(args["bank_id"], "isolated-test")
            self.assertFalse(args["retain_async"])
            self.assertEqual(len(args["items"]), 85)
            self.assertEqual(retain.call_args_list[0], retain.call_args_list[1])
            self.assertEqual(len({item["document_id"] for item in args["items"]}), 85)
            with closing(database.connect()) as conn:
                payload = str(args["items"])
                for row in conn.execute("SELECT name,phone FROM guests"):
                    self.assertNotIn(row["name"], payload)
                    self.assertNotIn(row["phone"], payload)
                self.assertEqual(conn.execute(
                    "SELECT COUNT(*) FROM memory_outbox WHERE status='ready'"
                ).fetchone()[0], 85)
                self.assertEqual(tuple(conn.execute("SELECT * FROM memory_seed").fetchone()),
                                 ("isolated-test", seed.SEED_VERSION))

        class FakeSDK:
            def __enter__(self): return self
            def __exit__(self, *_): return False
            def recall(self, **_):
                return SimpleNamespace(chunks={}, results=[
                    SimpleNamespace(chunk_id="seed", text=args["items"][0]["content"])
                ])

        from app.memory import recall_evidence
        with patch("app.memory.client_settings", return_value=(FakeSDK(), "isolated-test")):
            recalled = recall_evidence("Room 204 AC history", rooms=(204,), category="ac")
        self.assertEqual(recalled["memory_status"], "ready")
        self.assertEqual(recalled["memories"], [args["items"][0]["content"]])

    def test_legacy_and_iso_deadlines_and_stage_one_health(self):
        soon = (datetime.now() + timedelta(minutes=45)).isoformat()
        with closing(database.connect()) as conn, conn:
            conn.execute("INSERT INTO rooms VALUES (?,?,?,?,?,?,?,?)", seed.ROOMS[0])
            conn.executemany("INSERT INTO tasks(description,deadline) VALUES (?,?)",
                             [("Legacy", "-1 hour"), ("ISO", soon)])
        with TestClient(app) as client:
            self.assertEqual(client.get("/health").json(), {"status": "ok"})
            briefing = client.get("/briefing").json()
        self.assertEqual([task["description"] for task in briefing["overdue"]], ["Legacy"])
        self.assertEqual([task["description"] for task in briefing["due_soon"]], ["ISO"])

    def test_fresh_startup_seeds_sqlite_only_and_restart_preserves_counts(self):
        database.DB_PATH = database.DB_PATH.with_name("fresh.db")
        with patch.object(seed, "Hindsight") as sdk:
            for _ in range(2):
                with TestClient(app) as client:
                    self.assertEqual(client.get("/health").json(), {"status": "ok"})
                    with closing(database.connect()) as conn:
                        for table, count in (
                            ("rooms", 20), ("guests", 40), ("tasks", 5),
                            ("complaints", 38), ("outcomes", 38), ("memory_seed", 0),
                        ):
                            self.assertEqual(
                                conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0],
                                count,
                            )
            sdk.assert_not_called()

    def test_startup_preserves_saved_complaint_even_without_room_data(self):
        with closing(database.connect()) as conn, conn:
            conn.execute("INSERT INTO complaints(description) VALUES ('Existing report')")
        with patch.object(seed, "Hindsight") as sdk, TestClient(app) as client:
            self.assertEqual(client.get("/health").status_code, 200)
            with closing(database.connect()) as conn:
                rows = conn.execute("SELECT description FROM complaints").fetchall()
                self.assertEqual([row["description"] for row in rows], ["Existing report"])
                for table in ("rooms", "guests", "tasks", "outcomes"):
                    self.assertEqual(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0)
            sdk.assert_not_called()
