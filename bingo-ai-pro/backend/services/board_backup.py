"""Best-effort board-only backup. Never writes to the official draw store."""
from contextlib import closing
from datetime import datetime, timedelta
import json
import os
import sqlite3

from collectors.taiwan_lottery_collector import TAIPEI_TZ
from services.board_presence import is_active
from providers.auzo import get_distribution_draws

DB = os.environ.get("BOARD_BACKUP_PATH", "/tmp/bingo-board-backup.sqlite")
_last = None


def stored(day):
    with closing(sqlite3.connect(DB, timeout=2)) as db:
        db.execute("create table if not exists board_backup(day text, issue text, payload text, primary key(day, issue))")
        return [json.loads(r[0]) for r in db.execute(
            "select payload from board_backup where day=?", (day.isoformat(),)
        )]


def collect(now=None):
    global _last
    now = now or datetime.now(TAIPEI_TZ)
    slot = now.replace(minute=now.minute//5*5, second=0, microsecond=0)
    if slot.hour*60+slot.minute < 425 or now-slot < timedelta(seconds=40) or _last == slot:
        return
    # A heartbeat grants only a short head start, never disables fallback.
    active = is_active()
    if active and now-slot < timedelta(seconds=60):
        return
    try:
        from database.official_draw_store import get_official_draws_by_date
        if not active:
            official = []
        else:
            official = get_official_draws_by_date(slot.date().isoformat())
        if any(
            datetime.fromisoformat(row["draw_time"].replace("Z", "+00:00")) == slot
            and len(row.get("numbers") or []) == 20
            and row.get("super_number") in row["numbers"]
            for row in official
        ):
            _last = slot
            return
    except Exception:
        pass
    day = slot.date()
    previous = {r["issue"]: r for r in stored(day)}
    changed = []
    for row in get_distribution_draws(day, now):
        if row.get("source") != "auzo" or row.get("draw_date") != day.isoformat():
            continue
        balls = row["numbers"]
        if len(balls)!=20 or len(set(balls))!=20 or not all(1<=v<=80 for v in balls) or row["super_number"] not in balls:
            continue
        stamp = datetime.fromisoformat(row["draw_time"])
        if stamp.astimezone(TAIPEI_TZ).date()!=day or stamp>slot:
            continue
        if previous.get(row["issue"])!=row:
            changed.append((day.isoformat(),row["issue"],json.dumps(row)))
    if changed:
        with closing(sqlite3.connect(DB, timeout=2)) as db, db:
            db.executemany("insert or replace into board_backup values (?,?,?)",changed)
            db.execute("delete from board_backup where day<?",((day-timedelta(days=2)).isoformat(),))
    current = next((r for r in stored(day) if datetime.fromisoformat(r["draw_time"])==slot),None)
    if current:
        _last = slot
        print("BOARD_BACKUP_READY",current["issue"],datetime.now(TAIPEI_TZ).isoformat(),flush=True)


def install(scheduler):
    scheduler.add_job(collect, "cron", second="0,20,40", hour="7-23",
                      timezone=TAIPEI_TZ, id="board_backup", replace_existing=True,
                      max_instances=1, coalesce=True, misfire_grace_time=10)
