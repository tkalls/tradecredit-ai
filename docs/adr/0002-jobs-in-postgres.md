# ADR-0002: Jobs in a Postgres table, not Celery and Redis

- Status: accepted
- Date: 2026-12-22

## Context

`POST /applications` answers `202` and leaves a job for a worker. So far that queue was a list in memory, inside the
API process. Restart the app and every waiting job is gone. If a worker dies halfway, its application sits in
`EXTRACTING` looking busy, and nobody comes for it.

The plan in `AGENTS.md` was Celery with Redis. The applications, the audit log and the officers' decisions are moving to
Postgres anyway, so the question is whether the queue needs a second service of its own.

What the queue has to do:

- Survive a restart.
- Give each job to one worker, even when several ask at the same moment.
- Bring a job back when its worker dies without saying anything, but not forever.
- Hold a job for minutes. An extraction on a local model takes up to 3 minutes, and gets 3 attempts.

A bank gets tens or hundreds of these applications a day, not thousands a second.

## Options

1. **Celery with Redis.** The usual answer in Python. It comes with scheduling, fan-out, rate limits and dashboards, and
   it goes far past any volume we'd see. But it's one more service to run, secure and back up. With its defaults it drops
   the job when a worker dies, so late acknowledgement and a visibility timeout have to be set, and set right. It also
   wants to own retries, and ours already live inside a stage (design section 6).
2. **A `jobs` table in Postgres.** Workers take the oldest free row with `SELECT ... FOR UPDATE SKIP LOCKED`, which means
   two workers never get the same row and never wait for each other. Taking a job writes a lease on it, a time until when
   it's theirs. It's one service and one backup, and you can see the queue with a `SELECT`. We have to write the lease
   ourselves, workers have to poll, and there's no scheduling and no fan-out.
3. **A library that does option 2** (Procrastinate, PGMQ). Less code to write, but a new dependency with its own ideas
   about workers and retries, for about 50 lines we can read and test.

## Decision

Option 2. The hard parts are a lock Postgres already has and one column with a time in it, and it leaves one thing to
run instead of two.

The rules:

- `take()` leases the oldest free job for 15 minutes and counts the attempt. `done()` deletes it.
- If the lease runs out, the next `take()` gives the job out again. The application is still in the state the dead
  worker left it in, and `run_job` carries on from there. That stage runs again, the ones before it don't.
- After 3 attempts the worker stops trying and moves the application to `FAILED` with the reason in the audit log. That's
  F1 to F5 in the state machine, so a person sees it instead of a state that looks busy forever.
- A worker that was only slow, not dead, can come back after someone else took its job. Its save is refused because the
  version moved on, and its `done()` does nothing because the attempt number did too.

## Consequences

- There's one service to run and one place to back up, and the tests use a real Postgres, not a fake queue.
- A dead worker's application waits up to 15 minutes before anyone picks it up. The lease has to be longer than a slow
  extraction, and that's the price. If the wait starts to matter, the worker should renew a short lease while it works.
- If an extraction takes longer than the lease, two workers do the same work and one result is thrown away. Nothing
  breaks, but on a paid model that costs money twice.
- Workers ask for a job twice a second when there's nothing to do. That's nothing for Postgres with a few workers.
- Saving an application and queueing its job are still two steps. If the process dies between them, the application is
  saved with no job. The sweeper in design section 6 is meant to catch that, and it isn't built yet.
- Queue traffic and credit records share a database, so a flood of jobs would slow down both.

I'd switch to a real queue if we needed scheduled jobs or fan-out (one application split across many workers), if several
services had to listen to the same event, or if we got to hundreds of jobs a second. `JobQueue` is a port with three
methods, so that would be a new adapter and not a rewrite.
