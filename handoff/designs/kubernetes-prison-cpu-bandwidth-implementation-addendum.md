# Kubernetes pod CPU controller: implementation addendum

2026-12-02. Design work only; no enforcement is implemented or qualified by
this document. This supplements, and does not replace,
`kubernetes-prison-cpu-bandwidth-controller.md`. Source inspected at `/usr/src`
HEAD `976b9c3d0c573af39fddffd721a61d35f6330732`; the worktree has local
changes, so HEAD alone does not identify the inspected tree. Selected SHA256:
`sched_ule.c` 59b81a13a8c582e6bd9970bc866a887a9047fb325dfafddd977275d7a26d0c66;
`kern_clock.c` f251767d1b38ecf9276a3173425442dbf933866a13208bdfa728dcf4caefde41;
`kern_jail.c` 9d4c5a24e44ee9c3ab22c1614449af7f1b6b46a1a9183ebf5d5c025e8f287641;
`jail.h` 3335cd5d546092767aca4f9163a99e68256ba9f63150edabf7fb47fb622e7116.
The full candidate and its source manifest must be pinned before coding.

## Source constraints

* ULE `tdq_choose()` selects realtime, timeshare and idle queues while holding
  the per-CPU spin lock. `tdq_add()` requires that lock and a blocked thread
  lock. `sched_switch_migrate()` deliberately drops one run-queue lock before
  taking another; controller code must not introduce a cross-CPU lock order.
  Stealing, binding, preemption, wakeup and priority changes also need audit;
  checking eligibility only at one enqueue path is insufficient.
* `mi_switch()` (`kern_synch.c`), statclock (`kern_clock.c`), and resource
  snapshots (`kern_resource.c`) all advance `PCPU(switchtime)` and charge
  thread runtime. An implementation reusing this cursor must handle all three
  sites, or use a separate cursor and prove no double charge. `cpu_ticks()`
  units, conversion and cross-CPU migration behavior must be verified on each
  supported architecture; tick rounding must not silently add budget.
* Jail attach updates the cpuset and credentials in `kern_jail.c` and then
  updates RCTL and relinks the process. `struct prison` has reference and
  user-reference lifetimes, and `prison_free()` defers the final destruction.
  Neither the jail name nor a naked pointer read on a scheduler fast path is a
  safe pod identity. Fork, credential propagation, attach, process exit and
  in-flight switch/accounting need explicit reference and synchronization rules.
* The ULE tick is not an exact quota timer. Switch-out-only charging permits
  simultaneous CPUs to overspend, and delayed preemption or kernel execution
  can continue after a deadline. A design must state a measurable overshoot
  bound and its exceptions before claiming a Linux-compatible quota. The
  original strict upper-bound wording cannot be assumed achievable without
  resolving preemption and clock behavior.

## Candidate design — review required

This is a proposed implementation approach, not a validated lock protocol.
Use a separately reference-counted, non-name-based pod object, held by each
member and by every queued timer or asynchronous wake operation. Give the
privileged runtime an opaque capability or descriptor for create, configure,
attach and query. Resolve its exact ABI and authorization with jail and MAC
owners before exposing it; never allow an unprivileged process to select another
pod merely by guessing a name or ID. Bind membership before workload threads
can run, define attach/fork inheritance and prevent an attach transition from
escaping its old or new charge. Object destruction first prevents new members,
then cancels and drains callbacks and references without holding a run-queue
spin lock. Reusing a jail name must create a distinct object and fresh budget.

Represent configuration as one versioned snapshot (quota, period, flags and
weight); validate ranges and arithmetic overflow before publishing. Runtime
updates must atomically change accounting epoch, settle outstanding CPU
reservations and wake or throttle affected members. Specify the semantics of
shortening a quota or period during an active interval, including running CPUs;
do not grant both old and new full budgets. Infinite quota has an explicit
representation, not a magic value that can overflow. Failed validation must
leave the old configuration and running membership unchanged.

