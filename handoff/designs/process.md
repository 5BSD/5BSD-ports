# 5BSD branch process (owner-approved 2026-12-19)

Adopted after the S3 queue sat idle five hours on `pwait 0` and CF2a took
five review cycles, each repeating the full guest evidence. Four rules.

## 1. Queues announce every step

- Every build or guest queue sources `/usr/obj/5BSD-queue/qlib.sh` with a
  `Q_NAME`, calls `q_begin`, and runs each step through `q_step` (host work)
  or `q_guest` (guest runs under fair-slot.sh).
- Dependencies are waited on with `q_wait_line FILE REGEX [PRODUCER_PID]`
  (event-driven; fails if the producer exits without the line), never with a
  bare `pwait` of a pid passed as an argument. `q_require_pid` refuses 0, 1,
  non-numbers and dead pids.
- Every step gives `expect=<seconds>`: its own expected length from earlier
  runs of the same kind. It is used only by `q-status.sh` to flag a step for a
  look (OVERDUE), never to stop anything.
- Events go to `/usr/obj/5BSD-queue/status.log`; the coordinator follows it.
  `sh /usr/obj/5BSD-queue/q-status.sh` lists open steps with age, DEAD (no
  process, no END) and OVERDUE flags. Queues started before qlib are put on
  the board with `adopt.sh NAME PID STEP EXPECT`.
- A queue refuses to start (exit with QUEUE_FAIL) when an input is missing;
  it never waits for something that cannot arrive.

## 2. Code review before guest evidence

1. Implementer writes the change and the pins, builds once (world and kernels,
   -Werror), and stops. No guest runs yet beyond a smoke run if a test is new.
2. Code review (independent reviewer, source only). Findings fixed; repeat
   only for High/Medium findings.
3. Evidence once, on the reviewed code: branch runs, red runs for each new
   pin, branch-vs-dev pairs.
4. Evidence check (same reviewer): runs, reds and pairs match the claims.
   READY means both the code review and the evidence check passed.

A late finding that changes code reruns only the suites and reds it touches.

A case that timed out while the host carried build-level load (HOST_LOAD
peak near or above the CPU count, or a heavy-build lock held) is rerun once,
alone, at low load before it counts against a branch; both results go into
the evidence. A timeout that recurs at low load counts. A GUEST_STALL line
in the run supports reading a timeout as load (owner decision 2026-12-23).

## 3. Combined integration builds

- Small follow-up branches (review lows, test fixes, docs) that are ready
  together are stacked into one integration branch `int/<date>-<n>` for one
  build and one set of runs against one dev control.
- Each branch keeps its own commits and is reviewed on its own diff; they
  merge to dev separately (in stack order) once the combined evidence passes.
- A failure is attributed by suite to the owning branch; if unclear, rerun
  only the suspect suites with that branch removed.
- Feature slices (kernel behaviour, new syscalls) still build alone unless
  they touch disjoint subsystems and the coordinator says otherwise.

## 4. Implementer checklist before asking for review

See `/home/koryheard/5bsd-designs/implementer-checklist.md`. The hand-back
must state each item as done or not applicable.

### Build lock (added 2026-12-19)
World and kernel builds take the host-wide lock
`/usr/obj/5BSD-heavy-build.lock` (one at a time; -j16 each). Run them with
`q_build NAME EXPECT cmd...`: it logs QUEUED while waiting for the lock and
START when it holds it. Never leave a `lockf` waiter behind when stopping a
queue (kill the queue's process group, or check `pgrep -lf heavy-build.lock`).
Build only what the next step needs: a no-world rebuild when only kernel or
test sources changed.
- Step names must be unique within a queue: the board matches START to
  END/FAIL by queue+step name, so a restarted step reuses its name only after
  the old one has logged END/FAIL (use `name-2`, `run3`, ... for restarts).
