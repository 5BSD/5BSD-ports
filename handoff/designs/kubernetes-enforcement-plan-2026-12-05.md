# Kubernetes resource enforcement: consolidated plan

Status: proposal for owner approval, 2026-12-05. No kernel code is written,
built or run by this document. It consolidates and orders three existing
designs against `/usr/src` dev 5e09d98bded:

- `kubernetes-prison-cpu-bandwidth-controller.md` (CPU quota and weight)
- `kubernetes-prison-memory-controller.md` and
  `kubernetes-memory-reservation-slice-2026-12-02.md` (hard memory)
- `/home/koryheard/k8s-static-cpu-admission-gap-r1/scheduler-controller-design.md`
  (implementation mechanics for the CPU controller)

## What is enforced today (all fail-closed, none enforcement)

| Request | Behaviour now | Why it is not enforcement |
| --- | --- | --- |
| CPU quota/period | CRI-O rejects finite quota (resource-failclosed patch) | `RACCT_PCTCPU` is a decaying average, not a per-period budget |
| CPU weight | CRI-O rejects non-default shares | ULE has no hierarchical group weight |
| Hard memory | CRI-O rejects positive limits, including updates | `RACCT_RSS` is reclaimable and sampled during pageout; it cannot refuse an allocation |
| Static CPU manager | kubelet rejects `static` (resource_policy patch) | pod CPU admission rejects every positive CPU request, so no Guaranteed pod is admissible |
| Integer CPU placement | works (cpuset via ocijail) | placement only; reserves no CPU time |

Rule that stays until a feature is qualified end to end: unsupported requests
fail before any side effect. Never report placement as quota enforcement.

## Shared foundation (build once, used by both controllers)

A pod resource domain: a refcounted, generation-bearing object with a stable
identity independent of jail name or JID, owned through a descriptor with
explicit rights (configure, observe, attach, delete). Container jails of one
pod attach to one domain; the domain outlives its last charge or member.
Both the CPU and memory controllers hang off it, so lifetime, authority and
teardown are designed and reviewed once.

Open input: the unbuilt `rdom-k0` draft (`/dev/rdom` registry, `PRIV_RDOM_ADMIN`,
about 1,400 lines, README says "NOT BUILT, NOT RUN, NOT PROMOTED") may already
be this object. Audit it against the contract above before writing a new one.

## Order of work (each slice needs a ready review and VM tests before the next)

| Slice | Content | Gate |
| --- | --- | --- |
| E0 | Foundation: domain object, descriptor and rights, generation, membership inheritance at fork/exec/jail attach, teardown. All policies rejected. | E0a (object, descriptor, rights, jail bind, teardown) gate: create/remove, fd-rights, races and teardown under INVARIANTS+WITNESS; no-policy fast paths unchanged. Unload does not apply: rdom is a built-in cdev. The fork/exec/attach/exit race tests need process membership, so they are an E0b entry gate. |
| E1 | Memory counter core, detached from VM: atomic `committed + reserved + requested <= limit`, single-owner reserve/commit/cancel/release, EBUSY on lowering below usage. | concurrency stress, double-release caught in debug kernels |
| E2 | CPU quota: per-CPU credit reservation, scheduler-owned parking, event-driven refill, remote preemption. First for one documented scheduling class; others rejected. | two-CPU budget conservation, period boundaries, exit/teardown while parked, unconstrained neighbour unaffected, measured overshoot bound |
| E3 | CPU weight: hierarchical per-group virtual runtime, work-conserving, SMP balancing. | ratio tests under contention, thread-count asymmetry, idle borrowing |
| E4 | Memory VM integration: charge at fault/COW/object paths per the decided scope. | no over-limit success; shared-page rule; teardown retires charges |
| E5 | Runtime: ocijail create/exec/cleanup, CRI-O create/update/status/restart with rollback and readback, then kubelet admission (static CPU, reserved CPUs). Remove the fail-closed gates only here. | CRI full suites native and Linux; mixed-worker run |

E0 and E1 can proceed in parallel. E2 needs E0. E4 needs E0 and E1 and the
scope decision. Estimate carried from the CPU design: 800-1,500 kernel lines
plus 400-700 test lines plus 200-400 runtime lines for CPU alone; memory is
wider (VM hooks) and is estimated separately in its own design.

## Shortcuts considered and rejected

- RCTL `pcpu` for quota: smoothed feedback, not a period budget.
- Skipping a thread in `tdq_choose`: breaks `tdq_setlowpri`, stealing and load
  accounting; denied threads must move to a scheduler-owned parked state once.
- Killing a process after an RSS sample as memory enforcement: the allocation
  already succeeded.
- Linux cgroup filesystem or a generic hierarchical ABI in the first patch.

## Decisions needed from the owner (recommendation first)

1. Foundation: reuse the `rdom-k0` draft if the audit shows it fits; otherwise a
   prison-owned object. Recommend: audit first, adopt if it does.
2. Order: E0 and E1 in parallel, then CPU quota (E2), then memory integration
   (E4). Recommend this; CPU is scheduler-only, memory touches VM everywhere.
3. Memory scope for v1: resident user pages (anonymous, COW, tmpfs, mapped
   file) charged once to the owning domain; kernel allocations, socket
   buffers and swap explicitly out of v1 and documented as a difference from
   Linux. Recommend narrow and honest over broad and unproven.
4. Shared pages across jails: one deterministic owner (the creating domain),
   never "last faulter". Recommend.
5. Quota error bound: state the maximum overshoot after exhaustion, including
   remote preemption latency, and measure it; no Linux-equivalence claim until
   measured and reviewed. Recommend.
6. Weight v1: two levels (pod, container), work-conserving; RT and idle
   classes rejected. Recommend.
7. Unsupported CFS and cgroup knobs: rejected, never silently accepted.
8. Performance claims wait for a quiet bhyve host (standing decision); until
   then only correctness and bounded-cost checks run, under TCG.

## Open audit tasks before E0 starts (against current dev)

- Map the exact charge points in `sched_ule.c` (switch-out accounting,
  `tdq_add`/`tdq_choose`, `tdq_setlowpri`, steal, load accounting) and the
  prison lifecycle in `kern_jail.c` (`pr_ref`/`pr_uref`, dying state, attach,
  failed creation). The dq jail-supervision work and the jail-descriptor
  designs changed this area since the CPU design was written.
- Read the owner's dirty drafts (`rdom`, `jaildesc_affinity`, cpuset docs)
  as inputs; do not modify them.
- Decide how E0 reaches `build-bsd`: any feature, kernel config or test tier
  that changes build inputs must update `usr.sbin/bsd-build` (frontend,
  backend, verification helpers, tests, manual) in the same change.

## Process

Design goes to review before code (this document and the three it
consolidates). Implementation briefs carry the staff-level FreeBSD bar and
the regression-test rule. Work happens in a dedicated `/usr/src` worktree under
`/usr/obj`; tests run in disposable VMs with the capability plane on, taking
guest slots through the fair-slot queue. Nothing is installed on the host and
the host is not rebooted.
