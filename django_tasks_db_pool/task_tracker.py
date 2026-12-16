from __future__ import annotations

import queue
import threading
from collections.abc import Callable
from typing import Any

from .messages import EventKind, WorkEvent, WorkItem

EventHandler = Callable[[WorkEvent, bool], None]
RESULT_GROWTH_STEP = 2  # +1 freed slot + 2 growth = 3 new claims on result


class InFlightTaskTracker:
    """
    Tracks active tasks, worker readiness/ownership, and BoundedSemaphore capacity
    slots on the single database coordinator thread.

    - Tracks which worker slots have reported `WORKER_READY`.
    - Starts with an active limit of 1 claim per process (`num_processes`).
    - When a result arrives and room remains below `total_capacity`, expands
      `_current_limit` by 2 so the loop claims 3 tasks instead of 1.
    """

    def __init__(
        self,
        total_capacity: int,
        initial_limit: int,
        num_processes: int,
        task_queue: Any,
        relinquish_task: Callable[[Any], None],
    ) -> None:
        self._total_capacity = total_capacity
        self._current_limit = min(max(1, initial_limit), total_capacity)
        self._num_processes = num_processes
        self._ready_slots: set[int] = set()
        self._slots = threading.BoundedSemaphore(total_capacity)
        self._task_queue = task_queue
        self._relinquish_task = relinquish_task
        self._active: dict[str, tuple[Any, WorkItem]] = dict()
        self._owner: dict[str, int] = dict()
        self._process_pids: dict[int, tuple[int, str]] = dict()
        self._process_retirement: set[tuple[int, int, bool]] = set()
        self._event_handlers: dict[EventKind, EventHandler] = {
            EventKind.PROCESS_BUDGET_SET: self._on_process_budget_set,
            EventKind.PROCESS_RETIREMENT: self._on_process_retirement,
            EventKind.WORKER_READY: self._on_worker_ready,
            EventKind.STARTED_IN_PROCESS: self._on_started,
            EventKind.RELINQUISH: self._on_relinquish,
            EventKind.REQUEUE: self._on_requeue,
            EventKind.SUCCEEDED: self._on_succeeded,
            EventKind.FAILED: self._on_failed,
        }

    def __bool__(self) -> bool:
        return bool(self._active)

    def __len__(self) -> int:
        return len(self._active)

    @property
    def current_limit(self) -> int:
        return self._current_limit

    @property
    def is_pool_ready(self) -> bool:
        return len(self._ready_slots) >= self._num_processes

    def _grow_on_result(self) -> None:
        if self._current_limit < self._total_capacity:
            self._current_limit = min(
                self._total_capacity,
                self._current_limit + RESULT_GROWTH_STEP,
            )

    def try_acquire_slot(self) -> bool:
        if len(self._active) >= self._current_limit:
            return False
        return self._slots.acquire(blocking=False)

    def release_slot(self) -> None:
        self._slots.release()

    def dispatch(self, task_record: Any) -> None:
        from .db_adapter import create_work_item

        work_item = create_work_item(task_record)
        self._active[task_record.id] = (task_record, work_item)
        self._task_queue.put(work_item)

    def assign_owner(self, task_id: str, worker_slot: int) -> None:
        if task_id in self._active:
            self._owner[task_id] = worker_slot

    def return_to_ready(self, task_id: str) -> None:
        entry = self._active.pop(task_id, None)
        self._owner.pop(task_id, None)
        if entry is None:
            return
        task_record, _ = entry
        try:
            self._relinquish_task(task_record)
        finally:
            self._slots.release()

    def mark_failed(self, task_id: str, exc: BaseException, *, grow: bool = False) -> None:
        entry = self._active.pop(task_id, None)
        self._owner.pop(task_id, None)
        if entry is None:
            return
        task_record, _ = entry
        try:
            task_record.mark_failed(exc)
        finally:
            self._slots.release()
            if grow:
                self._grow_on_result()

    def mark_succeeded(self, task_id: str, value: Any) -> None:
        entry = self._active.pop(task_id, None)
        self._owner.pop(task_id, None)
        if entry is None:
            return
        task_record, _ = entry
        try:
            task_record.mark_successful(value)
        finally:
            self._slots.release()
            self._grow_on_result()

    def requeue(self, task_id: str, is_shutting_down: bool) -> None:
        if is_shutting_down:
            self.return_to_ready(task_id)
            return
        entry = self._active.get(task_id)
        if entry is None:
            return
        _, work_item = entry
        self._owner.pop(task_id, None)
        self._task_queue.put(work_item)

    def drain_unstarted_queue(self) -> None:
        while True:
            try:
                queued_item: WorkItem | None = self._task_queue.get_nowait()
            except queue.Empty:
                break
            if queued_item is not None:
                self.return_to_ready(queued_item.task_id)

    def _on_process_budget_set(self, ev: WorkEvent, is_shutting_down: bool) -> None:
        assert ev.pid is not None
        self._process_pids[ev.worker_slot] = (ev.pid, '')
        if 0 < ev.value:
            row = (ev.worker_slot, ev.pid, True)
            self._process_retirement.add(row)

    def _on_process_retirement(self, ev: WorkEvent, is_shutting_down: bool) -> None:
        assert ev.pid is not None
        row = (ev.worker_slot, ev.pid, True)
        if row in self._process_retirement:
            self._process_retirement.discard(row)
            row = (ev.worker_slot, ev.pid, False)
            self._process_retirement.add(row)
            self._process_pids[ev.worker_slot] = (
                ev.pid,
                f'process recycling after {ev.value} tasks',
            )

    def _on_worker_ready(self, ev: WorkEvent, is_shutting_down: bool) -> None:
        self._ready_slots.add(ev.worker_slot)

    def _on_started(self, ev: WorkEvent, is_shutting_down: bool) -> None:
        self.assign_owner(ev.task_id, ev.worker_slot)

    def _on_relinquish(self, ev: WorkEvent, is_shutting_down: bool) -> None:
        self.return_to_ready(ev.task_id)

    def _on_requeue(self, ev: WorkEvent, is_shutting_down: bool) -> None:
        self.requeue(ev.task_id, is_shutting_down)

    def _on_succeeded(self, ev: WorkEvent, is_shutting_down: bool) -> None:
        self.mark_succeeded(ev.task_id, ev.value)

    def _on_failed(self, ev: WorkEvent, is_shutting_down: bool) -> None:
        assert ev.error is not None
        self.mark_failed(ev.task_id, ev.error, grow=True)

    def handle_event(self, ev: WorkEvent, is_shutting_down: bool) -> None:
        handler = self._event_handlers[ev.kind]
        handler(ev, is_shutting_down)

    def process_pid(self, slot: int) -> int | None:
        t = self._process_pids.get(slot)
        return None if t is None else t[0]

    def retirement_enabled(self, slot: int, pid: int) -> bool:
        row = (slot, pid, True)
        if row in self._process_retirement:
            return True
        row = (slot, pid, False)
        return row in self._process_retirement

    def retire_process(self, slot: int, pid: int) -> str:
        if not self.retirement_enabled(slot, pid):
            return str()
        t = self._process_pids.get(slot)
        if t is None or pid != t[0]:
            return str()

        self._process_pids.pop(slot, None)
        self._process_retirement.discard((slot, pid, False))
        self._process_retirement.discard((slot, pid, True))

        return t[1]

    def tasks_for_slot(self, slot: int) -> list[str]:
        return [tid for tid, owner in self._owner.items() if owner == slot]

    def all_active_ids(self) -> list[str]:
        return list(self._active.keys())

    def all_owned_ids(self) -> list[str]:
        return list(self._owner.keys())
