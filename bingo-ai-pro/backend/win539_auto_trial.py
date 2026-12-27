"""Finite public-page research, separate from the permission-gated adapter CLI.
No scheduler outside this fixed two-slot closing trial and no production dependencies.
"""
from datetime import datetime, timedelta, timezone
from threading import Lock
from time import sleep, monotonic
from urllib.request import Request, build_opener
from urllib.error import HTTPError, URLError
from urllib.robotparser import RobotFileParser
from providers.win539 import URL, TAIPEI, parse_snapshot, SnapshotError, _NoRedirect
import json
import math

AGENT = "BingoAI-539win-isolated-research/1.0"
ROBOTS = "https://dpt.539win.com/robots.txt"
SLOTS = [(datetime.fromisoformat("2026-12-27T23:50:00+08:00") + timedelta(minutes=5*i),
          str(115073282+i)) for i in range(2)]
LOCK = Lock()
STATE = {"status": "waiting", "robots": "pending", "rows": [
    {"slot": slot.isoformat(), "expected_issue": issue, "status": "waiting", "attempts": []}
    for slot, issue in SLOTS]}
MAX_TRIES = 8

def publish():
    with LOCK:
        return json.loads(json.dumps(STATE))

def request(url, limit):
    start = monotonic()
    with build_opener(_NoRedirect()).open(Request(url, headers={"User-Agent": AGENT, "Accept": "text/html, text/plain"}, method="GET"), timeout=8) as res:
        body = res.read(limit+1)
        if len(body)>limit:
            raise ValueError("response too large")
        return res.status, res.headers.get_content_type(), body.decode(res.headers.get_content_charset() or "utf-8"), round((monotonic()-start)*1000, 2)

def rules():
    try:
        status, mime, content, _ = request(ROBOTS, 128*1024)
    except HTTPError as e:
        if e.code in (404,410):
            return "robots absent (HTTP %d)" % e.code, 15
        raise RuntimeError("robots HTTP %d; trial stopped" % e.code)
    if status != 200 or mime not in ("text/plain", "text/robots"):
        raise RuntimeError("robots response unverified; trial stopped")
    p=RobotFileParser()
    p.parse(content.splitlines())
    if not p.can_fetch(AGENT,URL):
        raise RuntimeError("robots disallows page; trial stopped")
    rate=p.request_rate(AGENT) or p.request_rate("*")
    delay=p.crawl_delay(AGENT) or p.crawl_delay("*") or 0
    if rate and rate.requests>0:
        delay=max(delay, math.ceil(rate.seconds/rate.requests))
    return "robots permits this path", max(15,delay)

def update(row=None, **kw):
    with LOCK:
        (STATE if row is None else row).update(kw)

def record(row, item):
    with LOCK:
        row["attempts"].append(item)
    print("WIN539_TRIAL "+json.dumps({"slot":row["slot"],**item},ensure_ascii=False),flush=True)

def wait_until(at):
    while (left:=(at-datetime.now(timezone.utc)).total_seconds())>0:
        sleep(min(left,20))

def run():
    if datetime.now(timezone.utc) >= SLOTS[-1][0]+timedelta(seconds=45):
        update(status="expired")
        for row in STATE["rows"]: update(row,status="missed")
        return
    try:
        label, interval = rules()
        update(robots=label,interval_seconds=interval,status="running")
    except Exception as e:
        update(status="stopped",robots=str(e)[:200])
        for row in STATE["rows"]: update(row,status="not_run")
        print("WIN539_TRIAL_STOP "+str(e)[:200],flush=True)
        return
    for (slot, expected), row in zip(SLOTS,STATE["rows"]):
        first=slot+timedelta(seconds=40)
        if datetime.now(timezone.utc)>first+timedelta(seconds=5):
            update(row,status="missed")
            continue
        wait_until(first)
        update(row,status="observing")
        for i in range(MAX_TRIES):
            scheduled=first+timedelta(seconds=i*interval)
            if scheduled>=slot+timedelta(seconds=240):
                break
            wait_until(scheduled)
            if datetime.now(timezone.utc)>scheduled+timedelta(seconds=8):
                continue
            try:
                status,mime,html,http_ms=request(URL,2*1024*1024)
                seen=datetime.now(timezone.utc)
                age=round((seen-slot).total_seconds(),3)
                if status!=200 or mime!="text/html":
                    raise RuntimeError("unexpected response; trial stopped")
                try:
                    latest=parse_snapshot(html,seen)[0]
                except (SnapshotError,ValueError):
                    record(row,{"status":status,"observed_at":seen.isoformat(),"age_seconds":age,"http_ms":http_ms,"outcome":"invalid_snapshot"})
                    update(row,status="invalid_snapshot")
                    break
                current=latest["issue"]==expected and datetime.fromisoformat(latest["draw_time"])==slot
                item={"status":status,"observed_at":seen.isoformat(),"age_seconds":age,"http_ms":http_ms,
                      "issue":latest["issue"],"outcome":"current" if current else "stale"}
                record(row,item)
                if current:
                    update(row,status="current",observed_age_seconds=age,latest=latest)
                    break
            except HTTPError as e:
                record(row,{"status":e.code,"observed_at":datetime.now(timezone.utc).isoformat(),"outcome":"stopped"})
                update(row,status="stopped")
                update(status="stopped",reason="HTTP %d; no further requests"%e.code)
                return
            except Exception as e:
                record(row,{"status":None,"observed_at":datetime.now(timezone.utc).isoformat(),"outcome":"stopped"})
                update(row,status="stopped")
                update(status="stopped",reason=type(e).__name__+"; no further requests")
                return
        if row["status"]=="observing": update(row,status="not_observed")
    update(status="finished")
