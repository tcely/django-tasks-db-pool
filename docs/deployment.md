# Deployment & Healthchecks

## Process Supervision

Run `db_pool_worker` under systemd, s6, Docker, or Kubernetes with `NOTIFY_SOCKET` or `--s6-notify-fd` configured:

```bash
python manage.py db_pool_worker \
  --processes 4 \
  --workers 16 \
  --lock-file /run/django-tasks/pool.lock \
  --grace-timeout 30
```

Readiness notifications (`sd_notify` `READY=1`, `--s6-notify-fd`, and lock-file creation) are emitted only after all worker processes have started and reported `WORKER_READY`.

## Healthchecks

`db_pool_worker` updates `WorkerStatus` heartbeats (`status.ping()`) whenever:

- A task result event (`SUCCEEDED`, `FAILED`, `REQUEUE`, or `RELINQUISH`) arrives from a worker process.
- The polling backoff reaches `--max-delay` during idle periods.
- All worker slots are busy and a `--max-delay` wait interval elapses.

Use `django-tasks-db`'s built-in healthcheck command against `--lock-file`, setting `--max-age` comfortably above `--max-delay`:

```bash
python manage.py db_worker_healthcheck /run/django-tasks/pool.lock --max-age 30
```

## Database Sizing

- **Coordinator connection**: The command process holds `1` persistent database connection for claiming tasks and recording results.
- **Worker task connections**: Worker threads open database connections only if task code performs ORM queries, and `close_old_connections()` cleans up stale connections around every task execution.
- **SQLite vs. PostgreSQL/MySQL**: Centralizing task claims and status writes on `db-coordinator-thread` avoids multi-process lock contention on SQLite, while PostgreSQL and MySQL scale cleanly when running multiple `db_pool_worker` instances across hosts.

