# rdom E2: CPU quota (design)

Status: rev 2, 2026-12-11 (implemented; section 0 records what changed from
rev 1, resolves V-1..V-7 and gives the implementation handoff as built).
Rev 1, 2026-12-11, was design only.  Written by the session that implemented
E1; not independently reviewed.  Branch `kern/rdom-e2`, worktree
`/usr/obj/5BSD-src-e2`, from dev 5b66ca4c45e with `kern/rdom-e1` (6bb1c1e2fe1)
merged in: dev does not carry E1 (its merge 26e822337f3 is no longer on dev).
Where section 0 and sections 1-11 disagree, section 0 is the truth; sections
1-11 are kept as the rev 1 text.
Slice E2 of `kubernetes-enforcement-plan-2026-12-05.md`; needs E0a/E0b (on
dev 6043e8aae3c) and reuses the E1 counter pattern
(`rdom-e1-memory-counter.md`).  Source read: ULE in
`sys/kern/sched_ule.c` at dev 6043e8aae3c (`sched_ule_switch`,
`sched_ule_clock`, `tdq_add`, `sched_ule_add`, `sched_ule_throw`,
`sched_ule_fork_exit`), `mi_switch()` in `kern_synch.c`, the AST framework
(`subr_trap.c`, `TDA_*` in `proc.h`), the existing userret throttle of RACCT
(`ast_racct`, `racct_proc_throttle` in `kern_racct.c`) and `rtp_to_pri()` in
`kern_resource.c`.  It supersedes, for E2, the candidate mechanics in
`kubernetes-prison-cpu-bandwidth-controller.md`, its implementation addendum
and `scheduler-controller-design.md` (it keeps their contract and takes the
open choices).

## 000. Rev 4: E2N, nested quotas (kern/rdom-e2n, from dev 86c9e9eada2)

Written before the code; the implementation follows it and a deviation is
recorded at the end of this section.  Owner decision 2026-12-12: a limited
domain's effective quota is the minimum over itself and its ancestors, as Linux
CFS bandwidth; nesting is no longer `EBUSY`.  Kubernetes (E5) sets pod-level
and container-level limits.  Not independently reviewed.

### 000.1 Choice among options a, b, c of 00.3

(a) keeps `EBUSY`: refused by the owner's decision.  (c) clamps at configuration
time: it cannot express a parent budget shared by children that may each burst
to their own limit, which is the pod/container case, so it is not the Linux
semantic either (00.3 says the same).  **Recommendation and choice: (b), the
minimum enforced by the scheduler, with the credit model kept as it is.**  I
looked for a reason to stop and redesign the credit model and found none: the
credit is already a per-group reservation `{epoch, used}` in one word with a
return at switch-out, and a thread that draws from d groups does d independent
instances of the same protocol.  What changes is the number of instances per
thread, not the protocol.

Considered and rejected inside (b):

- *Charge the leaf only and propagate at the boundary* (hierarchical `used`
  summed lazily): a parent could not throttle between boundaries without reading
  every child, and the parent's debt would be wrong for a period.
- *One shared credit* (a single reservation that is the minimum over levels,
  one epoch per thread): the epochs of different groups advance independently,
  so one tag cannot say which level's boundary voided it.  One `{credit, epoch}`
  per level instead.

### 000.2 Mechanism

1. **State.**  `struct td_rdomcpu` becomes `rc_t0`, `rc_resolved`, `rc_parking`,
   `rc_n` and `rc_lv[RDOM_CPU_NEST_MAX]`, a level being `{grp, credit, epoch}`
   (24 bytes), innermost first, only levels that carry a quota.  The cursor
   `rc_t0` stays one per thread: every level is charged the same run.
   `RDOM_CPU_NEST_MAX` is 4 (container, pod, namespace slice, tenant).  The
   record grows from 40 to 120 bytes in `td_sched`, and
   `thread0_storage.t0st_sched` from 12 to 20 words (a static assertion checks
   it on every architecture).  Each thread costs 80 bytes more, quota or not;
   the hot path with no quota is unchanged.
2. **Chain and bound.**  `rdom_cpu_chain()` returns the limited groups on a
   chain, innermost first.  The depth bound is held by the setter: at `claim`,
   (limited ancestors) + 1 + (the longest run of limited descendants) must be at
   most `RDOM_CPU_NEST_MAX`, else `EBUSY` (a walk of the subtree under
   `rdom_lock`, at most `kern.rdom.max` = 16384 nodes, on a policy call only).
   Every domain therefore has at most 4 limited levels on its chain, so a
   moving or resolving thread never exceeds the array.  `cpu_below` goes away.
3. **Draw: all or nothing, innermost first.**  The cap of a draw is the least
   `chunk` of the limited levels, lowered to what an earlier level granted, so
   the reservations at the outer levels are not larger than the thread can use
   (its run is bounded by its least credit).  Each level is one `fcmpset` of
   that level's `bw` as before.  A refusal at level k returns the credits of
   levels 0..k-1 (with their wake, as any return) and reports k's group.
   Innermost first because the inner group is the likelier to refuse (a
   container is tighter than its pod), which then costs no CAS on the shared
   pod line.
4. **Charge.**  One run time `ran` per charge, applied to every level by that
   level's own rule (within its credit and epoch it is already in `used`, else
   debt; a stale epoch charges only the time since that level's boundary).
   `usage` per group is therefore the sum over everything below, as cgroup v2.
   Return: every level, each with its own epoch test and its own wake.
5. **Expiry.**  The per-CPU timer is armed for the least nonzero credit; at
   expiry the thread charges, returns and draws again at all levels.
6. **Park and wake.**  A thread parks on the group that refused (`parked`,
   the sleep queue and the M2 handshake are per group and unchanged); it holds
   no credit while parked.  A group's boundary and every return to it wake its
   own parkers, who draw at all levels again.  A thread refused by the pod parks
   on the pod, so the pod's boundary releases the threads of every container.
   The per-CPU deferred wake becomes a small array (one slot per level).
7. **Policy events.**  A new quota at any level scans the subtree as before.
   Clearing or deactivating a quota scans it too (round-2 M3): threads drop the
   group once, the hooks cost nothing again and `cpu_usage_ns` of a cleared
   group stops.  A move re-resolves the process's threads; a thread whose chain
   changed charges and returns every old level and starts the new levels at its
   next draw (as rev 3 did for one group).  The pointer rule of 00.1 item 1 holds
   per level: moves only deepen, so the old chain is a prefix of the new one.
8. **Interface.**  `RDOM_CAP_CPU_NESTED` (0x8) in `rdom_state.capabilities` and
   `kern.rdom.features`, set in the same change that makes nesting work, so a
   consumer that needs pod-level limits requires both bits and a one-level
   kernel is never taken for this one.  `rdom_state` is unchanged in size and
   `cpu_quota` of a domain stays its own quota, not the effective one.

### 000.3 Cost, and what is not measured

At depth d a thread does d CAS on d lines per draw and d on the return, and one
`sbinuptime()` (shared); the expiry timer is one per thread as before.  Depth 1
is the old cost plus a loop of one.  With no quota anywhere: one load and an
untaken branch per hook, as before; the objdump of the four hooked functions is
compared with dev's (000.5).  **Not measured:** the cost per switch at depth 2
to 4, the herd of a wake that releases the children of one pod, fairness under
many CPUs, false throttling of a small quota with many levels.  All need the
quiet bhyve host (QEMU TCG on a loaded host cannot resolve them).  The
fairness test only finds a sibling that never runs.

### 000.4 Round-2 mediums folded in

M1 (`c17`/`r17`): `r17` expects the second wait (`base + 2`); an order-reverting
mutation `RDOM_CMUT_PARK_CHECK_FIRST` with a gate (`debug.rdom.cpu_park_gate`)
shows the old check-then-publish order loses the wake while the shipped order
does not; a thread-based case returns credit through a real switch-out and
checks the parked thread is woken before the boundary while `used < quota`.
M2: the table of 00.5 says what the log showed.  M3: 000.2 item 7.  M4: the
second capability bit.  L1 stale comments; L4 the phantom credit holder is
cleared when its group is freed.  L2 (class change against jail attach) stays
recorded.

### 000.5 Tests first (red on dev 86c9e9eada2), evidence

Branch `kern/rdom-e2n`, worktree `/usr/obj/5BSD-src-e2n`, from dev 86c9e9eada2.
Commits: 99a638f9618 tests first; 9d5f869dceb the kernel; 97d1bf23122,
fe5a63b30c6, 6deba5f72a1 test and test-driver fixes after the runs.  Logs and
serial logs: `/usr/obj/5BSD-e2n-logs/` (`evidence/*-serial.log`, `run-*.out`);
guests are QEMU TCG, four vCPUs, plane on, one at a time, at a host load of
25 to 70.

