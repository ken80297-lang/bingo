from __future__ import annotations

import logging
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from services.http_client import safe_get_json

logger = logging.getLogger(__name__)

OFFICIAL_BINGO_URL = "https://api.taiwanlottery.com/TLCAPIWeB/Lottery/BingoResult"
OFFICIAL_BINGO_LATEST_URL = "https://api.taiwanlottery.com/TLCAPIWeB/Lottery/LatestBingoResult"
TAIPEI_TZ = ZoneInfo("Asia/Taipei")
_LAST_FETCH_DIAGNOSTICS: list[dict] = []

BINGO_DRAWS_PER_DAY = 203
BINGO_FIRST_DRAW_HOUR = 7
BINGO_FIRST_DRAW_MINUTE = 5
BINGO_DRAW_INTERVAL_MINUTES = 5
# Verified production anchor: 2026-09-24 final draw 115054201 at 23:55.
BINGO_SCHEDULE_ANCHOR_DATE = date(2026, 9, 24)
BINGO_SCHEDULE_ANCHOR_LAST_ISSUE = 115054201


def _scheduled_draw_time(issue: Any, open_date: str | date) -> str | None:
    try:
        issue_number = int(issue)
        draw_date = open_date if isinstance(open_date, date) else date.fromisoformat(str(open_date))
    except Exception:
        return None
    day_offset = (draw_date - BINGO_SCHEDULE_ANCHOR_DATE).days
    expected_last_issue = BINGO_SCHEDULE_ANCHOR_LAST_ISSUE + day_offset * BINGO_DRAWS_PER_DAY
    first_issue = expected_last_issue - (BINGO_DRAWS_PER_DAY - 1)
    draw_index = issue_number - first_issue
    if not 0 <= draw_index < BINGO_DRAWS_PER_DAY:
        return None
    local_midnight = datetime(draw_date.year, draw_date.month, draw_date.day, tzinfo=TAIPEI_TZ)
    minutes = BINGO_FIRST_DRAW_HOUR * 60 + BINGO_FIRST_DRAW_MINUTE + draw_index * BINGO_DRAW_INTERVAL_MINUTES
    local_draw_time = local_midnight.replace(hour=0, minute=0) + timedelta(minutes=minutes)
    return local_draw_time.astimezone(timezone.utc).isoformat()


def _as_int(value: Any) -> int | None:
    try:
        number = int(value)
    except Exception:
        return None
    return number if 1 <= number <= 80 else None


def _as_numbers(values: Any) -> list[int]:
    numbers = []
    for value in values or []:
        number = _as_int(value)
        if number is not None and number not in numbers:
            numbers.append(number)
    return numbers


def _remember_diagnostic(payload: dict) -> None:
    _LAST_FETCH_DIAGNOSTICS.append(payload)
    del _LAST_FETCH_DIAGNOSTICS[:-20]


def get_last_official_fetch_diagnostics() -> list[dict]:
    return list(_LAST_FETCH_DIAGNOSTICS)


def _rt_code_ok(value: Any) -> bool:
    text = str(value).strip()
    return text in {"0", "00", "000", "0000"}


def _draw_date(open_date: str, d_date: str | None) -> str:
    if not d_date or str(d_date).startswith("0001-01-01"):
        return open_date
    return str(d_date).split("T", 1)[0]


def _parse_draw_time(value: Any) -> tuple[str | None, str | None]:
    if value is None or value == "":
        return None, "missing"
    if isinstance(value, (int, float)):
        try:
            timestamp = float(value)
            if timestamp > 10_000_000_000:
                timestamp = timestamp / 1000
            return datetime.fromtimestamp(timestamp, tz=timezone.utc).isoformat(), None
        except Exception:
            return None, "invalid_unix_timestamp"

    text = str(value).strip()
    if not text or text.startswith("0001-01-01"):
        return None, "placeholder_datetime"
    normalized = text.replace("/", "-").replace(" ", "T")
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(normalized)
    except Exception:
        return None, "invalid_datetime_format"
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=TAIPEI_TZ)
    return parsed.astimezone(timezone.utc).isoformat(), None


def _record_draw_time_parse_failure(issue: Any, raw_value: Any, reason: str | None) -> None:
    if not reason or reason in {"missing", "placeholder_datetime"}:
        return
    try:
        from services.operations_center import record_operation_event

        record_operation_event(
            component="official_collector",
            event_type="official_draw_time_parse_failed",
            status="warning",
            issue=str(issue) if issue else None,
            message=(
                f"official draw_time parse failed "
                f"raw_value_type={type(raw_value).__name__} reason={reason}"
            ),
            error_type=reason,
        )
    except Exception:
        logger.exception("official draw_time parse failure event failed")


