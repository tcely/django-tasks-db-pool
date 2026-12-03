from __future__ import annotations

from itertools import islice

from django.test import SimpleTestCase

from django_tasks_db_pool.backoff import PollingBackoff


class PollingBackoffTestCase(SimpleTestCase):
    def test_huey_exponential_formula_and_iterator(self) -> None:
        backoff = PollingBackoff(initial_delay=0.1, backoff=2.0, max_delay=1.0)

        steps = list(islice(backoff, 5))

        self.assertEqual(
            steps,
            [
                (0.1, False),
                (0.2, False),
                (0.4, False),
                (0.8, False),
                (1.0, True),
            ],
        )
        self.assertTrue(backoff.is_at_max)

    def test_reset_returns_to_initial_delay(self) -> None:
        backoff = PollingBackoff(initial_delay=0.1, backoff=2.0, max_delay=1.0)
        next(backoff)
        next(backoff)
        self.assertEqual(backoff.attempts, 2)

        backoff.reset()

        self.assertEqual(backoff.attempts, 0)
        self.assertEqual(next(backoff), (0.1, False))