**Red.**  Run R1: GENERIC-TEST at the E2 tip kernel (39344c3ae069), whose
rdom, scheduler and `proc.h` sources are identical to dev's (`git diff
8f02dbc82fd 86c9e9eada2` over them is empty); it is not a build of 86c9e9eada2
itself.  Tests at the first commit's content.  36/56, 19 failed: every new case
failed at its first nested step (`EBUSY`): n1, n2, n3, n4, n5, n6, n6b, n7,
n8, n9, n11, r6b, c10_policy_errors (nesting expected), r17g (no gate on that
kernel), c17g, and c20 at `hook_charges == hook_charges` (a cleared group is
still charged: the review-2 M3 red, which needs no nesting).  c17t and r17t
passed on it (a real switch-out wakes, and the mutation is caught).  c12, c1w
and c7 also failed there, host load.

**Green.**  G4: GENERIC-TEST at fe5a63b30c6, tests at 6deba5f72a1,
`rdom_cpu_test`: 55/56, VM_CLEAN, 1 skip (the production-tier case).  C1:
GENERIC-TEST-NODEBUG (same sources), the five rdom suites: 152/155, VM_CLEAN,
3 skips (production tier, panic run).  B1 and B2: real GENERIC-NODEBUG
(`rdom_cpu_test`, `rdom_test`, `rdom_mem_test`, `rdom_member_test`,
`kinfo_proc_layout_test`, and 13 scheduler suites in B1): B1 169/243, 0 failed,
74 skipped with the tier token, VM_CLEAN; `c0`, `c10_policy_errors`,
`c14`, `n8` and `n9` run on it.  G1 (GENERIC-TEST, all rdom suites and 14
scheduler suites, kernel 9d5f869dceb): 304/311, 3 failed (r17g, n6b, r6b: test
defects, fixed in the later commits), 4 skipped.  G3 (final kernel, earlier
tests): 302/311, with c17t and c5_stop_and_continue broken by a 600 s timeout and
cond_timedwait_race (broken on every baseline of the E2 lane too); c17t's
hang was its own setup (a child that joins a group in debt parks before it can
say it is in), fixed; c5_stop_and_continue passed in G4 and was not reproduced
(unexplained: it followed c17t's timeout in the same run).

**Per test.**  n1: the child's 20 ms binds, the parent is charged what the child
ran.  n2: the parent's 20 ms binds, the child parks nobody beyond the debt a
host stall leaves.  n3: both children's spinners park on the parent (parent
`parked` 2, children 0), the parent's boundary releases them.  n4: five phases
of set and clear at either level, each window held to the quota that binds
(for example 13 periods, usage 388 ms of at most 564 ms for 30 ms; cleared
groups stop being charged).  n5: a process in the parent joins the child (the
child's quota binds from then on), a sideways join is `EPERM`, an outward one a
no-op.  n6: three levels, `used == usage` at each and the levels equal.  n6b: a
pinned thread under two never-throttling quotas is charged once at each level
(r6b: 2.0 x with the double charge).  n7: four spinners under two children
under a parent of one CPU, 50 periods, none starved.  n8: depth bound from
either end.  n9: the bit.  n11: the stress case with a quota at both levels.
c20: a cleared group is let go.  c17g/r17g: publish-then-look against
look-then-publish with the gate (r17g is red for the right reason in G4).
c17t/r17t: early wake from a real switch-out.

**Cross builds.**  arm64 and riscv64 GENERIC `buildkernel`: XK_OK_arm64,
XK_OK_riscv (`xk-*.log`), compile and link only, no boot.  Built at the kernel
sources of 9d5f869dceb / fe5a63b30c6, which differ only in `kern_rdom_faultinj.c`
(a test-kernel file GENERIC does not compile).  The Bazel inputs list no new
file (none was added); the Bazel build was not run.

**Hot path with no quota.**  `sched_ule.c`, `kern_synch.c`, `kern_fork.c`,
`kern_thread.c` and `sched_shim.c` are untouched (`git diff dev..HEAD` empty), so
the call sites, each one load and an untaken branch on `rdom_cpu_nactive`, are
the ones dev has; no paired baseline was run.  What changed is per-thread
memory (+80 bytes) and the work inside the hooks once a quota exists.

**Not proven.**  The cost of nesting (depth 2 to 4) and of the hooks at depth 1;
the herd when a parent's boundary releases many children's threads; fairness
beyond "none starved"; the M2 ordering race itself (the mutation shows the old
order loses the wake when the window is held open, not that the shipped order
cannot lose it on hardware); the c5_stop_and_continue hang in G3; the class
change against jail attach race (L2) stays open; arm64 and riscv64 were not
booted.

### 000.6 Review 1 of E2N (reviews/rdom-e2n-review-1.md): what changed

- **H1.**  The G3 timeouts were a test deadlock, not a kernel hang: `spawn()`
  waits for a ready byte the child writes after joining the group, and a child
  in a tiny quota with the boundary held can be parked before it writes it
  while the parent, the only one who can force the boundary, is blocked in
  `read(2)`.  `park_one()` (c5) and `chk_c17t()` use `spawn_async()` and ask
  the kernel (`kern.proc.pid`, wait message `piperd`) whether the child is
  blocked, forcing a boundary if it is parked; `wait_stopped()` is bounded.
  Audit of the other `spawn()` calls with a held period: c17, c17g, n3 already
  used `spawn_async()`; c18 spawns outside the domain; the rest have a natural
  period.  `h1` repeats c5 stop/continue and c17t 20 times under a hog.
- **M1.**  `RDOM_CMUT_NO_ROLLBACK` (a refused draw keeps what the inner levels
  granted) with `r3b`; `n3`, `n3b` and the tail of `n11` compare the inner
  level's `used` with what was charged to it at a moment when its thread is
  parked on the parent, and again after a stop, so a reservation kept by a
  refusal shows exactly; `n7` is tightened (slowest thread at least half the
  mean, each child at least 30 % of the usage, the parent delivering 80 % of
  its quota).
- **M2.**  `n6b` compares with the thread's own rusage (at least 0.6) and keeps
  the wall-clock upper bound; `RDOM_CMUT_HALF_CHARGE` with `r6c` is the lower
  bound's red twin.  rusage is in ticks of a rate the guest estimates, so 0.6
  is the margin, not a precision claim.
- **M3.**  `n1`, `n2`, `n4`, `n5`, `n6b`, `n7` and `c20n` need no test driver
  and run on the production GENERIC-NODEBUG kernel.
- **L1.**  `rdc_grace()` returns what the switch in drew (epoch checked) and
  wakes; `rdc_in_chain()` is gone.  **L3.**  rdom.4 restores the veto sentence,
  the comment at `rdom_cpu_depth_below()` states the walk under `rdom_lock`.
  Imprecise rdom.4 sentences (usage of a domain without a quota,
  `throttled_ns` counted at the domain that refused) corrected.
- **Layouts.**  Kubernetes' Linux cgroup layout kubepods / QoS class / pod /
  container is exactly four limited levels, so on Linux nothing is left to
  spare; the 5BSD E5 layout (root, 5bsd-cri, pod, container) uses at most
  three limited levels (root carries none), one level to spare.  E5 sets the
  outer quota first.
- **Hot path.**  `hotpath.sh` compiles the four hooked files from dev and from
  the branch with the same flags and headers: `sched_ule_switch`,
  `sched_ule_clock`, `sched_ule_add`, `mi_switch`, `fork_exit`, `thread_exit`
  have identical instruction streams (immediates and relocations masked, so
  the 80-byte move of the `ts_*` fields does not show); `sched_ule_fork_thread`
  differs by the larger `bzero` of `ts_rdc`.  Not a measurement of speed.

**Evidence of the review-1 round** (tests at e2f05f11348, kernel sources at
9375f5dbc9c; the only later change is test code):

- G6, GENERIC-TEST (WITNESS, INVARIANTS) at 9375f5dbc9c, all rdom suites and
  14 scheduler suites: 311/316, 0 broken, 1 failed (h1, a strict proof of c17t
  under eight hogs after ten clean passes; h1 is lenient since), 4 skipped.
- C3, GENERIC-TEST-NODEBUG, rdom suites, host load 5: 157/160, VM_CLEAN, 0
  failed; h1 ran 20 passes of c5 stop/continue plus c17t under 8 hogs, all
  result 0 (a hang would have been a 600 s timeout).  C2, the same kernel on a
  busy host, was paused by the host for 40 minutes by a full disk (QEMU
  io-error, resumed by `cont`) and its three failures (c13, n4, x10) follow the
  pause; C3 is the clean run.
- B3, real GENERIC-NODEBUG (production) at 9375f5dbc9c: 176/248, VM_CLEAN, 0
  failed, 72 skipped with the tier token; n1, n2, n4, n5, n6b, n7, c20n, n8,
  n9 (nested enforcement, no driver) ran on it.
- The earlier G5 (kernel 48e0cf6d55d) failed r17t, r3b (test text and a mutation
  that was invisible: the switch out returns what the thread holds, so a
  skipped rollback leaks nothing; NO_ROLLBACK now forgets the credit), n4 once
  at host load 54 (phase 4 usage 21 ms against 130; phase numbers are now
  printed; not seen again in G6, C3, B3), c13, x13/x15/x6 (load).
- Red proofs of the new twins: r3b, r6c, r17g, r17t pass in G6/C3 (the mutation
  makes the named check fail); R1 (the E2 kernel) is red for every new nesting
  case.
- Hot path: `evidence/hotpath.txt` in the logs directory, see above.
- Unproven: the cause of the single n4 phase-4 starvation; the speed of the
  nested hooks; the G tier was not rerun in full at the last test commit.

## 00. Rev 3: review 1 fixes (kern/rdom-e2, after tip 649ea443f64)

Review: `reviews/rdom-e2-review-1.md` (NOT READY) and
`rdom-e2-vs-linux-cfs-bandwidth.md`.  Section 0 below stays as rev 2 where it
is not replaced here.

### 00.1 What changed

1. **H1 and M1: the global generation is gone.**  Reproduced first: with a
   pinned spinner under a 20 ms quota of 100 ms and another domain getting and
   losing a quota, plus a process joining it, every 10 ms, the spinner ran
   3654 ms of its own count in 39 periods (quota 780 ms) and was charged 179 ms
   (`c16`, red on a6af75849c9); and a held credit was burnt by the same events
   (`c1c`, red).  Now a thread keeps the group it has.  That pointer is valid
   for as long as the thread is a member of a domain at or below the group's
   domain: moves only deepen (`rdom_move_decide()`), so the old chain is the
   new domain's ancestors and every group on it stays alive, and a domain is
   freed only with no member.  A policy event that can change a thread's
   chain tells only the threads it concerns, under the process lock, to look
   again (`rc_resolved = 0` and the AST): a new quota (`rdc_scan()`, every
   member thread of the domain and below) and a move (`rdom_cpu_moved()`, every
   thread of the moving process, which are held by the single-threading of the
   move).  A deactivation or a free tells nobody: a group with no quota (quota
   `RDOM_CPU_UNLIMITED`) meters nothing, and the cached pointer is still valid.
   The AST pays and returns the credit of the group a thread leaves
   (`rdc_resolve()`); nothing is dropped.  The hooks no longer have a mismatch
   branch.
2. **M2: the park handshake.**  The parker increments `g->parked`, a full
   fence, then reads the budget under the chain lock (undo if it is back); a
   returner publishes the budget (CAS), a full fence, then reads `parked`.  One
   of the two sees the other (store buffering with fences on both sides), on
   x86 and on arm64 and riscv64 where the atomics are relaxed.  `c17` pins the
   early wake with a test-driver draw that has no thread behind it; its red
   twin is the mutation `RDOM_CMUT_NO_RETURN_WAKE`.  The ordering race itself
   is not reproducible on demand: the fix is by argument and the test pins the
   behaviour.
3. **L1:** `rdom_join(2)` repeats the class check under the lock of the commit.
   A jail attach cannot be refused at commit (its credentials are already
   changed): the race stays for attach (unproven, see 00.4).  **L3:** `rdom.4`
   (a stop does not end the park; what a pending signal does; the nesting
   veto), `rdom.h` text, and `rtp_to_pri()` answers `EINVAL` for an invalid
   request before `EPERM` from the gate.  **L5:** a wake left by a switch out
   is told by `fork_exit()` too and is not overwritten (a second one is
   dropped: the boundary wakes it).  **L6:** include order, declarations,
   `bw` not volatile.
4. **Item 5 of the Linux comparison (reclaim while a parked thread is
   suspended).**  Traced.  `thread_single()` suspends a parked thread inside
   `sleepq_wait_sig()`, before `g->parked` is decremented.  The group can only
   be freed by `rdom_cpu_free()` from the reclaim of its domain, and a domain
   is reclaimed only with no member, handle, jail binding or child (`RDOM_REFS`).
   A process that moves leaves its old domain only by going to a descendant of
   it, so the old domain keeps a child reference; it is a member until it is
   reaped, and reaping is after every thread has exited, which is after the
   thread returned from the sleep and decremented `parked`.  So the `KASSERT`
   in `rdc_destroy()` and the post-sleep uses of `g` cannot see a freed or
   busy group; the comment in `ast_rdomcpu()` says so.  Tests: c6 (retire and
   reap with a parked member), `c18` (a jail bound to the limited domain, a
   process attached to it and parked, `jail_remove(2)`: the process dies out of
   the park, nothing is parked, the domain is freed and the hooks stop).  A
   move-out of the last member by `rdom_join` with a parked sibling cannot be
   timed from a test (the joiner is throttled by the same budget, 0.7).

### 00.2 Measured-later items (not redesigned, not measured here)

From the Linux comparison, items 2 and 3.  Exact regimes, for a quiet bhyve
host (the owner's rule: no performance claims from QEMU TCG):

- **Wake-all herd.**  Every boundary and every credit return does `wakeup(g)`
  for the whole group.  Regime: one group with N parked threads, N >= 64, a
  quota of one CPU, 100 ms period; measure CPU time spent in `wakeup()` and
  the context switches per period against N, and how much of the quota the
  woken threads burn before they re-park.  Open question: wake as many as the
  budget serves.
- **Who wins the budget.**  Whoever draws first after a wake takes `chunk`;
  there is no queue.  Regime: M threads of one group on a quota of C CPUs,
  M > C, over at least 100 periods.  `c19` (four spinners, one CPU of quota, 5 s,
  QEMU TCG, 4 vCPUs) is the cheap form: the spinners made 76.6, 74.6, 72.6 and
  68.7 million loops, the smallest 94% of the mean, so none is starved in that
  regime.  What was not measured: more threads than CPUs of quota by a large
  factor, mixed sleeping and spinning threads, and many CPUs.
- **Many-CPU contention and false throttling when `quota < 2 * ncpu * tick`.**
  Two CAS on one cache line per context switch of a limited thread, a chunk of
  `max(tick, quota / (2 ncpu))` reserved per switch in, so with a small quota
  the reservations of short-lived runs fill the pool and throttle the group
  below its quota.  Regime: >= 32 vCPUs (bhyve), a group of >= 32 threads that
  each run a few hundred microseconds between sleeps, quota 10% to 100% of
  one CPU; measure the charged time against the quota, the park count and the
  cycles per switch.  Not measurable under QEMU TCG with 4 vCPUs (what the
  runs here are): not measured.

### 00.3 M3: nested quotas (owner decision: the minimum over the chain)

Owner decision (after review 1): a limited domain's effective quota is the
minimum over itself and its ancestors, as Linux; nesting is no longer `EBUSY`.
**Not landed in this round.**  What stays in the tree is rev 2's behaviour:
one quota per chain, `EBUSY` for nesting both ways, and `rdom.4` says who can
veto whom.  The reasons and the design follow, so the change can be made as one
reviewable series.

Why it is not a small change.  Today a thread has one group, one credit, one
epoch tag, one expiry timer.  The minimum over a chain means a thread draws from
every limited ancestor, so:

1. *State.*  `td_rdomcpu` holds one `{group, credit, epoch}` per limited level:
   an array bounded by a new `RDOM_CPU_NEST_MAX` (4 proposed: container, pod,
   namespace-slice, tenant; a fifth level gets `EBUSY`, stated in `rdom.4`), 3
   words per level, so `td_sched` grows by ~100 bytes and `thread0_storage` with
   it.
2. *Draw.*  All-or-nothing over the levels, innermost first, with rollback of
   the levels drawn when one refuses (a refusal at a level parks the thread on
   that level's channel).  The credit is the least of the chunks.  Each level
   has its own epoch, so a credit is void per level.
3. *Charge and return.*  Per level, the run charged to every level (debt to every
   level, carried per level).  Statistics per group stay per group (`usage` of a
   parent is the sum of its children's, which is what cgroup v2 `cpu.stat` shows).
4. *Park and wake.*  A thread parks on the channel of the level that refused;
   a returning thread wakes the levels it returned to; the boundary of each level
   wakes its own parkers, who re-draw all levels.  The M2 handshake applies per
   level.
5. *Policy events.*  Setting or clearing a quota at any level re-resolves the
   members of its subtree (`rdc_scan()` already does that for a new quota, and the
   rule "a thread's chain can only be deepened by a move" still holds); the class
   scan and the `RT` gate look at the chain, not at one group.  The
   `cpu_below`/`cpu_has` bookkeeping of `rdom_cpu_claim()` is dropped.
6. *Hot path.*  Every switch in and out of a thread under a nest of depth d does d
   CAS pairs on d cache lines: d times the cost M5 already says is unmeasured.
   The depth-1 case must not get slower; this is the measurement the owner's
   quiet bhyve host is for.

Tests for the series, red first on rev 2 (each fails on the unnested code with
`EBUSY` or by running unthrottled): child tighter than parent (the child's quota
binds); parent tighter than child (the parent's binds, the child's threads are
parked by the parent); a parent's throttle parks the threads of every child, and
its boundary releases them; set and clear at either level while spinners run (the
other level keeps binding; the H1 test shape: no thread is unmetered); a move
between levels (into a deeper limited domain tightens, out is impossible, a move
under a parent only); the two-level conservation of `c1b` (`used` equals the
charged time at each level); and the depth bound.

Options, if the owner wants a smaller step first:

- (a) Keep `EBUSY` (rev 2): the administrator sets the quota before delegating a
  domain; documented in `rdom.4`.  No cost.
- (b) The minimum, as above: Linux behaviour; one series of about the size of this
  slice; cost per switch grows with depth.
- (c) The minimum only at configuration time: a child's quota is clamped when set
  to the parent's remaining rate, and a parent's later setting that is tighter
  than a child's quota is refused with `EBUSY` ("the parent may not be set below
  what a child may use").  One group per chain at run time as now; the tightest
  rule is enforced by the setter rather than by the scheduler.  It does not
  express a parent that is tighter in *period-sharing* terms (a shared pod
  budget across children that each may burst to their own limit), which is what
  the Linux semantic gives kubelet's pod-level limit; so it is not (b).

### 00.4 Unproven after this round

- The ordering race of M2 is not reproduced; the fix is by argument and fences.
- A class change racing with a jail attach is not closed.
- Idle-group debt gap (review L2): debt added by a hook does not arm an idle
  group's timer; the next draw arms it with `epoch_start = now`.  Accepted;
  noted in rdom(4).
- Hot-path cost of a limited thread (review M5) is not measured: QEMU TCG on a
  busy host cannot resolve it.

### 00.5 State, evidence, and what is left

Production knob: **left enabled** (`RDOM_CAP_CPU_BANDWIDTH` in `kern.rdom.features`).
H1, M1 and M2 are fixed and green; the review said to enable after that, subject
to M3.  M3 is not landed: with the owner's decision (minimum over the chain) not
implemented, nesting is `EBUSY` (rev 2 behaviour) and the veto is in `rdom.4`.  If
the owner wants the knob gated until M3 lands, it is one line (`rdom_features` in
`kern_rdom.c`).  M3 was judged too large to land safely in this round: see 00.3.

Red first, then green (kernel `kern/rdom-e2-n288590-39344c3ae069` for the fix,
GENERIC-TEST, QEMU TCG, 4 vCPUs):

| Item | Test | Red (a6af75849c9, run R1) | Green (fix, runs G1-G3, C4) |
| --- | --- | --- | --- |
| H1 | c16 | 39 periods of a 20 ms quota: the thread ran 3654 ms by its own count, charged 179 ms | 58 / 54 / 44 periods: ran 426 / 521 / 656 ms, charged 1077 / 1091 / 875 ms (quota x periods: 1160 / 1080 / 880) |
| M1 | c1c | on a6af75849c9 c1c failed at its first check, the H1 symptom (`usage > 100 ms`, time not charged); the M1 check (`used == usage`) was never reached, so M1's red was not shown (rev 4 corrects this row after review 2 M2) | `used` == charged, passes |
| M2 | c17 / r17 | not red on the unfixed kernel (the ordering race cannot be provoked); the early wake is pinned, red twin `NO_RETURN_WAKE` | c17 passes; r17 fails the named condition |
| Item 5 | c18 | (not red: pins) | passes: jail removed with a parked member |
| Item 6 | c19 | (information) | 4 spinners on one CPU of quota: min 94 % / 93 % / 91 % of the mean loops |

Runs at kernel ident `...39344c3ae069` / `...8e50e92e7397` (the tests moved on
by tests-only commits): G1 GENERIC-TEST all rdom suites and 14 scheduler suites,
281/294 with the new cases before the test fixes (c13, c16 and c17 were test
defects, fixed; x13, x15, x6 timed out at a host load of 50, as E1's own runs did);
G2 the rdom suites: 130/138 (c13 old bound, x13, x15 load); G3 rdom_cpu_test on
GENERIC-TEST: 38/39, 1 skipped (the production-tier case), reds all red; C4
GENERIC-TEST-NODEBUG, rdom_cpu_test and rdom_mem_test, final tests: 58/61, 0
failed, 3 skipped (production tier, panic run), VM_CLEAN; B2 GENERIC-NODEBUG
(production), rdom_cpu_test, rdom_test, rdom_mem_test, kinfo_proc_layout_test and
13 scheduler suites: VM_CLEAN, 131/184, 0 failed, 53 skipped with the tier token
`DEFERRED_TEST_KERNEL_TIER` and the panic run.  No paired baseline rerun: the
scheduler paths touched are the same hooks as before (the baselines D and F stand).

M4: both cross builds compile and link from the tree: arm64 `GENERIC` (722 s) and
riscv64 `GENERIC`, `buildkernel` only, no boot (`/usr/obj/5BSD-e2-logs/xk-{arm64,riscv}.log`).
They were built at the fix commit's sources (the later commits are tests, the
manual and nothing in the kernel); the Bazel build was not run.

Test defects found by the runs, fixed: c13's reference (the loop count, one cache
line a thread); c16's lower bound by the kernel's charge; c17's spawn (a child
whose group is out of budget cannot say it is in); c18's wait for the jail to go.

## 0. Rev 2: as built

This section is the truth where it disagrees with sections 1-11.  Those are
kept as rev 1, which is what the owner approved (section 2).

### 0.1 Base

`kern/rdom-e2` in `/usr/obj/5BSD-src-e2`, from dev 5b66ca4c45e.  The task said
dev contains E1 (merge 26e822337f3); it does not (another lane reset dev), so
the branch merges `kern/rdom-e1` (6bb1c1e2fe1) first.  The E2 commits sit on
that merge.  Nothing is pushed or merged.

### 0.2 What changed from rev 1, and why

1. **No wakeup from a scheduler hook.**  rev 1 4.3 woke parked threads from
   `rdc_return()`, which runs at switch-out under the tdq spin lock; wakeup()
   takes the sleepqueue chain lock and then the woken thread's lock (another
   tdq), the wrong order.  The hook now records the group in a per-CPU slot and
   the next thread to switch in on that CPU (mi_switch(), interrupts off, no
   lock) calls wakeup().  The AST path and the expiry timer call it directly.
2. **The park is a sleepqueue sleep, not msleep() on a mutex.**  A lock-free
   waker (the deferred wake above) cannot pair with a mutex; the parker takes
   the sleepqueue chain lock, re-reads the budget under it and then adds
   itself, and every waker calls wakeup() after it changes the budget, so a
   wakeup cannot be lost.  The sleep is `SLEEPQ_INTERRUPTIBLE`.  The rollover
   wakes unconditionally (rev 1 woke only if `parked` was set, which races with
   a parker that has read the old budget and not yet counted itself).
3. **V-1: no AST re-arm.**  rev 1 re-armed `TDA_RDOMCPU` when the park was
   left by a signal; that spins while the signal is pending (the sleep fails
   at once) and a handled signal runs user code with no credit and no timer.
   A thread that leaves the park by a signal, a stop, `thread_single()` or a
   debugger gets one tick of grace instead: no reservation, one expiry timer
   for `g->tick`; its time is debt; the expiry sends it back to the park if
   the group is still out of budget.  `ast_handler()` is re-entered by the
   return path while `td_ast` is non-zero (`doreti_ast`, `fast_syscall_common`
   loop), so a flag set by a hook while the handler runs is not lost.
4. **V-3: the clock is `sbinuptime()`, not `cpu_ticks()`.**  Time is charged in
   nanoseconds rounded up, from one system-wide monotonic clock, so a
   thread's cursor and the period boundary (`epoch_start`) share a base and a
   thread that migrates is never charged from two CPUs' bases.  The cost is a
   timecounter read per charge (limited threads only).  Consequence: charged
   time includes time a virtual CPU is descheduled by the hypervisor, as the
   kernel's own run time does.
5. **Resolution by generation.**  A thread caches its group with the global
   policy generation it read.  Activation, deactivation and a domain move bump
   the generation; a hook that sees a mismatch forgets the cache (no
   dereference) and flags the AST, which resolves under `PROC_LOCK(p)` (the
   lock `rdom_move_commit()` holds), so the domain a group belongs to is
   pinned while it is read.  A thread with no group caches "none" at the
   generation it read.  Cost of the design: a policy change anywhere makes
   every running limited thread forget its credit (it stays counted until the
   boundary: conservative) and the time since its last charge (under-charge up
   to one credit).  A move is handled in `rdom_move_commit()` itself
   (`rdom_cpu_moved()`: the committing thread pays its group, then the
   generation moves), so `sys_rdom_join()` and `do_jail_attach()` are
   unchanged; `rdom_move_prepare()` calls `rdom_cpu_member_ok()`.
6. **No scheduler hook takes the callout lock.**  The callout lock is the
   thread lock of the idle softclock thread (kern_timeout.c), so tdq lock then
   callout lock is an order the kernel also takes the other way.  Debt added at
   switch-out therefore never arms the period timer (rev 1 4.3 allowed it);
   the next draw does.  A group can only be idle with a charge pending if a
   thread ran a whole period past its credit.  The expiry timer is armed from
   `mi_switch()` after the cpu_switch and from the AST, never from inside
   `sched_ule_switch()`.
7. **Hook placement.**  The switch-in hook is in `mi_switch()` before
   `spinlock_exit()`, not after (rev 1 4.5): after it the thread can be
   preempted between the switch and the hook and charge a stale cursor.
8. **Class gate.**  `rdom_cpu_class_ok()` is called by `rtp_to_pri()`,
   `thread_create()` (`thr_new(2)` with a policy; the second call is made under
   the process lock) and, through `rtp_to_pri()`, by `ksched_setscheduler()`,
   which used to ignore its result (it now returns it: the only new
   behaviour for a thread outside a limited domain is none).  The gate and the
   class scan of `rdom_cpu_set()` are both under the process lock, which
   orders them (rev 1 6.4 had a flag/thread-lock Dekker).  `rdom_move_prepare()`
   refuses (`EPERM`) a process with a non-timeshare thread when the target's
   chain has a quota.  A class change that races with the commit of a move is
   not closed (the thread is then charged and parked like any other: this
   implementation enforces the quota on every class; the gate is the D-E2-1
   policy, not the enforcement's precondition).
9. **State.**  `td_sched` carries `struct td_rdomcpu` as its first member
   (`td_rdomcpu(td)`); `thread0_storage` grew from 10 to 12 words.  `struct
   rdom` carries `cpu` (the group, kept until the domain is reclaimed), `cpu_has`
   (the quota is in force) and `cpu_below` (descendants that carry one), all
   under `rdom_lock`; nesting is `EBUSY` from the claim.  Root is `EINVAL`.
10. **Interface.**  `rdom_policy.reserved[2]` became `value2` and
    `reserved[1]` (the size is unchanged).  `rdom_state` is 256 bytes, so the
    numbers of `RDOM_INFO` and `RDOM_NEXT` changed: E0 and E1 test programs
    must be rebuilt, and the three assertions that pinned "no feature bit"
    (`rdom_test:policy_rejected`, `rdom_test:reclaim_counts` and
    `rdom_mem_test:m11_production_kernel`, which also pinned `capabilities`)
    now expect `RDOM_CAP_CPU_BANDWIDTH`, and `policy_rejected` expects `EINVAL`
    for the 1 ns quota its helper sends (it was `EOPNOTSUPP`).  `RDOM_CAP_CPU_BANDWIDTH` and `kern.rdom.features`
    are on in the same change that wires the enforcement.
11. **Overdraw statistic.**  `cpu_overdraw_max_ns` is the largest `used -
    quota` seen at a boundary: charged debt, which under-reports by the
    reservations that were outstanding (they are void).  The independent
    check is `cpu_usage_ns` against the processes' rusage.
12. `sched_is_ule()` (`sched_shim.c`): the knob is `EOPNOTSUPP` unless the ULE
    instance was selected.  A test switch reaches that refusal on a ULE kernel.
13. **The park does not sleep with a signal or a stop pending.**  `ast_handler()`
    clears `td_ast` before it runs the handlers and a sleep decides what is
    pending from `td_ast` (`sleepq_check_ast_sc_locked()`), so a signal or a
    suspension that was in the pass's own snapshot is invisible to a thread
    that sleeps in a handler: it would sleep to the next boundary.  The handler
    gets the snapshot (its `tda` argument); when it holds `TDA_SIG` or
    `TDA_SUSPEND` it re-flags itself and returns, the pass runs those handlers
    (they follow it in the enum), and the pass after parks.  Argued from the
    sleep queue code, not shown by a red twin: `exit1()` and `thread_single()`
    abort every interruptible sleep, so the kill cases cannot tell the guard
    from its absence, and a pinned signal arriving at exactly the right moment
    is not constructible without a timing hook (unproven, section 0.7).  It
    was found while chasing a join case that failed for another reason: the
    joiner is a thread of the group, throttled by the same budget (a 1 ms
    quota goes to whichever thread wakes first), so a join of a parked process
    from inside the group cannot be timed; that case was dropped.
14. **A stop does not end the park.**  A parked thread that is stopped
    (`SIGSTOP`) and continued goes on asleep: the stop is taken in the sleep,
    as for any interruptible sleep.  rev 1 expected a re-park after a continue;
    the case now forces a boundary after the continue and sees the thread run
    and park again.
15. **The test events.**  `debug.rdom.cpu_parks` counts threads that went to
    sleep in the park: the switch-out hook sees the thread's `rc_parking` flag
    and the next switch in on that CPU adds and calls wakeup(); the waiter
    (`cpu_parks_wait`) pairs with that on the sleep queue lock.  (A first
    version took a mutex under the sleep queue lock and panicked WITNESS.)
16. **The period timer can be held.**  `debug.rdom.cpu_period_hold` makes the
    period timer fire and do nothing, so the park cases (kill, stop, attach)
    are not overtaken by a natural boundary on a loaded host and the deaf-park
    red is a process that does not exit.  The cases drop every quota before
    they reap, which wakes anything a red case left asleep.
17. **Reference clocks of the tests.**  rusage is kept in cpu ticks, whose rate
    the guest estimates; under emulation on a loaded host it differed from the
    clock by 40%, so no case compares the charge with rusage.  The charge is
    compared with the guest clock (c1w, c13) and with the kernel's own debt
    (c1), and probes outside every domain measure the longest stop the host
    gave the guest while c0 and c12 ran (the bound includes twice that).

### 0.3 V-1 .. V-7

- V-1: resolved by 0.2 item 3.
- V-2: `thread_lock(td)` in the direct callout is the same lock
  `sched_ule_clock()` takes from the clock interrupt on the running thread; it
  runs with interrupts off and nothing it calls recurses (`ast_sched_locked()`
  is one atomic).
- V-3: 0.2 item 4.
- V-4: `callout_reset_sbt_on(C_DIRECT_EXEC)` takes the CPU's callout spin lock
  and no sleepable lock; allowed with interrupts off and no tdq lock held; it
  is what the AST, `mi_switch()` and the handler itself (a re-arm of the
  running callout is handled by `callout_reset_sbt_on()`) do.
- V-5: `used` is 40 bits, the quota at most 2^39, a CTASSERT keeps debt headroom
  equal to the largest quota and `rdc_add_debt()` saturates.  The epoch tag is
  24 bits: a credit never lives across 16 million boundaries (a period is at
  least 1 ms, a credit is returned at every switch-out and ends with its timer).
- V-6: the expiry timer sets an AST and nothing else; it neither preempts nor
  touches `tdq_owepreempt`; `sched_ule_clock()` and the run queue code are
  unchanged.
- V-7: the move hook runs inside `rdom_move_commit()` under `PROC_LOCK(p)` and
  takes no lock but the spin state of the committing thread; the resolution
  takes `PROC_LOCK(p)` in the AST with no lock held.

### 0.4 Handoff as built

`sys/sys/rdom.h`, `sys/sys/rdom_faultinj.h`, `sys/sys/proc.h` (`TDA_RDOMCPU`,
`t0st_sched[12]`), `sys/sys/sched.h` (`sched_is_ule()`), `sys/kern/kern_rdom_cpu.c`
(new; `sys/conf/files`), `sys/kern/kern_rdom.c`, `sys/kern/kern_rdom_faultinj.c`,
`sys/kern/sched_ule.c`, `sys/kern/sched_shim.c`, `sys/kern/kern_synch.c`,
`sys/kern/kern_fork.c`, `sys/kern/kern_thread.c`, `sys/kern/kern_resource.c`,
`sys/kern/kern_thr.c`, `sys/kern/ksched.c`, `sys/conf/test-options` (the row of
`RDOM_FAULT_INJECTION`: five `debug.rdom.cpu_*` sysctls), `share/man/man4/rdom.4`,
`lib/libsys/{rtprio,sched_setscheduler,rdom_join}.2`,
`tests/sys/kern/{rdom_cpu_test.c,Makefile,rdom_test.c,rdom_mem_test.c}`, Bazel
(`sys/kern/BUILD.bazel`, `tools/build/bazel/{amd64,arm64}_generic_kernel_inputs.bzl`).
`usr.sbin/bsd-build`: no change (it reads the test-option ledger and
`check-test-kernel.sh`; the ledger row is the change).

### 0.5 Tests as built (`tests/sys/kern/rdom_cpu_test.c`, 34 cases)

Every case keeps the design id.  Reds turn one check off with
`debug.rdom.cpu_mutate` and must fail at the condition they name (`red_case()`
checks the text of the failed condition).  CPU time is read from the kernel's
own numbers and from the guest clock; rusage is not used (0.2 item 17).

| Case | Checks | Red |
| --- | --- | --- |
| c0 | the quota is enforced on any kernel (30 periods of a 20 ms quota, usage, throttle numbers, feature bit) | |
| c1 | 4 spinners, half a CPU of quota, 50 periods: usage <= (n+1)q + (ncpu-1) chunk + the kernel's overdraw + 20 ms, and >= nq/2 | |
| c1w / r1 | one pinned, unthrottled thread is charged the time it ran by the guest clock (<= 1.05 wall + 50 ms, >= 0.8 wall) | double charge: 2.0 x |
| c1b | one stopped thread: epoch `used` == charged usage (credit returned at switch out) | |
| c2 / r2 | spinner parks once per period: 4 parks, `nr_periods + 1 >= parks`, throttle numbers | no wake at rollover: the second park never comes |
| c3 / r3 | a credit across a forced boundary is void: used after >= the time since the boundary (expiry held) | honor stale credit: used 0 |
| c4 / r4 | quota lowered under what a thread used: debt, repaid one quota per forced boundary, to 0, exactly | forgive debt |
| c5 kill / r5 | SIGKILL of a parked process with the boundary held: it goes, no boundary came | deaf park: it does not go |
| c5 stop, ptrace, two-thread kill | the park survives a stop (a forced boundary lets it run and park again); PT_ATTACH; SIGKILL with one thread parked and one asleep in a read | |
| c6 clear / r6 | clearing the quota wakes the parked: the thread runs | clear without wake |
| c6 retire | retire + reap with a parked member; the reclaimed domain stops the hooks | |
| c7 | neighbour outside the domain: 7 pairs of 300 ms (the 4 limited spinners stopped, then running and throttled); median progress ratio >= 0.85 | |
| c8 | no policy: the switches run no hook; a quota elsewhere: hooks run, charge nobody outside it; cleared: hooks stop | |
| c9 | lowering below usage allowed; raising releases the parked in the same period; one budget, not two; a shorter period moves the boundary; same pair a no-op | |
| c10 gate / r10 | RT, idle, FIFO give EPERM in a limited chain, allowed when cleared (any kernel) | no class gate |
| c10 policy | ranges, burst, other knobs, nesting both ways, root, RT member EBUSY (any kernel) | |
| c10 join | an RT process does not `rdom_join` a limited chain (any kernel) | |
| c10 not ule | `EOPNOTSUPP` (switch) | |
| c11 | 12 workers (fork, sleep, yield, join) in 4 groups; 300 flips of quota, clears and forced boundaries; nobody left parked; debt drains to 0 | |
| c12 | quotas 1, 10, 50 ms of 100 ms, 100 periods each: usage, overdraw max, bound | |
| c13 / r13 | 4 migrating threads, never throttled: charged <= 4 CPUs of the guest clock + slack and >= 2 wall | double charge: 5 x |
| c14 | a kernel without the option has none of the hooks | |
| c15 | the cost of a context switch, reported (no bound) | |

The 8 reds: r1, r2, r3, r4, r5, r6, r10, r13.

### 0.6 Evidence, at tip a6af75849c9 (the later commit 649ea443f64 is rdom.4 only)

Kernels built from a clean tree: `GENERIC-TEST` (INVARIANTS and WITNESS),
`GENERIC-NODEBUG`, `GENERIC-TEST-NODEBUG`, each at ident
`kern/rdom-e2-n288587-a6af75849c98`; guests are QEMU TCG, 4 vCPUs, plane on,
one at a time, direct (no fair queue).  Serial logs and verdicts:
`/usr/obj/5BSD-e2-run-{A3,B,C,D,F}/` (A3 GENERIC-TEST, B GENERIC-NODEBUG, C
GENERIC-TEST-NODEBUG, D and F the E1 kernels, GENERIC-TEST and
GENERIC-NODEBUG, as the unmerged baseline).

| Run | Kernel | Suites | Verdict |
| --- | --- | --- | --- |
| A3 | GENERIC-TEST | rdom_cpu_test, rdom_mem_test, rdom_test, rdom_member_test, kinfo_proc_layout_test, 14 scheduler-sensitive suites incl. ptrace_test | VM_CLEAN, 284/288 passed, 0 failed, 0 broken, 4 skipped (c14, m11, m5c: production-kernel tier; m12 ends the guest by design) |
| B | GENERIC-NODEBUG | rdom_cpu_test, rdom_test, rdom_mem_test, kinfo_proc_layout_test, 13 scheduler suites | VM_CLEAN, 131/178 passed, 0 failed, 47 skipped with DEFERRED_TEST_KERNEL_TIER (the cases that need the test driver) and the m12 panic run |
| C | GENERIC-TEST-NODEBUG | rdom_cpu_test, rdom_mem_test | VM_CLEAN, 52/55 passed, 3 skipped (production tier, panic run); `m5c_production_misuse_path` passes |
| D | E1 GENERIC-TEST (6bb1c1e2fe1) | the scheduler suites, c15 | 156/157 passed, 1 broken (`lib/libthr/cond_test:cond_timedwait_race` timed out) |
| F | E1 GENERIC-NODEBUG (bb3f17f8e5a) | 13 scheduler suites, c15 | VM_CLEAN, 89/89 |

Paired scheduler suites: in A3 all 157 of them pass, including
`cond_timedwait_race` (broken on the baseline run D: a load-sensitive case,
not a branch difference); no case that passes on the baseline fails on the
branch.

Numbers the cases report (A3 unless noted):

- c0: 30 periods of a 20 ms quota charged 620.1 ms (600.2 ms on GENERIC-NODEBUG
  in B), overdraw max 2.0 ms (0.7 ms).
- c1: 50 periods, half a CPU of quota, four spinners: 2525.4 ms charged for
  2500 ms of quota; overdraw max 2.1 ms (C: 2505.4 ms, 2.9 ms).
- c1w: ran 1505.9 ms by the clock, charged 1505.0 ms; with the double charge on
  3013.2 ms.  c13: 4 migrating threads, 4.02 s: charged 9.51 s; double charge
  20.84 s.
- c3: 38.4 ms charged after the boundary; with the stale credit honored, 0.
- c7: median 972 per mille (7 pairs 895 .. 1222).
- c8: 170,724 context switches with no policy; the hook count did not move.
- c9: 400.1 ms used of a 400 ms quota after the raise, first park at 300.3 ms.
- c12 (100 periods of 100 ms each): quota 1 ms: mean 1.0112 ms a period, overdraw
  max 11.5 ms; 10 ms: 10.0039 ms, 1.6 ms; 50 ms: 49.77 ms, 7.7 ms.  C
  (NODEBUG, test kernel): 1.0115 / 10.0018 / 50.0031 ms; 2.0 / 0.4 / 0.4 ms.
  The measured bound `B` of rdom(4) is quoted from these.
- Earlier runs of the same cases on a host at a load of 40 to 50 saw the
  guest stopped for 0.1 to 0.5 s (c1 overdraw 88, 196, 470 ms in three runs):
  charged as run time and carried, as designed; the cases now size their
  bounds with probes that measure the stops (0.2 item 17).

Scheduler hot path with no quota (`GENERIC-NODEBUG`, objdump of the kernel
against the E1 build): `sched_ule_switch` +9 instructions, `mi_switch` +5,
`fork_exit` +5, `thread_exit` +5, each a single `cmpl $0, rdom_cpu_nactive(%rip)`
and an untaken `jne` to a call placed out of line; nothing else on the path.
The TCG context-switch benchmark (c15) could not resolve a difference: the
medians of 9 runs of a pipe round trip were 169 µs (branch, no quota), 147 µs
(quota elsewhere) and 180 µs (inside a quota that never throttles) on B and
421 µs on the baseline F, with min-to-max spreads of 3x within one run; the
host load, not the kernel, moves them.  No claim is made beyond the
instruction count.

### 0.7 Unproven or deliberately not done

- Builds: amd64 only (GENERIC-TEST, GENERIC-NODEBUG, GENERIC-TEST-NODEBUG, all
  clean ident).  arm64 and riscv64 were not compiled (the code uses only
  `atomic_*_64`, `sbinuptime()` and callouts, but nothing is claimed); the
  Bazel entries were edited in the same way as `kern_rdom.c`'s and not built.
- The cost of the hooks with a quota (a CAS per switch in and out, one
  `sbinuptime()` read, one callout reset per switch in) is not measured: see 0.6.
- Jail removal with parked members, and the 1000-period distribution of C12
  (100 periods per quota are run): not built.
- A join of a parked process by one of its own threads cannot be timed (the
  joiner is throttled by the same budget); `thread_single()` of a parked
  thread is covered by the kill and the PT_ATTACH cases only.
- The AST-snapshot guard of the park (0.2 item 13) has no red twin.
- A class change that races with the commit of a move into a limited chain is
  not closed (0.2 item 8); the thread is charged and parked like any other.
- Debt added by a scheduler hook does not arm an idle group's timer (0.2 item 6).
- Policy changes elsewhere make every running limited thread forget its credit
  and the time since its last charge (0.2 item 5).
- `rdom_test`/`rdom_member_test`/`rdom_mem_test` programs are rebuilt against
  the new header by the host compiler as the E1 lane did; `rdom_paths_test`,
  `rdom_linux_*` and `dq_jail_test` were not part of the final runs (the first
  two are slow on this host, `fork_exit_wait_loop_leaks_nothing` timed out
  after 1800 s in E1's own runs; `dq_jail_test` fails without DTrace preload
  here and timed out in E1's runs).  `rdom_member_test:x13_stress` and `x15`
  timed out once in an earlier run at a load of 40 (as E1's run post3 did) and
  passed in A3.
- No self-review claim: written and run by the implementing session.

## 1. Contract

A domain with a CPU bandwidth policy `(quota, period)` bounds the CPU time its
timeshare threads (all members, all threads, all CPUs, descendant domains
included) consume per period: over any N consecutive periods the group's
charged usage is at most `N * quota + B`, where `B` is the overshoot bound of
section 7, stated per kernel, measured and reported, not assumed.  Unconstrained
processes (not in a domain with a quota) see no change in behaviour, no new
lock and no new atomic on any scheduler path (section 8).  Nothing here claims
Linux `cpu.max` equivalence beyond what the tests measure.

Out of scope: weight (E3), hierarchical quotas, burst, RT and idle classes,
`cpu.max.burst`, CPU hotplug beyond not crashing, non-ULE schedulers (4BSD is
rejected: the policy knob returns `EOPNOTSUPP` unless the ULE instance is
selected).

## 2. Decisions taken (owner may overrule)

D-E2-1  First scheduling class: ULE timeshare (`PRI_TIMESHARE`) only.  A quota
applies to a process's timeshare threads.  Escape routes are closed, not
tolerated: a thread of a process whose domain chain has a quota cannot move to
the realtime or idle class (`rtp_to_pri()` fails `EPERM`, covering
`rtprio(2)`, `rtprio_thread(2)`, `sched_setscheduler(2)` and the Linux and
pthread forms that reach it), and setting a quota fails `EBUSY` while any
member thread is not timeshare (section 6.4).  `P_SYSTEM`/`P_KPROC` processes
are never charged or parked (the RACCT rule).

D-E2-2  One quota per chain.  A domain may carry a quota only if no ancestor and
no descendant carries one (`EBUSY` otherwise); a thread is charged to the single
quota domain on its chain (its own domain or the nearest ancestor with one).
Pod and container quotas at the same time need the hierarchical form shared
with weights (E3); kubelet's pod-level limit is the sum of its containers'
limits, so the container-level quota alone bounds the pod, and the pod-level
write is a no-op for the runtime (E5 decides how it is reported).

D-E2-3  Throttle at return to user mode, never in the scheduler.  A group that is
out of budget parks its threads in an AST handler (the RACCT shape,
`TDA_RDOMCPU`, section 5), not in `sched_ule_switch()`.  A thread parked in
the kernel could hold a vnode or other lock for a whole period (the priority
inversion Linux CFS bandwidth had until it moved to throttle-at-user-return);
at the AST no kernel lock is held (the AST asserts it).  Kernel time spent
before the return to user mode is charged and may overdraw the budget: this is
the "debt" of section 4 and the largest term of `B`.

D-E2-4  Precise expiry by a per-CPU one-shot direct callout, not by the tick.
The statistics clock (`sched_ule_clock`, stathz about 127 Hz) would give an
overshoot of one stat tick per CPU, which is the whole quota of a 10 m CPU
(1 ms per 100 ms) many times over.  Each limited thread arms a per-CPU
callout for the end of its credit (section 4.3).  Both callouts are justified in
section 4.5.

D-E2-5  Debt carries over.  CPU time consumed beyond the budget (kernel time to
the next return to user mode, timer latency) is subtracted from the next
period's budget, never forgiven; unused budget is not banked (no burst).
Long-run average usage equals the quota exactly; only the per-period
distribution exceeds it, by at most `B`.

D-E2-6  Periods are lazy and per group, not on a global grid.  A group with no
activity has no timer.  A period starts at the first charge after idleness (or
at the previous boundary while the group stays active) and a group that was
idle gets a full fresh budget, which is also what cgroup v2 does.

D-E2-7  Units: nanoseconds, `uint64_t`; `RDOM_CPU_UNLIMITED` is `UINT64_MAX`.
Period `1 ms .. 1 s` and quota `1 ms .. 2^39 ns` (about 550 s; the packed
counter of section 4.1), the Linux v2 ranges, in the ABI; a quota at or above
`period * ncpus` is accepted and never throttles.  `burst` is not accepted.

## 3. Interface

`RDOM_KNOB_CPU_BANDWIDTH` in `RDOM_POLICY` (`CAP_RDOM_CONFIGURE`, no new
privilege): `value` is the quota and `value2` (taken from `reserved[0]`; the
structure size does not change) the period, both nanoseconds; `value =
RDOM_CPU_UNLIMITED` clears the quota (then `value2` must be 0).  Errors:
`EINVAL` (range, nonzero `value2` with unlimited), `EBUSY` (nested quota,
non-timeshare member, section 6.4), `EOPNOTSUPP` (ULE not selected), the
descriptor errors of E0a.  Setting the same pair again is a no-op success.
`RDOM_CAP_CPU_BANDWIDTH` in `rdom_state.capabilities` and `kern.rdom.features`
turns on in the commit that wires the enforcement and not before.

`struct rdom_state` gains (append; no version bump pre-1.0):
`cpu_quota`, `cpu_period` (the policy; both `UNLIMITED`/0 if none),
`cpu_usage_ns` (all charged time), `cpu_nr_periods`, `cpu_nr_throttled`
(periods that ended with a parked thread or a debt), `cpu_throttled_ns` (sum
over parked threads of their time parked), `cpu_overdraw_max_ns` (largest
per-period excess so far: the measured `B`).  These map to cgroup v2
`cpu.stat` (`usage_usec`, `nr_periods`, `nr_throttled`, `throttled_usec`) for
the E5 runtime.

OCI/CRI mapping (E5, stated here because it fixes the ABI units): the
runtime-spec `linux.resources.cpu.quota` (int64 microseconds per period; `<= 0`
means none) and `period` (uint64 microseconds; 0 with a quota means the Linux
default, 100000) become `value = quota * 1000`, `value2 = period * 1000`
exactly, no rounding; kubelet's `quota = milliCPU * period / 1000` is already
integral microseconds.  `burst` nonzero, `shares` and `cpus`-weight remain
`EOPNOTSUPP`/rejected by the runtime until E3.

## 4. The budget protocol

### 4.1 State (in `struct rdom_cpu`, allocated at first configuration, one
per quota domain, freed with the domain)

```
_Atomic uint64_t bw;       /* epoch:24 | used:40  (used = spent + reserved) */
uint64_t quota, period;    /* policy snapshot; changed under lock only      */
sbintime_t epoch_start;    /* of the current epoch; under lock, read atomic  */
struct callout period_co;  /* the period boundary; callout_init_mtx(lock)    */
struct mtx lock;           /* slow path only: policy, rollover, park list    */
u_int parked;              /* threads sleeping in the AST handler, under lock*/
bool timer_armed;          /* under lock                                      */
stats (atomic u64): usage, nr_periods, nr_throttled, throttled_ns, overdraw_max
```

`bw` packs the epoch tag and the budget used in this epoch in one word so a
reservation checks and charges against exactly one epoch with one
compare-and-set (`used` 40 bits: the quota bound above; `epoch` 24 bits: 16 M
periods, an epoch tag held across that many boundaries is impossible because a
credit lives at most one chunk of CPU time and its expiry callout fires, or the
thread is parked, long before).  `used >= quota` is "throttled".

### 4.2 A thread's credit (in `struct td_sched`, `ts_rdc` pointer + fields)

`ts_rdc` (the group, or NULL), `ts_rdc_gen` (the global policy generation it
was resolved at), `ts_credit` (ns it may still run without asking), `ts_epoch`
(the epoch the credit was drawn in), `ts_t0` (`cpu_ticks()` cursor of its last
charge).  This is a separate cursor, not `PCPU(switchtime)`: `mi_switch()`,
`statclock` and `rufetch` all advance that one, and reusing it would charge
twice (the addendum's warning).

### 4.3 Operations (all lock free, all on the running thread)

`rdc_acquire(td)`: take a chunk.  `chunk = max(tick_ns, quota / (2 * mp_ncpus))`, limited by `quota - used`: a CPU holds at most half the quota divided by the CPU count, so for quotas of at least `2 * mp_ncpus * tick_ns` at least half the quota stays in the pool however many CPUs hold credit; `tick_ns` (one stat tick) is the least useful granule, and for a smaller quota the first CPU may take all of it (the pool then reads as used, other CPUs wait for the return, and `B` loses its `chunk * (n_running - 1)` term because there is nothing more to hold).

```
w = load(bw)
loop:
    e = epoch(w); u = used(w)
    if u >= quota: return THROTTLED
    c = min(chunk, quota - u)
    if fcmpset(&bw, &w, pack(e, u + c)): ts_credit = c; ts_epoch = e; break
