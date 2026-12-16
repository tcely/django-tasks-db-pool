from __future__ import annotations

import contextlib
import multiprocessing as mp
import threading
from collections.abc import Callable
from concurrent.futures import Future, ProcessPoolExecutor
from typing import Any

from django.db import connections
from django_tasks_db.worker_status import WorkerStatus

from .db_coordinator import database_thread_loop
from .pool_health import workers_for_slot
from .process_worker import process_worker
from .processes import MIN_PROCESSES
from .signals import install_signal_handlers


def _terminate_pool_processes(pool: ProcessPoolExecutor) -> None:
    """Forcefully terminate child processes when grace_timeout expires or second signal arrives."""
    processes = getattr(pool, '_processes', None) or {}
    for proc in processes.values():
        if proc.is_alive():
            proc.terminate()
    for proc in processes.values():
        proc.join(timeout=1.0)
        if proc.is_alive():
            proc.kill()


def _shutdown_workers(
    pool: ProcessPoolExecutor,
    worker_futures: dict[int, Future[None]],
    task_queue: Any,
    shutdown_event: Any,
    num_processes: int,
    is_forced: bool,
) -> None:
    """Stop worker processes cleanly or terminate them if forced/timed out."""
    shutdown_event.set()
    for _ in range(num_processes):
        task_queue.put(None)

    if is_forced or any(not wf.done() for wf in worker_futures.values()):
        if not is_forced:
            for wf in worker_futures.values():
                with contextlib.suppress(Exception):
                    wf.result(timeout=0.5)
        if any(not wf.done() for wf in worker_futures.values()):
            _terminate_pool_processes(pool)
        return

    for wf in worker_futures.values():
        wf.result()


def run_worker_pool(
    claim_next_task: Callable[[], Any | None],
    relinquish_task: Callable[[Any], None],
    status: WorkerStatus,
    on_pool_ready: Callable[[], None] | None = None,
    num_processes: int = MIN_PROCESSES,
    total_workers: int = 4,
    grace_timeout: float = 60.0,
    initial_delay: float = 0.1,
    backoff_factor: float = 1.15,
    max_delay: float = 20.0,
    max_tasks: int = 1_000_000,
    stop_event: threading.Event | None = None,
    force_event: threading.Event | None = None,
) -> None:
    """Starts the ProcessPoolExecutor workers and the single database coordinator thread."""
    if num_processes < MIN_PROCESSES:
        raise ValueError(f'num_processes must be at least {MIN_PROCESSES}')
    if total_workers < num_processes:
        raise ValueError('total_workers must be greater than or equal to num_processes')

    stop_event = stop_event or threading.Event()
    force_event = force_event or threading.Event()
    install_signal_handlers(stop_event, force_event)

    connections.close_all()
    ctx = mp.get_context('spawn')

    with ctx.Manager() as manager:
        task_queue = manager.Queue()
        event_queue = manager.Queue()
        shutdown_event = manager.Event()

        pool = ProcessPoolExecutor(
            max_workers=num_processes,
            mp_context=ctx,
            max_tasks_per_child=1,
        )
        process_pool_holder = [pool]

        try:
            worker_futures: dict[int, Future[None]] = {
                slot: pool.submit(
                    process_worker,
                    slot,
                    task_queue,
                    event_queue,
                    shutdown_event,
                    max_tasks,
                    workers_for_slot(slot, num_processes, total_workers),
                )
                for slot in range(num_processes)
            }

            db_thread = threading.Thread(
                target=database_thread_loop,
                args=(
                    stop_event,
                    force_event,
                    shutdown_event,
                    task_queue,
                    event_queue,
                    process_pool_holder,
                    worker_futures,
                    claim_next_task,
                    relinquish_task,
                    status,
                    on_pool_ready,
                    max_tasks,
                    num_processes,
                    total_workers,
                    ctx,
                    grace_timeout,
                    initial_delay,
                    backoff_factor,
                    max_delay,
                ),
                name='db-coordinator-thread',
            )
            db_thread.start()
            db_thread.join()

            _shutdown_workers(
                pool=process_pool_holder[0],
                worker_futures=worker_futures,
                task_queue=task_queue,
                shutdown_event=shutdown_event,
                num_processes=num_processes,
                is_forced=force_event.is_set(),
            )
        finally:
            process_pool_holder[0].shutdown(wait=False, cancel_futures=True)
            connections.close_all()
