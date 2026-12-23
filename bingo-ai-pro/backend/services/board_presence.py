"""Track whether any current-day board reported activity recently.
No device identifiers; per-process state for the single-worker board service.
"""
from threading import Lock
from time import monotonic

TTL_SECONDS = 45
_lock = Lock()
_last_seen = None


def mark_active(now=None):
    global _last_seen
    with _lock:
        _last_seen = monotonic() if now is None else now


def is_active(now=None):
    with _lock:
        current = monotonic() if now is None else now
        return _last_seen is not None and 0 <= current - _last_seen < TTL_SECONDS
