from collections import deque
from collections.abc import Callable, Iterable
from concurrent.futures import Future
from contextlib import ExitStack
from types import SimpleNamespace
from typing import Self, TypeVar, cast
from unittest import TestCase
from unittest.mock import patch

from django import db

import django_tasks_db_pool.process_worker as worker
from django_tasks_db_pool.messages import EventKind, WorkEvent

T = TypeVar('T')


class RecordingQueue[T]:
    def __init__(self, items: Iterable[T] | None = None) -> None:
        self.items = deque(items or ())
        self.events: list[T] = []

    def get(self) -> T:
        return self.items.popleft()

    def put(self, event: T) -> None:
        self.events.append(event)


class NeverShutdown:
    def is_set(self) -> bool:
        return False


class ImmediateThreadPool:
    """Run submitted work immediately so the test doesn't start extra threads."""

    def __init__(self, **kwargs: object) -> None:
        pass

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        pass

    def submit(self, fn: Callable[..., object], *args: object, **kwargs: object) -> Future[object]:
        future: Future[object] = Future()
        try:
            future.set_result(fn(*args, **kwargs))
        except BaseException as exc:
            future.set_exception(exc)
        return future


class ProcessWorkerRecyclingTests(TestCase):
    def run_worker(
        self, *, max_tasks: int, queued_items: list[WorkEvent | None]
    ) -> tuple[RecordingQueue[WorkEvent | None], list[WorkEvent]]:
        task_queue: RecordingQueue[WorkEvent | None] = RecordingQueue(queued_items)
        event_queue: RecordingQueue[WorkEvent] = RecordingQueue()
        registry = SimpleNamespace(close_all=lambda: None)

        def completion_event(
            _future: object, worker_slot: int, task_id: str, _is_shutting_down: bool
        ) -> WorkEvent:
            return WorkEvent(
                kind=EventKind.SUCCEEDED,
                worker_slot=worker_slot,
                task_id=task_id,
            )

        with ExitStack() as stack:
            stack.enter_context(patch.object(worker, 'setup'))
            stack.enter_context(patch.object(worker, '_apply_startup_jitter'))
            stack.enter_context(patch.object(db.connections, 'close_all'))
            stack.enter_context(patch.object(worker, 'ThreadRunnerRegistry', return_value=registry))
            stack.enter_context(patch.object(worker, 'ThreadPoolExecutor', ImmediateThreadPool))
            stack.enter_context(patch.object(worker, 'execute_on_worker_thread', return_value=None))
            stack.enter_context(
                patch.object(worker, 'build_completion_event', side_effect=completion_event)
            )

            worker.process_worker(
                worker_slot=0,
                task_queue=task_queue,
                event_queue=event_queue,
                shutdown_event=NeverShutdown(),
                max_tasks=max_tasks,
                execution_threads=1,
            )

        return task_queue, event_queue.events

    def test_budget_exhaustion_leaves_unsubmitted_work_queued(self) -> None:
        task_queue, events = self.run_worker(
            max_tasks=2,
            queued_items=[
                cast(WorkEvent, SimpleNamespace(task_id='task-1')),
                cast(WorkEvent, SimpleNamespace(task_id='task-2')),
                cast(WorkEvent, SimpleNamespace(task_id='task-3')),
            ],
        )

        started = [event.task_id for event in events if event.kind == EventKind.STARTED_IN_PROCESS]
        succeeded = [event.task_id for event in events if event.kind == EventKind.SUCCEEDED]

        self.assertEqual(started, ['task-1', 'task-2'])
        self.assertEqual(succeeded, ['task-1', 'task-2'])
        self.assertEqual(
            [item.task_id for item in task_queue.items if item is not None],
            ['task-3'],
        )
        self.assertTrue(any(event.kind == EventKind.PROCESS_BUDGET_SET for event in events))
        self.assertTrue(any(event.kind == EventKind.PROCESS_RETIREMENT for event in events))

    def test_zero_budget_does_not_emit_recycling_events(self) -> None:
        task_queue, events = self.run_worker(
            max_tasks=0,
            queued_items=[
                cast(WorkEvent, SimpleNamespace(task_id='task-1')),
                cast(WorkEvent, SimpleNamespace(task_id='task-2')),
                None,  # normal worker stop sentinel
            ],
        )

        succeeded = [event.task_id for event in events if event.kind == EventKind.SUCCEEDED]

        self.assertEqual(succeeded, ['task-1', 'task-2'])
        self.assertFalse(
            any(
                event.kind
                in {
                    EventKind.PROCESS_BUDGET_SET,
                    EventKind.PROCESS_RETIREMENT,
                }
                for event in events
            )
        )
        self.assertFalse(task_queue.items)
