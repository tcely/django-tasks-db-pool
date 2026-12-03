from __future__ import annotations

from django.test import TransactionTestCase, override_settings
from django_tasks_db.models import DBTaskResult

from django_tasks_db_pool.db_adapter import DatabaseTaskAdapter
from tests import tasks as test_tasks


@override_settings(
    TASKS={
        'default': {
            'BACKEND': 'django_tasks_db.DatabaseBackend',
            'QUEUES': ['default', 'emails'],
        },
    }
)
class DatabaseTaskAdapterTestCase(TransactionTestCase):
    def test_snapshots_configured_queues_and_ignores_unconfigured(self) -> None:
        # Insert a ready task in an unconfigured queue
        test_tasks.sync_add.using(queue_name='emails').enqueue(1, 2)
        DBTaskResult.objects.create(
            task_path='tests.tasks.sync_add',
            args_kwargs={'args': (), 'kwargs': {}},
            queue_name='retired_queue',
            backend_name='default',
        )

        adapter = DatabaseTaskAdapter(
            backend_name='default',
            queue_names=['*'],
            excluded_queue_names=[],
            worker_id='worker-1',
        )

        self.assertEqual(adapter.effective_queues, ['default', 'emails'])

        claimed = adapter.claim_next_task()
        self.assertIsNotNone(claimed)
        assert claimed is not None
        self.assertEqual(claimed.db_result.queue_name, 'emails')

        # The retired_queue task must never be claimed
        self.assertIsNone(adapter.claim_next_task())

    def test_relinquish_task_resets_to_ready(self) -> None:
        result = test_tasks.sync_add.enqueue(10, 20)
        adapter = DatabaseTaskAdapter(
            backend_name='default',
            queue_names=['default'],
            excluded_queue_names=[],
            worker_id='worker-1',
        )

        claimed = adapter.claim_next_task()
        assert claimed is not None
        self.assertEqual(claimed.db_result.status, 'RUNNING')

        adapter.relinquish_task(claimed)

        result.refresh()
        self.assertEqual(result.status, 'READY')
        self.assertIsNone(result.started_at)