```

`rdc_charge(td, now)`: `ran = now - ts_t0; ts_t0 = now`.  If `ts_epoch ==
epoch(bw)` and `ran <= ts_credit`: `ts_credit -= ran` (already counted in
`used`).  Else the excess `d = ran - ts_credit` is debt: `used += d` (an
unconditional add, it may pass the quota: this is the overdraft) and the credit
is 0.  If the epoch moved, the credit is void (its reservation was
discarded by the rollover) and the time run since the new epoch began,
`min(ran, now - epoch_start)`, is charged as debt to the new epoch.  The
`usage` statistic gets `ran` either way.

`rdc_return(td)`: at switch-out or exit, after a charge: `u = ts_credit`; if the
epoch is unchanged, `used -= u` (CAS; `used >= u` asserted), else drop it.  If that
leaves `used < quota` and `parked` (an atomic load, written under the lock) is
nonzero, `wakeup(rdc)`: a thread parked only because other CPUs held the
budget as credit (small quotas, above) runs as soon as the credit comes back,
not at the boundary.

Conservation (the test M-C1 invariant): in an epoch,
`used = spent + reserved_outstanding`, `reserved_outstanding <= n_running *
chunk` (at most `quota / 2` for quotas of at least `2 * mp_ncpus * tick_ns`), a reservation never makes `used > quota`, and the only
way `used` passes the quota is debt.  At rollover `used' = max(0, used - quota)`
(debt carried); reservations of the old epoch are void and cost the new epoch
nothing; when a group is throttled it holds no credit (parked threads return it
first), so the carry is exact then.

