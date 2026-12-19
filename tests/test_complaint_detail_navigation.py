"""Regression checks for the complaint-detail navigation cue."""
from pathlib import Path
import unittest


class ComplaintDetailNavigationTests(unittest.TestCase):
    def test_viewing_a_complaint_moves_focus_to_its_detail(self):
        page = (Path(__file__).resolve().parents[1] / "app" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="complaintDetailCard"', page)
        self.assertIn('id="complaintDetailHeading" tabindex="-1"', page)
        self.assertIn("heading.focus({preventScroll:true})", page)
        self.assertIn("scrollIntoView({behavior:'smooth',block:'start'})", page)

