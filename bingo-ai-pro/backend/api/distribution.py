from __future__ import annotations

from datetime import date as date_type, datetime, timedelta
import os
import logging
from hashlib import sha256
from typing import Literal
from pydantic import BaseModel, Field

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from collectors.taiwan_lottery_collector import TAIPEI_TZ
from database.official_draw_store import get_official_draws_by_date
from providers.auzo import get_distribution_draws

router = APIRouter(prefix="/api", tags=["distribution"])


class DetectorEvent(BaseModel):
    slot: int = Field(ge=0, le=4102444800)
    start_ms: int = Field(ge=-300000, le=3600000)
    end_ms: int = Field(ge=-300000, le=3600000)
    outcome: Literal["current", "stale", "inactive", "403", "429", "timeout", "error"]
    issue: str | None = Field(default=None, pattern=r"^\d{9}$")
    paint_ms: int | None = Field(default=None, ge=-300000, le=3600000)
    trigger: Literal['poll', 'mqtt', 'mqtt_retry', 'manual'] | None = None
    mqtt_received_ms: int | None = Field(default=None, ge=-300000, le=3600000)


class HeartbeatReport(BaseModel):
    events: list[DetectorEvent] = Field(default_factory=list, max_length=8)


@router.post("/distribution/heartbeat")
def distribution_heartbeat(request: Request, report: HeartbeatReport | None = None) -> Response:
    from urllib.parse import urlsplit
    from services.board_presence import mark_active, TTL_SECONDS

    origin = request.headers.get("origin", "")
    if not origin or urlsplit(origin).netloc.lower() != request.headers.get("host", "").lower():
        raise HTTPException(status_code=403, detail="same-origin required")
    mark_active()
    if report and report.events:
        for event in report.events:
            print("BOARD_DETECTOR", event.model_dump_json(), flush=True)
    return JSONResponse({"ok": True, "ttl_seconds": TTL_SECONDS},
                        headers={"Cache-Control": "no-store"})


@router.get("/distribution")
def distribution(
    request: Request,
    date: str = Query(..., pattern=r"^\d{4}-\d{2}-\d{2}$"),
    compact: bool = False,
    include_backup: bool = False,
) -> Response:
    day = date_type.fromisoformat(date)
    draws = get_official_draws_by_date(date)
    backup_count = 0
    if include_backup:
        now = datetime.now(TAIPEI_TZ)
        ready = now - timedelta(seconds=40)
        expected = 203 if day < now.date() else 0
        if day == ready.date():
            minutes_since_first = ready.hour * 60 + ready.minute - (7 * 60 + 5)
            expected = max(0, min(203, minutes_since_first // 5 + 1))
        if len(draws) < expected:
            backup = {}
            if os.getenv("BOARD_BACKGROUND_BACKUP") == "1" and day == now.date():
                try:
                    from services.board_backup import stored
                    backup = {row["issue"]: row for row in stored(day)}
                except Exception:
                    logging.exception("Board-only cache read failed")
            if not backup or len(backup) < expected:
                backup.update({row["issue"]: row for row in get_distribution_draws(day, now)})
            official = {str(row["issue"]): row for row in draws}
            backup_count = len(backup.keys() - official.keys())
            draws = sorted((backup | official).values(), key=lambda row: int(row["issue"]), reverse=True)
    if compact:
        fields = ("issue", "numbers", "super_number", "draw_time")
        if include_backup:
            fields += ("source", "read_storage")
        draws = [{key: draw[key] for key in fields if key in draw} for draw in draws]
    payload = {"date": date, "count": len(draws), "draws": draws}
    if include_backup:
        payload["backup_count"] = backup_count
    response = JSONResponse(payload)
    # Hash the complete representation so corrections to older rows also refresh.
    etag = '"' + sha256(response.body).hexdigest() + '"'
    headers = {"ETag": etag, "Cache-Control": "private, no-cache"}
    candidates = request.headers.get("if-none-match", "").split(",")
    if any(value.strip().removeprefix("W/") in (etag, "*") for value in candidates):
        return Response(status_code=304, headers=headers)
    response.headers.update(headers)
    return response


@router.get("/distribution/events")
async def distribution_events(request: Request) -> StreamingResponse:
    from services.distribution_events import draw_events

    return StreamingResponse(
        draw_events(request), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
