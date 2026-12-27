"""Isolated 539win HTML adapter. Not registered with production collectors."""
from datetime import datetime, timezone
from html.parser import HTMLParser
import json
import re
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo

URL = "https://dpt.539win.com/info/BingoBingo"
SOURCE = "539win_html"
TAIPEI = ZoneInfo("Asia/Taipei")
MAX_BYTES = 2 * 1024 * 1024


class SnapshotError(ValueError):
    pass


class _Records(HTMLParser):
    """Read only the visible history rows and latest card; no scripts execute."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.history = None
        self.latest = None
        self.div_depth = 0
        self.record = None
        self.row_depth = None
        self.header_depth = None
        self.span = None
        self.rows = []
        self.latest_issue = None
        self.latest_ball = None
        self.latest_conflict = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        classes = (a.get("class") or "").split()
        if tag == "article" and a.get("id") == "game-BingoBingo":
            self.latest = True
        if self.latest and tag == "span" and "period" in classes:
            if self.latest_issue is not None:
                self.latest_conflict = True
            self.latest_issue = a.get("data-gnum")
        if tag == "div":
            self.div_depth += 1
            if a.get("id") == "history":
                self.history = self.div_depth
            if self.history is not None and "record" in classes:
                if self.record is not None:
                    raise SnapshotError("Nested history record")
                self.record = {"clock": [], "issue": [], "balls": []}
                self.row_depth = self.div_depth
            if self.record is not None and "record-header" in classes:
                self.header_depth = self.div_depth
            if "bingo-numbers" in classes:
                ball = (a.get("data-original"), a.get("data-special"))
                if self.record is not None:
                    self.record["balls"].append(ball)
                if self.latest:
                    if self.latest_ball is not None:
                        self.latest_conflict = True
                    self.latest_ball = ball
        if tag == "span" and self.record is not None and self.header_depth is not None:
            self.span = "issue" if "period" in classes else "clock"

    def handle_data(self, data):
        if self.record is not None and self.span:
            self.record[self.span].append(data)

    def handle_endtag(self, tag):
        if tag == "span":
            self.span = None
        if tag == "article":
            self.latest = None
        if tag == "div":
            if self.div_depth == self.header_depth:
                self.header_depth = None
            if self.div_depth == self.row_depth:
                self.rows.append(self.record)
                self.record = None
                self.row_depth = None
            if self.div_depth == self.history:
                self.history = None
            self.div_depth -= 1


def _balls(pair):
    if not pair:
        return None
    original, special = pair
    if not original or not re.fullmatch(r"[0-9]{1,2}(?:,[0-9]{1,2}){19}", original):
        return None
    nums = list(map(int, original.split(",")))
    if not special or not re.fullmatch(r"[0-9]{1,2}", special):
        return None
    if len(set(nums)) != 20 or not all(1 <= n <= 80 for n in nums) or int(special) not in nums:
        return None
    return sorted(nums), int(special)


def parse_snapshot(html: str, observed_at: datetime) -> list[dict]:
    """Return validated, newest-first results; never label them as official."""
    if observed_at.tzinfo is None:
        raise ValueError("observed_at must be timezone-aware")
    p = _Records()
    p.feed(html)
    p.close()
    draws = {}
    for row in p.rows:
        issue_match = re.fullmatch(r"第\s*([0-9]{9})\s*期", "".join(row["issue"]).strip())
        clock = "".join(row["clock"]).strip()
        if not issue_match or not re.fullmatch(r"[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}", clock):
            continue
        issue = issue_match[1]
        balls = _balls(row["balls"][0]) if len(row["balls"]) == 1 else None
        if balls is None:
            continue
        try:
            dt = datetime.strptime(f"{int(issue[:3]) + 1911}-{clock}", "%Y-%m-%d %H:%M:%S").replace(tzinfo=TAIPEI)
        except ValueError:
            continue
        minute = dt.hour * 60 + dt.minute
        if dt > observed_at or dt.second or not 425 <= minute <= 1435 or minute % 5:
            continue
        numbers, special = balls
        draw = {"issue": issue, "draw_date": dt.date().isoformat(),
                "draw_time": dt.astimezone(timezone.utc).isoformat(), "numbers": numbers,
                "super_number": special, "source": SOURCE}
        if issue in draws and draws[issue] != draw:
            raise SnapshotError("Conflicting duplicate issue")
        draws[issue] = draw
    ordered = sorted(draws.values(), key=lambda d: (d["draw_time"], d["issue"]), reverse=True)
    if not ordered or p.latest_conflict:
        raise SnapshotError("No complete current snapshot")
    latest = ordered[0]
    if p.latest_issue != latest["issue"] or _balls(p.latest_ball) != (latest["numbers"], latest["super_number"]):
        raise SnapshotError("Latest card and history disagree")
    return ordered


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def probe_once(*, permission_reference: str = "") -> dict:
    """One normal HTTPS GET only after operator confirms provider permission.

    No redirect, retry, session cookies, proxy rotation or database writes.
    """
    if not permission_reference.strip():
        raise PermissionError("Provider permission must be confirmed before automated requests")
    request = Request(URL, headers={
        "User-Agent": "BingoAI-539win-isolated-research/1.0",
        "Accept": "text/html",
    }, method="GET")
    start = monotonic()
    try:
        with build_opener(_NoRedirect()).open(request, timeout=8) as response:
            status = response.status
            body = response.read(MAX_BYTES + 1)
            observed = datetime.now(timezone.utc)
            http_ms = round((monotonic() - start) * 1000, 1)
            if status != 200 or len(body) > MAX_BYTES:
                return {"status": status, "http_ms": http_ms, "error": "unexpected response"}
            if response.headers.get_content_type() != "text/html":
                return {"status": status, "http_ms": http_ms, "error": "unexpected content type"}
            try:
                rows = parse_snapshot(body.decode(response.headers.get_content_charset() or "utf-8"), observed)
            except (SnapshotError, UnicodeError, LookupError) as exc:
                return {"status": status, "http_ms": http_ms, "error": str(exc)}
    except HTTPError as exc:
        return {"status": exc.code, "http_ms": round((monotonic() - start) * 1000, 1),
                "retry_after": exc.headers.get("Retry-After") if exc.headers else None,
                "error": "HTTP request stopped; no retry"}
    except (URLError, TimeoutError, OSError):
        return {"status": None, "http_ms": round((monotonic() - start) * 1000, 1),
                "error": "connection failed; no retry"}
    latest = rows[0]
    return {"status": status, "http_ms": http_ms, "observed_at": observed.isoformat(),
            "scheduled_age_seconds": (observed - datetime.fromisoformat(latest["draw_time"])).total_seconds(),
            "valid_rows": len(rows), "latest": latest}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="One-shot permission-gated 539win probe; no database")
    parser.add_argument("--permission-reference", required=True, help="Documented permission reference (do not include credentials)")
    args = parser.parse_args()
    print(json.dumps(probe_once(permission_reference=args.permission_reference), ensure_ascii=False))
