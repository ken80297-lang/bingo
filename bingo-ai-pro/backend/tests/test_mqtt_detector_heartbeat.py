"""Validate the actual heartbeat API model and logging without a live database."""
from contextlib import redirect_stdout
from datetime import timezone
from io import StringIO
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch
import importlib.util
import json
import sys
import unittest

from pydantic import ValidationError

API_FILE = Path(__file__).resolve().parents[1] / "api" / "distribution.py"


def load_api():
    collector = ModuleType("collectors.taiwan_lottery_collector")
    collector.TAIPEI_TZ = timezone.utc
    store = ModuleType("database.official_draw_store")
    store.get_official_draws_by_date = lambda *_: []
    auzo = ModuleType("providers.auzo")
    auzo.get_distribution_draws = lambda *_: []
    spec = importlib.util.spec_from_file_location("_mqtt_detector_heartbeat_test", API_FILE)
    api = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {
        spec.name: api,
        "collectors.taiwan_lottery_collector": collector,
        "database.official_draw_store": store,
        "providers.auzo": auzo,
    }):
        spec.loader.exec_module(api)
    return api


class MqttDetectorHeartbeatTests(unittest.TestCase):
    def setUp(self):
        self.api = load_api()

    def event(self, trigger):
        return dict(slot=1798289400, start_ms=70500, end_ms=70600,
                    outcome="current", issue="115073043", paint_ms=70800,
                    trigger=trigger, mqtt_received_ms=67500)

    def test_retry_and_existing_trigger_values_are_accepted(self):
        for trigger in ("mqtt_retry", "mqtt", "poll", "manual", None):
            with self.subTest(trigger=trigger):
                report = self.api.HeartbeatReport(events=[self.event(trigger)])
                self.assertEqual(report.events[0].trigger, trigger)
        with self.assertRaises(ValidationError):
            self.api.HeartbeatReport(events=[self.event("invalid")])

    def test_retry_trigger_is_logged_by_actual_heartbeat_handler(self):
        presence = ModuleType("services.board_presence")
        presence.mark_active = lambda: None
        presence.TTL_SECONDS = 45
        req = SimpleNamespace(headers={"origin": "https://example.test", "host": "example.test"})
        report = self.api.HeartbeatReport(events=[self.event("mqtt_retry")])
        out = StringIO()
        with patch.dict(sys.modules, {"services.board_presence": presence}), redirect_stdout(out):
            response = self.api.distribution_heartbeat(req, report)
        self.assertEqual(response.status_code, 200)
        line = out.getvalue().strip()
        self.assertTrue(line.startswith("BOARD_DETECTOR "))
        record = json.loads(line.split(" ", 1)[1])
        self.assertEqual(record["trigger"], "mqtt_retry")
        self.assertEqual(record["mqtt_received_ms"], 67500)
