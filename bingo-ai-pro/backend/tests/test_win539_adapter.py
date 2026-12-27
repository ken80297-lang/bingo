import unittest
from datetime import datetime
from email.message import Message
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from providers import win539

NOW = datetime.fromisoformat("2026-12-27T21:38:37+08:00")
# Minimal fixture reconstructed from publicly visible data attributes;
# not a complete copy of the website or its code.
NUMS = "22,21,77,61,76,27,66,24,42,08,13,33,55,02,56,50,18,54,62,04"
PREV = "45,60,76,74,43,42,28,66,71,09,14,65,57,03,18,78,75,80,27,40"

def row(issue="115073255", clock="12-27 21:35:00", nums=NUMS, special="04"):
    return f'<div class="record"><div class="record-header"><span>{clock}</span><span class="period">第 {issue} 期</span></div><div class="winning-numbers"><div class="bingo-numbers" data-original="{nums}" data-special="{special}"><div><span>04</span></div></div></div></div>'

def fixture(history=None, latest_issue="115073255", latest_nums=NUMS, latest_special="04"):
    if history is None:
        history = row() + row("115073254", "12-27 21:30:00", PREV, "40")
    return f'<article id="game-BingoBingo"><h2><span class="period BingoBingo" data-gnum="{latest_issue}">{latest_issue}</span></h2><div class="bingo-numbers" data-original="{latest_nums}" data-special="{latest_special}"></div><span class="countdown" data-gnum="115073256">1分鐘</span></article><div id="history"><div class="card-body">{history}</div></div>'

class AdapterTests(unittest.TestCase):
    def test_actual_shape(self):
        result = win539.parse_snapshot(fixture(), NOW)
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]["issue"], "115073255")
        self.assertEqual(result[0]["super_number"], 4)
        self.assertEqual(result[0]["numbers"], sorted(map(int, NUMS.split(","))))
        self.assertEqual(result[0]["draw_time"], "2026-12-27T13:35:00+00:00")
        self.assertEqual(result[0]["source"], "539win_html")
        self.assertEqual(result[1]["super_number"], 40)

    def test_bad_current_rejected(self):
        for nums, special in [(NUMS.replace(",04", ",22"), "22"), (NUMS.replace(",04", ",81"), "81"),
                              (NUMS.rsplit(",", 1)[0], "04"), (NUMS, "80"), (NUMS, "")]:
            with self.subTest(nums=nums, special=special):
                with self.assertRaises(win539.SnapshotError):
                    win539.parse_snapshot(fixture(row(nums=nums, special=special), latest_nums=nums, latest_special=special), NOW)

    def test_mismatch_rejected(self):
        with self.assertRaises(win539.SnapshotError):
            win539.parse_snapshot(fixture(latest_issue="115073256"), NOW)
        with self.assertRaises(win539.SnapshotError):
            win539.parse_snapshot(fixture(latest_special="22"), NOW)

    def test_future_invalid_slot_rejected(self):
        for clock in ["12-27 21:40:00", "12-27 21:36:00", "12-27 21:35:01", "02-30 21:35:00", "12-27 06:55:00"]:
            with self.subTest(clock=clock):
                with self.assertRaises(win539.SnapshotError):
                    win539.parse_snapshot(fixture(row(clock=clock)), NOW)

    def test_conflicting_duplicates_rejected(self):
        with self.assertRaises(win539.SnapshotError):
            win539.parse_snapshot(fixture(row() + row(special="22")), NOW)

    def test_permission_gate_no_network(self):
        with patch.object(win539, "build_opener") as opener:
            with self.assertRaises(PermissionError):
                win539.probe_once()
            opener.assert_not_called()

    def test_http_denials_not_retried(self):
        for status in (301, 403, 429, 503):
            with self.subTest(status=status), patch.object(win539, "build_opener") as opener:
                headers = Message()
                headers["Retry-After"] = "60"
                opener.return_value.open.side_effect = HTTPError(win539.URL, status, "error", headers, None)
                result = win539.probe_once(permission_reference="mock only")
                self.assertEqual(result["status"], status)
                self.assertEqual(result["retry_after"], "60")
                opener.return_value.open.assert_called_once()

    def test_success_response_and_observation_delay(self):
        with patch.object(win539, "build_opener") as opener, patch.object(win539, "datetime") as clock:
            clock.strptime.side_effect = datetime.strptime
            clock.fromisoformat.side_effect = datetime.fromisoformat
            clock.now.return_value = NOW
            response = opener.return_value.open.return_value.__enter__.return_value
            response.status = 200
            response.headers = Message()
            response.headers["Content-Type"] = "text/html; charset=utf-8"
            response.read.return_value = fixture().encode()
            result = win539.probe_once(permission_reference="mock only")
            self.assertEqual(result["status"], 200)
            self.assertEqual(result["valid_rows"], 2)
            self.assertEqual(result["latest"]["issue"], "115073255")
            self.assertEqual(result["scheduled_age_seconds"], 217)
            self.assertGreaterEqual(result["http_ms"], 0)
            opener.return_value.open.assert_called_once()
            req = opener.return_value.open.call_args.args[0]
            self.assertEqual(req.full_url, win539.URL)
            self.assertEqual(req.get_method(), "GET")

    def test_connection_failure_not_retried(self):
        with patch.object(win539, "build_opener") as opener:
            opener.return_value.open.side_effect = URLError("mock unavailable")
            self.assertIsNone(win539.probe_once(permission_reference="mock only")["status"])
            opener.return_value.open.assert_called_once()

if __name__ == "__main__":
    unittest.main()
