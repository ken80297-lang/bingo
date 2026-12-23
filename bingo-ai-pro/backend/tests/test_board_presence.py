"""Presence and bounded fallback regression tests."""
from datetime import datetime, timedelta
from fastapi import FastAPI
from fastapi.testclient import TestClient
from services import board_presence as presence, board_backup as backup
from api import distribution as api
from database import official_draw_store


def test_presence_expires_and_refreshes(monkeypatch):
    monkeypatch.setattr(presence, "_last_seen", None)
    assert not presence.is_active(100)
    presence.mark_active(100)
    assert presence.is_active(144.99)
    assert not presence.is_active(145)
    presence.mark_active(120)
    assert presence.is_active(145)
    assert not presence.is_active(165)


def test_heartbeat_route(monkeypatch):
    monkeypatch.setattr(presence, "_last_seen", None)
    app = FastAPI()
    app.include_router(api.router)
    with TestClient(app) as client:
        path = "/api/distribution/heartbeat"
        assert client.post(path).status_code == 403
        assert client.post(path, headers={"origin": "https://other.test"}).status_code == 403
        assert client.post(path, headers={"origin": "http://testserver"}).json()["ttl_seconds"] == 45
        assert presence.is_active()


def test_active_backup_has_bounded_delay(tmp_path, monkeypatch):
    slot = datetime(2026, 12, 23, 10, 0, tzinfo=backup.TAIPEI_TZ)
    row = dict(issue="115072461", draw_date=slot.date().isoformat(),
               draw_time=slot.isoformat(), numbers=list(range(1,21)),
               super_number=14, source="auzo")
    monkeypatch.setattr(backup, "DB", str(tmp_path / "cache.db"))
    monkeypatch.setattr(backup, "_last", None)
    calls = []
    def fetch(*args):
        calls.append(args)
        return [row]
    monkeypatch.setattr(backup, "get_distribution_draws", fetch)
    monkeypatch.setattr(backup, "is_active", lambda: False)
    backup.collect(slot + timedelta(seconds=39))
    assert not calls
    backup.collect(slot + timedelta(seconds=40))
    assert len(calls) == 1
    assert backup.stored(slot.date()) == [row]
    backup.collect(slot + timedelta(seconds=60))
    assert len(calls) == 1
    monkeypatch.setattr(backup, "_last", None)
    monkeypatch.setattr(backup, "is_active", lambda: True)
    monkeypatch.setattr(official_draw_store, "get_official_draws_by_date", lambda *_: [])
    backup.collect(slot + timedelta(seconds=40))
    assert len(calls) == 1
    backup.collect(slot + timedelta(seconds=60))
    assert len(calls) == 2
    monkeypatch.setattr(backup, "_last", None)
    monkeypatch.setattr(official_draw_store, "get_official_draws_by_date", lambda *_: [row])
    backup.collect(slot + timedelta(seconds=60))
    assert len(calls) == 2
