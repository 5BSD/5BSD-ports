# Kubernetes prison CPU bandwidth controller design

Status: proposal for owner review, 2026-12-01. No kernel code was changed,
compiled, or tested while preparing this proposal.

## Problem and existing behavior

CRI-O currently rejects finite Kubernetes CPU quota and non-default weight
requests on 5BSD. Keep that behavior until a kernel controller and runtime path
are qualified. The current alternatives do not provide those semantics:

- `RACCT_PCTCPU` is a decaying average in `sys/kern/kern_racct.c` and RCTL
  evaluates it from the `racctd` loop. It is not a quota per period.
- `cpuset` binds a thread to eligible CPUs; it does not bound CPU time or
  distribute a relative share.
- ocijail's current integer CPU assignment is placement only.

Linux cgroup v2 exposes `cpu.max` as quota/period bandwidth and `cpu.weight`
as relative distribution among competing groups. See the [Linux cgroup v2
CPU controller documentation](https://docs.kernel.org/admin-guide/cgroup-v2.html).
FreeBSD `rctl` documents `pcpu` as a percentage of one CPU core; it is not a
quota/period ABI. See the [FreeBSD rctl manual](https://man.freebsd.org/cgi/man.cgi?query=rctl).

The Kubernetes process group may span several container jails belonging to one
pod. The controller therefore cannot be keyed only by a jail name or a single
process. It needs a stable pod resource identity shared by every process that
consumes that pod's CPU budget, with a lifetime extending until all members and
in-flight accounting operations are gone.

## Required contract

1. A configured quota is an upper bound on aggregate scheduled execution time
   over a defined monotonic period. Concurrent CPUs cannot each spend the full
   group quota independently.
2. When the group exhausts its budget, its runnable threads stop receiving CPU
   until replenishment; unrelated groups and host work continue to run.
3. A group's threads are charged exactly once across migration, preemption,
   exit, fork, exec, jail attach/detach, and process teardown. No name reuse
   transfers old budget or accounting to a new pod.
4. Weights affect only relative distribution among runnable groups that
   contend for CPU. They do not mean CPU pinning or a hard ceiling. Uncontended
   groups may use idle CPU unless they also have a finite quota.
5. Configuration updates are atomic from the controller's view. Invalid
   quota/period/weight values fail before CRI creates or updates the
   container; teardown and update cannot leak membership references.
6. Every path is observable: configured quota, period, weight, consumed
   execution time, throttled time, and throttling count can be checked from
   jail-scoped runtime stats without exposing host processes.
7. Unsupported requests remain fail-closed. CPU placement can continue to use
   cpusets independently, but must not be reported as quota enforcement.

## Kernel design questions

The scheduler needs a refcounted controller object representing one pod CPU
group. All container jails for that pod join the same object. The design review
must choose the narrowest safe integration point for group runtime accounting
and throttling, and establish lock ordering against run-queue locks, thread
locks, prison teardown, and timer/callout code before implementation.

The main implementation choices to evaluate are:

- Charge elapsed execution at scheduler switch-out/accounting points, atomically
  against the group budget. A per-CPU local budget can reduce contention only
  if reservations prevent aggregate overrun across CPUs and migration.
- Make exhausted groups ineligible on each affected run queue until a
  period-boundary event replenishes the group. Replenishment must be event
  driven; do not add racctd polling or periodic sleep loops to the scheduler.
- Decide whether weight scheduling uses a group virtual-runtime model or a
  smaller weighted share mechanism compatible with ULE. It must be defined for
  simultaneous runnable groups, migration, and nested pod/container grouping.
- Tie controller identity and lifetime to a prison-owned resource object, not
  the mutable jail name. CRI-O/ocijail needs an unforgeable way to create/update
  the pod group and attach each container jail to it.

Do not add a generic hierarchical controller, cgroup filesystem, or a broad
resource ABI as part of the first patch. The initial kernel prototype should
support only the Kubernetes quota/period and weight contract above, plus
read-only stats needed to qualify it. If that cannot be done with a narrow
prison/scheduler interface, return to design review before widening scope.

## Test plan for the first implementation

- Kernel tests: exact budget conservation across two CPUs; no double charging
  on migration; exhausted-group throttling and event-driven replenishment;
  teardown while runnable; concurrent quota updates; weight ratios under
  sustained contention; idle CPU use when no quota is configured.
- Jail tests: two container jails in one pod group share one budget; separate
  pod groups do not share budget; destroy/recreate with the same name starts a
  fresh controller; unprivileged callers cannot join or change another pod's
  controller.
- Runtime tests: CRI create/update maps Kubernetes millicores, quota and
  period without rounding up; unsupported values fail before side effects;
  stats agree with independent wall-time/CPU-time measurement under contention.
- Qualification: run in disposable two-vCPU guests first, then use the
  already-requested 4-6 VM mixed workload and endurance run after memory and
  networking gates are ready. Compare measured group CPU time and unaffected
  host/neighbor progress; do not infer correctness from API acceptance alone.

## Scope and estimate

This is larger than a port-only patch. A first design-approved implementation
is estimated at 800-1,500 kernel lines across scheduler, jail/prison, control
API and counters, plus 400-700 lines of kernel/runtime tests and about 200-400
lines in CRI-O/ocijail integration. The estimate excludes a memory controller,
which has a separate design at
`/home/koryheard/5bsd-designs/kubernetes-prison-memory-controller.md` and
substantially wider VM accounting hooks. Refine the estimate after mapping the
current ULE scheduling/accounting and jail lifecycle call paths.

## Build workflow requirements

If approved, use a dedicated `/usr/src` worktree and the standard `/usr/obj`
object root. Before implementation, check `usr.sbin/bsd-build/build-bsd.c`,
its maintained backend, kernel staging and verification helpers, tests, and
manual. Add the feature to the normal `build-bsd` path and update affected
parts in the same change. Build with all logical CPUs. Do not install the
kernel or reboot the host as part of qualification.
