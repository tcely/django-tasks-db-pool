# TODO

## Test Suite Expansion

### Process & Thread Resilience
- [ ] **Worker process crash recovery**: Kill a child worker PID (`SIGKILL`) mid-task and verify `check_and_recover_workers` respawns the slot, re-queues the interrupted task, and completes it on a healthy worker.
- [ ] **`BrokenProcessPool` recovery**: Force `ProcessPoolExecutor` into a broken state and verify the coordinator tears down the pool, spawns a fresh pool, and re-queues all in-flight tasks without losing `BoundedSemaphore` capacity.
- [ ] **Fatal thread abort (`BaseException`)**: Run `abort_thread_task` (raising `SystemExit` or `KeyboardInterrupt` inside a worker thread) and verify `build_completion_event` emits `REQUEUE` during normal operation and `RELINQUISH` during shutdown.
- [ ] **Per-thread `asyncio.Runner` isolation**: Verify two concurrent `async` tasks on different worker threads run on distinct event loops without blocking each other, and confirm sequential `async` tasks on the same thread reuse the same loop.

### Shutdown & Signal Lifecycle
- [ ] **Graceful shutdown timeout (`--grace-timeout`)**: Enqueue a task sleeping longer than `--grace-timeout`, send `SIGINT`, and verify the pool exits promptly after `--grace-timeout` and marks the unfinished task `FAILED` with `TimeoutError`.
- [ ] **Unstarted queue relinquishing on shutdown**: Enqueue more tasks than initial capacity, trigger graceful shutdown while tasks are still sitting in `task_queue`, and verify unstarted tasks are returned to `READY` (`started_at=None`, `worker_ids` cleaned) while active tasks finish cleanly.
- [ ] **Subprocess end-to-end CLI signal tests**: Spawn `python manage.py db_pool_worker --lock-file ...` as a subprocess (draining `stdout` via `communicate()` or `DEVNULL`) and test:
  - Readiness barrier (`db_worker_healthcheck` succeeds only after all worker processes emit `WORKER_READY`).
  - First `SIGINT` / `SIGTERM` graceful exit (`returncode == 0`).
  - Second `SIGINT` immediate forced exit marking running tasks `FAILED`.

### Database, Backoff & Healthchecks
- [ ] **Lock-file heartbeat freshness during idle backoff**: Configure `--max-delay 2.0`, let the pool sit idle past `max_delay`, and assert `db_worker_healthcheck --max-age 3` continues passing.
- [ ] **Backoff reset on task arrival and completion**: Verify `PollingBackoff` climbs toward `max_delay` when idle and immediately snaps back to `--interval` as soon as a task is claimed or a worker returns a result.
- [ ] **Queue filtering & snapshotting**: Test `--queue-name a,b`, `--queue-name * --exclude-queues c`, and warning/no-op behavior when no configured queues match.
- [ ] **Database connection recovery**: Simulate transient `OperationalError` / locked database exceptions during `claim_next_task` and verify the coordinator backs off and retries without crashing.

---

## GitHub Actions Workflows

### CI Matrix Enhancements (`.github/workflows/ci.yml`)
- [ ] **PostgreSQL & MySQL service containers**: Add Postgres (e.g., 16/17) and MariaDB/MySQL services with `dj-database-url` so row-level locking (`SELECT FOR UPDATE SKIP LOCKED`) is tested alongside SQLite.
- [ ] **Free-threaded Python (`3.13t` / `3.14t`)**: Add an experimental free-threaded CPython build to verify thread safety without the GIL.
- [ ] **Combine coverage across OS & DB jobs**: Upload `.coverage` artifacts from each matrix job and run `coverage combine` in a summary job before enforcing `--fail-under`.
- [ ] **Dependency caching & `uv` speedups**: Cache pip/uv environments to cut CI setup time.

### Automated PyPI Publishing (`.github/workflows/publish.yml`)
- [ ] **Create release workflow triggered on GitHub Release (`release: types: [published]`)**:
  - Build sdist and wheel with `python -m build` (`pyproject.toml` + `build`).
  - Verify package metadata and README rendering with `twine check dist/*`.
  - Publish to **TestPyPI** on pre-releases and **PyPI** on full releases using **PyPI Trusted Publishing (OIDC)** (`pypa/gh-action-pypi-publish@release/v1` with `id-token: write`, no long-lived API tokens required).
- [ ] **Tag/version consistency check**: Fail the publish workflow if the Git release tag (`vX.Y.Z`) does not match `project.version` in `pyproject.toml`.

