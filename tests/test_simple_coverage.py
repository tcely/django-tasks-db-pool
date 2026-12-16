import asyncio
import datetime
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any, cast
from unittest import TestCase
from unittest.mock import patch

from django_tasks_db_pool.messages import EventKind, WorkItem
from django_tasks_db_pool.pool_health import workers_for_slot
from django_tasks_db_pool.runner_registry import ThreadRunnerRegistry
from django_tasks_db_pool.task_executor import (
    build_completion_event,
    execute_on_worker_thread,
)


@dataclass
class FakeTask:
    func: Callable[..., Any]


@dataclass
class FakeTaskResult:
    task: FakeTask
    args: tuple[Any, ...]
    kwargs: dict[str, Any]
    errors: list[Any]
    last_attempted_at: datetime.datetime | None


def make_item(*, context: bool = False, last_attempted_at: str = '') -> WorkItem:
    return cast(
        WorkItem,
        SimpleNamespace(
            task_id='task-1',
            errors=[],
            last_attempted_at=last_attempted_at,
            context=context,
        ),
    )


class SimpleCoverageTests(TestCase):
    def test_execute_sync_task_and_close_connections(self) -> None:
        result = FakeTaskResult(
            task=FakeTask(lambda value: value + 1),
            args=(1,),
            kwargs={},
            errors=[],
            last_attempted_at=None,
        )

        with (
            patch(
                'django_tasks_db_pool.db_adapter.create_task_result',
                return_value=result,
            ),
            patch(
                'django_tasks_db_pool.task_executor.close_old_connections',
            ) as close_connections,
        ):
            value = execute_on_worker_thread(
                make_item(),
                cast(ThreadRunnerRegistry, SimpleNamespace()),
            )

        self.assertEqual(value, 2)
        self.assertEqual(close_connections.call_count, 2)

    def test_execute_async_task_with_context_and_timestamp(self) -> None:
        expected_time = datetime.datetime.fromisoformat('2026-01-02T03:04:05+00:00')

        async def task(context: object, value: int) -> tuple[object, int]:
            return context, value

        result = FakeTaskResult(
            task=FakeTask(task),
            args=(7,),
            kwargs={},
            errors=[],
            last_attempted_at=None,
        )

        with asyncio.Runner() as runner:
            registry = cast(
                ThreadRunnerRegistry,
                SimpleNamespace(get_for_current_thread=lambda: runner),
            )
            with (
                patch(
                    'django_tasks_db_pool.db_adapter.create_task_result',
                    return_value=result,
                ),
                patch(
                    'django_tasks_db_pool.task_executor.close_old_connections',
                ),
            ):
                context, value = execute_on_worker_thread(
                    make_item(
                        context=True,
                        last_attempted_at=expected_time.isoformat(),
                    ),
                    registry,
                )

        self.assertEqual(value, 7)
        self.assertEqual(
            context.task_result.last_attempted_at,
            expected_time,
        )

    def test_completion_event_outcomes(self) -> None:
        for shutting_down, expected_kind in (
            (False, EventKind.REQUEUE),
            (True, EventKind.RELINQUISH),
        ):
            future: Future[Any] = Future()
            future.cancel()
            event = build_completion_event(
                future,
                2,
                'task-1',
                shutting_down,
            )
            self.assertEqual(event.kind, expected_kind)

        future = Future()
        future.set_result(42)
        event = build_completion_event(future, 2, 'task-1', False)
        self.assertEqual((event.kind, event.value), (EventKind.SUCCEEDED, 42))

        error = ValueError('task failed')
        future = Future()
        future.set_exception(error)
        event = build_completion_event(future, 2, 'task-1', False)
        self.assertEqual((event.kind, event.error), (EventKind.FAILED, error))

        future = Future()
        future.set_exception(KeyboardInterrupt())
        event = build_completion_event(future, 2, 'task-1', True)
        self.assertEqual(event.kind, EventKind.RELINQUISH)

    def test_workers_for_slot_distributes_remainder(self) -> None:
        self.assertEqual(
            [workers_for_slot(slot, 3, 8) for slot in range(3)],
            [3, 3, 2],
        )
        self.assertEqual(
            [workers_for_slot(slot, 3, 6) for slot in range(3)],
            [2, 2, 2],
        )