### 4.4 Period rollover and refill (`period_co`, a callout on the group's
mutex, softclock context)

Armed (section 4.5) for `epoch_start + period`.  On firing, under `lock`:
`nr_periods++`; `w -> pack(epoch + 1, max(0, used - quota))` by CAS loop;
`epoch_start = now_boundary` (the boundary, not the late `now`, so lateness
cannot erase debt: the period grid stays aligned while the group is active);
if the group was throttled or has debt, `nr_throttled++`; `wakeup(rdc)` for the
parked threads if `used < quota`; re-arm if `parked > 0` or the epoch that
ended had any `used`; otherwise `timer_armed = false` (idle: no timer).
A group whose debt exceeds a whole quota stays throttled into the next epoch and
the callout re-arms (parked > 0).

### 4.5 Callouts: why they are needed and how few there are

1. `period_co`: one per active group, armed only while the group has charged
   since its last boundary or has parked threads.  It is the only event that
   can end a throttle: nothing else happens at a period boundary, so a
   parked thread cannot wake itself; any polling alternative (a periodic
   sweep over groups, as racctd does) is exactly what the rule forbids.  It
   is a one-shot per period per active group, not a sweep.
2. A per-CPU `expiry` callout (`DPCPU`, `C_DIRECT_EXEC | C_ABSOLUTE`), armed at
   switch-in of a limited thread for `now + ts_credit` and re-armed when the
   handler draws a new chunk.  The handler (hard interrupt context, no sleep)
   validates `curthread == armed thread && token == per-CPU generation` (a stale
   timer after the thread switched out does nothing; the generation increments
   at every limited switch-out, so no `callout_stop` is needed while a tdq lock
   is held), charges, tries `rdc_acquire`; on success re-arms; on `THROTTLED`
   does `thread_lock(td); ast_sched_locked(td, TDA_RDOMCPU); thread_unlock(td)`
   and, because the thread may be in user mode, nothing more is needed: the
   timer interrupt itself returns through the AST check on the same CPU
   (`ast_sched_locked` plus the interrupt return path), so no IPI is required
   for the local case.  Arming is in the new thread's own context, after
   `spinlock_exit()` in `mi_switch()` and in `sched_ule_fork_exit()` (a small
   `rdom_cpu_switchin(td)` hook in each), never with a tdq lock held, so the
   order tdq lock -> callout lock never exists.
