"""Sliding-window rate limiter to protect budget and prevent abuse."""

from __future__ import annotations

import threading
import time
from collections import deque


class SlidingWindowRateLimiter:
    def __init__(self, max_per_min: int, max_per_day: int):
        self.max_per_min = max_per_min
        self.max_per_day = max_per_day
        self._lock = threading.Lock()
        self._minute: dict[str, deque[float]] = {}
        self._day: dict[str, deque[float]] = {}

    def check_and_record(self, key: str) -> tuple[bool, str | None]:
        now = time.monotonic()
        with self._lock:
            min_q = self._minute.setdefault(key, deque())
            while min_q and now - min_q[0] > 60.0:
                min_q.popleft()
            if len(min_q) >= self.max_per_min:
                return False, "請求過於頻繁，請稍候一分鐘再試。"

            day_q = self._day.setdefault(key, deque())
            while day_q and now - day_q[0] > 86400.0:
                day_q.popleft()
            if len(day_q) >= self.max_per_day:
                return False, "今日使用次數已達上限，請聽日再試。"

            min_q.append(now)
            day_q.append(now)
            return True, None
