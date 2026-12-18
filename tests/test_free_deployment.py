"""Free Render deployment configuration and temporary SQLite regressions."""
import os
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from app import database
import seed


ROOT = Path(__file__).resolve().parents[1]
STAFF_TOKEN = "Z9rQ2_xLm7Vd4Np8Hs1Wk6Cy0Bg5Tf3J"
ADMIN_TOKEN = "R4vM8q_X2Ld7Hs0Kc5Wp9By1Gn6Tf3Ja"


class FreeDeploymentTests(unittest.TestCase):
    def test_free_blueprint_has_no_disk_or_provider_credentials(self):
        content = (ROOT / "render-free.yaml").read_text(encoding="utf-8")
        self.assertIn("name: shiftmemory-demo-free", content)
        self.assertIn("plan: free", content)
        self.assertIn("SHIFTMEMORY_DB_PATH", content)
        self.assertIn("/tmp/shiftmemory-demo-free.db", content)
        self.assertIn("SHIFTMEMORY_ENV", content)
        self.assertIn("protected_demo", content)
        self.assertNotIn("disk:", content)
        self.assertNotIn("GROQ_API_KEY", content)
        self.assertNotIn("HINDSIGHT_API_KEY", content)
        self.assertNotIn("BANK_ID", content)

    def test_temporary_database_can_start_seed_and_reset_without_cloud_memory(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(database, "DB_PATH", Path(folder) / "demo.db"), \
             patch.dict(os.environ, {
                 "SHIFTMEMORY_ENV": "protected_demo",
                 "SHIFTMEMORY_STAFF_TOKEN": STAFF_TOKEN,
                 "SHIFTMEMORY_ADMIN_TOKEN": ADMIN_TOKEN,
                 "SHIFTMEMORY_DEMO_MODE": "true",
             }, clear=False):
            seed.seed_sqlite(only_if_empty=True)
            with closing(database.connect()) as conn, conn:
                original_rooms = conn.execute("SELECT COUNT(*) FROM rooms").fetchone()[0]
                conn.execute("INSERT INTO complaints(room,category,description,status) VALUES (204,'ac','Temporary demo entry','open')")
            seed.seed_sqlite(reset=True)
            with closing(database.connect()) as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM rooms").fetchone()[0], original_rooms)
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM complaints WHERE description='Temporary demo entry'").fetchone()[0], 0)
                self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])

