"""Taipei draw schedule for annual ROC-year Bingo Bingo issue numbers."""

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

BINGO_DRAWS_PER_DAY = 203
BINGO_FIRST_DRAW_HOUR = 7
BINGO_FIRST_DRAW_MINUTE = 5
BINGO_DRAW_INTERVAL_MINUTES = 5
TAIPEI_TZ = ZoneInfo("Asia/Taipei")


def issue_range(draw_date: date) -> tuple[int, int]:
    """Each ROC year restarts at NNN000001; 203 five-minute draws per day."""
    roc_year = draw_date.year - 1911
    day_offset = (draw_date - date(draw_date.year, 1, 1)).days
    first = roc_year * 1_000_000 + day_offset * BINGO_DRAWS_PER_DAY + 1
    return first, first + BINGO_DRAWS_PER_DAY - 1


def scheduled_draw_time(issue: object, draw_date: date | str) -> str | None:
    """Return the scheduled UTC timestamp, never fabricate a mismatched issue."""
    try:
        day = draw_date if isinstance(draw_date, date) else date.fromisoformat(draw_date)
        issue_text = str(issue).strip()
        if not issue_text.isascii() or not issue_text.isdigit() or len(issue_text) != 9:
            return None
        first, last = issue_range(day)
        issue_number = int(issue_text)
        if not first <= issue_number <= last:
            return None
        draw_index = issue_number - first
        local = datetime(day.year, day.month, day.day, BINGO_FIRST_DRAW_HOUR,
                         BINGO_FIRST_DRAW_MINUTE, tzinfo=TAIPEI_TZ)
        return (local + timedelta(minutes=draw_index * BINGO_DRAW_INTERVAL_MINUTES)).astimezone(timezone.utc).isoformat()
    except (AttributeError, TypeError, ValueError, OverflowError):
        return None
