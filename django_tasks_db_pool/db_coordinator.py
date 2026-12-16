from __future__ import annotations

import multiprocessing as mp
import queue
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, ProcessPoolExecutor
from typing import Any

from django.db import close_old_connections
from django_tasks_db.worker_status import WorkerStatus

from .app_logger import logger
from .backoff import PollingBackoff
from .messages import EventKind, WorkEvent
from .pool_health import check_and_recover_workers
from .task_tracker import InFlightTaskTracker


def _is_result_event(ev: WorkEvent) -> bool:
    return ev.kind in (
        EventKind.SUCCEEDED,
        EventKind.FAILED,
        EventKind.REQUEUE,
        EventKind.RELINQUISH,
    )


def _drain_events(
    event_queue: Any,
    tracker: InFlightTaskTracker,
    is_stopping: bool,
) -> tuple[int, bool]:
    """Drain all queued worker events, returning `(total_events, had_result_event)`."""
    processed = 0
    had_result = False
    while True:
        try:
            ev: WorkEvent = event_queue.get_nowait()
        except queue.Empty:
            break
        tracker.handle_event(ev, is_stopping)
        processed += 1
        if _is_result_event(ev):
            had_result = True
    return processed, had_result


def _wait_for_event(
    event_queue: Any,
    tracker: InFlightTaskTracker,
    timeout: float,
    is_stopping: bool,
) -> tuple[bool, bool]:
    """Wait up to `timeout` for a worker event, returning `(got_event, is_result_event)`."""
    try:
        ev: WorkEvent = event_queue.get(timeout=timeout)
    except queue.Empty:
        return False, False
    tracker.handle_event(ev, is_stopping)
    return True, _is_result_event(ev)


def database_thread_loop(
    stop_event: threading.Event,
    force_event: threading.Event,
    shutdown_event: Any,
    task_queue: Any,
    event_queue: Any,
    process_pool_holder: list[ProcessPoolExecutor],
    worker_futures: dict[int, Future[None]],
    claim_next_task: Callable[[], Any | None],
    relinquish_task: Callable[[Any], None],
    status: WorkerStatus,
    on_pool_ready: Callable[[], None] | None,
    max_tasks: int,
    num_processes: int,
    total_workers: int,
    ctx: mp.context.BaseContext,
    grace_timeout: float = 30.0,
    initial_delay: float = 0.1,
    backoff_factor: float = 1.15,
    max_delay: float = 10.0,
) -> None:
    """
    Single database coordinator thread in the command process:
    - Waits for all worker processes to report WORKER_READY before marking started.
    - Starts at 1 claim per process (`num_processes`) and grows by 3 per result
      (`+1` freed slot + `2` new slots) until reaching `total_workers`.
    - Iterates `PollingBackoff` on idle polls and resets on activity.
    - Pings `WorkerStatus` immediately on incoming results or when reaching `max_delay`.
    """
    tracker = InFlightTaskTracker(
        total_capacity=total_workers,
        initial_limit=num_processes,
        num_processes=num_processes,
        task_queue=task_queue,
        relinquish_task=relinquish_task,
    )
    backoff = PollingBackoff(
        initial_delay=initial_delay,
        backoff=backoff_factor,
        max_delay=max_delay,
    )
    shutdown_deadline: float | None = None
    ready_notified = False

    def record_activity(should_ping: bool) -> None:
        backoff.reset()
        if should_ping and ready_notified:
            status.ping()

    try:
        while not stop_event.is_set() or tracker:
            is_stopping = stop_event.is_set()

            drained_count, had_result = _drain_events(event_queue, tracker, is_stopping)
            if drained_count > 0:
                record_activity(should_ping=had_result)

            if is_stopping:
                if shutdown_deadline is None:
                    shutdown_event.set()
                    shutdown_deadline = time.monotonic() + grace_timeout

                tracker.drain_unstarted_queue()
                check_and_recover_workers(
                    process_pool_holder,
                    worker_futures,
                    tracker,
                    task_queue,
                    event_queue,
                    shutdown_event,
                    max_tasks,
                    num_processes,
                    total_workers,
                    ctx,
                    is_stopping=True,
                    is_forced=force_event.is_set(),
                )

                if not tracker:
                    break

                if force_event.is_set():
                    logger.warning(
                        'Forced shutdown requested; failing %d running task(s)',
                        len(tracker),
                    )
                    abort_exc = SystemExit('Worker shutdown forced by second signal')
                    for tid in tracker.all_active_ids():
                        tracker.mark_failed(tid, abort_exc)
                    break

                remaining_grace = shutdown_deadline - time.monotonic()
                if remaining_grace <= 0:
                    logger.warning(
                        'Graceful shutdown timed out after %.2fs; failing %d running task(s)',
                        grace_timeout,
                        len(tracker),
                    )
                    timeout_exc = TimeoutError(
                        f'Task aborted after {grace_timeout}s graceful shutdown timeout'
                    )
                    for tid in tracker.all_active_ids():
                        tracker.mark_failed(tid, timeout_exc)
                    break

                got_event, is_result = _wait_for_event(
                    event_queue,
                    tracker,
                    timeout=min(max_delay, remaining_grace),
                    is_stopping=True,
                )
                if got_event and is_result and ready_notified:
                    status.ping()
                continue

            if not ready_notified:
                for slot, wf in worker_futures.items():
                    if wf.done():
                        exc = wf.exception()
                        raise RuntimeError(
                            f'Worker process slot {slot} failed during startup: {exc!r}'
                        ) from exc

                if tracker.is_pool_ready:
                    if on_pool_ready is not None:
                        on_pool_ready()
                    ready_notified = True
                else:
                    _wait_for_event(
                        event_queue,
                        tracker,
                        timeout=min(0.1, max_delay),
                        is_stopping=False,
                    )
                    continue

            check_and_recover_workers(
                process_pool_holder,
                worker_futures,
                tracker,
                task_queue,
                event_queue,
                shutdown_event,
                max_tasks,
                num_processes,
                total_workers,
                ctx,
                is_stopping=False,
                is_forced=False,
            )

            if not tracker.try_acquire_slot():
                got_event, is_result = _wait_for_event(
                    event_queue, tracker, max_delay, is_stopping=False
                )
                if got_event:
                    record_activity(should_ping=is_result)
                else:
                    status.ping()
                continue

            close_old_connections()
            task_record = claim_next_task()

            if task_record is None:
                tracker.release_slot()
                wait_delay, hit_max = next(backoff)
                if hit_max:
                    status.ping()

                got_event, is_result = _wait_for_event(
                    event_queue, tracker, wait_delay, is_stopping=False
                )
                if got_event:
                    record_activity(should_ping=is_result)
                continue

            backoff.reset()
            tracker.dispatch(task_record)
    finally:
        tracker.drain_unstarted_queue()
        if tracker:
            abort_exc = SystemExit('Worker shutdown forced')
            for remaining_id in tracker.all_active_ids():
                tracker.mark_failed(remaining_id, abort_exc)
        close_old_connections()
