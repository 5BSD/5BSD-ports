# Review 4 of kubernetes-e5-runtime-enforcement.md (rev 4)

Reviewer: independent, read-only. Date 2026-12-13. Earlier rounds: `e5-design-review-1.md` to
`-3.md`. Verified against: the ocijail port patches (`patch-zz-lifecycle`,
`patch-zzz-create-channel`), the CRI-O checkout (`internal/oci/runtime_oci.go`,
`container.go`), `git show` of `sys/sys/rdom.h` on `dev`, `kern/rdom-e2n`, `kern/rdom-e4-0`,
`kern/rdom-e4`, and the cpu-parent CRI-O patch (`freeBSDPodCPU`). Not verified: r66 CRI-O,
the kubelet fork, conmon.

## Round-3 findings: status

- M1 (sweep): the single orphan rule (not kept; create lock free; no state or jail-less state;
  members==0 and prisons==0) is consistent now and closes the crashed-create leak. The 60 s age is
  gone. Checked the danger cases you listed: a pod domain whose infra container is alive has a
  `jailed` state with a `jid`, so rule 3 protects it even when all containers are stopped; a
  created-not-started container has `prisons==1`; a stopped container keeps its state (with
  `jid`) until `ocijail delete`, which retires the domain itself. The rule cannot retire a live
  domain through these paths. Two follow-ups below (F1, F2).
- M2 (`mem_oomerr` own domain): correct reasoning (a SIGBUS is delivered to a process, hence one
  domain). The "spare word" statement is true: `reserved[1]` after `members` is free in
  `rdom_state` on dev, `kern/rdom-e2n`, `kern/rdom-e4-0` and `kern/rdom-e4`. See L1 for the
  framing.
- M3 (stop persistence): verified that CRI-O's main-process stop reaches `ocijail kill` on
  exactly the two sites the design relies on, `StopLoopForContainer` (`runtime_oci.go:1001`,
  the stop signal, and `:1091`, the KILL loop); `signalContainer` (`:1361`, only caller `:1276`,
  SIGKILL -a for node-level PID namespace) runs after the oom test; exec-PID kills
  (`container.go:934`) go straight to the process and do not touch the main process. So `kill`
  is the only main-process stop path in this checkout. The restart-between-stop-and-status test
  now exists (6.3 step 4 (c), red-first).
- M4 (deterministic tests): variants (a)-(e) in 6.3 step 4 use barriers and are each
  falsifiable; the 6.1 CRI-O row now states the two timings per option. The retired-but-unfreed
  equality is dropped and replaced by a headroom measurement (see L3).
- M5: decision 4 is the owner's with A as the working assumption; the slice table is
  conditional. The overhead claim is TRUE: `freeBSDPodCPU` adds `overhead` memory only `if memory > 0`
  (`patch-zzzzzzzzzz-cpu-parent`, "memory += overhead"), so overhead-only pods are not rejected
  today and the withdrawal of rev 3's tightening is right. Stale text remains (L2).

## Medium (follow-ups for the E5-0 brief; none blocks the design)

### F1. The "new" create lock duplicates an existing one; reuse it (3.4, 8 E5-0)

ocijail already takes a per-container exclusive state lock for create:
`runtime_state::create()` opens the state lock with `O_RDWR|O_CREAT|O_EXCL|O_EXLOCK|O_CLOEXEC`
(`patch-zz-lifecycle`), the creator holds it through `jail::create` and `fork_child`, and
unlocks only after the child is forked ("Only the creator owns the state lock. Do not retain its
descriptor", `patch-zzz-create-channel`). That is exactly the semantics 3.4 wants (held from the
state write to jail creation, crash-released by the kernel, CLOEXEC, not inherited by the
container). A second `<id>.create.lock` adds a file whose location is ambiguous (the per-container
directory does not exist before create and `create_directory` fails if it does; the parent is
what `state_init_lock` flocks), a lifecycle to clean up, and a fork-inheritance question the
existing lock already answers. Specify: the sweep probes the existing per-container `state_lock_`
with `LOCK_NB` and treats a held lock as "create in progress"; the intent record is written under
it; no new file. Note the existing `lock()` opens with `O_NONBLOCK`: the probe must pass `LOCK_NB`
to `flock` explicitly. Unverified item 3 in section 14 (conflict with `state_init_lock`/conmon) is
then answered: `state_init_lock` flocks the parent directory only around mkdir/open and does not
conflict; conmon takes no flock on ocijail's state (not read in full).

