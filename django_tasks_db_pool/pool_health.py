from __future__ import annotations

import multiprocessing as mp
from concurrent.futures import Future, ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from typing import Any

from .app_logger import logger
from .process_worker import process_worker
from .task_tracker import InFlightTaskTracker


def workers_for_slot(slot: int, num_processes: int, total_workers: int) -> int:
    """Distribute `total_workers` evenly across `num_processes`."""
    base, extra = divmod(total_workers, num_processes)
    return base + (1 if slot < extra else 0)


def check_and_recover_workers(
    process_pool_holder: list[ProcessPoolExecutor],
    worker_futures: dict[int, Future[None]],
    tracker: InFlightTaskTracker,
    task_queue: Any,
    event_queue: Any,
    shutdown_event: Any,
    max_tasks: int,
    num_processes: int,
    total_workers: int,
    ctx: mp.context.BaseContext,
    is_stopping: bool,
    is_forced: bool,
) -> None:
    """Detect crashed worker processes, recover their tasks, and respawn workers."""
    for slot, wf in list(worker_futures.items()):
        if not wf.done():
            continue

        msg = str()
        pid = None
        if not is_stopping:
            pid = tracker.process_pid(slot)
            if pid is not None and tracker.retirement_enabled(slot, pid):
                msg = tracker.retire_process(slot, pid)

        if msg and pid:
            logger.info('Worker process (PID: %d) slot %d exited; %s', pid, slot, msg)
        else:
            exc = wf.exception()
            logger.error('Worker process slot %d exited unexpectedly: %r', slot, exc)

        for tid in tracker.tasks_for_slot(slot):
            if is_forced:
                tracker.mark_failed(tid, SystemExit('Worker shutdown forced'))
            elif is_stopping:
                tracker.return_to_ready(tid)
            else:
                tracker.requeue(tid, is_shutting_down=False)

        if is_stopping:
            continue

        pool = process_pool_holder[0]
        try:
            worker_futures[slot] = pool.submit(
                process_worker,
                slot,
                task_queue,
                event_queue,
                shutdown_event,
                max_tasks,
                workers_for_slot(slot, num_processes, total_workers),
            )
        except BrokenProcessPool:
            logger.warning('ProcessPoolExecutor broken; recreating pool')
            pool.shutdown(wait=False, cancel_futures=True)
            new_pool = ProcessPoolExecutor(
                max_workers=num_processes,
                mp_context=ctx,
                max_tasks_per_child=1,
            )
            process_pool_holder[0] = new_pool

            for tid in tracker.all_owned_ids():
                tracker.requeue(tid, is_shutting_down=False)

            for s in range(num_processes):
                worker_futures[s] = new_pool.submit(
                    process_worker,
                    s,
                    task_queue,
                    event_queue,
                    shutdown_event,
                    max_tasks,
                    workers_for_slot(s, num_processes, total_workers),
                )
            break
