from __future__ import annotations

import threading
import time

from django.test import TransactionTestCase, override_settings
from django_tasks_db.compat import TaskResultStatus
from django_tasks_db.worker_status import WorkerStatus

from django_tasks_db_pool.db_adapter import DatabaseTaskAdapter
from django_tasks_db_pool.pool_runner import run_worker_pool
from tests import tasks as test_tasks


@override_settings(
    TASKS={
        'default': {
            'BACKEND': 'django_tasks_db.DatabaseBackend',
            'QUEUES': ['default'],
        },
    }
)
class WorkerPoolIntegrationTestCase(TransactionTestCase):
    def _stop_pool_thread(
        self,
        thread: threading.Thread,
        stop_event: threading.Event,
        force_event: threading.Event,
    ) -> None:
        """Request graceful shutdown, escalating to forced shutdown if needed."""
        stop_event.set()
        thread.join(timeout=15.0)

        if thread.is_alive():
            force_event.set()
            thread.join(timeout=15.0)

        self.assertFalse(thread.is_alive())

    def test_executes_async_and_sync_tasks_and_shuts_down_cleanly(self) -> None:
        r_sync = test_tasks.sync_add.enqueue(2, 3)
        r_async = test_tasks.async_add.enqueue(10, 15)
        r_ctx = test_tasks.async_context_task.enqueue()
        r_fail = test_tasks.async_failing_task.enqueue()

        stop_event = threading.Event()
        force_event = threading.Event()
        ready_called = threading.Event()

        adapter = DatabaseTaskAdapter(
            backend_name='default',
            queue_names=['default'],
            excluded_queue_names=[],
            worker_id='test-pool-worker',
        )
        status = WorkerStatus(worker_id='test-pool-worker')

        thread = threading.Thread(
            target=run_worker_pool,
            kwargs={
                'claim_next_task': adapter.claim_next_task,
                'relinquish_task': adapter.relinquish_task,
                'status': status,
                'on_pool_ready': ready_called.set,
                'num_processes': 2,
                'total_workers': 4,
                'grace_timeout': 5.0,
                'initial_delay': 0.02,
                'max_delay': 0.1,
                'stop_event': stop_event,
                'force_event': force_event,
            },
        )

        thread.start()
        try:
            # Worker processes use the actual startup jitter (up to 5 seconds),
            # plus time for process creation and Django setup.
            self.assertTrue(ready_called.wait(timeout=30.0))

            deadline = time.monotonic() + 15.0
            results = (r_sync, r_async, r_ctx, r_fail)

            while time.monotonic() < deadline:
                for result in results:
                    result.refresh()

                if all(result.is_finished for result in results):
                    break

                time.sleep(0.05)
        finally:
            self._stop_pool_thread(thread, stop_event, force_event)

        for result in (r_sync, r_async, r_ctx, r_fail):
            result.refresh()

        self.assertEqual(r_sync.status, TaskResultStatus.SUCCESSFUL)
        self.assertEqual(r_sync.return_value, 5)
        self.assertEqual(r_async.status, TaskResultStatus.SUCCESSFUL)
        self.assertEqual(r_async.return_value, 25)
        self.assertEqual(r_ctx.status, TaskResultStatus.SUCCESSFUL)
        self.assertEqual(r_ctx.return_value, r_ctx.id)
        self.assertEqual(r_fail.status, TaskResultStatus.FAILED)

    def test_forced_shutdown_marks_running_tasks_failed(self) -> None:
        running_task = test_tasks.async_sleep.enqueue(10.0)

        stop_event = threading.Event()
        force_event = threading.Event()
        ready_called = threading.Event()

        adapter = DatabaseTaskAdapter(
            backend_name='default',
            queue_names=['default'],
            excluded_queue_names=[],
            worker_id='test-force-worker',
        )
        status = WorkerStatus(worker_id='test-force-worker')

        thread = threading.Thread(
            target=run_worker_pool,
            kwargs={
                'claim_next_task': adapter.claim_next_task,
                'relinquish_task': adapter.relinquish_task,
                'status': status,
                'on_pool_ready': ready_called.set,
                'num_processes': 2,
                'total_workers': 2,
                'grace_timeout': 10.0,
                'initial_delay': 0.02,
                'max_delay': 0.1,
                'stop_event': stop_event,
                'force_event': force_event,
            },
        )

        thread.start()
        try:
            self.assertTrue(ready_called.wait(timeout=30.0))

            deadline = time.monotonic() + 15.0
            while time.monotonic() < deadline:
                running_task.refresh()
                if running_task.status == TaskResultStatus.RUNNING:
                    break
                time.sleep(0.05)

            self.assertEqual(running_task.status, TaskResultStatus.RUNNING)

            stop_event.set()
            force_event.set()
        finally:
            self._stop_pool_thread(thread, stop_event, force_event)

        running_task.refresh()
        self.assertEqual(running_task.status, TaskResultStatus.FAILED)
