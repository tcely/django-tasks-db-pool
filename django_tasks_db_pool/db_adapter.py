from __future__ import annotations

import datetime
from typing import Any

from django.core.exceptions import SuspiciousOperation
from django.db.utils import OperationalError
from django.utils import timezone
from django_tasks_db.backend import TaskResult
from django_tasks_db.compat import (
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

from .app_logger import logger
from .messages import WorkItem


class ClaimedTaskHandle:
    """
    Wraps a claimed DBTaskResult so the coordinator thread can extract its
    callable/arguments and persist SUCCEEDED, FAILED, or READY transitions cleanly.
    """

    def __init__(self, db_task_result: DBTaskResult[..., Any]) -> None:
        self.db_result = db_task_result
        task = self.db_result.task
        task_result = self.db_result.task_result

        self.id = task_result.id
        self.context = task.takes_context
        self.func = task.func
        self.module_path = task.module_path
        self.args = tuple(task_result.args)
        self.kwargs = dict(task_result.kwargs)

    def notify_started(self) -> None:
        task = self.db_result.task
        task_result = self.db_result.task_result

        backend_type = type(task.get_backend())
        task_started.send(sender=backend_type, task_result=task_result)

    def mark_successful(self, return_value: Any) -> None:
        task = self.db_result.task
        task_result = self.db_result.task_result

        try:
            self.db_result.set_successful(return_value)
        except BaseException as exc:
            self.mark_failed(exc)
            return

        backend_type = type(task.get_backend())
        task_finished.send(sender=backend_type, task_result=task_result)

    def mark_failed(self, exc: BaseException) -> None:
        self.db_result.set_failed(exc)
        try:
            task = self.db_result.task
            task_result = self.db_result.task_result
            backend_type = type(task.get_backend())
        except (ImportError, SuspiciousOperation):
            logger.exception('Task id=%s failed unexpectedly', self.db_result.id)
        else:
            task_finished.send(sender=backend_type, task_result=task_result)


class DatabaseTaskAdapter:
    """
    Provides atomic task claiming and shutdown relinquishing on the single
    database coordinator thread.

    Snapshots the backend's configured queues at startup so unconfigured or
    retired queues in the database are never claimed.
    """

    def __init__(
        self,
        *,
        backend_name: str,
        queue_names: list[str],
        excluded_queue_names: list[str],
        worker_id: str,
    ) -> None:
        self.backend_name = backend_name
        self.worker_id = worker_id

        backend = task_backends[backend_name]
        configured_queues = set(backend.queues)

        if '*' in queue_names:
            candidate_queues = configured_queues
        else:
            requested = set(queue_names)
            unknown = requested - configured_queues
            if unknown:
                logger.warning(
                    'Ignoring unconfigured queue(s) for backend %r: %s',
                    backend_name,
                    ', '.join(sorted(unknown)),
                )
            candidate_queues = requested & configured_queues

        self.effective_queues = sorted(candidate_queues - set(excluded_queue_names))
        if not self.effective_queues:
            logger.warning(
                'No configured queues remain to process for backend %r.',
                backend_name,
            )

    def claim_next_task(self) -> ClaimedTaskHandle | None:
        if not self.effective_queues:
            return None

        tasks = DBTaskResult.objects.ready().filter(
            backend_name=self.backend_name,
            queue_name__in=self.effective_queues,
        )

        with exclusive_transaction(tasks.db):
            try:
                db_task_result = tasks.get_locked()
                if db_task_result is None:
                    return None
                db_task_result.claim(self.worker_id)
            except OperationalError as exc:
                if is_locked_database_exception(exc):
                    return None
                raise

        handle = ClaimedTaskHandle(db_task_result)
        handle.notify_started()
        return handle

    def relinquish_task(self, handle: ClaimedTaskHandle) -> None:
        """Revert an unstarted claimed task back to READY on shutdown."""
        claimed = handle.db_result
        claim_field_names = {'started_at', 'status'}
        retry_save = retry(retries=5)(claimed.save)

        claimed.refresh_from_db()
        for field_name in claim_field_names:
            default = None
            field = claimed._meta.get_field(field_name)
            if callable(get_default := getattr(field, 'get_default', None)):
                default = get_default()
            setattr(claimed, field_name, default)

        claimed.worker_ids = [wid for wid in claimed.worker_ids if wid != self.worker_id]
        claim_field_names.add('worker_ids')
        retry_save(update_fields=claim_field_names)


def create_task_result(item: WorkItem) -> TaskResult[..., Any]:
    return DBTaskResult(
        id=item.task_id,
        status=item.status,
        enqueued_at=datetime.datetime.fromisoformat(item.enqueued_at)
        if item.enqueued_at
        else timezone.now(),
        started_at=datetime.datetime.fromisoformat(item.started_at) if item.started_at else None,
        finished_at=datetime.datetime.fromisoformat(item.finished_at) if item.finished_at else None,
        args_kwargs=dict(
            args=list(item.args),
            kwargs=item.kwargs,
        ),
        priority=item.priority,
        task_path=item.task_path,
        worker_ids=item.worker_ids,
        queue_name=item.queue,
        backend_name=item.backend,
        run_after=datetime.datetime.fromisoformat(item.run_after)
        if item.run_after
        else timezone.now(),
    ).task_result


def create_work_item(task_record: ClaimedTaskHandle) -> WorkItem:
    db_result = task_record.db_result
    task_result = db_result.task_result

    return WorkItem(
        task_id=task_record.id,
        task_path=str(db_result.task_path),
        args=tuple(task_record.args),
        context=bool(task_record.context),
        kwargs=dict(task_record.kwargs),
        attempts=int(task_result.attempts or 0),
        backend=str(db_result.backend_name),
        enqueued_at=str()
        if task_result.enqueued_at is None
        else task_result.enqueued_at.isoformat(),
        errors=task_result.errors or list(),
        finished_at=str()
        if task_result.finished_at is None
        else task_result.finished_at.isoformat(),
        last_attempted_at=str()
        if task_result.last_attempted_at is None
        else task_result.last_attempted_at.isoformat(),
        priority=int(db_result.priority or 0),
        queue=str(db_result.queue_name),
        run_after=str() if db_result.run_after is None else db_result.run_after.isoformat(),
        started_at=str() if task_result.started_at is None else task_result.started_at.isoformat(),
        status=str(db_result.status),
        worker_ids=task_result.worker_ids or list(),
    )
