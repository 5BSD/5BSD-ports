# rdom E1: the memory counter core

Status: rev 4, 2026-12-12 (counted charges for the VM, section 11),
rev 3, 2026-12-11 (review 1 changes, section 10),
rev 2, 2026-12-11, written by the implementing session (rev 1 before
the code; rev 2 after it: section 7 records how the red variants are made, and
the test table as built; not independently reviewed).  Slice E1 of
`kubernetes-enforcement-plan-2026-12-05.md`; builds on E0a/E0b
(`rdom-e0b-membership.md` rev 5.1).  Branch `kern/rdom-e1`, worktree
`/usr/obj/5BSD-src-e1`, from dev 6043e8aae3c.

## 1. Scope

E1 is the accounting arithmetic and its lifetime rules, detached from the VM.
It adds no hook in any VM, scheduler, fork, exec or syscall path.  Nothing
calls it in production until E4, so nothing a process does can change a
counter.  What E1 delivers:

- per domain: `limit`, `committed`, `reserved`, `failcnt` and the number of
  outstanding charge tokens, inclusive of descendants;
- a single-owner token (`struct rdom_charge`) with the lifecycle
  reserve, then commit or cancel, then release; every transition is an
  atomic state change, so a double commit, double release or release of a
  never-reserved token is detected on every kernel and panics INVARIANTS ones;
- the invariant `committed + reserved + requested <= limit` decided with no
  lock on the charge path;
- `EBUSY` when the limit is lowered below `committed + reserved`;
- a token pins its domain (a new term in the domain's reference sum), so a
  retired domain is not reclaimed while a charge is outstanding and release
  never touches freed memory;
- the numbers in `struct rdom_state` (rdom(4), `RDOM_INFO`, `RDOM_NEXT`);
- a test-kernel driver (options `RDOM_FAULT_INJECTION`) that exposes the
  kernel API to the test suite, two pause points for the limit race, and a
  survive-misuse knob.

Out of scope (E4): who is charged and when, the shared-page owner rule, kernel
allocations, swap, any charge from a page fault, moving a process's pages when
it joins a domain, the OOM action.  The production policy knob
`RDOM_KNOB_MEMORY` stays `EOPNOTSUPP` and `RDOM_CAP_MEMORY` stays 0 until E4
wires the counter to the VM: a limit nothing enforces must not be accepted
(plan rule 7, "never silently accepted").  E4 flips both in one change.

## 2. Decisions taken (owner may overrule; none blocks E1)

D-E1-1  Usage is inclusive up the parent chain and every level with a limit is
checked.  Pods are the usual parent of container domains, and kubelet's
eviction and stats want pod usage; the same walk gives a pod limit for free.
The chain is at most `RDOM_DEPTH_MAX` (32) long, usually 2 or 3 atomics.  The
root domain is never charged.

D-E1-2  The production policy knob stays `EOPNOTSUPP` (section 1).  In E1 the
limit is settable only through the kernel function `rdom_mem_set_limit()` and
the test driver.  The alternative (accept `RDOM_KNOB_MEMORY` now and set
`RDOM_CAP_MEMORY` only at E4) lets a client believe a limit is enforced.

D-E1-3  A refused reservation is `ENOMEM`, a lowering below usage is `EBUSY`,
a zero or oversized request is `EINVAL`.

D-E1-4  Counters are bytes in `uint64_t` (LP64 only, as the rest of rdom);
`limit` is at most `RDOM_MEM_MAX` (`INT64_MAX`) or `RDOM_MEM_UNLIMITED`
(`UINT64_MAX`), which is also the default.  Page granularity is E4's choice.

D-E1-5  Retiring a domain does not fence reservations: its members, and tokens
held by objects that outlive them, keep accounting until they are gone (the
same rule as bound jails and members in E0).

## 3. Interface

### 3.1 Kernel (`sys/sys/rdom.h`, `#ifdef _KERNEL`)

```c
#define RDOM_MEM_UNLIMITED  UINT64_MAX
#define RDOM_MEM_MAX        ((uint64_t)INT64_MAX)

struct rdom_charge {
        struct rdom     *rc_rd;         /* pinned while state != FREE; NULL
                                           for the root domain: no-op */
        uint64_t         rc_bytes;
        u_int            rc_state;      /* RDOM_CH_* ; atomic */
};
enum { RDOM_CH_FREE, RDOM_CH_RESERVED, RDOM_CH_COMMITTED, RDOM_CH_BUSY };
#define RDOM_CHARGE_INITIALIZER { NULL, 0, RDOM_CH_FREE }

int  rdom_charge_reserve(struct rdom *rd, struct rdom_charge *c, uint64_t n);
void rdom_charge_commit(struct rdom_charge *c);   /* RESERVED  -> COMMITTED */
void rdom_charge_cancel(struct rdom_charge *c);   /* RESERVED  -> FREE */
void rdom_charge_release(struct rdom_charge *c);  /* COMMITTED -> FREE */
int  rdom_mem_set_limit(struct rdom *rd, uint64_t limit);
```

Rules: a token has one owner at a time; the caller of reserve holds a count in
`rd` (a member count, a handle, a prison binding or another token); `rd` is
`NULL` or `&root_domain` means "no domain": the call succeeds, the token goes
RESERVED with `rc_rd == NULL` and nothing is counted, so a caller needs no
branch of its own, and E4 branches on `p_rdom == NULL` first to keep the
no-domain path free.  No lock is held across any of these calls and none
sleeps (usable in a fault path); all are `M_NOWAIT`-free (no allocation).

### 3.2 Userland (`rdom_state`, appended; sizes change, rdom(4) has no version
bump pre-1.0)

```c
uint64_t mem_limit;      /* RDOM_MEM_UNLIMITED if none */
uint64_t mem_committed;  /* bytes, this domain and its descendants */
uint64_t mem_reserved;
uint64_t mem_failcnt;    /* reservations this domain's limit refused */
uint64_t charges;        /* outstanding tokens pinning this domain */
```

