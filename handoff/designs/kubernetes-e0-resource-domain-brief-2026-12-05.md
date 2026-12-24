# E0 brief: pod resource domain foundation

Status: implementation brief for owner review, 2026-12-05. No kernel code is
written, built or run by this document. Parent plan:
`kubernetes-enforcement-plan-2026-12-05.md` (owner took all recommendations on
2026-12-05, including decision 1: audit the rdom draft and adopt it if it
fits). Audit outcome below. Base: `/usr/src` dev 5e09d98bded.

## Outcome of decision 1: adopt the rdom draft with changes

Audit of `rdom-k0-source-r2` (k0.patch) and `5BSD-k8s-rss-fixture-source-r6`
(`kern_rdom.c` 521 lines, `rdom.h`; r4 and r6 identical): keep the registry
and jail-association skeleton (immutable parent chain, id and key trees,
lock order allprison_lock then rdom_lock, no-sleep release). It does not meet
four parts of the contract and E0 must add them:

| Gap in the draft | E0 requirement |
| --- | --- |
| Rights are "root and not jailed" re-checked on every ioctl; no per-descriptor configure/observe/attach/delete | Descriptor rights, reusing the jail descriptor vocabulary (`DTYPE_JAILDESC`, `cap_jail_set_rights`, `cap_jail_attach_rights`, `kern_jaildesc.c`), not a parallel Capsicum ioctl-token scheme |
| Counters under one mutex; objects never freed; 16384 entries per boot including tombstones then ENOSPC | Real reference counts and reclaim: free when retired, unreferenced and empty; ids stay non-recycled (64-bit id plus boot nonce) so no reuse inherits accounting; tombstones only as long as a stale open could exist |
| Membership only through `cr_prison`; no per-process or per-thread reference; host processes cannot be members | A pinned reference per process and thread: charge anchor for CPU and memory |
| `rdom_prison_enter` checks retired then proceeds without a reference | Take the reference under the domain lock before the check result is used |

Also fix: leftover unbound intents after a copyout failure consume entries;
`rdom_fd_get` fallback skips the command-token check (dead if CAPABILITIES is
mandatory, so delete it); `PRIV_RDOM_ADMIN` is 713 and must be renumbered
against current `priv.h`; the ioctl embeds a userspace out-address (replace by
a returned descriptor or fixed-size reply); a root-only `/dev/rdom` is
unusable from a jailed CRI-O, so access goes through descriptor rights and an
opener with authority, not ambient root.

The patch no longer applies: hunks fail in `kern_jail.c` (about :3271), `file.h`
(:81) and `tests/sys/kern/Makefile` (:189). Its base is fb399ce698bb. The owner's
uncommitted drafts touch `kern_jail.c` (`prison_racct_modify`, next to the
racct detach hook) and `tests/sys/kern/Makefile` (`jaildesc_affinity_test`).
Rebase on a clean dev worktree under `/usr/obj`; never edit those drafts, and
record any overlap as a merge note.

## Membership design (the part that is new)

Carrier: a per-process pointer in `struct proc` to the domain (plus thread
access through `td_proc`), not `td_ucred`. Credentials are copied constantly
and are not the right lifetime. Rationale from the hook map: `fork1` takes
`crcowget`, `thread_create` takes `thread_cow_get`, but domain identity must
not change when a credential is replaced.

Publication points (from the code map, file:line against dev):

