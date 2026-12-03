from __future__ import annotations

from django.test import SimpleTestCase

from django_tasks_db_pool.pool_health import workers_for_slot


class WorkerDistributionTestCase(SimpleTestCase):
    def test_even_distribution(self) -> None:
        counts = [workers_for_slot(slot, num_processes=2, total_workers=8) for slot in range(2)]
        self.assertEqual(counts, [4, 4])

    def test_uneven_distribution_spreads_remainder(self) -> None:
        counts = [workers_for_slot(slot, num_processes=3, total_workers=8) for slot in range(3)]
        self.assertEqual(counts, [3, 3, 2])
        self.assertEqual(sum(counts), 8)