def fetch_official_bingo_results(
    open_date: str | date,
    page_num: int = 1,
    page_size: int = 10,
    *,
    fresh: bool = False,
) -> list[dict]:
    query_date = open_date.isoformat() if isinstance(open_date, date) else str(open_date)
    page_num = max(1, int(page_num or 1))
    page_size = max(1, min(int(page_size or 10), 100))
    diagnostic = {
        "open_date": query_date,
        "page_num": page_num,
        "page_size": page_size,
        "ok": False,
        "parsed_count": 0,
        "fresh": fresh,
    }
    try:
        # Realtime collection uses the official latest endpoint; date-range
        # lookups keep using BingoResult for history/backfill.
        latest_endpoint = (
            fresh
            and page_num == 1
            and page_size == 1
            and query_date == datetime.now(TAIPEI_TZ).date().isoformat()
        )
        # Keep the official latest URL cacheable. A cache-busting query
        # forces the CDN to fetch its origin and can receive an edge FORBIDDEN.
        # Historical date queries remain explicitly fresh when requested.
        params = (
            {}
            if latest_endpoint
            else {
                "openDate": query_date,
                "pageNum": page_num,
                "pageSize": page_size,
            }
        )
        if fresh and not latest_endpoint:
            params["_"] = str(time.time_ns())
        headers = {
            "Accept": "application/json, text/plain, */*",
            "Origin": "https://apislb.taiwanlottery.com",
            "Referer": "https://apislb.taiwanlottery.com/lotto/result/bingo_bingo",
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"
            ),
        }
        if fresh and not latest_endpoint:
            headers.update({"Cache-Control": "no-cache", "Pragma": "no-cache"})
        endpoint = OFFICIAL_BINGO_LATEST_URL if latest_endpoint else OFFICIAL_BINGO_URL
        diagnostic["api_endpoint"] = endpoint.rsplit("/", 1)[-1]
        result = safe_get_json(endpoint, params=params, headers=headers)
        diagnostic.update(
            {
                "http_ok": result.get("ok"),
                "error_type": result.get("error_type"),
                "message": result.get("message"),
                "elapsed_ms": result.get("elapsed_ms"),
                "ssl_fallback": result.get("ssl_fallback"),
                "attempts": result.get("attempts"),
            }
        )
        if not result.get("ok"):
            logger.warning("official bingo api fetch skipped: %s", result)
            _remember_diagnostic(diagnostic)
            return []
        payload = result.get("data") or {}
        diagnostic["rt_code"] = payload.get("rtCode")
        if not _rt_code_ok(payload.get("rtCode")):
            logger.error("official bingo api returned error: %s", payload)
            diagnostic["message"] = payload.get("rtMsg") or "rt_code_error"
            _remember_diagnostic(diagnostic)
            return []

        content = payload.get("content") or {}
        if latest_endpoint:
            latest_row = content.get("lotteryBingoLatestPost")
            rows = [latest_row] if isinstance(latest_row, dict) else []
        else:
            rows = content.get("bingoQueryResult") or []
        diagnostic["row_count"] = len(rows)
        diagnostic["total_size"] = (payload.get("content") or {}).get("totalSize")
        observed_at = datetime.now(timezone.utc).isoformat()  # Backend observation, not official publication.
        draws = []
        for row in rows:
            issue = row.get("drawTerm")
            numbers = _as_numbers(row.get("bigShowOrder"))
            open_order_numbers = _as_numbers(row.get("openShowOrder"))
            if not issue or len(numbers) != 20 or len(set(numbers)) != 20:
                continue
            draw_date = _draw_date(query_date, row.get("dDate"))
            # Never import yesterday's cached latest draw into today's poll.
            if latest_endpoint and draw_date != query_date:
                continue
            draw_time, parse_reason = _parse_draw_time(row.get("dDate"))
            _record_draw_time_parse_failure(issue, row.get("dDate"), parse_reason)
            if draw_time is None and parse_reason in {"missing", "placeholder_datetime"}:
                draw_time = _scheduled_draw_time(issue, query_date)
            prize_num = row.get("prizeNum") or {}
            super_number = prize_num.get("bullEye") if latest_endpoint else row.get("bullEyeTop")
            draws.append(
                {
                    "issue": str(issue),
                    "draw_date": draw_date,
                    "draw_time": draw_time,
                    "numbers": numbers,
                    "open_order_numbers": open_order_numbers,
                    "super_number": _as_int(super_number),
                    "win_no_only": bool(row.get("winNoOnly")),
                    "source": "taiwan_lottery",
                    "fetched_at": observed_at,
                    "verified": False,
                    "raw_json": row,
                }
            )
        diagnostic["ok"] = True
        diagnostic["parsed_count"] = len(draws)
        _remember_diagnostic(diagnostic)
        return draws
    except Exception as exc:
        diagnostic["error_type"] = exc.__class__.__name__
        diagnostic["message"] = str(exc)
        _remember_diagnostic(diagnostic)
        logger.exception("official bingo api fetch failed")
        return []
