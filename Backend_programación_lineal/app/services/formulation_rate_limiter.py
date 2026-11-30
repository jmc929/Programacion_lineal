from collections import deque
import math
import threading
import time


MINUTE_SECONDS = 60
DAY_SECONDS = 86_400


class FormulationRateLimitExceeded(Exception):
    def __init__(self, retry_after: int):
        self.retry_after = max(1, int(retry_after))
        super().__init__("Límite de formulación alcanzado.")


class FormulationRateLimiter:
    def __init__(self, max_requests_per_minute: int, max_requests_per_day: int):
        self.max_requests_per_minute = max_requests_per_minute
        self.max_requests_per_day = max_requests_per_day
        self._minute_requests = deque()
        self._day_requests = deque()
        self._lock = threading.Lock()

    def _purge(self, now: float) -> None:
        while self._minute_requests and now - self._minute_requests[0] >= MINUTE_SECONDS:
            self._minute_requests.popleft()
        while self._day_requests and now - self._day_requests[0] >= DAY_SECONDS:
            self._day_requests.popleft()

    @staticmethod
    def _wait_for(oldest: float, now: float, window: int) -> int:
        return max(1, math.ceil(oldest + window - now))

    def reserve(self) -> None:
        with self._lock:
            now = time.monotonic()
            self._purge(now)
            waits = []
            if len(self._minute_requests) >= self.max_requests_per_minute:
                waits.append(self._wait_for(self._minute_requests[0], now, MINUTE_SECONDS))
            if len(self._day_requests) >= self.max_requests_per_day:
                waits.append(self._wait_for(self._day_requests[0], now, DAY_SECONDS))
            if waits:
                raise FormulationRateLimitExceeded(max(waits))
            self._minute_requests.append(now)
            self._day_requests.append(now)
