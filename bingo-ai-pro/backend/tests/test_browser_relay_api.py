"""Browser relay tests with isolated dependencies (no live DB or upstream API)."""
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch
import importlib.util
import json
import os
import sys
import unittest

from fastapi import HTTPException

API_FILE = Path(os.getenv("RELAY_TEST_API", str(Path(__file__).resolve().parents[1] / "api" / "official_verification.py")))

def load_api():
    service = ModuleType("services.official_verification")
    for name in ("collect_official_today", "official_history", "official_latest", "official_statistics",
                 "official_summary_history", "official_verification_history", "official_verification_latest", "reverify_recent_draws"):
        setattr(service, name, lambda *args, **kwargs: None)
    store = ModuleType("database.official_draw_store")
    store.save_official_draws = lambda rows: None
    events = ModuleType("services.distribution_events")
    events.publish_draw = lambda issue: None
    spec = importlib.util.spec_from_file_location("_browser_relay_test_api", API_FILE)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {"services.official_verification": service,
                                  "database.official_draw_store": store,
                                  "services.distribution_events": events}):
        spec.loader.exec_module(module)
    return module

class BrowserRelayTests(unittest.TestCase):
    def setUp(self):
        self.api = load_api()
        self.published = []
        self.received = []
        self.api.publish_draw = self.published.append
        self.api.save_official_draws = self.save_cloud
        self.origin = SimpleNamespace(headers={"origin": self.api.BROWSER_INGEST_ORIGIN})
        self.env = patch.dict(os.environ, {"DATABASE_TYPE": "postgres"})
        self.env.start()
        self.addCleanup(self.env.stop)

    def save_cloud(self, rows):
        self.received.extend(rows)
        return {"status": "ok", "saved": len(rows), "storage": "cloud"}

    def batch(self, **changes):
        row = {"issue": "115072988", "draw_time": "2026-12-26T08:15:00Z",
               "numbers": list(range(1, 21)), "super_number": 19}
        row.update(changes)
        # Fixed, real historical day for deterministic validation. In CI before
        # that date, use an older date/issue with the same five-minute mapping.
        day = "2026-09-24"
        row["issue"] = "115054001"
        row["draw_time"] = "2026-09-23T23:15:00Z"
        return self.api.BrowserOfficialBatch(draw_date=day, draws=[row], lane="latest", queue_wait_ms=4)

    def test_cloud_success_emits_sse_and_timing(self):
        from contextlib import redirect_stdout
        from io import StringIO
        out = StringIO()
        with redirect_stdout(out):
            result = self.api.api_official_browser_ingest(self.batch(), self.origin)
        self.assertEqual(result["saved"], 1)
        self.assertEqual(self.published, ["115054001"])
        self.assertEqual(self.received[0]["source"], "taiwan_lottery_browser")
        self.assertFalse(self.received[0]["verified"])
        line = out.getvalue().strip()
        self.assertTrue(line.startswith("BROWSER_RELAY_INGEST "))
        logged = json.loads(line.split(" ", 1)[1])
        self.assertEqual(logged["lane"], "latest")
        self.assertEqual(logged["storage"], "cloud")
        self.assertEqual(logged["queue_wait_ms"], 4)
        self.assertGreaterEqual(logged["duration_ms"], 0)

    def test_new_year_issue_accepted_and_missing_time_filled(self):
        from datetime import datetime, timezone

        class FrozenDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2027, 1, 1, 5, 0, tzinfo=timezone.utc).astimezone(tz)

        row = {"issue": "116000067", "draw_time": None,
               "numbers": list(range(1, 21)), "super_number": 19}
        with patch.object(self.api, "datetime", FrozenDateTime):
            batch = self.api.BrowserOfficialBatch(draw_date="2027-01-01", draws=[row])
            result = self.api.api_official_browser_ingest(batch, self.origin)
            self.assertEqual(result["saved"], 1)
            self.assertEqual(self.received[0]["draw_time"], "2027-01-01T04:35:00+00:00")
            self.assertEqual(self.published, ["116000067"])
            for invalid in ("115074096", "116000204"):
                batch = self.api.BrowserOfficialBatch(draw_date="2027-01-01", draws=[{**row, "issue": invalid}])
                with self.assertRaises(HTTPException) as err:
                    self.api.api_official_browser_ingest(batch, self.origin)
                self.assertEqual(err.exception.status_code, 400)

    def test_cloud_fallback_is_retryable_not_confirmed(self):
        self.api.save_official_draws = lambda rows: {"status":"ok","saved":1,"storage":"sqlite"}
        with self.assertRaises(HTTPException) as err:
            self.api.api_official_browser_ingest(self.batch(), self.origin)
        self.assertEqual(err.exception.status_code, 503)
        self.assertEqual(self.published, [])

    def test_super_must_be_present_and_among_drawn_numbers(self):
        for invalid in (None, 80):
            with self.subTest(invalid=invalid):
                with self.assertRaises(HTTPException) as err:
                    self.api.api_official_browser_ingest(self.batch(super_number=invalid), self.origin)
                self.assertEqual(err.exception.status_code, 400)
        self.assertEqual(self.received, [])

    def test_mismatched_origin_rejected(self):
        with self.assertRaises(HTTPException) as err:
            self.api.api_official_browser_ingest(self.batch(), SimpleNamespace(headers={"origin": "https://example.invalid"}))
        self.assertEqual(err.exception.status_code, 403)
        self.assertEqual(self.received, [])


class BoardStorageSourceTests(unittest.TestCase):
    def test_sqlite_fallback_has_explicit_storage_source(self):
        import tempfile
        path = Path(os.getenv("RELAY_TEST_STORE", str(API_FILE.parents[1] / "database" / "official_draw_store.py")))
        spec = importlib.util.spec_from_file_location("_relay_test_store", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"DATABASE_URL": "", "DATABASE_TYPE": "sqlite"}):
            mod.SQLITE_PATH = Path(directory) / "test.db"
            mod.init_official_draw_tables()
            result = mod.save_official_draws([{
                "issue": "115054001", "draw_date": "2026-09-24", "draw_time": "2026-09-23T23:15:00+00:00",
                "numbers": list(range(1, 21)), "source": "taiwan_lottery_browser", "super_number": 19,
            }])
            self.assertEqual(result["storage"], "sqlite")
            rows = mod.get_official_draws_by_date("2026-09-24")
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["read_storage"], "sqlite")
            self.assertEqual(rows[0]["issue"], "115054001")

    def test_node_browser_regressions(self):
        import shutil
        import subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("Node is not installed")
        fixture = Path(__file__).with_name("test_browser_relay.cjs")
        subprocess.run([node, "--test", str(fixture)], check=True, timeout=20)

if __name__ == "__main__":
    unittest.main()
