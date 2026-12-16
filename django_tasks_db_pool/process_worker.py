from __future__ import annotations

import os
import random
import signal
import threading
from concurrent.futures import Future, ThreadPoolExecutor, wait
from typing import Any

from django import setup
from django.db import connections

from .messages import EventKind, WorkEvent, WorkItem
from .runner_registry import ThreadRunnerRegistry
from .task_executor import build_completion_event, execute_on_worker_thread

MIN_STARTUP_JITTER = 0.001
MAX_STARTUP_JITTER = 5.0


def _apply_startup_jitter(shutdown_event: Any) -> None:
    """Always stagger process startup with a non-zero interruptible jitter up to 5.0s."""
    jitter = random.uniform(0.0, MAX_STARTUP_JITTER)
    shutdown_event.wait(timeout=max(MIN_STARTUP_JITTER, jitter))


def process_worker(
    worker_slot: int,
    task_queue: Any,
    event_queue: Any,
    shutdown_event: Any,
    max_tasks: int,
    execution_threads: int,
) -> None:
    """
    Long-lived coordinator thread inside each ProcessPoolExecutor worker.

    Applies mandatory non-zero interruptible startup jitter, signals WORKER_READY
    once its ThreadPoolExecutor is active, and pulls work from `task_queue`.
    """
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    signal.signal(signal.SIGTERM, signal.SIG_IGN)

    setup()
    connections.close_all()
    _apply_startup_jitter(shutdown_event)
    if shutdown_event.is_set():
        return

    balance = max(1, max_tasks)
    pid = os.getpid()
    local_slots = threading.BoundedSemaphore(execution_threads)
    in_flight_lock = threading.Lock()
    local_in_flight: dict[Future[Any], str] = dict()
    runner_registry = ThreadRunnerRegistry()

    if 0 < max_tasks and 0 < balance:
        event_queue.put(
            WorkEvent(
                kind=EventKind.PROCESS_BUDGET_SET,
                worker_slot=worker_slot,
                pid=pid,
                value=balance,
            ),
        )

    try:
        with ThreadPoolExecutor(
            max_workers=execution_threads,
            thread_name_prefix=f'worker-{worker_slot}',
        ) as thread_pool:
            event_queue.put(
                WorkEvent(
                    kind=EventKind.WORKER_READY,
                    worker_slot=worker_slot,
                    pid=pid,
                )
            )

            while 0 < balance and not shutdown_event.is_set():
                local_slots.acquire()

                if shutdown_event.is_set():
                    local_slots.release()
                    continue

                item: WorkItem | None = task_queue.get()
                if item is None:
                    local_slots.release()
                    break

                if shutdown_event.is_set():
                    local_slots.release()
                    event_queue.put(
                        WorkEvent(
                            kind=EventKind.RELINQUISH,
                            worker_slot=worker_slot,
                            task_id=item.task_id,
                        )
                    )
                    continue

                event_queue.put(
                    WorkEvent(
                        kind=EventKind.STARTED_IN_PROCESS,
                        worker_slot=worker_slot,
                        task_id=item.task_id,
                        pid=pid,
                    )
                )

                def on_done(fut: Future[Any], task_id: str = item.task_id) -> None:
                    with in_flight_lock:
                        local_in_flight.pop(fut, None)
                    try:
                        event = build_completion_event(
                            fut, worker_slot, task_id, shutdown_event.is_set()
                        )
                        event_queue.put(event)
                    finally:
                        local_slots.release()

                try:
                    fut = thread_pool.submit(execute_on_worker_thread, item, runner_registry)
                except BaseException:
                    local_slots.release()
                    abort_kind = (
                        EventKind.RELINQUISH if shutdown_event.is_set() else EventKind.REQUEUE
                    )
                    event_queue.put(
                        WorkEvent(
                            kind=abort_kind,
                            worker_slot=worker_slot,
                            task_id=item.task_id,
                        )
                    )
                    break

                with in_flight_lock:
                    local_in_flight[fut] = item.task_id
                fut.add_done_callback(on_done)
                if 0 < max_tasks:
                    balance -= 1

            with in_flight_lock:
                remaining = list(local_in_flight.keys())
            if remaining:
                wait(remaining)
            if 0 < max_tasks and 0 >= balance:
                event_queue.put(
                    WorkEvent(
                        kind=EventKind.PROCESS_RETIREMENT,
                        worker_slot=worker_slot,
                        pid=pid,
                        value=max_tasks,
                    ),
                )
    finally:
        runner_registry.close_all()
        connections.close_all()
