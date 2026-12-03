import logging
import re
from datetime import date, datetime, timezone
from threading import Lock
from time import monotonic

import requests
from bs4 import BeautifulSoup

from collectors.taiwan_lottery_collector import TAIPEI_TZ

from .base import BaseProvider

logger = logging.getLogger(__name__)
_BALL_CLASS = re.compile(r"(?:bb|br)(?:n|[blr]p)s?")
_DRAW_HEADER = re.compile(r"(\d{9})\s+(\d{2}:\d{2})")
_CACHE_LOCK = Lock()
_CACHE: dict[date, tuple[float, list[dict]]] = {}


def _parse_distribution_draws(html: str | bytes, day: date, now: datetime) -> list[dict]:
    draws = {}
    for row in BeautifulSoup(html, "html.parser").find_all("tr"):
        cells = row.find_all("td", recursive=False)
        if len(cells) != 5:
            continue
        match = _DRAW_HEADER.fullmatch(cells[0].get_text(" ", strip=True))
        if not match:
            continue
        issue, clock = match.groups()
        if not issue.startswith(str(day.year - 1911)):
            continue
        try:
            draw_time = datetime.fromisoformat(f"{day}T{clock}").replace(tzinfo=TAIPEI_TZ)
        except ValueError:
            continue
        minute = draw_time.hour * 60 + draw_time.minute
        if draw_time > now or not 425 <= minute <= 1435 or minute % 5:
            continue
        numbers = []
        super_numbers = []
        for ball in cells[1].find_all("div", recursive=False):
            ball_class = next((css for css in ball.get("class", []) if _BALL_CLASS.fullmatch(css)), "")
            number_text = ball.get_text(strip=True)
            if not ball_class or not re.fullmatch(r"[0-9]{2}", number_text):
                continue
            number = int(number_text)
            numbers.append(number)
            if ball_class.endswith("s"):
                super_numbers.append(number)
        if len(numbers) != 20 or len(set(numbers)) != 20 or not all(1 <= n <= 80 for n in numbers):
            continue
        if len(super_numbers) != 1:
            continue
        draws[issue] = {
            "issue": issue,
            "draw_date": day.isoformat(),
            "draw_time": draw_time.astimezone(timezone.utc).isoformat(),
            "numbers": sorted(numbers),
            "super_number": super_numbers[0],
            "source": "auzo",
        }
    return list(draws.values())


def get_distribution_draws(day: date, now: datetime) -> list[dict]:
    with _CACHE_LOCK:
        expires, cached = _CACHE.get(day, (0, []))
        if monotonic() < expires:
            return cached
        try:
            response = requests.get(
                f"https://lotto.auzo.com.tw/bingobingo/list_{day:%Y%m%d}.html",
                timeout=(2, 3),
            )
            response.raise_for_status()
            # Keep previously observed results through an upstream outage or stale response.
            draws = {row["issue"]: row for row in cached}
            draws.update({row["issue"]: row for row in _parse_distribution_draws(response.content, day, now)})
            cached = list(draws.values())
        except requests.RequestException as exc:
            logger.warning("Auzo distribution backup unavailable for %s: %s", day, exc)
        if len(_CACHE) >= 8 and day not in _CACHE:
            del _CACHE[min(_CACHE, key=lambda key: _CACHE[key][0])]
        _CACHE[day] = (monotonic() + 15, cached)
        return cached


class AuzoProvider(BaseProvider):
    def fetch_latest(self):
        return None

    def fetch_history(self, days=7):
        return []
