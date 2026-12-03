from __future__ import annotations

import queue
from dataclasses import dataclass, field
from typing import Any

from django.test import SimpleTestCase
from django_tasks_db.models import DBTaskResult

from django_tasks_db_pool.messages import EventKind, WorkEvent
from django_tasks_db_pool.task_tracker import InFlightTaskTracker


def db_result_for_sleep() -> DBTaskResult[..., Any]:
    return DBTaskResult(
        args_kwargs=dict(args=list(), kwargs=dict()),
        backend_name='default',
        queue_name='default',
        task_path='tests.tasks.sync_sleep',
    )


@dataclass
class FakeTaskRecord:
    id: str
    context: bool = False
    func: Any = lambda: None
    args: list[Any] = field(default_factory=list)
    kwargs: dict[str, Any] = field(default_factory=dict)
    db_result: DBTaskResult[..., Any] = field(default_factory=db_result_for_sleep)
    succeeded_with: Any = None
    failed_with: BaseException | None = None

    def mark_successful(self, value: Any) -> None:
        self.succeeded_with = value

    def mark_failed(self, exc: BaseException) -> None:
        self.failed_with = exc


class InFlightTaskTrackerTestCase(SimpleTestCase):
    def test_starts_at_one_per_process_and_grows_by_three_on_result(self) -> None:
        task_queue: queue.Queue[Any] = queue.Queue()
        relinquished: list[str] = []

        tracker = InFlightTaskTracker(
            total_capacity=8,
            initial_limit=2,
            num_processes=2,
            task_queue=task_queue,
            relinquish_task=lambda rec: relinquished.append(rec.id),
        )

        # Starts capped at initial_limit = 2 (1 per process)
        self.assertEqual(tracker.current_limit, 2)
        self.assertTrue(tracker.try_acquire_slot())
        task_record_1 = FakeTaskRecord(id='t1')
        task_record_1.args = list((0.1,))
        task_record_1.db_result.args_kwargs = dict(
            args=task_record_1.args, kwargs=task_record_1.kwargs
        )
        tracker.dispatch(task_record_1)
        self.assertTrue(tracker.try_acquire_slot())
        task_record_2 = FakeTaskRecord(id='t2')
        task_record_2.args = list((0.1,))
        task_record_2.db_result.args_kwargs = dict(
            args=task_record_2.args, kwargs=task_record_2.kwargs
        )
        tracker.dispatch(task_record_2)
        self.assertFalse(tracker.try_acquire_slot())

        # Completing t1 frees 1 slot AND grows _current_limit by 2 -> 3 slots open
        tracker.handle_event(
            WorkEvent(kind=EventKind.SUCCEEDED, worker_slot=0, task_id='t1', value='ok'),
            is_shutting_down=False,
        )
        self.assertEqual(tracker.current_limit, 4)
        self.assertTrue(tracker.try_acquire_slot())
        task_record_3 = FakeTaskRecord(id='t3')
        task_record_3.args = list((0.1,))
        task_record_3.db_result.args_kwargs = dict(
            args=task_record_3.args, kwargs=task_record_3.kwargs
        )
        tracker.dispatch(task_record_3)
        self.assertTrue(tracker.try_acquire_slot())
        task_record_4 = FakeTaskRecord(id='t4')
        task_record_4.args = list((0.1,))
        task_record_4.db_result.args_kwargs = dict(
            args=task_record_4.args, kwargs=task_record_4.kwargs
        )
        tracker.dispatch(task_record_4)
        self.assertTrue(tracker.try_acquire_slot())
        task_record_5 = FakeTaskRecord(id='t5')
        task_record_5.args = list((0.1,))
        task_record_5.db_result.args_kwargs = dict(
            args=task_record_5.args, kwargs=task_record_5.kwargs
        )
        tracker.dispatch(task_record_5)
        self.assertFalse(tracker.try_acquire_slot())

    def test_drain_unstarted_queue_relinquishes_pending_tasks(self) -> None:
        task_queue: queue.Queue[Any] = queue.Queue()
        relinquished: list[str] = []

        tracker = InFlightTaskTracker(
            total_capacity=4,
            initial_limit=2,
            num_processes=2,
            task_queue=task_queue,
            relinquish_task=lambda rec: relinquished.append(rec.id),
        )

        self.assertTrue(tracker.try_acquire_slot())
        task_record_1 = FakeTaskRecord(id='queued-1')
        task_record_1.args = list((0.2,))
        task_record_1.db_result.args_kwargs = dict(
            args=task_record_1.args, kwargs=task_record_1.kwargs
        )
        tracker.dispatch(task_record_1)
        self.assertTrue(tracker.try_acquire_slot())
        task_record_2 = FakeTaskRecord(id='queued-2')
        task_record_2.args = list((0.2,))
        task_record_2.db_result.args_kwargs = dict(
            args=task_record_2.args, kwargs=task_record_2.kwargs
        )
        tracker.dispatch(task_record_2)

        tracker.drain_unstarted_queue()

        self.assertEqual(relinquished, ['queued-1', 'queued-2'])
        self.assertEqual(len(tracker), 0)

    def test_readiness_barrier_requires_all_processes(self) -> None:
        tracker = InFlightTaskTracker(
            total_capacity=4,
            initial_limit=2,
            num_processes=2,
            task_queue=queue.Queue(),
            relinquish_task=lambda rec: None,
        )

        self.assertFalse(tracker.is_pool_ready)
        tracker.handle_event(
            WorkEvent(kind=EventKind.WORKER_READY, worker_slot=0, pid=1001),
            is_shutting_down=False,
        )
        self.assertFalse(tracker.is_pool_ready)
        tracker.handle_event(
            WorkEvent(kind=EventKind.WORKER_READY, worker_slot=1, pid=1002),
            is_shutting_down=False,
        )
        self.assertTrue(tracker.is_pool_ready)
