from __future__ import annotations

import datetime
import inspect
from concurrent.futures import Future
from dataclasses import replace
from typing import Any

from django.db import close_old_connections
from django_tasks_db.compat import TaskContext

from .app_logger import logger
from .messages import EventKind, WorkEvent, WorkItem
from .runner_registry import ThreadRunnerRegistry


def execute_on_worker_thread(
    item: WorkItem,
    registry: ThreadRunnerRegistry,
) -> Any:
    """
    Execute a task on the current ThreadPoolExecutor thread:
    - Coroutines run on this thread's persistent asyncio.Runner.
    - Synchronous functions run directly on this thread with Django DB cleanup.
    """
    from .db_adapter import create_task_result

    close_old_connections()
    try:
        task_result = create_task_result(item)
        task_result = replace(
            task_result,
            errors=item.errors,
            last_attempted_at=(
                datetime.datetime.fromisoformat(item.last_attempted_at)
                if item.last_attempted_at
                else task_result.last_attempted_at
            ),
        )
        args = list(task_result.args)
        if item.context:
            args.insert(0, TaskContext(task_result=task_result))
        if inspect.iscoroutinefunction(task_result.task.func):
            runner = registry.get_for_current_thread()
            return runner.run(task_result.task.func(*args, **task_result.kwargs))
        return task_result.task.func(*args, **task_result.kwargs)
    finally:
        close_old_connections()


def build_completion_event(
    fut: Future[Any],
    worker_slot: int,
    task_id: str,
    is_shutting_down: bool,
) -> WorkEvent:
    """Convert a completed Future into the appropriate WorkEvent."""
    abort_kind = EventKind.RELINQUISH if is_shutting_down else EventKind.REQUEUE

    if fut.cancelled():
        return WorkEvent(kind=abort_kind, worker_slot=worker_slot, task_id=task_id)

    exc = fut.exception()
    if exc is None:
        return WorkEvent(
            kind=EventKind.SUCCEEDED,
            worker_slot=worker_slot,
            task_id=task_id,
            value=fut.result(),
        )

    if isinstance(exc, Exception):
        return WorkEvent(
            kind=EventKind.FAILED,
            worker_slot=worker_slot,
            task_id=task_id,
            error=exc,
        )

    logger.warning('Worker thread aborted on task %s with %r', task_id, exc)
    return WorkEvent(kind=abort_kind, worker_slot=worker_slot, task_id=task_id)
