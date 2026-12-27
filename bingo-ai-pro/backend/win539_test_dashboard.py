"""Isolated 539 test dashboard: offline parser and manual observations only."""
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from time import perf_counter
from threading import Thread
import win539_auto_trial as trial
from providers.win539 import parse_snapshot, SnapshotError

PAGE = Path(__file__).with_suffix(".html").read_bytes()
OBSERVED = datetime.fromisoformat("2026-12-27T22:21:33.192+08:00")
NUMBERS = "01,06,09,12,24,28,32,33,35,38,41,45,46,49,53,56,61,65,76,78"
BALLS = '<div class="bingo-numbers" data-original="' + NUMBERS + '" data-special="33"></div>'
FIXTURE = ('<article id="game-BingoBingo"><span class="period" data-gnum="115073264">115073264</span>' + BALLS +
           '</article><div id="history"><div class="record"><div class="record-header"><span>12-27 22:20:00</span>'
           '<span class="period">第 115073264 期</span></div>' + BALLS + '</div></div>')


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, data, content_type="application/json; charset=utf-8"):
        body = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/":
            return self.reply(200, PAGE, "text/html; charset=utf-8")
        if self.path == "/healthz":
            return self.reply(200, {"ok": True, "isolated": True, "outbound_fetch": "bounded_trial"}
            )
        if self.path == "/api/trial":
            return self.reply(200, trial.publish())
        if self.path == "/api/sample":
            start = perf_counter()
            rows = parse_snapshot(FIXTURE, OBSERVED)
            return self.reply(200, {"kind": "historical_fixture", "latest": rows[0],
                "parser_ms": round((perf_counter() - start)*1000, 3),
                "observed_at": OBSERVED.isoformat(), "observed_age_seconds": 93.192,
                "cloud_persist_seconds": 83.521, "board_paint_seconds": None})
        return self.reply(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/api/parse":
            return self.reply(404, {"error": "not found"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 524288:
                return self.reply(413, {"error": "資料上限 512 KiB"})
            data = json.loads(self.rfile.read(length))
            html = data["html"]
            observed = datetime.fromisoformat(data["observed_at"])
            if not isinstance(html, str):
                raise ValueError("HTML 必須為文字")
            start = perf_counter()
            rows = parse_snapshot(html, observed)
            age = (observed - datetime.fromisoformat(rows[0]["draw_time"])).total_seconds()
            return self.reply(200, {"kind": "manual_snapshot", "latest": rows[0],
                "valid_rows": len(rows), "observed_at": observed.isoformat(),
                "observed_age_seconds": age, "parser_ms": round((perf_counter()-start)*1000, 3)})
        except (ValueError, TypeError, KeyError, SnapshotError):
            return self.reply(400, {"error": "無法驗證：請確認公開HTML包含完整最新一期及相符歷史紀錄，時間正確"})
        except Exception:
            return self.reply(400, {"error": "解析失敗"})

if __name__ == "__main__":
    Thread(target=trial.run, daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "10000"))), Handler).serve_forever()
