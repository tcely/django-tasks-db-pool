from __future__ import annotations

from unittest import skipIf

from django.core.management import CommandError, call_command
from django.test import SimpleTestCase

from django_tasks_db_pool.processes import MIN_PROCESSES


class CommandValidationTestCase(SimpleTestCase):
    @skipIf(MIN_PROCESSES < 2, 'Fewer than two processes are allowed.')
    def test_rejects_fewer_than_two_processes(self) -> None:
        with self.assertRaises(CommandError):
            call_command('db_pool_worker', '--processes', '1', '--workers', '2')

    def test_rejects_workers_less_than_processes(self) -> None:
        with self.assertRaises(CommandError):
            call_command('db_pool_worker', '--processes', '4', '--workers', '3')

    def test_rejects_exclude_queues_without_wildcard(self) -> None:
        with self.assertRaises(CommandError):
            call_command(
                'db_pool_worker',
                '--queue-name',
                'default',
                '--exclude-queues',
                'emails',
            )