| Event | Where | Rule |
| --- | --- | --- |
| fork | `do_fork` in `kern_fork.c`, next to `prison_proc_hold` (:514), before `sched_add` (:982) | child takes a reference before it can run. `do_fork` is called from `fork1` (:1280) after every failure path (fail0/1/2, :1285-1293) and nothing after :514 can fail, so there is NO undo in fork1 (rev 1 said fail0/fail1: wrong). The source of the domain is fixed in "Rev 2 decisions" 2 |
| thread create | `kern_thr.c` `thread_create` (starts :191): near `thread_cow_get` (:239), before `sched_fork_thread` (:256) | thread uses the process reference; no per-thread count needed until a controller charges threads |
| exec | `kern_exec.c` (not yet read; first task) | membership persists across exec; verify no point resets it |
| jail attach | `do_jail_attach` (`kern_jail.c:3247`), commit point `proc_set_cred` under `PROC_LOCK` (:3324) | no `PR_METHOD_ATTACH` hook: it fires before the commit (:3284) and the revert (:3371) calls the OLD prison's methods, so a hook cannot tell forward from revert. Call `rdom_proc_attach(p, pr)` directly beside `proc_set_cred`; acquire the new reference earlier (before the lock) and drop it on every failure exit before the commit (`e_revert_osd`, `cpuset_setproc_update_set`); the post-attach dying-prison SIGKILL (:3350) must still leave the release correct |
| process exit | `kern_exit.c`: `prison_proc_free` call at :827 (under PROC_LOCK and the parent's lock, mutexes not spin) | mirror `prison_proc_free` (`kern_jail.c:3606`): defer the last release to a task. `sched_exit` (:849) is not the hook point; `sched_throw` (spin lock held) is thread exit and must never free |

Do not read the domain through the prison in any scheduler or VM hot path.
The domain pointer lives in `struct proc`; the prison holds its own pinned
reference (OSD slot, as dq does in `kern_dqres.c:4289-4310`, allocated lazily
under allprison_lock exclusive).

## Lifetime and teardown

- Object states: ALIVE, RETIRED (no new members), DEAD (all references gone).
  Retire marks and fences; free happens only at DEAD and empty.
- Final releases are deferred out of spin and tdq context to a taskqueue.
  `prison_free` itself can sleep (`vrele`), so it is never called from a
  scheduler path. Never take `allprison_lock` or `pr_mtx` from a thread, tdq
  or racct lock.
- Generation-check every deferred callback so a delayed release cannot touch a
  reused identity.
- Failed jail creation reaches `PR_METHOD_REMOVE` with the prison INVALID
  (fixed in e545f7f617f): the release must be correct for a prison that was
  never ALIVE.
- A dq-bound jail can fail creation with EAGAIN: bind order with dq must be
  stated and tested.

## What E0 does not do

No quota, weight, memory limit, charge hook, or scheduler change. Any attempt
to configure a policy is rejected with a documented errno, and the enforcement
feature bits report zero. The CRI-O and kubelet fail-closed gates stay.

## Checks to run first (not yet done)

1. Read the exec path in `kern_exec.c` and state where membership is carried.
2. Decide whether `osd_call` (rmlock) is sleepable; if not, no allocation or
   sleep in the domain's OSD methods.
3. Read the owner's `jaildesc_affinity` and cpuset drafts so the domain's
   descriptor rights and the jail descriptor model do not diverge.
4. Check `build-bsd` (`usr.sbin/bsd-build/build-bsd.c`, backend, staging,
   verification helpers, tests, manual): a new device, kernel option, test tier
   or package content changes build inputs and must update those in the same
   change.

## Tests (kernel-side, VM only, capability plane on, INVARIANTS+WITNESS)

- Identity: ids never reused across create/retire/free; a stale open gets ESTALE.
- Rights: observe-only descriptor cannot configure, attach or delete; a
  descriptor passed to an unprivileged process grants exactly its rights.
- Membership: fork, thread create, exec and jail attach carry the reference;
  failed fork and failed attach leave counts unchanged (fault injection).
- Lifetime: retire with members present; last member exit frees; unload and
  forced jail removal; no use after free under stress; reference counts return
  to baseline.
- Concurrency: attach racing fork and exit; retire racing attach; two threads
  opening the last reference.
- Policy rejection: every policy knob returns the documented errno.
- No-policy baseline: scheduler and fork fast paths unchanged (inspect, and
  bounded-cost microbench only; performance claims wait for the quiet bhyve
  host).

## Gates

Ready review of this brief, then implementation in a dedicated `/usr/src`
worktree under `/usr/obj`, then a ready kernel review, then VM tests passing
under INVARIANTS+WITNESS with the pre-change comparison for any shared path
touched (fork, exec, jail attach, exit). Nothing installed on the host and no
reboot. Commits end with the Co-Authored-By line only.

## Handoff to the implementer

Start with checks 1 to 4, write the invariant and lock-order specification as a
short section appended here, write failing tests, then rebase the draft and
add the four missing parts in the order: rights, refcount and reclaim,
membership, rebase fixes. Report the lock order you prove, not the one you
intend.

## Rev 2 (2026-12-05): changes after design review 1 (NOT READY)

Review 1 checked the brief against dev and found the items below. The in-place
corrections above (fork undo, thread and exit hook points, direct attach call)
are rev 2 text. The rest are decisions the brief now makes.

### Split: E0a and E0b

- **E0a**: object, descriptor, rights, creation authority and quota, reclaim,
  observation, tests. No process membership; jails may bind a domain as in the
  draft. Reviewable on its own.
- **E0b**: process membership hooks (fork, attach, exit, host join). Starts only
  after E0a has a ready review. The rest of this section says what E0b must do.

### Rev 2 decisions

1. **Where the pointer lives (E0b).** `struct proc` field outside both the
   zeroed (`p_startzero`..) and copied (`p_startcopy`..) ranges in `proc.h`
   (about :733-789), so zone reuse and the `bzero` at `kern_fork.c:514` cannot
   clobber it. Stated and tested.
2. **Fork source.** The child's `p_ucred` and prison come from the forking
   thread's `td_ucred` (`crcowget`, :1254), so a domain copied from `p1->p_rdom`
   can disagree with the prison if a sibling thread has committed
   `proc_set_cred` (:3324) while this thread's `td_ucred` is stale. Rule: for a
   jailed process derive the child's domain from
   `p2->p_ucred->cr_prison->pr_rdom`; for a host process copy `p1->p_rdom`
   under `PROC_LOCK(p1)` in the same critical section as the other p1 reads
   (:495-507), taking the reference there. Invariant tested: a jailed process's
   `p_rdom` equals its prison's binding unless explicitly joined (point 3).
3. **Host processes (kubelet, CRI-O) join explicitly.** New operation
   `rdom_join(fd)` on a domain descriptor (ioctl or syscall; choose with the
   rights design): requires the attach right, runs under `PROC_LOCK`, fails if
   the process is jailed and the domain is not an ancestor-compatible binding,
   moves nothing implicitly, and is inherited across fork and exec like any
   membership. When a jail is bound to a domain after it already has
   processes, existing members are NOT moved implicitly; an explicit
   `rdom_join` per process (or bind-before-first-process, enforced) is
   required, because `pr_proclist` is under `allproc_lock` and
   `prison_proc_relink` runs after the `PROC_LOCK` commit.
4. **Rights.** Jail rights are three fixed Capsicum bits (`CAP_JAIL_ATTACH`,
   `CAP_JAIL_REMOVE`, `CAP_JAIL_SET`, `capsicum.h` :352-356), there is no
   observe right, and `jaildesc_find` is wired to `DTYPE_JAILDESC`. So the
   domain is a new `DTYPE_RDOM` with its own `fileops`, `DFLAG_PASSABLE`, and
   its own rights: configure, observe, attach, delete. This needs new bits from
   the unused Capsicum pool, an ABI change: **owner decision D9**, recommend
   yes. Specified: passing and `cap_rights_limit` narrowing, behaviour in
   capability mode, jailed openers allowed (the draft's `jailed() -> EPERM`
   goes away; authority comes from the descriptor, not from being unjailed).
5. **Creation authority and exhaustion.** Creating a domain needs
   `PRIV_RDOM_CREATE` (new; `_PRIV_HIGHEST` is 713 and must be bumped, not
   merely renumbered), a per-creator and global count cap, and nesting depth
   `RDOM_DEPTH_MAX` 32 from the draft. An unprivileged creator must not be able
   to exhaust the registry; the draft's global ENOSPC cap alone is a DoS.
6. **Complete lock order (to be proved, not assumed).** Place and justify
   `allprison_lock`, `pr_mtx`, `allproc_lock`, `proctree_lock`, `PROC_LOCK`,
   `rdom_lock`; state whether `rdom_lock` may be taken with `PROC_LOCK` held
   (the attach and fork hooks take it there, so it must be below `PROC_LOCK`);
   `rdom_lock` is a leaf mutex, never held across sleep or prison free. Final
   release order is prison last-free then domain release, never the reverse; a
   domain pinned only by a prison OSD slot is released from the OSD destructor
   path, tolerating a NULL binding.
7. **OSD methods do not sleep.** `osd_call` takes an rmlock (non-sleepable,
   `kern_osd.c:225`), confirmed. Allocation follows the dq model
   (`kern_dqres.c:4295-4312`): lazy, `osd_reserve`, set under `allprison_lock`
   exclusive.
8. **State machine detail.** `rdom_prison_enter` takes its reference under
   `rdom_lock` and fails if RETIRED at that instant; retire waits for no one
   (existing members keep running), and retire-then-attach races are a tested
   case. A domain id stays reachable (ESTALE on open) only while a tombstone is
   needed; ids are never recycled.
9. **dq bind order.** dq creation can fail with EAGAIN at `PR_METHOD_CREATE`
   (:2331). Order: the domain binds after dq's create succeeds, and
   `rdom_prison_release` runs on every create-failure path including an
   INVALID prison reaching `PR_METHOD_REMOVE` (:4143, `allprison_lock`
   exclusive, so `rdom_lock` sits below it).
10. **Linuxulator, procdesc, vfork.** `linux_clone`, `pdfork` and `RFSPAWN` all
    go through `fork1`, so the single hook in `do_fork` covers them. Tested:
    vfork with `RFMEM|RFPPWAIT` (shared vmspace, per-proc reference, fine).
11. **Observation.** E0a exposes per domain: id, parent, state, member
    process count, bound prison count, handle count, via a fixed-layout reply
    guarded by the observe right. CTASSERT sizes; no embedded user addresses;
    `COMPAT_FREEBSD32`: not supported (5BSD runs no 32-bit); stated.
12. **RACCT/RCTL and jail rename/reroot.** Domain identity is independent of
    jail name, so rename does not touch it. E0 does not change `pr_prison_racct`
    or `racct_proc_ucred_changed`; the interaction is "none yet" and tested as
    unchanged. `reboot -r` and vnet teardown: the domain survives while any
    handle or member exists; the test confirms reroot does not leak counts.

### Additional tests required

Fork racing `jail_attach` (the :2 mismatch); exit racing retire; `KASSERT`
underflow on double release under INVARIANTS; unload (the base-kernel hook
points need an unload-safe stub when the module is absent); a jailed process
creating a domain with a descriptor right; fd passing with rights narrowing;
the dq EAGAIN bind order; E0b: failed attach leaves counts unchanged (injected
at `e_revert_osd` and `cpuset_setproc_update_set`).

### Still unverified (first tasks for the implementer)

Exec path (`kern_exec.c:1148` `proc_set_cred` replaces credentials only, so a
`struct proc` pointer should persist, but this is not proved); whether
`thread_single` fully excludes a sibling `fork1` between :497 and :1254; the
owner's `jaildesc_affinity` and cpuset drafts; `build-bsd` impact; the draft's
remaining ~300 lines; that the patch applies after a rebase.

### Owner decisions added

D9. New `DTYPE_RDOM` descriptor with its own rights (configure, observe,
attach, delete), taking new bits from the unused Capsicum pool (ABI change).
Recommend yes.
D10. Host processes join explicitly through `rdom_join(fd)`; no implicit
migration of existing jail members. Recommend yes.
D11. Split E0 into E0a (no membership) and E0b (membership). Recommend yes.

## Rev 3 (2026-12-05): changes after design review 2

Review 2 verdicts: **E0a READY** (with N5, N6, N7 below), **E0b NOT READY**
(N1, N2, N3, N4). Findings 1, 4, 7, 8 resolved; 2, 3, 5, 6, 9 partly. Rev 3
replaces rev 2 decisions 2 and 3 with one membership model and fixes the rest.

### Membership model (replaces rev 2 decisions 2 and 3; closes N1, N2)

Membership is sticky, per-process state: `p_rdom` is the process's domain or
NULL. A process never leaves a domain and never hops to another one.

- **Fork** copies `p1->p_rdom` under `PROC_LOCK(p1)` in the same critical
  section as the other p1 reads (kern_fork.c :495-507), taking the reference
  there. Nothing is derived from the prison or from `td_ucred`, so the stale
  `td_ucred` window cannot produce a domain/prison mismatch. The invariant
  "p_rdom equals the prison binding" is dropped; the invariant is: a process is
  a member of at most one domain, for life.
- **`rdom_join(fd)`** requires the attach right. Allowed from host and jailed
  processes. Succeeds if `p_rdom` is NULL (sets it) or already the same domain
  (no-op); EPERM if the process is already in a different domain. Runs under
  `PROC_LOCK`. Joining is inherited by fork like any membership.
- **`jail_attach`** into a jail bound to domain D: if `p_rdom` is NULL it
  becomes D; if it is D, no change; if it is a different domain, EPERM, decided
  BEFORE the commit and taking the existing pre-commit failure path (so no
  half-attach). Into an unbound jail: `p_rdom` is unchanged (a limited
  process cannot escape its limits by entering an unbound jail). The check and
  the set happen inside the `PROC_LOCK` region at :3324; the implementer must
  prove no sibling can change `p_rdom` in between (single-threaded by
  `prison_attach_thread_single`, :3376; `rdom_join` also takes `PROC_LOCK`).
- **exec and set-id** keep `p_rdom` (a controller's limits are not an escape
  hatch); first implementation task is to read `kern_exec.c` and prove it.
- **Bind-before-processes** is enforced, not assumed: binding a domain to a
  jail is refused (EBUSY) when the jail has any process (`pr_proclist`
  nonempty), checked under `allprison_lock` exclusive; the race with a
  concurrent attach is a tested case. `pr_uref` is not a membership count.
- **Initialisation**: `proc0` and all kernel processes start with
  `p_rdom == NULL` (fork1 children of `proc0` inherit NULL). Stated and tested.
- **Thread create**: no action (membership is per process). The hook-table row
  is "none" (N4).

### Rights bits (closes N3)

Four new Capsicum rights taken downward from the top of index 1 per the 5BSD
convention (capsicum.h:359): `CAP_RDOM_CONFIGURE`, `CAP_RDOM_OBSERVE`,
`CAP_RDOM_ATTACH`, `CAP_RDOM_DELETE` = `CAP_UNUSED1_50` down to `_47`.
`CAP_ALL1` (:372) is widened to cover them, because
`cap_rights_is_valid` (`subr_capability.c`:306-318) rejects bits outside
`CAP_ALL`. Update list: `capsicum.h`, sysdecode/capnames, cap_rights tests,
`fdops_test.c`, `posix_fadvise_cap_test.c`, libc consumers (a full grep is a
first task). This is a header/compile-time ABI change only; old binaries
built with the narrower `CAP_ALL` cannot carry the new bits, acceptable
pre-1.0 and stated in the manual.

### E0a corrections (closes N5, N6, N7)

- **Prison binding storage (N5).** The binding is set once, under
  `allprison_lock` exclusive, while the jail has no processes, and is immutable
  afterwards; reads need only a pinned prison (readers hold `allprison_lock`
  shared or a prison reference). Say OSD slot or a plain `struct prison`
  field, not both: use the `pr_rdom` field as the draft does, protected by this
  rule, with the destructor tolerant of NULL. (OSD is for state that needs
  per-module lifetime; this does not.)
- **Test list (N6).** E0a tests use binding, handles, ESTALE, rights, unload,
  exhaustion, double release. Member-process tests (last member exit, failed
  fork, member counts in the observation reply) move to E0b. The observation
  reply in E0a carries id, parent, state, prison count, handle count.
- **Jailed creators (N7).** Add `PRIV_RDOM_CREATE` (and admin if still needed)
  to `priv.h` (bump `_PRIV_HIGHEST` from 713) and give it an explicit entry in
  the `prison_priv_check` allow list, since unlisted privileges are denied in
  jails. Per-creator quota keyed on the creator's `cr_ruidinfo` (count of live
  domains) plus a per-prison cap and the global cap; E0a tests exhaustion by an
  unprivileged and by a jailed creator. The dq EAGAIN bind order (rev 2
  decision 9) is an E0a test, because jail binding is E0a.

### Lock order to prove

`allprison_lock` -> `pr_mtx` ... and `PROC_LOCK` -> `rdom_lock`, with
`rdom_lock` a leaf. Compatible only if `allprison_lock` is never taken under
`PROC_LOCK`: true in `do_jail_attach`, which drops the sx at :3300 before the
commit; the implementer states and tests it. Release at `jail_attach` of the
old reference runs after the lock drops (deferred), because `proc_set_cred`
runs under `PROC_LOCK`.

### Status after rev 3

- **E0a**: ready for implementation once a rev 3 read confirms N5-N7 and D9 is
  recorded; implement in the order rights, refcount and reclaim, rebase fixes.
- **E0b**: NOT READY until review 3 of this rev 3 membership model. Open
  questions the review must answer: the exec read, the `thread_single`
  exclusion of a sibling `fork1`, and a proof that an `rdom_join` racing
  `do_jail_attach` cannot leave a process in two domains.

### Owner decisions (all recommended)

D9 (new rights bits, header ABI change), D10 (explicit join, now sticky
membership, no hopping, no implicit migration), D11 (E0a/E0b split).