Idle limited threads cost nothing (no timer while they sleep).  Remote members
other than the one that exhausts the budget notice at their own expiry timer
(at most one chunk later: bounded by `quota / 2n` of CPU time each); no
remote IPI machinery is added (D-E2-4 names the cost: the overshoot bound
carries a `chunk` term per other running CPU).

## 5. Parking

`TDA_RDOMCPU` is a new AST (`proc.h`, before `TDA_SIG`, like `TDA_RACCT`),
registered with `ASTR_ASTF_REQUIRED`.  `ast_rdomcpu(td)`:

```
loop:
    rdc_charge(td); rdc_return(td)            # no credit held while parked
    if rdc_acquire(td) == OK: arm expiry; return
    # throttled
    mtx_lock(&rdc->lock); if (!timer_armed) arm period_co (group went idle -> active)
    rdc->parked++; t1 = now
    error = msleep(rdc, &rdc->lock, PUSER | PCATCH, "rdomcpu", 0)
    rdc->parked--; throttled_ns += now - t1; mtx_unlock
    if error != 0 (a signal wake):
        if (thread must exit or suspend: P_WEXIT/P_SINGLE_EXIT/TDF_NEEDSUSPCHK
            or SIGKILL pending): ast_sched(td, TDA_RDOMCPU) so it re-parks once it has
            run its exit or suspension; return
        else continue          # a handled signal does not unpark a throttled thread
```

