from __future__ import annotations

import logging
import math
import os
from argparse import ArgumentParser, ArgumentTypeError
from functools import partial
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.utils.crypto import get_random_string
from django_tasks_db.backend import DatabaseBackend
from django_tasks_db.compat import (
    DEFAULT_TASK_BACKEND_ALIAS,
    DEFAULT_TASK_QUEUE_NAME,
    InvalidTaskBackend,
    task_backends,
)
from django_tasks_db.worker_status import WorkerStatus

from django_tasks_db_pool.app_logger import logger, tasks_logger
from django_tasks_db_pool.db_adapter import DatabaseTaskAdapter
from django_tasks_db_pool.pool_runner import run_worker_pool
from django_tasks_db_pool.processes import MIN_PROCESSES


def valid_backend_name(val: str) -> str:
    try:
        backend = task_backends[val]
    except InvalidTaskBackend as e:
        raise ArgumentTypeError(str(e)) from e
    if not isinstance(backend, DatabaseBackend):
        raise ArgumentTypeError(f'Backend "{val}" is not a DatabaseBackend')
    return val


def valid_minimum_int(minimum: int, val: str) -> int:
    num = int(val)
    if num < minimum:
        word = 'zero' if 0 == minimum else str(minimum)
        msg = f'Must be at least {word}'
        raise ArgumentTypeError(msg)
    return num


def valid_positive_float(val: str) -> float:
    num = float(val)
    if math.isnan(num) or math.isinf(num) or num <= 0:
        raise ArgumentTypeError('Must be a positive finite number')
    return num


def valid_backoff_factor(val: str) -> float:
    num = valid_positive_float(val)
    if num < 1.0:
        raise ArgumentTypeError('Must be at least 1.0')
    return num


def valid_worker_id(val: str) -> str:
    if not val or len(val) > 64:
        raise ArgumentTypeError('Must be between 1 and 64 characters')
    return val


def valid_fd_number(val: str) -> int:
    fd = valid_minimum_int(3, val)
    try:
        os.fstat(fd)
    except OSError as e:
        raise ArgumentTypeError(f'File descriptor {fd} is not open') from e
    return fd


class Command(BaseCommand):
    help = 'Run a multi-process, multi-worker database background task pool'

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument(
            '--queue-name',
            default=DEFAULT_TASK_QUEUE_NAME,
            type=str,
            help="The queues to process, separated by commas. Use '*' to process all queues.",
        )
        parser.add_argument(
            '--exclude-queues',
            default='',
            type=str,
            help="Queues to exclude when using --queue-name='*', separated by commas.",
        )
        parser.add_argument(
            '--backend',
            default=DEFAULT_TASK_BACKEND_ALIAS,
            type=valid_backend_name,
            dest='backend_name',
            help='The backend alias to operate on.',
        )
        parser.add_argument(
            '--processes',
            default=max(2, MIN_PROCESSES),
            type=partial(valid_minimum_int, MIN_PROCESSES),
            help=f'Number of worker processes to spawn (minimum {MIN_PROCESSES}).',
        )
        parser.add_argument(
            '--workers',
            default=max(4, MIN_PROCESSES),
            type=partial(valid_minimum_int, MIN_PROCESSES),
            help='Total concurrent task workers across all processes.',
        )
        parser.add_argument(
            '--grace-timeout',
            default=60.0,
            type=valid_positive_float,
            help='Seconds to wait for running tasks to finish on shutdown.',
        )
        parser.add_argument(
            '--interval',
            default=0.1,
            type=valid_positive_float,
            help='Initial polling interval in seconds.',
        )
        parser.add_argument(
            '--backoff',
            default=1.15,
            type=valid_backoff_factor,
            help='Exponential backoff multiplier on empty polls.',
        )
        parser.add_argument(
            '--max-delay',
            default=20.0,
            type=valid_positive_float,
            help='Maximum polling interval in seconds.',
        )
        parser.add_argument(
            '--worker-id',
            default=get_random_string(32),
            type=valid_worker_id,
            help='Unique identifier for this worker pool.',
        )
        parser.add_argument(
            '--lock-file',
            default=None,
            type=Path,
            help='Path to lock file for healthchecks.',
        )
        parser.add_argument(
            '--s6-notify-fd',
            default=None,
            type=valid_fd_number,
            help='File descriptor for s6 readiness notification.',
        )
        parser.add_argument(
            '--max-tasks',
            default=1_000_000,
            type=partial(valid_minimum_int, 0),
            help='Task-submission budget per process before recycling; 0 disables recycling.',
        )
        parser.set_defaults(verbosity=None)

    def configure_logging(self, verbosity: int | None) -> None:
        if verbosity is None:
            return
        levels = {
            0: logging.ERROR,
            1: logging.WARNING,
            2: logging.INFO,
            3: logging.DEBUG,
        }
        level = levels.get(verbosity, logging.DEBUG)
        tasks_logger.setLevel(level)
        logger.setLevel(level)

    def handle(
        self,
        *,
        verbosity: int | None,
        queue_name: str,
        exclude_queues: str,
        backend_name: str,
        processes: int,
        workers: int,
        grace_timeout: float,
        interval: float,
        backoff: float,
        max_delay: float,
        max_tasks: int,
        worker_id: str,
        lock_file: Path | None,
        s6_notify_fd: int | None,
        **options: Any,
    ) -> None:
        self.configure_logging(verbosity)

        if workers < processes:
            raise CommandError(f'--workers ({workers}) must be at least --processes ({processes}).')

        queue_names = queue_name.split(',')
        excluded_queue_names = exclude_queues.split(',') if exclude_queues else []
        if excluded_queue_names and '*' not in queue_names:
            raise CommandError("--exclude-queues can only be used with --queue-name='*'")

        status = WorkerStatus(
            worker_id=worker_id,
            lock_file=lock_file,
            sd_socket_path=os.environ.get('NOTIFY_SOCKET'),
            s6_notify_fd=s6_notify_fd,
        )

        started = False

        def on_pool_ready() -> None:
            nonlocal started
            if not status.mark_started():
                raise CommandError(
                    'Failed to mark worker as started - is another worker already running?'
                )
            started = True

        adapter = DatabaseTaskAdapter(
            backend_name=backend_name,
            queue_names=queue_names,
            excluded_queue_names=excluded_queue_names,
            worker_id=worker_id,
        )

        try:
            run_worker_pool(
                claim_next_task=adapter.claim_next_task,
                relinquish_task=adapter.relinquish_task,
                status=status,
                on_pool_ready=on_pool_ready,
                num_processes=processes,
                total_workers=workers,
                grace_timeout=grace_timeout,
                initial_delay=interval,
                backoff_factor=backoff,
                max_delay=max_delay,
                max_tasks=max_tasks,
            )
        finally:
            if started and not status.mark_stopped():
                raise CommandError('Failed to mark worker as stopped.')
