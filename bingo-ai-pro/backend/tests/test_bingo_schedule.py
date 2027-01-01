"""Annual issue reset and browser time display regression tests."""
from datetime import date
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from services.bingo_schedule import issue_range, scheduled_draw_time


class BingoScheduleTests(unittest.TestCase):
    def test_2026_to_2027_rollover(self):
        self.assertEqual(issue_range(date(2026, 12, 31)), (115073893, 115074095))
        self.assertEqual(issue_range(date(2027, 1, 1)), (116000001, 116000203))
        self.assertEqual(scheduled_draw_time("115074095", "2026-12-31"), "2026-12-31T15:55:00+00:00")
        self.assertEqual(scheduled_draw_time("116000001", "2027-01-01"), "2026-12-31T23:05:00+00:00")
        self.assertEqual(scheduled_draw_time("116000067", "2027-01-01"), "2027-01-01T04:35:00+00:00")
        self.assertEqual(scheduled_draw_time("116000203", "2027-01-01"), "2027-01-01T15:55:00+00:00")
        self.assertEqual(scheduled_draw_time("116000204", "2027-01-02"), "2027-01-01T23:05:00+00:00")

    def test_rejects_wrong_year_day_and_invalid_issue(self):
        for issue in ("115074096", "116000000", "116000204", "116000001.0", "", "116000001x"):
            with self.subTest(issue=issue):
                self.assertIsNone(scheduled_draw_time(issue, "2027-01-01"))
        self.assertIsNone(scheduled_draw_time("117000001", "2028-02-30"))

    def test_next_annual_reset_and_leap_day(self):
        self.assertEqual(issue_range(date(2028, 12, 31)), (117074096, 117074298))
        self.assertEqual(scheduled_draw_time("118000001", "2029-01-01"), "2028-12-31T23:05:00+00:00")

    def test_javascript_date_regression(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node not installed")
        subprocess.run([node, "--test", str(Path(__file__).with_name("test_board_time.cjs"))], check=True, timeout=20)


if __name__ == "__main__":
    unittest.main()
