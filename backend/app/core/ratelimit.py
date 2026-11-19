"""Small in-memory sliding-window limiter.

Good enough for a single-process deployment. With several workers/instances,
replace with a shared store (e.g. Redis) - tracked in DEVELOPMENT_PLAN.md.
"""

import threading
import time
from collections import defaultdict, deque


class SlidingWindowLimiter:
    def __init__(self, max_events: int, window_seconds: float):
        self.max_events = max_events
        self.window = window_seconds
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> deque[float]:
        q = self._events[key]
        while q and now - q[0] > self.window:
            q.popleft()
        return q

    def is_blocked(self, key: str) -> bool:
        with self._lock:
            return len(self._prune(key, time.monotonic())) >= self.max_events

    def hit(self, key: str) -> None:
        with self._lock:
            now = time.monotonic()
            self._prune(key, now).append(now)

    def reset(self, key: str | None = None) -> None:
        with self._lock:
            if key is None:
                self._events.clear()
            else:
                self._events.pop(key, None)


# 10 failed logins per email+IP in 15 minutes
login_failures = SlidingWindowLimiter(max_events=10, window_seconds=15 * 60)

# Public website widget
widget_sessions = SlidingWindowLimiter(max_events=20, window_seconds=60 * 60)  # new chats per IP per hour
widget_messages_session = SlidingWindowLimiter(max_events=20, window_seconds=60)  # messages per chat per minute
widget_messages_ip = SlidingWindowLimiter(max_events=60, window_seconds=60)  # messages per IP per minute


# Paid WhatsApp template sends per workspace per hour (guards against accidental spend).
template_sends = SlidingWindowLimiter(max_events=60, window_seconds=60 * 60)


def reset_all() -> None:
    for lim in (login_failures, widget_sessions, widget_messages_session, widget_messages_ip, template_sends):
        lim.reset()