For finite quota, a candidate approach is a shared atomic budget plus bounded
per-CPU reservations: a CPU reserves from the group before running a member,
consumes elapsed execution against that reservation, and returns unused time on
switch, migration, update or period transition. A reservation must never be
issued twice, including during a replenishment racing a return. Use epoch tags
and prove the invariant that total active reservations plus already consumed
budget cannot exceed the epoch's quota, subject to an explicitly measured
preemption overrun. An exhausted CPU marks the group ineligible and requests a
reschedule on all CPUs currently executing it. A monotonic deadline wakes the
blocked group at replenishment; timers must be event driven and cancel/drain
safely on update and destruction. The interrupt, IPI and non-preemptible
latencies and behavior when deadline and switch race remain unproven. Choose a
small reservation quantum only after measuring contention and worst-case
overshoot; do not promise exact enforcement based on a chosen quantum alone.

Eligibility must cover every ULE selection and migration/steal route without
spinning over an all-throttled run queue or hiding unrelated runnable work.
Define whether throttled members reside on separate per-CPU queues or are
removed and re-enqueued; preserve thread lock ownership, load counts,
priority, cpuset constraints and wakeups. Replenishment must not hold a group
lock while taking run-queue locks unless a complete verified lock graph makes
that safe. A practical candidate is to mark a generation and queue deferred
work with a held reference, then process run queues individually. Prove no
lost wakeup across throttle/replenish and no callback after free. The precise
atomic protocol, IRQ safety, and lock hierarchy remain review gates.

Weight requires group-level scheduling, not per-thread nice values: a group
with many threads must not multiply its entitlement. Specify fair competition
across run queues, CPU affinity, migration and runnable group count; measure
ratios only under contention and verify idle CPU remains usable. Until that
algorithm is reviewed and implemented, reject non-default weights. Likewise,
keep finite quota requests fail-closed until the complete kernel, runtime and
stats paths pass the tests; do not expose a write ABI that appears to enforce
limits merely because it stores settings.

Stats should identify one object generation and expose configuration, actual
charged execution, period count, throttle count and throttled duration with
well-defined concurrent-snapshot and overflow semantics. Query authorization
must not disclose another pod's members. Reservation accounting and user-facing
consumption are distinct: unused reservations must not appear as execution.

## First implementation and verification batch

1. Pin a clean isolated source candidate and agree the privilege/identity ABI,
   scheduler lock graph, period-update semantics, timing source, and measurable
   preemption overrun. Explicitly decide handling for realtime threads,
   interrupt attribution, CPU hotplug and unsupported scheduler configurations.
   Any unresolved item that affects enforcement blocks advertising support.
2. Implement object lifetime and authorized membership together with actual
   reservation, accounting, runnable eligibility, expiry, replenishment and
   teardown; wire CRI-O/ocijail only when all are operational. No partial
   accepting ABI. Implement and verify weights in the same feature batch if
   requested; otherwise reject non-default weights explicitly.
3. Use deterministic kernel tests for simultaneous reserve/return, epoch
   rollover, overflow, update, teardown and timer races. Run WITNESS/INVARIANTS
   guest tests with two CPUs: busy threads across two jails in one group;
   independent groups and host progress; migration, fork, attach, signals,
   kill, rename/recreate, quota changes and destroy with queued callbacks.
   Measure CPU time independently across repeated periods and record worst
   observed overrun and preemption conditions. Include an all-throttled queue
   and wakeup-race stress. Test authorization and unchanged state after errors.
4. Test CRI mapping, rollback and resource updates, then real pod workloads and
   contention/idle weight behavior in disposable guests. Exercise Linux and
   native containers, report measured limits, skips and timing uncertainty.
   Run the broader upstream and mixed-load qualification separately; narrow
   tests do not establish whole Kubernetes support.

Before merging, review `build-bsd` frontend, maintained backend, kernel staging,
verification, registered tests and manuals for any new option, input, security
policy or packaging requirement; update affected pieces in the same change.
Use `/usr/obj`, all logical CPUs for compilation, a matched guest kernel/world,
and never install or reboot the host as part of this work.
