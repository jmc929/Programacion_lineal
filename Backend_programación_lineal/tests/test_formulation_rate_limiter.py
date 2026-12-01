import threading
import unittest
from unittest.mock import patch

from app.config import _parse_positive_int
from app.services.formulation_rate_limiter import (
    FormulationRateLimitExceeded,
    FormulationRateLimiter,
)


class FormulationRateLimiterTests(unittest.TestCase):
    def test_minute_limit_and_retry_after(self):
        clock = [100.0]
        limiter = FormulationRateLimiter(2, 100)
        with patch("app.services.formulation_rate_limiter.time.monotonic", lambda: clock[0]):
            limiter.reserve()
            limiter.reserve()
            with self.assertRaises(FormulationRateLimitExceeded) as context:
                limiter.reserve()
        self.assertEqual(context.exception.retry_after, 60)

    def test_day_limit_and_joint_retry_after(self):
        clock = [0.0]
        limiter = FormulationRateLimiter(2, 2)
        with patch("app.services.formulation_rate_limiter.time.monotonic", lambda: clock[0]):
            limiter.reserve()
            clock[0] = 10.0
            limiter.reserve()
            with self.assertRaises(FormulationRateLimitExceeded) as context:
                limiter.reserve()
        self.assertEqual(context.exception.retry_after, 86_390)

    def test_expiration_purges_both_windows_and_releases_slot(self):
        clock = [0.0]
        limiter = FormulationRateLimiter(1, 1)
        with patch("app.services.formulation_rate_limiter.time.monotonic", lambda: clock[0]):
            limiter.reserve()
            clock[0] = 86_400.0
            limiter.reserve()
        self.assertEqual(len(limiter._minute_requests), 1)
        self.assertEqual(len(limiter._day_requests), 1)

    def test_rejection_does_not_consume_a_slot(self):
        clock = [0.0]
        limiter = FormulationRateLimiter(1, 2)
        with patch("app.services.formulation_rate_limiter.time.monotonic", lambda: clock[0]):
            limiter.reserve()
            with self.assertRaises(FormulationRateLimitExceeded):
                limiter.reserve()
            clock[0] = 60.0
            limiter.reserve()

    def test_invalid_configuration_uses_safe_defaults(self):
        for value in (None, "", "0", "-1", "abc"):
            with self.subTest(value=value):
                self.assertEqual(_parse_positive_int(value, 12), 12)
        self.assertEqual(_parse_positive_int("7", 12), 7)

    def test_concurrent_reservation_is_atomic(self):
        limiter = FormulationRateLimiter(1, 100)
        barrier = threading.Barrier(8)
        results = []

        def reserve():
            barrier.wait()
            try:
                limiter.reserve()
            except FormulationRateLimitExceeded:
                results.append(False)
            else:
                results.append(True)

        threads = [threading.Thread(target=reserve) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(results.count(True), 1)

    def test_monotonic_is_read_while_lock_is_held(self):
        limiter = FormulationRateLimiter(1, 1)
        lock_states = []

        def monotonic_inside_lock():
            lock_states.append(limiter._lock.locked())
            return 0.0

        with patch(
            "app.services.formulation_rate_limiter.time.monotonic",
            side_effect=monotonic_inside_lock,
        ):
            limiter.reserve()
        self.assertEqual(lock_states, [True])


if __name__ == "__main__":
    unittest.main()
