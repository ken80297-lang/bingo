import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from fastapi import FastAPI
from fastapi.testclient import TestClient
from api import distribution as api


def test_conditional_download_and_historical_correction(monkeypatch):
    rows = [dict(issue='115059458', numbers=[1, 2], super_number=2,
                 draw_time='2026-10-20T14:10:00+00:00', raw_json={'large': 'payload'})]
    monkeypatch.setattr(api, 'get_official_draws_by_date', lambda date: rows)
    app = FastAPI()
    app.include_router(api.router)
    with TestClient(app) as client:
        url = '/api/distribution?date=2026-10-20&compact=true'
        first = client.get(url)
        assert first.status_code == 200
        assert 'raw_json' not in first.json()['draws'][0]
        etag = first.headers['etag']
        unchanged = client.get(url, headers={'If-None-Match': etag})
        assert unchanged.status_code == 304
        assert unchanged.content == b''
        rows[0]['numbers'] = [1, 3]
        corrected = client.get(url, headers={'If-None-Match': etag})
        assert corrected.status_code == 200
        assert corrected.headers['etag'] != etag
        assert corrected.json()['draws'][0]['numbers'] == [1, 3]
        full = client.get('/api/distribution?date=2026-10-20')
        assert full.json()['draws'][0]['raw_json'] == {'large': 'payload'}
        assert full.headers['etag'] != corrected.headers['etag']


def test_ball_board_fills_missing_issues_and_prefers_official_rows(monkeypatch):
    first = dict(issue="115068006", numbers=[1, 2], super_number=2, draw_time=None)
    missing = dict(issue="115068007", numbers=[3, 4], super_number=4, draw_time=None)
    monkeypatch.setattr(api, "get_official_draws_by_date", lambda day: [first])
    monkeypatch.setattr(
        api, "get_distribution_draws",
        lambda day, now: [{**first, "super_number": 1}, missing],
    )
    app = FastAPI()
    app.include_router(api.router)
    with TestClient(app) as client:
        path = "/api/distribution?date=2026-12-02&compact=true"
        assert client.get(path).json()["draws"] == [first]
        response = client.get(path + "&include_backup=true").json()
        assert response["draws"] == [missing, first]
        assert response["backup_count"] == 1


def test_auzo_parser_preserves_super_number_and_rejects_future_or_incomplete_rows():
    from datetime import date, datetime
    from providers.auzo import _parse_distribution_draws

    def row(issue, clock, count=20):
        balls = "".join(
            f'<div class="{"brns" if n == 4 else "bbn"}">{n:02d}</div>'
            for n in range(1, count + 1)
        )
        return f"<tr><td><b>{issue}</b><br>{clock}</td><td>{balls}</td><td>4</td><td></td><td></td></tr>"

    html = "<table>" + row("115068006", "07:05") + row("115068007", "07:10", 19) + row("115068008", "07:15") + "</table>"
    draws = _parse_distribution_draws(
        html, date(2026, 12, 2), datetime.fromisoformat("2026-12-02T07:12:00+08:00"),
    )
    assert len(draws) == 1
    assert draws[0]["numbers"] == list(range(1, 21))
    assert draws[0]["super_number"] == 4
    assert draws[0]["draw_time"] == "2026-12-01T23:05:00+00:00"
