# django-tasks-db-pool

A multi-process, multi-threaded worker pool for [`django-tasks-db`](https://pypi.org/project/django-tasks-db) designed for Django 6.0+ and Python 3.12+.

## Features

- **Single database coordinator thread**: Eliminates multi-worker lock contention by centralizing task claims, status writes, and `WorkerStatus` heartbeats on one database connection.
- **Lazy, ramping task claims**: Starts at one claim per process and grows by three per completed task up to `--workers`, never claiming work without a free thread.
- **Unified sync & async execution**: Runs `async def` tasks on persistent per-thread `asyncio.Runner` event loops and executes synchronous tasks directly on worker threads.
- **Huey-style exponential polling backoff**: Backs off smoothly (`interval * backoff ** attempts`) when idle and resets immediately on activity.
- **Graceful & forced shutdown**: Returns unstarted queued tasks to `READY`, gives running tasks `--grace-timeout` seconds to finish on the first signal, and marks remaining tasks `FAILED` on timeout or a second signal.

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

