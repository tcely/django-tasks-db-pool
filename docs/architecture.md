# Pool Architecture & Execution Model

`django-tasks-db-pool` separates database coordination from task execution to avoid database lock contention and maximize throughput for both I/O-bound `async` tasks and CPU- or thread-bound synchronous tasks.

## Component Topology

```text
Command Process
 ├── db-coordinator-thread (single DB connection)
 │    ├── InFlightTaskTracker (BoundedSemaphore + ramp-up)
 │    ├── PollingBackoff (Huey exponential backoff)
 │    └── DatabaseTaskAdapter (claim / mark_successful / mark_failed / relinquish)
 └── ProcessPoolExecutor (spawn context)
      ├── Worker Process 0 (startup jitter -> ThreadPoolExecutor + ThreadRunnerRegistry)
      └── Worker Process N (startup jitter -> ThreadPoolExecutor + ThreadRunnerRegistry)
```

## Single Database Coordinator Thread

Pool-coordination database operations are handled only by `db-coordinator-thread` in the command process:

- **No cross-process contention for pool-coordination operations**: Child worker processes never open database connections to claim tasks or update task statuses.

> [!NOTE]
> Code inside custom task functions may also access the database from worker threads.

- **Readiness barrier**: Worker processes emit `WORKER_READY` after completing their startup jitter (`[0.001s, 5.0s]`) and initializing their `ThreadPoolExecutor`. The coordinator invokes `WorkerStatus.mark_started()` only after every process reports `WORKER_READY`.
- **Process recycling (`--max-tasks`)**: Once a worker process submits `--max-tasks` tasks to its thread pool, it stops pulling from `task_queue`, waits for in-flight tasks to finish, closes its `ThreadRunnerRegistry` event loops and database connections, and exits so the coordinator respawns a fresh process in that slot.


## Lazy Claiming & Burst Ramp-Up

`InFlightTaskTracker` coordinates global capacity using a `threading.BoundedSemaphore(total_workers)`:

1. **Lazy claims**: The database is queried only after `try_acquire_slot()` succeeds, keeping unclaimed tasks in `READY` status for other nodes when the pool is full.
2. **Controlled warm-up**: Active claims begin at `num_processes` (one task per process).
3. **Result-driven growth**: Each completed task frees its slot and raises the active ceiling by `2` (allowing up to `3` new claims per result) until `total_workers` is reached.

## Sync & Async Execution

For both asynchronous and synchronous tasks, `django.db.close_old_connections()` is called before and after execution.

Inside each worker process, `execute_on_worker_thread` runs tasks directly on the assigned `ThreadPoolExecutor` thread:

- **`async def` tasks**: Executed via a persistent per-thread `asyncio.Runner` (`ThreadRunnerRegistry`), reusing the event loop across consecutive tasks on that thread and closing all runners deterministically on exit.
- **`def` tasks**: Executed directly on the worker thread.