Why `PCATCH` where RACCT's park is not interruptible: `thread_single()`
(used by `rdom_join(2)`, jail attach, exec, exit) aborts interruptible sleeps,
and a throttled process that is being killed, traced or attached must not wait
a period for them.  On a fatal or suspending condition the handler returns
without parking, the thread proceeds to exit or to the suspension AST
(registered after it), and re-arms its own AST so it parks again afterwards if
still over budget (`ast_handler` re-enters while `td_ast` is non-zero).  This
interplay with `ast_suspend` and `ast_sig` ordering is verification item V-1.

No kernel lock is held at AST time (asserted by `ast_handler`), so a parked
thread blocks nobody; it holds no credit, no `tdq` entry (it is asleep, so ULE
sees an ordinary sleeping thread and its load accounting is untouched: the
"scheduler-owned parked state exactly once" of the plan is the existing
sleepqueue state, with the group's `parked` count and `wakeup()` as the exactly-once
edge pair).  Wakeup is a wakeup of the whole group; threads that find the budget
used again re-park; the order is the sleepqueue's, so no group member starves
another forever (priority order, then FIFO).

Threads of the group discover exhaustion at their own events (expiry
callout, switch-in check, switch-out charge), never by enumeration: a group has
no list of its threads and none is added.  A thread switched in while its group
is throttled (it was runnable when the budget ran out) gets `TDA_RDOMCPU` set by
`rdom_cpu_switchin()` after it starts running; it runs only until it
reaches the AST (kernel code, typically a few microseconds; charged as debt).

