"""Source-level regression checks for the Evidence Lab memory comparison message."""
from pathlib import Path
import unittest


class MemoryModeFeedbackTests(unittest.TestCase):
    def test_evidence_lab_explains_every_memory_mode(self):
        page = (Path(__file__).resolve().parents[1] / "app" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="memoryComparison"', page)
        self.assertIn("Memory OFF — this answer uses current local hotel facts only.", page)
        self.assertIn("Memory ON — Hindsight could not be reached", page)
        self.assertIn("Memory ON — this question intentionally uses current local operational facts only", page)
        self.assertIn("Memory ON — Hindsight was checked, but no current verified memory evidence", page)
        self.assertIn("verified Hindsight evidence item", page)

