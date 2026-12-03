from __future__ import annotations

import asyncio

from django.test import SimpleTestCase

from django_tasks_db_pool.runner_registry import ThreadRunnerRegistry


class ThreadRunnerRegistryTestCase(SimpleTestCase):
    def test_reuses_runner_on_same_thread_and_closes_cleanly(self) -> None:
        registry = ThreadRunnerRegistry()

        runner_a = registry.get_for_current_thread()
        runner_b = registry.get_for_current_thread()

        self.assertIs(runner_a, runner_b)
        self.assertIsInstance(runner_a, asyncio.Runner)

        result = runner_a.run(asyncio.sleep(0, result=42))
        self.assertEqual(result, 42)

        registry.close_all()
        runner_c = registry.get_for_current_thread()
        self.assertIsNot(runner_a, runner_c)
        registry.close_all()