## 6. Lifetime, membership and every exit path

6.1 Object and reference.  `struct rdom_cpu` is created (M_WAITOK) by the first
bandwidth policy on a domain, pointed to from `struct rdom` (`rd->cpu`,
store-release), and freed only when the domain is reclaimed.  A thread holds
no reference of its own: it caches `ts_rdc` only while its process is a member
(`p_rdom` pins the domain, which owns the object), so "set unlimited" just
marks `quota = UNLIMITED` and bumps the global policy generation; the object is
not freed, so there is no use after free to guard.  Reclaim (members 0, no
tokens or threads) runs in `rdom_free_list()` after `rdom_lock` is dropped:
`callout_drain(&period_co)`, assert `parked == 0`, free.  An armed `expiry`
callout cannot outlive its thread's membership (it is invalidated at switch-out
and its handler validates `curthread`), and a thread exiting cancels via the
generation bump in `rdom_cpu_thread_exit()`.

6.2 Fork and thread creation.  A new thread starts with `ts_rdc = NULL,
ts_credit = 0` (zeroed by `sched_ule_fork_thread`), resolves its group at its
first `rdom_cpu_switchin()` and so is charged from its first run.  A child
process joins its parent's domain at fork (E0b); a fork bomb inside a limited
group is bounded by the group quota, not by new accounting state.

