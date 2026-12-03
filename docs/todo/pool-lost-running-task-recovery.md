# TODO: coordinated lost-task recovery

### Confirm current behavior and dependencies

- [ ] Trace how the pool claims tasks, records `worker_ids`, dispatches work to internal executors, and handles task completion.
- [ ] Identify which tasks count as owned: include claimed and internally queued work, not only tasks already executing on a child thread.
- [ ] Confirm the installed `django-tasks-db` version includes `DBTaskPing` and its migration. Add or update the dependency constraint if needed.
- [ ] Confirm pool-command worker IDs are unique per invocation; generate a unique ID if they are not.

### Implement monitoring and response

- [ ] Add a thread-safe in-memory set of task IDs owned by the pool command; update it on claim, completion, internal recovery, and relinquishment.
- [ ] Add an observer scan for relevant `RUNNING` tasks in the configured backend and queues.
- [ ] On observation, create or retrieve ping rows for each recorded owner. Do not create rows during ordinary task execution.
- [ ] Track each observed owner/task counter baseline and sample count in memory.
- [ ] Implement the responder as a batched update of **existing** ping rows for owned task IDs only. Do not use `get_or_create` in the responder.
- [ ] Preserve the draft’s sampling behavior: after six samples, treat a changed counter as a response; no elapsed-time expiry.
- [ ] If any owner responds, leave the task `RUNNING`. If none responds, attempt recovery only after rechecking the task state and owner assignment.
- [ ] Make `RUNNING` → `READY` a single coordinated transition for that ownership episode.
- [ ] Delete ping rows after a decision and clean up rows for tasks that are no longer running.
- [ ] Stop and join the responder cleanly on shutdown; close its database connections.

### Define internal recovery boundaries

- [ ] Document the exact conditions under which the pool itself may retry work, limited to cases where the execution process is known to have failed.
- [ ] On internal relinquishment, remove the task from the active-owner set so the command no longer responds for it.
- [ ] Ensure an internal retry and a peer-command retry cannot both occur for the same ownership episode.
- [ ] Do not make retry decisions based on task duration or a timestamp threshold.

### Tests

- [ ] Verify ordinary task execution creates no ping rows when no other command is observing it.
- [ ] Verify an observer creates rows for a `RUNNING` task and a live owner increments the existing rows.
- [ ] Verify that after six samples, any responding owner keeps the task `RUNNING`.
- [ ] Verify that no responding owners make the task eligible to return to `READY`.
- [ ] Run two observers against the same lost task and verify only one wins the state transition.
- [ ] Verify a changed owner assignment or task state prevents a stale observer from requeuing it.
- [ ] Verify a task queued inside the pool remains owned and is not reclaimed by a peer.
- [ ] Verify internally recovered or relinquished tasks stop being pinged by that command.
- [ ] Verify rows are removed when the task is no longer running.
- [ ] Test multiple queues, backends, tasks, and executor processes/threads.
- [ ] Check query counts and confirm the responder only updates rows created by observers.

### Rollout and documentation

- [ ] Apply the `DBTaskPing` migration before enabling the feature.
- [ ] Drain or stop old pool-command instances before enabling monitoring, since they cannot respond to the new pings.
- [ ] Document that the sample threshold is a count, not a time limit; the ping cadence is not a lease.
- [ ] Document that a responsive but stalled task is not automatically retried.
- [ ] Document how to inspect temporary ping rows during active monitoring.

