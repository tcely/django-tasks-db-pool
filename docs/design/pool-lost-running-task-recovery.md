# Coordinated recovery of lost `RUNNING` tasks

**Status:** Proposed
**Basis:** Apply the sampled ping/pong mechanism from the draft PR to `django-tasks-db-pool`. The pool’s existing `WorkerStatus` heartbeat remains pool-level health reporting; this design adds task-level lost-work detection without a time-based lease.

### Goal

Allow multiple pool-command instances sharing a database to recognize when a task is left `RUNNING` by a pool command that has stopped responding. Have the instances coordinate so a lost task transitions back to `READY` only once for that ownership episode.

Do not retry a task merely because it has run for a long time or a duration threshold expired. Do not persist a heartbeat row for every task the pool has run.

### Design

**Use temporary, query-triggered ping rows.** Use the `DBTaskPing` model and unique key from the draft PR: worker ID, queue, backend, and task ID.

- A pool command that observes a `RUNNING` task creates or retrieves ping rows for the task’s recorded owner IDs.
- The owning pool command’s responder only increments existing matching rows. It must not create rows when tasks start, finish, or run unobserved.
- The responder updates rows for tasks the pool currently owns, ideally in a batched update. If no other command is monitoring those tasks, the update affects no rows.
- Observers keep sample counts and counter baselines in memory. After six samples, a change in an owner’s `pongs` counter means that owner responded.
- If any recorded owner responds, leave the task `RUNNING`. Return it to `READY` only if none of its owners responded.
- Delete temporary ping rows after making the decision or when the task is no longer running. A later observation can create fresh rows.

There is no last-heartbeat timestamp, lease duration, or elapsed-time expiry. The randomized ping interval in the draft is a polling cadence, not a timeout.

**Track ownership inside the pool, not in per-task heartbeat rows.** Maintain a thread-safe in-memory set of task IDs owned by the pool command. Include tasks from successful claim through completion or definitive relinquishment, including work queued to the pool’s internal executors. This prevents another command from reclaiming a task merely because it has not started executing on a child thread yet. The responder increments only existing ping rows whose task IDs are in this set.

**Coordinate recovery with a conditional state transition.** Before changing a task from `RUNNING` to `READY`, re-read and verify that it is still `RUNNING` and still has the owner assignment that was sampled. Use a database transaction and a row lock or an equivalent conditional update. If the state or owner assignment changed, do not requeue based on the old samples. Ensure a second observing command cannot also transition the same ownership episode.

Use a unique worker ID for each pool-command invocation. This avoids confusing a new command’s response with a previous invocation that used the same ID.

**Keep internal retry separate.** A pool command may recover work internally when it can establish that one of its own execution processes has failed. Do not retry internally because of task duration or missed time-based heartbeats. If the pool cannot safely establish whether a task is still executing, stop asserting ownership for that task and let peer commands use the sampled ping protocol. Avoid having both internal recovery and peer recovery retry the same ownership episode.

### Operational properties and limitations

- Database rows exist only for task-owner pairs currently being observed; the system does not accumulate one row per completed task.
- Ping rows are shared coordination state. Sample counts remain local to each observer.
- A pong proves that the owning pool command is responding for the task; it does not prove task progress. A task that is stuck while its owner continues to respond will remain `RUNNING`. This is intentional for avoiding retries based only on elapsed time.
- The `DBTaskPing` schema and migration must be available in the installed `django-tasks-db` dependency before the pool uses this mechanism.
- Mixed-version operation needs a rollout plan. An older pool command will not answer pings; a new command could mistake its still-running tasks for lost work. Apply the migration, drain or stop old pool commands, then enable monitoring.

