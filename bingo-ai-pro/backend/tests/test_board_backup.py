"""Isolated regression tests; no external network, database or clock dependencies."""
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi import FastAPI
from fastapi.testclient import TestClient
from api import distribution as api
from services import board_backup as bb


def test_background_and_official_priority(tmp_path, monkeypatch):
    now = datetime(2026, 12, 22, 22, 0, tzinfo=bb.TAIPEI_TZ)
    row = dict(issue="115072245", draw_date="2026-12-22", draw_time=now.isoformat(),
               source="auzo", numbers=list(range(1, 21)), super_number=14)
    monkeypatch.setattr(bb, "DB", str(tmp_path / "test.db"))
    monkeypatch.setattr(bb, "_last", None)
    monkeypatch.setattr(bb, "get_distribution_draws", lambda *_: [row])
    bb.collect(now + timedelta(seconds=39))
    assert not bb.stored(now.date())
    monkeypatch.setattr(bb, "get_distribution_draws", lambda *_: [dict(row, super_number=21)])
    bb.collect(now + timedelta(seconds=40))
    assert not bb.stored(now.date())
    monkeypatch.setattr(bb, "get_distribution_draws", lambda *_: [row])
    bb.collect(now + timedelta(seconds=60))
    assert bb.stored(now.date()) == [row]
    def unexpected(*args):
        raise AssertionError("repeated poll after success")
    monkeypatch.setattr(bb, "get_distribution_draws", unexpected)
    bb.collect(now + timedelta(seconds=80))

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now + timedelta(seconds=90)

    monkeypatch.setattr(api, "datetime", Clock)
    monkeypatch.setenv("BOARD_BACKGROUND_BACKUP", "1")
    monkeypatch.setattr(api, "get_distribution_draws", lambda *_: [])
    monkeypatch.setattr(api, "get_official_draws_by_date", lambda *_: [])
    app = FastAPI()
    app.include_router(api.router)
    with TestClient(app) as client:
        url = "/api/distribution?date=2026-12-22&compact=true"
        assert client.get(url).json()["count"] == 0
        url += "&include_backup=true"
        backup = client.get(url)
        assert backup.json()["draws"][0]["source"] == "auzo"
        monkeypatch.setattr(api, "get_official_draws_by_date",
                            lambda *_: [dict(row, source="taiwan_lottery_browser", super_number=7)])
        updated = client.get(url, headers={"If-None-Match": backup.headers["etag"]})
        assert updated.status_code == 200
        assert updated.json()["backup_count"] == 0
        assert updated.json()["count"] == 1
        assert updated.json()["draws"][0]["super_number"] == 7