6.3 Domain moves.  `rdom_join(2)` and jail attach deepen a process's domain
(E0b `rdom_move_commit`): the committing thread (the only one running, the
others are held by `thread_single` or the debugger's stop) calls
`rdom_cpu_resettle(td)` after the commit: charge, return credit, `ts_rdc =
NULL` (resolved again at the next switch-in).  Threads that were switched out
returned their credit then.

6.4 Setting a policy (`rdom_cpu_set(rd, quota, period)`, `rdom_lock` not held;
the group lock is): validates; checks nesting (`EBUSY`); to close the class
escape races, sets `rd->cpu_active` first, then scans `allproc` (shared) for
member processes (`p_rdom` at or below `rd`) and every thread's class under
its thread lock; a non-timeshare thread makes it clear `cpu_active` and return
`EBUSY`.  Class changes read `cpu_active` after taking the thread lock, so a
class change either sees the flag (`EPERM`) or was seen by the scan (the
Dekker argument of E1).  Then, under `lock`: install `quota`, `period`
(see 6.5), bump the global policy generation (an atomic increment that tells
threads to re-resolve `ts_rdc` at their next switch-in), arm `period_co` if the
group is active.

6.5 Update in the middle of a period.  The new quota applies to the current
period retroactively: `used` (what was already consumed) is kept and compared
with the new quota, so a lowered quota may throttle at once and a raised one
releases parked threads (`wakeup`); the group never holds the old and the new
full budget together.  A new `period` moves the current boundary to
`epoch_start + period'` (if that is already past, the group rolls at once, with
the usual debt carry).  An unchanged pair is a no-op.  Clearing the quota
(`UNLIMITED`): `wakeup(rdc)` all parked threads, clear `cpu_active`, bump the
generation.

6.6 Exit paths.  (a) Thread exit while holding credit: `thread_exit()` calls
`rdom_cpu_thread_exit(td)` (charge, return credit, invalidate the expiry
generation) before `sched_throw()`, which switches away without `mi_switch()`
(so the normal switch-out hook does not run).  (b) Process exit with parked
threads: `thread_single(SINGLE_EXIT)` aborts the interruptible sleep (section 5
returns without parking).  (c) `SIGKILL` of a parked process: same; the process
does not wait for the period.  (d) Jail removal and domain retire: members are
killed or keep running as in E0; a retired domain keeps its quota.  (e) A
process stopped by a debugger or `SIGSTOP` while parked: suspends at the
suspension AST, re-parks after the continue.  (f) Domain reclaim with parked
threads cannot happen (a parked thread is a live member).

6.7 `rtp_to_pri()` and the class gate (D-E2-1): `rdom_cpu_class_ok(td,
rtp->type)` before `thread_lock(td)`; false is `EPERM`.  It reads `p_rdom` and
`rd->cpu_active` (members only; a non-member costs one load of `p_rdom`).

## 7. Overshoot bound `B` (measured, not claimed)

Per period, per group: `B = sum over running CPUs of (expiry timer latency +
time from the AST being set to the return to user mode) + chunk * (n_running - 1)`,
where the last term is the credit other CPUs may still be holding when the
budget is gone (each holds at most `quota / 2n`).  The first two terms are
interrupt and kernel-path latencies; there is no preemption of a thread in a
non-preemptible kernel section.  The kernel reports the measured maximum
(`cpu_overdraw_max_ns`) and the tests print the distribution; the claim in
rdom(4) is "at most `B` over any period, repaid in the next", with `B`
quoted from the tier-run measurements on the guest (TCG latencies are
pessimistic and are not the owner's performance claim: standing decision, quiet
bhyve host later).

## 8. No-policy fast path (the pin)

Every hook is behind one global: `rdom_cpu_nactive` (the count of groups with
`cpu_active`), tested with `__predict_false` and an unlocked load.  With no
policy anywhere: `sched_ule_switch()` pays one load and one untaken branch per
call (in two places: charge old, `rdom_cpu_switchin` on the new thread's side
after `spinlock_exit()`), `sched_ule_clock()` and `sched_ule_add()` pay
nothing (no edit), `rtp_to_pri()` pays one load, `fork` and `exit` pay nothing
else.  No structure the fast path touches changes layout except `struct
td_sched` growing by the five fields of section 4.2 (it is a per-thread
extension past `struct thread`, already sized by `sched_sizeof_thread`).  With a
quota in one domain, members of other domains and processes in no domain pay
the global load plus one `p_rdom` load and test per switch, nothing else (they
resolve `ts_rdc = NULL` once per policy generation).  Pins: M-C8 (no hook
runs, counted by a test-kernel counter), the unchanged sched suites, and a
review diff check that `sched_ule_clock`, `tdq_add`, `tdq_choose`, `tdq_move`
and stealing are untouched.

## 9. Test table

New suite `tests/sys/kern/rdom_cpu_test.c` (is_exclusive), guest, plane on,
INVARIANTS+WITNESS (`GENERIC-TEST`) and `GENERIC`; "K" needs the test option
(fault knobs: arm a period boundary now, hold the expiry callout, read the
hook counter).  CPU-time assertions use CPU time, not wall time, and counts of
kernel periods, so host load (TCG) cannot make them flaky; wall-time bounds are
only liveness timeouts.

| Id | Case | Red variant |
| --- | --- | --- |
| C1 | two-CPU conservation: 4 spinners across 2 vCPUs in one limited domain (quota = 1/4 of 2 CPUs); over 50 periods `usage <= 50 * quota + B`, and process CPU time (rusage) equals the kernel's `usage` within a stated bound | R-C1: charge at both tick and switch (double charge): usage 2x |
| C2 | period boundaries: a throttled group wakes at the boundary (`nr_throttled` counts, parked threads resume, no thread resumes before the boundary: checked with kernel period counter, not wall time) | R-C2: no wakeup at rollover: spinners parked forever (test timeout) |
| C3 | stale credit: reserve then cross a boundary (K knob forces rollover while a thread holds credit): the old credit is void, the time since the boundary is charged to the new epoch | R-C3: honor stale credit: overshoot > B |
| C4 | debt carry: a 1 ms-quota group that overdraws by d in period 1 runs d less in period 2; long-run usage = quota | R-C4: forgive debt |
| C5 | exit while parked: `SIGKILL` of a parked process exits without waiting the period (bounded by liveness, well under a period); `kill -STOP`/`-CONT`; ptrace attach; `rdom_join(2)` of the parked process (single-threading) | R-C5: non-`PCATCH` sleep: kill waits the period |
| C6 | teardown: clear quota while parked wakes all; domain retire then reap; jail removal with parked members; reclaim asserts `parked == 0` | R-C6: clear without wakeup |
| C7 | unconstrained neighbour: a process outside the domain makes at least 90% of the CPU time it makes alone while 4 limited spinners are throttled (ratio of loop counts, quiet-run flagged) | |
| C8 | no-policy pin (K): after a million context switches with no policy the hook counter is 0; one limited domain: processes outside it run the hook only up to the `p_rdom` test; all sched/rdom suites unchanged | |
| C9 | mid-period update: lowering the quota below `used` throttles at once; raising releases; period change moves the boundary; `used` is kept (never both budgets) | |
| C10 | class gate and nesting: `rtprio`/`sched_setscheduler` to RT/idle `EPERM` in a limited chain; quota with an RT member `EBUSY`; nested quota `EBUSY`; range errors `EINVAL`; `EOPNOTSUPP` on 4BSD; burst field refused | R-C10: no class gate: a RT thread escapes (usage >> quota) |
| C11 | stress: 16 threads, random sleep/yield/fork/exit/join across 4 groups, quota flips, forced rollovers; WITNESS clean; at the end all credit returned (`used` equals unconsumed epoch usage) | |
| C12 | measured overshoot: record `cpu_overdraw_max_ns` and the distribution over 1000 periods for quotas 1 ms, 10 ms, 50 ms (informational lines in the run evidence, checked `<= B` with the declared `B` of the kernel under test) | |
| C13 | migration: threads pinned then unpinned across CPUs charge exactly once (sum of per-thread rusage = `usage`) | R-C1 again |

Entry gates (the plan): two-CPU budget conservation (C1, C13), period
boundaries (C2, C3), exit/teardown while parked (C5, C6), unconstrained
neighbour (C7), measured overshoot (C12).

## 10. Verification items for the review (not decided here)

V-1  `ast_handler()` re-entry and the order of `TDA_RDOMCPU`, `TDA_SUSPEND`,
`TDA_SIG` for the re-arm in section 5, including the `ptrace` stop.
V-2  `thread_lock(td)` in a direct callout handler on the CPU running `td`:
`td_lock` is the tdq spin lock; confirm nothing the handler does recurses.
V-3  `cpu_ticks()` units per architecture (amd64, arm64, riscv64): the in-tree
`cputick2usec()` gives microseconds, the budget needs nanoseconds, so the
slice adds an exported nanosecond conversion from `cpu_tick_frequency`
(`kern_tc.c`) with a 128-bit-safe multiply; rounding must never add budget (round
charges up).  A cursor `ts_t0` is read and charged only on the CPU the thread
runs on (it is reset at every switch-in), so `cpu_ticks()` values of different
CPUs are never subtracted (`tc_cpu_ticks` keeps per-CPU bases).
V-4  Whether `callout_reset_sbt_on(C_DIRECT_EXEC)` from a thread's own context
after `spinlock_exit()` is permitted on all three architectures.
V-5  The 24/40 bit packing with `mp_maxid` large (`quota` up to 2^39 ns).
V-6  Interaction with `td_slice`/`sched_ule_clock` preemption: the expiry
timer must not conflict with `tdq_owepreempt`.
V-7  `rdom_join`/attach `rdom_cpu_resettle()` ordering against `PROC_LOCK`.

## 11. Implementation handoff (literal; each step independently reviewable)

1. `sys/sys/rdom.h`: `RDOM_CPU_UNLIMITED`, ranges, `rdom_policy.value2`
   (replaces `reserved[0]`, validation of the rest unchanged), the new
   `rdom_state` fields, `RDOM_CAP_CPU_BANDWIDTH` stays 0 until step 8.
2. `sys/sys/proc.h`: `TDA_RDOMCPU` before `TDA_SIG` (renumbers the enum: ABI
   of nothing outside the kernel; check `ast_register` users and `libprocstat`
   do not export it).
3. `sys/kern/kern_rdom_cpu.c` (new, `sys/conf/files`): `struct rdom_cpu`,
   `rdom_cpu_set()`, `rdc_acquire/charge/return`, `ast_rdomcpu`, the period
   callout and the per-CPU expiry callout, `rdom_cpu_switchin()`,
   `rdom_cpu_resettle()`, `rdom_cpu_thread_exit()`, `rdom_cpu_class_ok()`,
   `rdom_cpu_nactive`, the policy generation; stats; SDT probes
   `rdom:::cpu-{charge,throttle,unthrottle,rollover,park,unpark}`.
4. `sys/kern/kern_rdom.c`: `struct rdom` gets `struct rdom_cpu *cpu`,
   `cpu_active`; `RDOM_KNOB_CPU_BANDWIDTH` calls `rdom_cpu_set()`;
   `rdom_fill_state` fills the CPU fields; reclaim drains and frees the
   object after the unlock; `rdom_move_commit` callers (`sys_rdom_join`,
   `do_jail_attach`) call `rdom_cpu_resettle()`.
5. `sys/kern/sched_ule.c`: `struct td_sched` fields (section 4.2);
   `sched_ule_switch()`: at the head of the function, with the thread lock
   held, `if (__predict_false(rdom_cpu_nactive != 0 && ts->ts_rdc != NULL))
   rdom_cpu_switchout(td)`: charge, return credit, bump the per-CPU expiry
   generation.  It takes no lock (it touches only `rdc->bw`, `ts_*` and the
   per-CPU generation), so it is legal under the tdq spin lock.
   `sched_ule_fork_thread()` zeroes the
   new fields; `mi_switch()` and `sched_ule_fork_exit()` call
   `rdom_cpu_switchin(curthread)` after the thread lock is gone.  No change in
   `tdq_*`, `sched_ule_clock`, `sched_ule_add`, stealing or balancing.
6. `sys/kern/kern_resource.c`: the class gate in `rtp_to_pri()`;
   `sys/kern/kern_thread.c`: `rdom_cpu_thread_exit()` in `thread_exit()`.
7. Test option: new knobs in `kern_rdom_faultinj.c` (force a rollover now,
   hold the expiry timer, the hook counter), row in `sys/conf/test-options`
   in the same change.  `usr.sbin/bsd-build`: as E1, no change except the
   ledger row.
8. Manuals: rdom.4 (policy, stats, the overshoot statement quoting the measured
   `B`, the escape rules), rtprio.2 (EPERM), rdom_join.2 note; then switch on
   `RDOM_CAP_CPU_BANDWIDTH` and `kern.rdom.features` in the last commit.
9. Verify in the order: build GENERIC-TEST and GENERIC; no-policy pins first
   (they must pass on a kernel with steps 1-7 and no knob use), then C1-C13
   one red variant at a time; guest runs launched one at a time with pids
   recorded.  Do not remove any CRI-O/kubelet gate (E5).
