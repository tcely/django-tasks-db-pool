from __future__ import annotations

try:
    from django_tasks_db_pool._vendor.django_tasks_db.backend import TaskResult
    from django_tasks_db_pool._vendor.django_tasks_db.compat import (
        TASKS_LOGGER,
        task_backends,
        task_finished,
        task_started,
    )
    from django_tasks_db_pool._vendor.django_tasks_db.models import DBTaskResult
    from django_tasks_db_pool._vendor.django_tasks_db.utils import (
        exclusive_transaction,
        is_locked_database_exception,
        retry,
    )
except ImportError:
    from django_tasks_db.backend import TaskResult
    from django_tasks_db.compat import (
        TASKS_LOGGER,
        task_backends,
        task_finished,
        task_started,
    )
    from django_tasks_db.models import DBTaskResult
    from django_tasks_db.utils import (
        exclusive_transaction,
        is_locked_database_exception,
        retry,
    )


__all__ = [
    'DBTaskResult',
    'TASKS_LOGGER',
    'TaskResult',
    'exclusive_transaction',
    'is_locked_database_exception',
    'retry',
    'task_backends',
    'task_finished',
    'task_started',
]
