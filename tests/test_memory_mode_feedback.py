"""Source-level regression checks for the Evidence Lab memory comparison message."""
from pathlib import Path
import unittest


class MemoryModeFeedbackTests(unittest.TestCase):
    def test_evidence_lab_explains_every_memory_mode(self):
        page = (Path(__file__).resolve().parents[1] / "app" / "static" / "index.html").read_text(encoding="utf-8")
        enhancements = (Path(__file__).resolve().parents[1] / "app" / "static" / "operations-enhancements.js").read_text(encoding="utf-8")
        self.assertIn('id="memoryComparison"', page)
        self.assertIn("MEMORY OFF · LOCAL SQLITE FACTS ONLY", page)
        self.assertIn("MEMORY ON · HINDSIGHT UNAVAILABLE", page)
        self.assertIn("MEMORY ON · LOCAL OPERATIONAL FACTS", page)
        self.assertIn("MEMORY ON · HINDSIGHT CHECKED", page)
        self.assertIn("MEMORY ON · LOCAL FACTS + VERIFIED HINDSIGHT", page)
        self.assertIn("verified Hindsight evidence item", page)
        self.assertIn("MEMORY ON · HINDSIGHT WILL BE CHECKED", enhancements)
        self.assertIn("showEvidenceModePreview", enhancements)

