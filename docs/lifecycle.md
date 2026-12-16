# Shutdown, Signals & Crash Recovery

## Two-Stage Signal Handling

The command process installs handlers for `SIGINT`, `SIGTERM`, and `SIGQUIT` (when available) while worker processes ignore those signals so shutdown is coordinated centrally:

1. **First signal (Graceful shutdown)**:
   - Sets `stop_event` and propagates `shutdown_event` across all worker processes.
   - Stops claiming new tasks from the database.
   - Drains unstarted `WorkItem` entries still waiting in `task_queue` and calls `DatabaseTaskAdapter.relinquish_task()` to reset them to `READY` (`started_at=None`, `worker_ids` cleaned).
   - Waits up to `--grace-timeout` seconds for actively running tasks to complete.
2. **Grace timeout expiry or second signal (Forced shutdown)**:
   - Immediately marks all remaining in-flight tasks `FAILED` (`TimeoutError` on timeout, `SystemExit` on second signal).
   - Terminates (`SIGTERM`, then `SIGKILL` after 1s) any still-running worker processes before exiting.

## Thread & Process Crash Recovery

- **Thread-level aborts (`BaseException`)**: If a worker thread aborts with `SystemExit` or `KeyboardInterrupt` during normal operation, `build_completion_event` emits `REQUEUE` so the task goes back onto `task_queue` for another worker without losing its semaphore slot. During shutdown, it emits `RELINQUISH` to reset the task to `READY`.
- **Worker process crashes & recycling**: `check_and_recover_workers` inspects `ProcessPoolExecutor` futures on every coordinator loop iteration. When a worker process retires after exhausting its `--max-tasks` budget, its slot is respawned without treating the exit as an error. If a worker process exits unexpectedly, its assigned tasks are re-queued and the worker slot is respawned. If the pool enters `BrokenProcessPool`, the pool is recreated and all owned tasks are re-queued.

