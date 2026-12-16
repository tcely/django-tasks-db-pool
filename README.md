# django-tasks-db-pool

A multi-process, multi-threaded worker pool for [`django-tasks-db`](https://pypi.org/project/django-tasks-db) designed for Django 6.0+ and Python 3.12+.

## Features

- **Centralized coordination**: A single `db_pool_worker` command coordinates its worker processes and threads, centralizing task claims and status writes to avoid contention among those workers. This differs from running multiple independent `db_worker` commands, which manage their tasks separately.
- **Lazy, ramping task claims**: Starts with one active claim for each process. After each task completes, the active claim ceiling increases by two, allowing up to three additional claims, until it reaches `--workers`. The pool never claims work without a free thread.
- **Unified sync & async execution**: Runs `async def` tasks on persistent per-thread `asyncio.Runner` event loops and executes synchronous tasks directly on worker threads.
- **Automatic process recycling**: Retires and respawns worker processes after `--max-tasks` submissions (defaulting to `1000000`, `0` to disable) to reclaim memory and refresh per-thread event loops without dropping queued work.
- **Graceful & forced shutdown**: Returns unstarted queued tasks to `READY`, gives running tasks `--grace-timeout` seconds to finish on the first signal, and marks remaining tasks `FAILED` on timeout or a second signal.
- **Huey-style exponential polling backoff**: Backs off smoothly (`interval * backoff ** attempts`) when idle and resets immediately on activity.

## Installation

```bash
pip install django-tasks-db-pool
```

Add both apps to `INSTALLED_APPS`:

```python
INSTALLED_APPS = [
    # ...
    'django_tasks_db',
    'django_tasks_db_pool',
]
```

## Quick Start

```bash
python manage.py db_pool_worker --processes 2 --workers 4
```

## Documentation

- [CLI Options & Configuration](docs/configuration.md)
- [Pool Architecture & Execution Model](docs/architecture.md)
- [Shutdown, Signals & Crash Recovery](docs/lifecycle.md)
- [Deployment & Healthchecks](docs/deployment.md)

