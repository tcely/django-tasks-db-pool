from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from django.tasks.base import TaskError


class EventKind(StrEnum):
    WORKER_READY = 'worker_ready'
    STARTED_IN_PROCESS = 'started_in_process'
    SUCCEEDED = 'succeeded'
    FAILED = 'failed'
    REQUEUE = 'requeue'
    RELINQUISH = 'relinquish'
    PROCESS_BUDGET_SET = 'process_budget_set'
    PROCESS_RETIREMENT = 'process_retirement'


@dataclass(frozen=True, slots=True)
class WorkItem:
    task_id: str
    task_path: str
    args: tuple[Any, ...]
    kwargs: dict[str, Any]
    attempts: int
    backend: str
    enqueued_at: str
    errors: list[TaskError]
    finished_at: str
    last_attempted_at: str
    priority: int
    queue: str
    run_after: str
    started_at: str
    status: str
    worker_ids: list[str]
    context: bool = False


@dataclass(frozen=True, slots=True)
class WorkEvent:
    kind: EventKind
    worker_slot: int
    task_id: str = str()
    pid: int | None = None
    value: Any = None
    error: BaseException | None = None
