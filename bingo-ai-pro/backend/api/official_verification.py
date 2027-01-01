import os
import json
import time
from typing import Literal
from datetime import date, datetime, timezone, timedelta

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from services.official_verification import (
    collect_official_today,
    official_history,
    official_latest,
    official_statistics,
    official_summary_history,
    official_verification_history,
    official_verification_latest,
    reverify_recent_draws,
)
from database.official_draw_store import save_official_draws
from services.distribution_events import publish_draw
from services.bingo_schedule import issue_range, scheduled_draw_time

router = APIRouter(prefix="/api/official", tags=["Official Verification"])


@router.get("/latest")
def api_official_latest():
    return official_latest()


@router.get("/history")
def api_official_history(limit: int | None = None, view: str = "full"):
    normalized_view = str(view or "full").strip().lower()
    if normalized_view == "summary":
        return official_summary_history(max(1, min(int(limit or 20), 100)))
    payload = official_history(max(1, min(int(limit or 30), 200)))
    payload["view"] = "full"
    return payload


@router.post("/collect-today")
def api_official_collect_today():
    return collect_official_today()


@router.get("/verification/latest")
def api_official_verification_latest():
    return official_verification_latest()


@router.get("/verification/history")
def api_official_verification_history(limit: int = 30):
    return official_verification_history(limit)


@router.post("/reverify")
def api_official_reverify(limit: int = 200):
    return reverify_recent_draws(limit)


@router.get("/statistics")
def api_official_statistics():
    return official_statistics()


# Same-origin relay for official results fetched by the browser when Render egress is blocked.
BROWSER_INGEST_ORIGIN = os.getenv("BINGO_PUBLIC_APP_ORIGIN", "https://bingo-ai-pro.onrender.com").rstrip("/")


class BrowserOfficialDraw(BaseModel):
    issue: str = Field(..., min_length=6, max_length=12)
    draw_time: datetime | None = None
    numbers: list[int] = Field(..., min_length=20, max_length=20)
    super_number: int | None = Field(default=None, ge=1, le=80)


class BrowserOfficialBatch(BaseModel):
    draw_date: date
    draws: list[BrowserOfficialDraw] = Field(..., min_length=1, max_length=203)
    lane: Literal['latest', 'history', 'legacy'] = 'legacy'
    queue_wait_ms: int | None = Field(default=None, ge=0, le=86400000)


@router.post("/browser-ingest")
def api_official_browser_ingest(payload: BrowserOfficialBatch, request: Request):
    received_at = datetime.now(timezone.utc).isoformat()
    started = time.perf_counter()
    origin = (request.headers.get("origin") or "").rstrip("/")
    if origin != BROWSER_INGEST_ORIGIN:
        raise HTTPException(status_code=403, detail="same-origin browser ingest required")

    taipei_today = datetime.now(timezone.utc) + timedelta(hours=8)
    if payload.draw_date > taipei_today.date():
        raise HTTPException(status_code=400, detail="future draw date is not allowed")

    first_issue, expected_last_issue = issue_range(payload.draw_date)
    prepared = []
    seen = set()
    for draw in payload.draws:
        issue = str(draw.issue).strip()
        if len(issue) != 9 or not issue.isascii() or not issue.isdigit() or not first_issue <= int(issue) <= expected_last_issue:
            raise HTTPException(status_code=400, detail=f"issue does not match draw date: {issue}")
        numbers = [int(number) for number in draw.numbers]
        if len(set(numbers)) != 20 or any(number < 1 or number > 80 for number in numbers):
            raise HTTPException(status_code=400, detail=f"invalid numbers for issue {issue}")
        if issue in seen:
            raise HTTPException(status_code=400, detail=f"duplicate issue: {issue}")
        seen.add(issue)
        if draw.super_number is None or int(draw.super_number) not in numbers:
            raise HTTPException(status_code=400, detail=f"invalid super number for issue {issue}")
        prepared.append({
            "issue": issue,
            "draw_date": payload.draw_date,
            "draw_time": draw.draw_time or scheduled_draw_time(issue, payload.draw_date),
            "numbers": numbers,
            "open_order_numbers": numbers,
            "super_number": draw.super_number,
            "win_no_only": False,
            "source": "taiwan_lottery_browser",
            "verification_status": "validated",
            "verified": False,
            "raw_json": {"relay": "daily_board_browser", "draw_date": payload.draw_date.isoformat()},
        })

    result = save_official_draws(prepared)
    latest_issue = max(seen, key=int)
    complete = result.get("status") == "ok" and int(result.get("saved") or 0) == len(prepared)
    cloud_configured = bool(os.getenv("DATABASE_URL") or os.getenv("DATABASE_TYPE") == "postgres")
    if cloud_configured and result.get("storage") != "cloud":
        complete = False
    print("BROWSER_RELAY_INGEST", json.dumps({
        "received_at": received_at, "latest_issue": latest_issue, "count": len(prepared),
        "lane": payload.lane, "queue_wait_ms": payload.queue_wait_ms,
        "duration_ms": round((time.perf_counter() - started) * 1000, 2),
        "storage": result.get("storage"), "status": "ok" if complete else "error",
    }), flush=True)
    if not complete:
        raise HTTPException(status_code=503, detail={"message": "database write failed"})
    publish_draw(latest_issue)
    return {
        "status": "ok",
        "received": len(prepared),
        "saved": result.get("saved", 0),
        "storage": result.get("storage"),
        "latest_issue": latest_issue,
    }