`committed` and `reserved` are separately atomic loads, not a snapshot: they
are exact at quiescence and each is monotone-correct under load.  `charges`
counts tokens pinned on this domain itself (not descendants').  The CTASSERTs
for `rdom_state`, `rdom_info`, `rdom_next` move with it.

Test-kernel only (`sys/sys/rdom_faultinj.h`, not installed, never built into
production): ioctl `RDOM_TEST_MEM` (`'R', 230`) on `/dev/rdom` with ops
`SET_LIMIT`, `RESERVE`, `COMMIT`, `CANCEL`, `RELEASE`, `RELEASE_ALL` on a
static pool of 1024 `rdom_charge` slots named by index.  RESERVE names the
domain by descriptor (needs `CAP_RDOM_CONFIGURE`).  Results carry
`charged_after` and `limit_seen` (the values the reservation validated
against) so a test can assert per call that a success never exceeded the limit
it saw.  Sysctls (`debug.rdom.*`): `mem_before_cas_pause`, `mem_after_cas_pause`
(+ `_wait`, `_release`) and `mem_misuse_survive`.

## 4. Algorithm

Per domain, in `struct rdom`:
`uint64_t mem_limit, mem_charged, mem_committed, mem_failcnt; u_int charges;`
`mem_charged = committed + reserved` is the value the limit is checked
against; `mem_committed` is kept so usage can be split for observation.

Reserve of `n` at one level (`mem_charge1`):

```
c = load(charged)
loop:
    l = load(limit)
    if n > RDOM_MEM_MAX - c  or  c + n > l:   refuse (failcnt++)
    if fcmpset(charged, &c, c + n): break      # c refreshed on failure
fence_seq_cst()
l = load(limit)                                # validation
if c + n > l:  charged -= n; failcnt++; refuse
```

Lower/set limit (`rdom_mem_set_limit`, serialized by `rdom_lock`, a leaf,
rare):

```
old = limit; store(limit, new); fence_seq_cst()
if load(charged) > new:  store(limit, old); return EBUSY
```

Why it is safe (the Dekker pair).  A reserver does CAS(charged), fence, read
limit; a setter does write limit, fence, read charged.  In the single total
order of the fences either the reserver's CAS precedes the setter's read of
`charged` (the setter sees the charge, and a limit below usage is `EBUSY`), or
the setter's write precedes the reserver's re-read (the reserver sees the new
limit, fails validation and undoes).  A reservation therefore never stays
accepted above a limit that was successfully lowered, and a lowering never
succeeds under an accepted reservation.  The pre-check inside the loop is not
needed for safety; it keeps a refused reservation from ever touching
`charged` in the common case.

Hierarchy (`rdom_charge_reserve`): first a read-only pass over the chain
(`c + n <= l` at every level, no write), then charge bottom up with the
validated step above; a refusal at level k subtracts `n` from the levels
already charged below it.  Release subtracts at every level of the same
chain (immutable, pinned: a domain with a live child or token is not
reclaimed).  Documented imprecision: a reservation can be refused because a
concurrent reservation that itself ends up refused held a transient charge
(hierarchy undo, or a racing failed lowering).  Never the converse (no
success over a limit, no leaked or lost charge).  `ENOMEM` from a contended
counter is therefore not proof that the sum of real holders exceeded the
limit; E4 treats it as a refusal like any other, which is correct for an
enforcement point.

Token state machine, every edge a `cmpset`:

```
FREE --reserve--> BUSY --charged--> RESERVED --commit--> BUSY --counted--> COMMITTED
RESERVED --cancel--> BUSY --> FREE        COMMITTED --release--> BUSY --> FREE
```

`BUSY` is entered by the thread that wins the transition and covers the
subtract and the drop of the domain pin, so a second thread doing the same
transition fails its `cmpset` and is a *misuse*: it is counted
(`kern.rdom.mem_misuse`), `KASSERT`ed under INVARIANTS (panic text
`rdom charge: <op> in state <n>`), and on a production kernel only logged
(rate limited) and ignored; no counter changes.  In a test kernel with
`debug.rdom.mem_misuse_survive=1` the KASSERT is skipped so the suite can
count the detection.  A reserve on a token that is not FREE is the same
misuse (the new reservation is refused with `EINVAL`).

Domain pin.  `rd->charges` is a `refcount(9)` counted in `RDOM_REFS(rd)`.
Reserve acquires it before the first charge (the caller's own count keeps `rd`
alive, so acquire needs no lock, as `rdom_member_inherit`); release drops it
after the last subtract with the E0b member rule: a drop that is not the last
is lock free, the one that can reach zero is made under `rdom_lock` together
with the reclaim of a retired domain (invariant I9 applies to `charges`
exactly as to `members`).  The reclaim asserts `mem_charged == 0 &&
mem_committed == 0`.

Lock order.  Nothing new: `rdom_lock` is taken only by `set_limit` (leaf, as
now) and by a releasing last pin.  The charge path takes no lock.

## 5. Cost and the no-policy rule

E1 changes no path outside `kern_rdom.c`, `rdom.h`, the test file, manuals and
the test-options row.  `sys_fork`, `exec`, exit, vm, sched and jail code are
byte-identical (pinned by a `git diff --stat` check recorded in the run
evidence, section 8).  `struct rdom` grows by 40 bytes.  With no limit set the
charge path is the unlimited path of the same code: but nothing reaches it
before E4, so the pin that matters now is that E1 changes no observable
behaviour: a domain member that mmaps and touches 32 MiB leaves every counter
at zero and `limit == UNLIMITED` on a production kernel, the production knob
is `EOPNOTSUPP`, `kern.rdom.features` is 0, and every E0 suite passes
unchanged on the E1 kernel.  E4 owns the per-fault cost measurement (quiet
bhyve host, standing decision).

## 6. build-bsd and the frontend

The test option's ledger row (`sys/conf/test-options`) gains the new sysctls;
`check-test-kernel` refuses any kernel with `rdom_faultinj_` symbols already,
so the new test driver is covered by the same prefix.  No build input,
signing, staging or publication rule changes; `usr.sbin/bsd-build` needs no
change (its tests read the ledger row).  Verified by running
`check-test-kernel` on GENERIC (exit 0) and GENERIC-TEST (refused) at the tip.

## 7. Test table

All in `tests/sys/kern/rdom_mem_test.c` (new, `is_exclusive`), plane on, in a
QEMU guest.  Cases marked K need the test kernel (else
`DEFERRED_TEST_KERNEL_TIER`).

"Red" variants (rev 2).  Rev 1 planned one broken kernel per variant, each
costing a kernel build, a stage and a 40-minute guest run on this host.  The
built form is one test kernel carrying `debug.rdom.mem_mutate`, a bit mask of
`RDOM_MUT_*` switches that each turn off one check of the counter; the
switches exist only with options `RDOM_FAULT_INJECTION` (a macro that is 0
otherwise), the same option and the same ledger row as the pause points.  Each
check is a function that returns 0 or the line it failed at; the green case
runs it on the correct counter, and a paired `r*` case runs the same function
with one switch on and passes only if the check notices.  So every run proves
both that the kernel is right and that the case can tell.  A mutated run can
leave counters skewed (the check stops at its first failed condition), so
`RDOM_TEST_MEM_REPAIR` zeroes a domain's counters afterwards, a domain freed
while a token still names it is leaked instead (R6, test option only), and the
reclaim assertion on zero counters is off while a switch is set.  The red cases
are part of every run of the suite.  The R5 mutation keeps the token's cleared
fields, so a mutated double release charges nothing twice (the underflow
KASSERT would panic the guest) and is seen only as an uncounted misuse; the
double subtraction itself is what R9 shows, by a window inside the mutated
plain subtract (`debug.rdom.mem_rmw_pause`) that makes two releases lose an
update deterministically instead of by luck.

| Id | Case | Kernel | Red variant |
| --- | --- | --- | --- |
| M1 | reserve/commit/cancel/release arithmetic; state fields after each step | K | |
| M2 | exact boundary (`n == limit` ok, `limit+1` ENOMEM); failcnt; usage untouched by a refusal; n=0, n>MAX EINVAL; overflow of `c+n` | K | |
| M3 | set_limit: below usage EBUSY and limit unchanged; equal ok; counts reserved; UNLIMITED; value above MAX EINVAL; root EPERM; descriptor without CONFIGURE ENOTCAPABLE | K | r3: setter skips the usage check |
| M4 | hierarchy: inclusive usage; parent limit refuses child's reservation and nothing is left at any level; failcnt on the refusing level; the undo of the child's charge when the pod's limit is lowered between the read-only pass and the pod's charge (pause point) | K | r4: no undo of lower levels |
| M5 | misuse: double commit, double cancel, double release, release after cancel, commit of FREE, release of a reserved token, reserve on a held token: counted, counters unchanged | K + survive | r5: token edges not checked (misuse uncounted) |
| M6 | teardown: token on a retired, handle-less, member-less domain keeps it listed; release reclaims it; parent's children drops only then; `RDOM_NEXT` shows `charges` | K | r6: `charges` not in `RDOM_REFS` |
| M7 | Dekker order 1: reserver parked after reading the limit, before the CAS; limit lowered (success); resume: ENOMEM, charged back | K | r7: no post-CAS validation |
| M8 | Dekker order 2: reserver parked after the CAS; lowering below its charge is EBUSY; resume: success | K | |
| M9 | stress: 8 threads, random reserve/commit/cancel/release on one 3-level tree, flipping limits; per success `charged_after <= limit_seen`; `sum(live token bytes) == committed + reserved` before the drain, all counters 0 after | K | |
| M9b | two concurrent releases lose no update (green: both run; red: one parked inside the plain subtract) | K | r9: non-atomic subtract (deterministic window) |
| M10 | no-policy pin: member mmaps and touches 32 MiB, forks, execs: counters 0, limit UNLIMITED; knob `RDOM_KNOB_MEMORY` EOPNOTSUPP; `kern.rdom.features` 0 | any | |
| M11 | production kernel (GENERIC, no test option): M10 and the state layout; `RDOM_TEST_MEM` is ENOTTY; no `rdom_faultinj_` symbol | NODEBUG | |
| M12 | INVARIANTS catches the double release: survive knob off, misuse -> panic text in the serial log | GENERIC-TEST, one-shot stage | (this *is* the debug-kernel gate) |
| M13 | all E0 suites (rdom_paths, rdom_member, rdom_linux_pins, rdom_test, rdom_linux_member, kinfo_proc_layout, dq_jail) pass unchanged | K | |

Entry gates (plan): concurrency stress (M9, INVARIANTS + WITNESS kernel and
NODEBUG) and double-release caught in a debug kernel (M5 + M12).

## 8. Implementation handoff (literal)

1. `sys/sys/rdom.h`: add the section 3 definitions; extend `struct rdom_state`
   (fields after `reserved[1]`); `RDOM_MEM_*`; `struct rdom_charge`; the two
   new `rdom_fi_pause` points `RDOM_FI_MEM_BEFORE_CAS`, `RDOM_FI_MEM_AFTER_CAS`
   (before `RDOM_FI_NPAUSE`); prototypes.
2. `sys/kern/kern_rdom.c`: add the five fields to `struct rdom`; add
   `refcount_load(&rd->charges)` to `RDOM_REFS`; `rdom_fill_state` fills the
   new fields (unlimited for the root); `rdom_unlink_locked` asserts zero
   counters and charges; implement `mem_charge1`, the chain functions, the token
   functions, `rdom_mem_set_limit`, the misuse handler, `kern.rdom.mem_misuse`
   and SDT probes `rdom:::mem-{reserve,refuse,commit,cancel,release,limit}`;
   share the member-release shape (`rdom_pin_release(u_int *, rd)` used by
   members and charges).  Update the CTASSERT sizes.  `rdom_init` sets
   `mem_limit = UNLIMITED` on the root; a new domain starts `UNLIMITED`.
3. `sys/kern/kern_rdom_faultinj.c`: the two pause points (macro rows), the
   survive knob, the slot pool and the `RDOM_TEST_MEM` handler; dispatch it from
   `rdom_dev_ioctl` under `#ifdef RDOM_FAULT_INJECTION`.
4. `sys/conf/test-options`: append the new `debug.rdom.*` names to the row.
5. `share/man/man4/rdom.4`: state fields, the E1 statement ("counters exist;
   nothing is charged; the knob stays refused"), `kern.rdom.mem_misuse`;
   `Dd` updated.
6. `tests/sys/kern/rdom_mem_test.c` and Makefile rows (`ATF_TESTS_C`,
   `is_exclusive`, `LIBADD pthread`, `CFLAGS -I${SRCTOP}/sys`); `rdom_test.c`
   and the others that compare `sizeof(struct rdom_state)` follow.
7. Verification: GENERIC-TEST (INVARIANTS+WITNESS) POST stage with all of M1-M10
   and M13; GENERIC (NODEBUG) for M10/M11 and the stress; one-shot stage for
   M12; red stages R3-R9 one at a time (`kernel` rebuilt from the broken
   source, cases M3/M4/M5/M6/M7/M9 must go red, the rest stay green);
   `check-test-kernel` and `check-mandatory-kernel`; kinfo layout check still
   passes; `git diff --stat dev..` lists only the files above.

## 9. For E4 (not done here)

- Context.  `rdom_charge_reserve()` and `rdom_charge_commit()` take no lock and
  never sleep.  `cancel` and `release` are lock-free except when they drop the
  last count of a domain (retired, or whose last member has gone): then they
  take `rdom_lock` (a sleep mutex) and free the domain (`free(9)`, `uifree()`).
  So no spin lock and no critical section may be held, and a caller's lock must
  order before `rdom_lock`.  `rdom_mem_set_limit()` always takes `rdom_lock`.
  E4 must say which VM lock is held at the cancel of a failed fault.
- Cost shape.  A reservation at depth d makes d compare-and-sets and d full
  fences on counters shared by every CPU of every pod below that ancestor
  (depth at most `RDOM_DEPTH_MAX`, usually 2-3), and a refusal increments
  `failcnt` on the refusing level.  E4 should charge in batches: a per-CPU or
  per-thread stock of a few pages that reserve consumes and a slow path
  refills (the token interface allows it: one token per batch).  Measurement is
  E4's, on a quiet bhyve host (standing decision).
- The Dekker fences are reasoned, not tested: no case can fail on a missing
  fence on amd64 (TSO).  The arm64 run of M7/M8/M9 is an E4 entry gate.

## 10. Review 1 changes (rev 3)

H1 `rdom_move_prepare()`'s and `rdom_charge_reserve_seen()`'s `old` are
`__diagused` (the first is E0b's, already on dev, in its own commit
`51a1d75e0dc`); a real GENERIC-NODEBUG now builds.  H2 the NODEBUG gate is run
on a GENERIC-NODEBUG kernel and, for the cases that need the driver, on a
GENERIC-TEST-NODEBUG kernel built from an out-of-tree configuration (the
ledger allows the option in GENERIC-TEST only, so no new in-tree
configuration).  H3 every run is from the clean committed tip.  L1 reserve
claims the token FREE->BUSY by compare-and-set and stores FREE on a refusal; L2
commit enters BUSY before it adds `mem_committed` and publishes COMMITTED; case
`m5b` pins the racing reserve.  L3 the header and section 9 state the context.
L4 M9 asserts `committed + reserved <= limit` for the pod and both children at
quiescence; M8 has a red twin `r8`.  L5 a red case also names the condition it
must fail at (`ck_failed` substring), so an early unrelated failure is not a
proof.  L6 include order, comments, `mutate_knob` style, the LP64 CTASSERT
comment.  L7 section 9.

### 10.1 Evidence at the tip (rev 3)

Kernels built from the committed tree (ident `kern/rdom-e1-n288407-bb3f17f8e5aa`,
no `-dirty`; the later commits `c2dcf02ade7`, `74981f21366`, `f61b69d7342`
change `tests/sys/kern/rdom_mem_test.c` only).  Under the heavy-build lock.

| Run (dir under /usr/obj) | Kernel | Result |
| --- | --- | --- |
| `5BSD-e1-run-nodebug1` | real GENERIC-NODEBUG (no WITNESS/INVARIANTS) | VM_CLEAN, 37/56, 0 failed, 19 deferred; m10, m11 pass |
| `5BSD-e1-run-testnd1`, `-testnd2` | GENERIC-TEST-NODEBUG (RDOM_FAULT_INJECTION, no INVARIANTS; out-of-tree config) | testnd1 VM_CLEAN 20/22 (m1-m9b, r3-r9 pass, m5c shows the `release in state 0: ignored` log line, no panic); testnd2 with the final test binary VM_CLEAN 20/22 (2 deferred, the same pass set) |
| `5BSD-e1-run-tip1` | GENERIC-TEST, clean tip | 155/162: rdom_mem 19 pass + 3 deferred; rdom_member 39 pass, 1 failed (x10), 2 broken (x6_forking, x15); rdom_paths 28 pass, 1 broken (fork_exit_wait_loop 1800 s); rdom_test 32; dq_jail 32; kinfo 3; linux_pins 1; linux_member 1 |
| `5BSD-e1-run-x10tip` / `-x10dev` | tip test kernel / E0b-tip (dev) test kernel | x10 alone, 5 runs each: 5/5 and 5/5 |
| `5BSD-e1-run-couple2` | GENERIC-TEST, tip | rdom_mem_test (19 pass) then x10: pass (no coupling) |

x10 fails only inside the full suite at host load 36-58 (twice), passes 5/5 alone
on both kernels and passes right after `rdom_mem_test`; E1 touches no attach
or bind code.  The test is a race on the binder's arrival (review 1).

### 10.2 Review 2 changes and records (rev 3, second pass)

Code and tests: a lowering can fail with EBUSY spuriously because the
comparison includes the transient charge of a reservation that may still back
out (rdom.4 and `rdom.h` say so: retry; it never succeeds under usage that
stays).  M9 counts the flipper's limit changes that took and that were refused
and requires at least one that took.  `r5` expects one condition (`dbl == m0 + 1`).
`m5b` is a check function and the case releases a parked reserver on any early
failure.  `m5c` asks `kern.conftxt` for `options INVARIANTS` instead of testing
the name in `kern.ident`.  Include order fixed; the production-tier token
message names GENERIC or GENERIC-NODEBUG.

Records for 10.1:

- Run names.  `5BSD-e1-run-nd1` (if still listed) is the first, wrong run: a
  GENERIC kernel with `std.debug`, which review 1 H2 found.  The real NODEBUG
  runs are `5BSD-e1-run-nodebug1` (GENERIC-NODEBUG) and
  `5BSD-e1-run-testnd1/2` (GENERIC-TEST-NODEBUG).  Finished run images were
  deleted after the verdicts; serial logs and progress files are kept.
- The out-of-tree configuration `/usr/obj/5BSD-e1-logs/conf/GENERIC-TEST-NODEBUG`
  (not publishable: `check-test-kernel` refuses it by its marker; the ledger
  keeps GENERIC-TEST as the only in-tree home):
  ```
  include "/usr/obj/5BSD-src-e1/sys/amd64/conf/GENERIC-TEST"
  include "std.nodebug"
  ident	GENERIC-TEST-NODEBUG
  ```
- `run-x10dev` was VM_NOT_CLEAN: its control kernel was the E0b tip
  (`6f64dc200efb`), identical to dev for rdom code but not dev 6043e8aae3c, and
  it lacks the knobs the current ledger names, so the kernel proof fails by
  construction.  Its x10 result (5/5) is a control caveat, not a clean run.
  The M13 pair is therefore redone against a GENERIC-TEST built from 6043e8aae3c
  itself (10.3).
- Test defects, not E1 work, for the E0 handoff: (1)
  `rdom_member_test:x10_attach_pause_bind_and_retire` is a race: the binder's
  arrival at `allprison_lock` is not ordered before the release (wait for the
  binder's wmesg); the case comment claims EBUSY "whichever order" but only the
  bind-first order gives it.  (2) `x6_join_with_forking_siblings` already uses
  97% of its 300 s bound on the E0b tip at load 11-34, so it will time out under
  load.

### 10.3 M13 paired proof (rev 3, second pass)

Two GENERIC-TEST kernels from clean trees, each in its own objdir:
tip `kern/rdom-e1-n288411-6bb1c1e2fe17` (worktree 5BSD-src-e1, objdir
5BSD-e1-obj) and dev `n288402-6043e8aae3c4` (detached worktree 5BSD-src-e1dev,
objdir 5BSD-e1dev-obj, the dev stage with the dev vm-provider and ledger, so
the kernel proof passes: VM_CLEAN).  Started together at the same load (10 to
27), each running the whole `rdom_member_test` plus
`rdom_paths_test:fork_exit_wait_loop_leaks_nothing`:

| case | tip | dev 6043e8aae3c |
| --- | --- | --- |
| `rdom_member_test` (all 42 cases incl. x10, x6_forking, x13, x15) | 42 pass | 42 pass |
| x10_attach_pause_bind_and_retire | 1.9 s | 2.2 s |
| x6_join_with_forking_siblings | 18.3 s | 8.6 s |
| x13_stress | 20.8 s | 19.1 s |
| x15_no_domain_baseline | 25.0 s | 23.4 s |
| fork_exit_wait_loop_leaks_nothing | 310.4 s | 307.4 s |
| verdict | VM_CLEAN 43/43 | VM_CLEAN 43/43 |

Neither kernel failed any case; the tip is no slower than dev beyond noise
(x6_forking 18 vs 9 s, both far under the 300 s bound).  The failures and
timeouts of `run-post3` and `run-tip1` (host load 36 to 58) were therefore load
plus the recorded test defects, not E1.  M13 is met at the tip.  Runs:
`5BSD-e1-run-pair-tip`, `5BSD-e1-run-pair-dev` (logs kept, images deleted).

## 11. Rev 4: counted charges (slice E4-0)

Status: rev 4, 2026-12-12, written by the implementing session of slice E4-0
(branch `kern/rdom-e4-0`, worktree `/usr/obj/5BSD-src-e40`, from dev
33f906dbd77).  Not independently reviewed.  Inputs: `rdom-e4-memory-vm-
integration.md` rev 1 (findings F1, F2, section 4.1 and 7), sections 1-10 of
this document, the E1 reviews.  This is the E1 amendment that E4 asked for.
No file under `sys/vm/` changes and no kernel code calls the new interface:
the memory knob stays `EOPNOTSUPP` and `kern.rdom.features` bit 0 stays 0.

### 11.1 What and why

A token (section 3) is one reservation of fixed bytes with one owner.  Page
accounting charges and frees one page at a time, thousands of times per
process, and the free side has no token to hold (`vm_page_remove_radixdone`),
and `struct vm_page` has no room for one.  The amendment adds a second
interface to the same counter: a *counted charge*.  An owner (a `vm_object`,
later) holds one *pin* on its domain and adds and subtracts bytes against the
pinned domain.  The domain keeps no per-owner state; the owner's own books
(`resident_page_count` for an object) say how much it holds.

Both interfaces share the counters, the limit, the hierarchy walk, the
fences and the misuse counter.  Nothing in sections 1-10 is weakened: the one
rule that changes is the limit-lowering check (11.5), and only for a state
that did not exist before.

### 11.2 Interface (`sys/sys/rdom.h`)

```c
struct rdom *rdom_mem_pin(struct rdom *rd);   /* NULL, or rd with a count */
void rdom_mem_unpin(struct rdom *rd);
int  rdom_mem_add(struct rdom *rd, uint64_t n);
int  rdom_mem_add_seen(struct rdom *rd, uint64_t n, struct rdom_mem_seen *);
void rdom_mem_add_force(struct rdom *rd, uint64_t n);
int  rdom_mem_sub(struct rdom *rd, uint64_t n);
```

`rd` is `NULL` or the root: pin returns `NULL` and every other call is a no-op
that succeeds, as with tokens, so an owner whose process is in no domain pays
a NULL test and nothing else.  The caller of `rdom_mem_pin()` holds a count in
`rd` (member count, handle, binding or another pin).  The pin is a count in
`rd->charges`, which is already a term of `RDOM_REFS()`: a retired domain, and
through each live child's count in its parent, every ancestor, stays allocated
until the last pin and token is dropped.  `rdom_state.charges` therefore
counts tokens and pins together.

`add` fails with `ENOMEM` if the limit of any level refuses (that level's
`failcnt` counts it, nothing is left charged at any level) and `EINVAL` for
`n == 0` or `n > RDOM_MEM_MAX`.  `add_force` cannot fail (11.7).  `sub`
returns 0, or `EINVAL` when it refused the call as misuse (11.6); a production
caller ignores the value, it exists so that the test driver and a kernel
without INVARIANTS can tell.

Context is that of tokens (section 9): add, force and sub take no lock and
never sleep; `unpin` takes `rdom_lock` only when it drops the last count of a
domain that is retired or has lost its last member, and then frees it, so it
may not be called from a spin lock or critical section and every lock held
must order before `rdom_lock`.  The VM object lock is an rwlock, which does
not allow sleeping, and it orders before `rdom_lock` (a leaf mutex: nothing
is acquired and nothing sleeps under it).  So the unpin must not sleep, and
does not: freeing a domain that owns a CPU group (a CPU bandwidth policy was
ever set) used to destroy the group inline, and the destroy drains the
group's period callout, which can sleep (review 1, M1).  The group now stops
counting at the drop (`rdom_cpu_unhook`, lock free) and the destroy and the
free of the domain are made by a task on `taskqueue_thread`
(`rdom_defer_destroy`).  The domain is unlinked first, so it is gone from
every listing at the unpin; only its memory outlives it by a task.  Cases c9
and c9b make the calls under an rw lock that WITNESS knows by the object
lock's name (`vmobject`), with the thread marked as not allowed to sleep
(`THREAD_NO_SLEEPING`); c9b gives the domain a CPU policy and checks that no
CPU group destroy was made by such a thread
(`debug.rdom.cpu_destroy_nosleep`).  Order evidence only for the orders the
guest exercised (11.12).

`rdom_state` grows by 16 bytes at its end: `mem_counted` and `mem_overcommit`
(sizeof 256 to 272, `rdom_info` 272 to 288, `rdom_next` 296 to 312; no version
bump, pre-1.0; every test that uses the structure is rebuilt against the new
header, the ioctl numbers encode the size).

### 11.3 Counters and conservation

Per domain, beside E1's `mem_charged`, `mem_committed`, `mem_limit`,
`mem_failcnt`: `mem_counted` (the bytes charged *to this level itself* through
the counted interface, not descendants') and `mem_overcommit` (11.7).

A counted charge of n at domain d is committed at once: `mem_charged` and
`mem_committed` of d and of every ancestor but the root grow by n, and
`mem_counted` of d only.  Invariants at quiescence, for every domain d:

- C1  `committed(d) = counted(d) + sum of committed tokens on d + sum over
  children c of committed(c)`; `reserved` is only tokens' (a counted charge has
  no reserved phase at quiescence: it is in `mem_charged` before it is in
  `mem_committed`, so a reader can see it as `reserved` in between), so
  `charged = committed + reserved`.
- C2  `counted(d) >= 0` is exact: `sub` claims its bytes from `mem_counted`
  first, by compare-and-set, and refuses (misuse) if they are not there.
  Underflow of the level totals above it cannot then happen unless a counter
  was corrupted; the existing underflow KASSERTs stay.
- C3  Every pin and token on d is a count in `d->charges`; `rdom_unlink_locked`
  asserts `charged == committed == counted == 0` as before plus the new total.
- C4  A success of `add` or of a token reservation never leaves any level
  with `charged > limit` at the time of its own validation (the Dekker rule of
  section 4); only `add_force` may.

What the domain cannot know is which owner added what.  An owner that
subtracts more than it added while other owners of the same domain hold enough
is not caught: the books are the owner's.  A per-owner check would need a
per-owner word next to the pin; E4 has `resident_page_count` and asserts it
against its own subtract (section 11.8), which is the exact check.

### 11.4 Algorithms and ordering

`add(rd, n)`: the chain of E1 section 4, factored into one function shared with
`rdom_charge_reserve()`: for every level from `rd` to the root, exclusive, a
read-only pass (skipped when `rd` is a child of the root: the first level's
own pre-check is the pass), then per level compare-and-set on `mem_charged`,
`seq_cst` fence, re-read of the limit, undo of this level and of the lower
levels on a failed validation or refusal.  Then, with the charge accepted at
every level, `mem_counted` of `rd` and `mem_committed` of every level are
incremented.  The pause points of E1 (`mem_before_cas`, `mem_after_cas`) are
in the shared per-level function, so the Dekker orders are tested for the
counted add by the same hooks.

`sub(rd, n)`: claim `n` from `rd->mem_counted` (compare-and-set loop that fails
if the value is below `n`: misuse), then at each level from `rd` up:
`fetchadd(mem_committed, -n)` then `fetchadd(mem_charged, -n)`.  Committed
first so that a reader of both never sees committed above charged by more than
a racing pair (and `rdom_fill_mem` clamps `reserved` anyway).  No fence:
subtracting can only make a concurrent setter see a larger usage than the
truth (a spurious `EBUSY`, documented since rev 3), never a smaller one, and
can only make a concurrent reserver's pre-check pessimistic.

Memory ordering on arm64 and riscv64 (weak).  Everything that must be ordered
against something on another CPU is the E1 pair: reserver (CAS on `charged`,
fence, load `limit`) against setter (store `limit`, fence, load `charged`);
`atomic_thread_fence_seq_cst()` is a full barrier on both, and the CAS and the
`fetchadd`s are atomic read-modify-writes (single copy atomic, coherent per
location) with no ordering the design relies on beyond that.  The counted add
adds nothing to the argument: its charge on `charged` is exactly a
reservation's, and `mem_counted` and `mem_committed` are statistics that
nothing validates against.  The one cross-location ordering of the new calls is
*sub before unpin*: an owner's last `sub` must be visible to the thread that
drops the last count and reclaims the domain (which asserts the counters are
zero).  `refcount_release()` has release semantics and its last-count path an
acquire fence, and the reclaim runs under `rdom_lock` after it, so the assert
sees every `sub` that happened before an unpin on any CPU.  That is the same
argument as for tokens (the release of the token's state word precedes the pin
drop).  The arm64 run of the E1 stress cases (M7/M8/M9) stays an entry gate of
E4a, with the counted cases c6, c7, c11, c12 added to it; this slice compiles
for arm64 and riscv64 and boots neither.

### 11.5 The limit rule

`rdom_mem_set_limit()` is checked against the usage only for a *lowering*
(`new < old`): store, fence, load `charged`, `EBUSY` and restore if the usage
is above `new`.  A limit that is not below the old one is stored and accepted.
Before rev 4 the comparison was made for every new value; the two differ only
when `charged > old`, which needs a forced charge (an accepted token or add
never leaves `charged` above the limit it was validated against), so no
state reachable before this slice behaves differently.  With forced charges
the old rule would refuse an administrator who raises a limit that is still
under the usage, for no safety gain: a higher limit cannot make any accepted
charge exceed it more than before.  The Dekker argument is unchanged: a
validating reserver reads either the old limit or the new one, and the new
one, being not below the old, fails fewer validations, each of which was
correct against the old limit.  A lowering below the usage a force made is
`EBUSY`; the equal value is accepted.  Every token reservation and every add
is refused (`c + n > l`, counted in `failcnt`) while the level is above its
limit, so the usage can only come back down.

### 11.6 Misuse

Counted under `kern.rdom.mem_misuse` with the token misuse, a KASSERT under
INVARIANTS, logged (rate limited) and ignored on a production kernel, and
skipped for the KASSERT only by the test kernel's survive knob (as in 4):

- `sub(n)` with `n == 0`, `n > RDOM_MEM_MAX`, or `n` above the domain's own
  `mem_counted`.  Nothing at any level changes.
- `add_force(n)` with `n == 0` or `n > RDOM_MEM_MAX`: nothing is charged.
- An owner that unpins while still holding bytes leaves the domain's counters
  above what any owner will ever subtract, so the reclaim assertion fires on an
  INVARIANTS kernel when the domain is freed; production keeps no stale
  state in the domain (it is freed; no use after free: the counters are only
  statistics), but its bytes would stay charged in every ancestor for good.
  The reclaim therefore counts a misuse, logs, and subtracts the residual from
  every ancestor (`rdom_mem_return_residual`; review 1, L2; case c4d).  The owner is responsible; E4a asserts `resident_page_count ==
  0` before its unpin.  The test driver refuses the unpin of an owner whose
  tally is not zero (`EBUSY`), as the VM owner will assert.

`add` with a bad `n` is `EINVAL`, not misuse, as for `reserve`.

### 11.7 Force

`rdom_mem_add_force(rd, n)` charges every level whatever the limits are, for
the caller that cannot refuse: an insertion site with no failure path whose
action the caller must complete.  Per level: `fetchadd(charged, n)`, fence,
load the limit; a level now above its limit counts one `mem_overcommit`, and
`kern.rdom.mem_overcommit` counts the calls that left any level over.  It is
not a refusal (`failcnt` does not move).  The fence is the reserver's, so the
Dekker pair holds against a concurrent lowering: either the setter sees the
charge (`EBUSY`) or the forcer sees the new limit (overcommit counted).  Pause
points `mem_before_cas` and `mem_after_cas` are in it (cases c6a, c6b).

Who may call it (this is the contract E4a's table of insertion sites must
meet; this slice only provides the call): a caller with no way to return a
refusal to a user-visible action *and* that must complete (page-in for a
vnode, swap-in and pageout paths, kernel-context insertion).  A fault, a
tmpfs or shm growth, a madvise and any other site with an errno must use
`add`.  `mem_overcommit` is a lower bound of the forced charges that went
over a limit: a forcer that runs while `rdom_mem_set_limit()` has published a
lowering it is about to refuse (it must publish before it can read the usage,
the Dekker order) reads the lowered limit and counts, though the limit that
stands afterwards was not exceeded.  The same transience gives the spurious
EBUSY and ENOMEM of rev 3 (review 1, M2).  So an E4a case that asserts
`kern.rdom.mem_overcommit == 0` must not change limits while it runs; c11, which
flips limits, asserts nothing about it and c12 does not flip.  Force does not evade the limit: every new
`add` and reservation is refused until the usage is under it again, so a
domain cannot ratchet itself further than the forced sites let it.  The
design for reclaim at those sites is E4b's.

### 11.8 Hierarchy, teardown, moves

Charges propagate to every ancestor but the root, inclusive of descendants, as
E1 does (D-E1-1); a refusal at any level leaves nothing at any level.  The
root and `NULL` are not charged.  Teardown: the pin keeps its domain and
parents allocated after retirement and after every handle is closed (case c8);
the last `sub` and the last unpin free them, and the reclaim asserts the
counters are zero.  A process moving between domains (`rdom_join`, jail
attach) changes no counter in this slice: there is no hook; E4's rule (an
object keeps its creator's pin, a new object takes the new domain) is E4a's.
The rdom lock order is E1's: nothing takes `rdom_lock` and then an object lock
(`rdom_lock` is a leaf).

### 11.9 Batching: not in this slice

E4 asked for a per-CPU stock of pages with an IPI drain.  It is left out
because the ordering and exactness cannot be shown sound in this slice:

- A stock held for CPU k is a charge already in `charged` (so Dekker is not
  endangered: an accepted charge is visible before the fence) but it is *not
  usage*.  A refusal at `charged + n > limit` while stock sits idle on other CPUs
  is a false refusal of up to `NCPU * stock` bytes per domain, which breaks the
  exactness the E4 gate demands ("floor(L/PAGE_SIZE) pages, then SIGBUS").  The
  fix is to drain the stocks of every CPU before a refusal is final, which is an
  IPI rendezvous (or a sleep) in a context holding a VM object lock, in a path
  that must not sleep, and a limit lowering needs the same drain to learn the
  real usage.
- A per-CPU, per-domain stock needs an array in every domain
  (`mp_ncpus * sizeof(stock)`, allocated or leaked), a reclaim that returns
  stocks before it frees, CPU hotplug and migration between the choice of the CPU
  and its use (a critical section), and the stock of a retired domain.
- Nothing here has been measured.  The cost question is open (11.11), and the
  owner decision "performance later on a quiet bhyve host" applies.

What E4a can do without it: `n` is any number of bytes, so a fault that
populates several pages (fault-around, `vm_object_populate`, a tmpfs write of
many pages) charges once.  If measurement then shows the per-page cost matters,
a stock can be added to this interface behind the same calls, with its own
design and its own review of the drain; the interface does not preclude it
(the stock would live in the pin).

### 11.10 The production knob

`RDOM_KNOB_MEMORY` stays `EOPNOTSUPP`, `RDOM_CAP_MEMORY` stays 0 and
`kern.rdom.features` has no memory bit: no kernel code calls the counted
interface, so no limit set through it could be enforced on a process.  The
cases that set a limit do so through the test driver (`RDOM_TEST_MEM`), which
exists only in a kernel built with `RDOM_FAULT_INJECTION`.  Case m10 and m11
(counters 0 after a member maps, touches, forks and execs; the knob refused)
run unchanged on every kernel.  The only production-visible additions are the
two `rdom_state` fields (always 0) and the sysctl `kern.rdom.mem_overcommit`
(always 0).

### 11.11 Cost with no limit

No domain (`NULL`): the owner's one test; nothing else.  A domain with no
limit anywhere: `add` at depth d, d > 1: d loads of (charged, limit) in the
read-only pass, then per level a compare-and-set, a full fence and a load of
the limit, then d + 1 atomic adds (committed per level, counted once): about
d CAS + d fences + (d + 1) fetch-adds + 2d loads; for d = 1 (a child of the
root, no pass): 1 CAS + 1 fence + 2 adds.  A committed token costs a
reservation (the same CAS and fence) plus d adds at commit.  `sub` costs 1 CAS
(on the owner's domain's `mem_counted`) and 2 fetch-adds per level, no fence.
These are the counts per page for E4a, not measurements: nothing was timed
(host load 15 to 50, QEMU TCG guests; a quiet bhyve host is the standing
requirement).  The committed counter is a second shared word per level that
every CPU of every pod below an ancestor writes, so ancestors are contended
lines; E4a decides whether to count pages in the object instead and charge in
batches of n.

### 11.12 Test driver additions and the test table

Under `RDOM_FAULT_INJECTION` only (`sys/sys/rdom_faultinj.h`; the ledger row of
`sys/conf/test-options` is unchanged: no new `debug.rdom.*` name, the existing
pause points are used): `RDOM_TEST_MEM` ops 9 to 17 on a pool of
`RDOM_TEST_OWNERS` (64) owners, each a pin and a tally of its bytes (the
owner's books): `OWN_PIN` (by descriptor), `ADD` (returns the validated total
and limit), `FORCE`, `SUB` (the call goes through whatever the tally says, so a
test can over-subtract; the tally clamps at 0), `UNPIN` (`EBUSY` while the
tally is not 0), `STATE`, `SUB_ALL`, `FORGET` (zero the tally only),
`ABANDON` (unpin all, subtract nothing, for after a mutation); `DRAIN` takes
`RDOM_TEST_F_NO_OWNERS`; flag `RDOM_TEST_F_UNDER_OBJLOCK` makes an `OWN_` call
with a `vmobject`-named rw lock held.  New mutation switches
(`debug.rdom.mem_mutate`): `SUB_NO_UNDERFLOW` 0x40, `ADD_NO_LIMIT` 0x80,
`COUNTED_NO_ANCESTORS` 0x100, `FORCE_NOT_COUNTED` 0x200.

Cases (all in `tests/sys/kern/rdom_mem_test.c`, K = test kernel).  "rc" cases
are red twins: the same check function with one mutation, must fail at the
named condition.

| Id | Case | Red twin |
| --- | --- | --- |
| c1 | pin, add, sub arithmetic; pin counts in `charges`; token + counted share usage; owner books; root takes no pin | |
| c2 | exact limit: shared with a token, page units (10 of 10 pages, not 11), n=0 and above MAX EINVAL, no wrap, failcnt per refusal | rc2: add ignores limits |
| c3 | tree: child charge in the parents, refusal at the pod or the child leaves nothing anywhere, sub propagates, conservation C1 at every step, lowering below children's sum EBUSY | rc3: counted calls stop at the domain |
| c4 | misuse: sub 0 and sub over the total counted, nothing changes at any level; over-subtract hidden by another owner's bytes is not caught (the documented limit) and the next one is | rc4: over-subtract passes |
| c4b | INVARIANTS: over-subtract panics (one-shot stage, as m12) | |
| c5 | force: under the limit not an overcommit, over it counted at each level it ends over (and once globally), not a refusal, add and token refused while over, lowering below usage EBUSY, raise under usage accepted, equal accepted, back under by sub, unlimited level never over | rc5: forced charge not counted; rc5b: the old always-check limit rule (c5's accepted raise fails) |
| c6a, c6b | Dekker for force: charged-then-parked, lowering EBUSY; limit lowered then forcer resumes, overcommit counted | rc6a: setter ignores usage; rc6b: not counted |
| c7a, c7b | Dekker for the counted add (before the CAS: lowering takes, add fails and leaves nothing; after: lowering EBUSY, add succeeds) | rc7a: no validation; rc7b: setter ignores usage |
| c8 | pin outlives retirement and closed handles, parent too; sub and unpin free them; pin alone holds a domain | rc8: pin not in the refs |
| c9 | counted calls and the freeing unpin under a `vmobject`-named rw lock (WITNESS exercise) | |
| c9b | as c9 for a domain with a CPU policy: the unpin that frees it, by a thread that may not sleep, destroys no CPU group inline | (red on the kernel before the fix: the counter moves) |
| c4d | an unpin with bytes held: the reclaim returns them to the ancestors and counts a misuse (kernel without INVARIANTS) | (red before the fix: the parent keeps them) |
| c10 | two concurrent subtracts lose no update | rc10: plain read-modify-write, parked inside it |
| c11 | stress: 8 threads, 4 domains in a tree, add/sub/sub_all while a flipper lowers and raises limits; per success `after <= limit`; at quiescence owners' books == counted, C1, no domain over its limit; drain leaves 0 | |
| c12 | stress with forced charges on small limits: C1 and books exact, overcommit seen | |

Not covered by a red twin and why: c9 (a WITNESS report is on the console, not
in the case), c11 and c12 (their failure condition is data-dependent; the
deterministic twins are c10, rc3, rc10), the memory-order claims of 11.4 (not
testable on amd64 TSO).

### 11.13 Unproven, out of scope

- arm64 and riscv64 weak-memory behaviour: compiled only (11.4).
- The WITNESS order object lock then `rdom_lock` for the real `vm_object`
  lock, and the reverse never happening anywhere in the kernel: c9 shows only
  that the orders of one guest run are consistent.
- Cost (11.11).  Batching (11.9).
- Per-owner underflow detection beyond the domain total (11.3).
- Whether E4a's force sites need a different contract than 11.7.

### 11.14 Evidence (slice E4-0, branch `kern/rdom-e4-0`)

Commits on dev 33f906dbd77: `6471f888ed6` tests, driver, layout and a stubbed
(accounting-nothing) counted interface (the red stage; not meant to merge as a
separate state); `4e47991c8a5` the implementation and rdom.4; `43804c8d379`
test fix (a refused ioctl copies nothing out); `c19f7ba4ffa` production
kernel pins the new counters at 0; `fc04213ba87` c4c.  Kernel sources at the
tip equal those of `4e47991c8a5` (later commits touch tests only).

Red (stub kernel `6471f888ed64`, GENERIC-TEST, `red1`): rdom_mem_test 23/47;
every new case that needs accounting failed (c1-c5, c8-c12, rc3, rc10) or
timed out at 300 s because the parked thread never arrived (c6a/b, c7a/b and
their rc twins: no pause point reached on a stub).  The old m*/r* cases pass,
as on dev.  The rc2/rc4/rc5/rc8 twins pass on the stub (their check already
fails there): the twins prove nothing on a stub, only on the real kernel.

Green (real kernel, clean ident `...n288603-4e47991c8a53`; load 15-50):

| Run | Kernel | Result |
| --- | --- | --- |
| green1 | GENERIC-TEST, rdom_mem/rdom/member/cpu/kinfo suites | 154/163; c2 and c5 failed (the refused-ioctl test defect, fixed in `43804c8`), x10 (recorded E1 load flake), rdom_cpu_test:c13_migration (E2 calibration test, see below); no WITNESS report |
| green2 | GENERIC-TEST, mem suite + c13 + x10 | 44/49: all mem cases pass, x10 passes alone, c13 fails again |
| gt3 | GENERIC-TEST, rdom_mem_test at tip tests | VM_CLEAN 43/48 (5 skipped by tier: c4b, m12 panic runs; c4c, m11, m5c production) |
| tnd1 / tnd2 | GENERIC-TEST-NODEBUG (RDOM_FAULT_INJECTION, no INVARIANTS) | VM_CLEAN 79/82 and 45/48; c4c and m5c pass (counted and token misuse logged, ignored, counters unchanged) |
| nd1 | real GENERIC-NODEBUG | VM_CLEAN; m10, m11 pass, driver cases deferred by tier |

c13 (E2): `charged` is 2.8 times the calibration's `expect` against a bound of
2.0; the calibration (loops per ms of a pinned loop) is taken at a different
host load than the migrating run.  Nothing in E4-0 touches CPU accounting.
The dev control run (same test, dev 33f906dbd77 kernel built, stage `5BSD-e40-stage-ctl` ready) was NOT run: the guest queue did not grant a slot.  c13 is therefore unattributed by pair, only by reading (no CPU-accounting code changed).

arm64 and riscv64 GENERIC `buildkernel` (own objdirs, `-Werror`, kern_rdom.c
compiled): XK_OK_arm64, XK_OK_riscv; only an unrelated openzfs
unused-function warning.  The test driver is not compiled there (no
RDOM_FAULT_INJECTION in GENERIC).  Nothing was booted on either.

### 11.15 Review 1 and the gates at the merged tip

Review 1 (`reviews/rdom-e4-0-review-1.md`) found M1 (the freeing unpin could
sleep: 11.2), M2 (overcommit is a lower bound: 11.7) and lows L1-L5, all
addressed in 11.2, 11.3, 11.6, 11.7, the 11.12 table and the code.  Commits
after the first review: `82580a805e5` tests red-first, `24e3dda5bcc` the fix,
`4704539b9a2` a test-driver defect found by the red run (a leaked pin kept its
tally), then the merge of dev (kern/rdom-e2n, `ee0b74adae1`) as `0fd78ff26a8`.
The merge conflicted in `rdom.h` (E2N's CPU comment), `kern_rdom_cpu.c` (E2N's
`rdc_phantom_forget` moved into `rdom_cpu_destroy`, the task side of the split)
and the test-options row.  `rdom_state` is 272 bytes (dev 256 plus the two
fields); `rdom_info` 288, `rdom_next` 312 (CTASSERTs in `kern_rdom.c`).

Red (kernel `...n288607-82580a805e5c`, GENERIC-TEST-NODEBUG, run red2):
c9b failed at `cpu_nosleep_count() == n0` (the unpin destroyed the group on a
thread that may not sleep) and c4d failed (the leaked bytes stayed in the
parent); rc5b passed (the old always-check rule fails c5's raise).  c5 also
failed in that run, after c4d, from the driver defect fixed in `4704539`.

Green, kernels built from the merged tip `0fd78ff26a8` (clean ident), runs at
host load 10-30 unless noted:

| Run | Kernel | Suites | Result |
| --- | --- | --- | --- |
| gt5 | GENERIC-TEST | rdom_mem, cpu, rdom, member, kinfo | 181/190; every rdom_mem case passes (c9b and rc5b included); `rdom_cpu_test:c11_stress` and `n11_nested_stress` failed (`s.members == 0` after a bounded 10 s wait) |
| gt6 | GENERIC-TEST | c11, n11, c13 | c11 and c13 pass; n11 failed at `t.parked == 0` of the nested group (host load 30) |
| gt7 | GENERIC-TEST | c11, n11 | VM_CLEAN, both pass (3 and 4 s, load below 10) |
| ctl4 | dev `ee0b74adae1` GENERIC-TEST | c11, n11 | both pass (load about 2); not clean only through the control kernel's own tier tokens |
| nd3 | real GENERIC-NODEBUG | rdom_mem, rdom, kinfo | VM_CLEAN; m10 and m11 pass (new counter pins), driver cases deferred by tier |
| tnd5 | GENERIC-TEST-NODEBUG | rdom_mem, rdom, cpu | 140/145, 4 skipped by tier; every rdom_mem case passes (c4c, c4d, m5c included); one failure, E2's red twin `rdom_cpu_test:r3_honor_stale_credit` ("the check passed with the mutation on") at host load peaking at 80 |
| pan2 | GENERIC-TEST | c4b | the guest panics with `rdom 2: counted charge change of 101 bytes, 100 counted` (VM_NOT_CLEAN by design) |

The c11 and n11 failures in gt5 and gt6 are E2N test timing under host load (a
bounded retry on member exit; a parked counter read at once): they pass at the
same tip when the host is quiet (gt7) and on dev (ctl4, also quiet); no counted
charge or CPU group destroy is involved (the unpin task only frees a domain
that has no members).  Not paired at equal load: unproven.  The earlier
pre-merge runs (`gt4` GENERIC-TEST 116/123 clean, `tnd3` GENERIC-TEST-NODEBUG
80/83 clean, `nd2` NODEBUG clean) are at `24e3dda5bcc`/`4704539b9a2`; the merge
changes only CPU-group code and tests.

Qemu guests were killed twice by another lane's `pkill` (tnd4, ctl3); both were
rerun.  arm64 and riscv64 compile checks (pre-merge, XK_OK_arm64 and
XK_OK_riscv) are not repeated at the merged tip: see the report.

### 11.13 additions

- The unpin's free of a CPU group moved to a task; a domain's memory outlives
  the unpin by that task (nothing can reach it).
- The weak-memory orderings of 11.4 and the arm64 stress run stay E4a gates.