### F2. Pod-domain sweep must also require no live children (3.4)

`RDOM_RETIRE` is recursive and a retired domain refuses new members (`ESTALE` at jail attach), so
retiring a pod domain that still has live child domains would break `exec` and restarts in that
pod. Protection today rests entirely on the infra container's state existing. Add rule 5 for a pod
domain: `children == 0` (a field of `rdom_state`) or retire the children first by the same rule,
and log, never retire, when a child has members. Defence in depth, cheap, and it makes the safety
argument local instead of dependent on CRI-O never deleting infra state early.

### F3. `stop_requested` should be recorded only if the container is running (3.5)

`ocijail kill` records the stop at the moment CRI-O issues it. If the container has just died of a
SIGBUS and CRI-O's `StopContainer` is racing (its `Living()` check passes just before exit), the
record suppresses a true OOM. Record only when the kill finds the jail/process present, and record
the result of the signal (delivered or ESRCH); suppress only on delivered. The design already says
the in-memory flag is correct for the racing case; apply the same to the persisted record.

## Low

- L1. "Consumes the last spare word; the next field needs an ABI step" overstates scarcity. E2 and
  E4-0 both appended fields at the tail (`mem_counted`, `mem_overcommit` on `kern/rdom-e4-0`), size
  CTASSERTs move each time pre-1.0, so appending is the normal path and the spare slot is a
  convenience. Say "may use `reserved[1]` or append"; leave placement to the E4a review.
- L2. Stale text: decision 10.3 still says "pod-level resources and overhead are rejected until
  E5-2/E5-3", contradicting 3.3 (overhead CPU rejected throughout v1; overhead memory not
  rejected). 6.3 step 4 says "under the rev 3 delta rule"; it is the rev 4 rule.
- L3. The headroom measurement bound ("shrinks by at most the number of pinned shapes run") is
  loose: a leak in an unpinned shape is hidden if pinned shapes also ran. Run the unpinned shapes
  in a separate phase and assert shrink == 0 there; run the pinned shapes in another and assert
  shrink <= count and recovery after the volumes are deleted. Creating domains until EDQUOT as root
  also consumes `kern.rdom.max`/`max_per_uid` for live pods; do it only in the dedicated guest and
  restore by retiring what it made.
- L4. The `mem_oomerr` counter's delivery site (`vm_fault_trap` mapping of
  `KERN_RESOURCE_SHORTAGE`) must attribute to the faulting process's `p_rdom` and count only
  `BUS_OOMERR` deliveries to a user process; a signal sent by `kill(2)` with the same si_code must
  not count (a test in the E4a request).
- L5. The create fault point and kill test use test-build defines; make sure the shipped-binary
  scan (6.1/6 intro) includes these symbols too.
- L6. Section 12's "Still unverified" list and section 13/14 lists should be merged into one list
  at the end so the next reader finds it in one place.

## Owner decisions as now written

All twelve are decidable. 4: recommend A (E5-3 waits for E4a plus the own-domain counter); B only
with the named examples accepted. Others as recommended.

## Assessment

Rounds 1 to 3 found real defects in the OOM rule, the sweep and the sandbox-quota path; rev 4
resolves them against the sources I could read, and the remaining items are implementation-level
(F1 reuses an existing mechanism, F2 and F3 are hardening, L1-L6 text). The design is a sound
basis for E5-0 and E5-1 now; E5-2 and E5-3 keep their stated kernel prerequisites (E2N; E4a with
`RDOM_CAP_MEMORY`, and the counter under option A), and each slice still needs its own ready
review of the code and its guest runs.

VERDICT: READY
