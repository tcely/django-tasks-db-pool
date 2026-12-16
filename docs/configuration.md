# CLI Options & Configuration

Run the worker pool via the `db_pool_worker` management command:

```bash
python manage.py db_pool_worker [options]
```

## Process & Worker Sizing

| Option | Default | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `--processes` | `2` | `>= 1` | Number of worker processes spawned via `ProcessPoolExecutor`. 2 or more are recommended when process recycling is enabled. |
| `--workers` | `4` | `>= --processes` | Total concurrent task workers distributed evenly across processes. |
| `--max-tasks` | `1000000` | `>= 0` | Task-submission budget per worker process before graceful recycling (`0` disables recycling). |


Each worker process has one internal coordinator thread to manage queue intake and completion events, plus `workers_for_slot` execution threads in its `ThreadPoolExecutor`. When `--workers` is not evenly divisible by `--processes`, remainder workers are distributed one per slot starting at slot `0`.

## Queue & Backend Selection

| Option | Default | Description |
| :--- | :--- | :--- |
| `--queue-name` | `default` | Comma-separated list of queues to process, or `*` for all configured queues on the backend. |
| `--exclude-queues` | `""` | Comma-separated queues to exclude (only valid with `--queue-name *`). |
| `--backend` | `default` | Task backend alias from `settings.TASKS` (must be a `DatabaseBackend`). |

At startup, `DatabaseTaskAdapter` snapshots `task_backends[backend_name].queues` and filters queries to configured queues so retired or unknown queues in the database are never claimed.

## Polling & Backoff

| Option | Default | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `--interval` | `0.1` | `> 0` | Initial polling interval in seconds when the database has no ready tasks. |
| `--backoff` | `1.15` | `>= 1.0` | Exponential backoff multiplier applied on consecutive empty polls. |
| `--max-delay` | `20.0` | `> 0` | Maximum polling interval in seconds. |

Idle delays follow Huey's exponential formula:

```text
min(max_delay, interval * (backoff ** attempts))
```

Any incoming task event or claimed task resets `attempts` back to `0`.

## Shutdown, Identity & Healthchecks

| Option | Default | Description |
| :--- | :--- | :--- |
| `--grace-timeout` | `60.0` | Seconds to wait for actively running tasks to finish after the first shutdown signal. |
| `--worker-id` | Random 32-char string | Unique identifier recorded in `DBTaskResult.worker_ids`. |
| `--lock-file` | `None` | Path to a lock file updated by `WorkerStatus` for healthchecks. |
| `--s6-notify-fd` | `None` | Open file descriptor (`>= 3`) used to signal s6 readiness once all worker processes start. |

