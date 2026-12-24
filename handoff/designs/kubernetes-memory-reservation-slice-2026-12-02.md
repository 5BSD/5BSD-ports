# Kubernetes memory: proposed reservation substrate and open VM ownership

Status: source audit and proposed implementation slice, 2026-12-02. No code,
build, guest test, limit capability, or enforcement has been added by this
document. This complements `kubernetes-prison-memory-controller.md`; do not
interpret this slice as Kubernetes memory-limit support.

## Source basis and current state

Read `/usr/src` HEAD `976b9c3d0c573af39fddffd721a61d35f6330732` on 2026-12-02.
`sys/kern/kern_jail.c` was locally modified at the time, so HEAD alone does not
identify the jail code audited. Captured source SHA256:

* `sys/kern/kern_jail.c`: `9d4c5a24e44ee9c3ab22c1614449af7f1b6b46a1a9183ebf5d5c025e8f287641`
* `sys/kern/kern_racct.c`: `76d7d699b210277a1c58388eb9d471d0bf63c5e3bc20e0e9be8439e3f63dc87c`
* `sys/vm/vm_fault.c`: `329d4a25676cb037f9cee2c960b99a972c42ac453e2da9cebea6295d68e9b8ca`
* `sys/vm/vm_page.c`: `4b7aff80e91c8da29823416d2c65a1b0cbfa4923fd2b63472bb5981553e6f452`
* `sys/sys/jail.h`: `3335cd5d546092767aca4f9163a99e68256ba9f63150edabf7fb47fb622e7116`

The current integration port's CRI-O create guard rejects positive hard memory
limits, the update guard rejects nonzero hard memory updates, and ocijail's
create/update guard rejects unsupported OCI memory resources. Keep those guards.
Do not advertise support through private RSS annotations: RACCT_RSS is
reclaimable but not deniable (`sys/kern/kern_racct.c`), and
`sys/vm/vm_swapout.c` samples resident usage. It cannot reserve every charge
before visibility. Existing aggregate pod-availability suppression also does
not implement enforcement or allocatable-memory eviction.

The source audit identified a critical error boundary: `vm_fault_allocate_oom`
in `sys/vm/vm_fault.c` can invoke global `vm_pageout_oom(VM_OOM_MEM_PF)`.
Jail-budget denial must have a distinct result and must not be passed off as a
global page-shortage path that can kill an unrelated host process. A future
jail-local reclaim/OOM policy still needs specification and proof.

## First code slice: private reservation core

Build a private refcounted memory-domain object and a test-only exerciser, not
an administrative ABI or a CRI feature. The domain carries instance identity,
limit state, committed and outstanding reserved byte counters, a closed bit,
and synchronization. Define finite versus unlimited explicitly; never infer
unlimited from arithmetic overflow. Initially no VM charge hooks and no
production callers use finite enforcement. The core's atomic operation must
check `committed + reserved + requested <= limit` without integer overflow;
failed reserve changes no counters. Each successful reservation has one owner
and can be committed or canceled exactly once; a committed charge is released
exactly once. Double cancellation, release or underflow is caught in debug/test
kernels. Define synchronization so simultaneous consumers cannot acquire the
same last byte. Limit lowering below committed plus reserved returns EBUSY and
leaves the old limit unchanged; this is the proposed synchronous policy, not a
claim about Linux semantics. Closing rejects new reservations, while holders
can commit/cancel/release and retire references. Never sleep under the counter
lock. Decide whether early versions use fixed-size reservation tokens or an
explicit API invariant before implementation; prove cancellation under fault
and interruption.

Proposed lifetime integration requires review, not an unexamined pointer in
`struct prison`: `kern_jail.c` initializes prisons around `pr_ref`/`pr_uref`
and defers final free until after prison/list locks are released. The domain
needs an independent lifetime for outstanding page/object charges even if a
jail's name or JID is reused. Define the exact close linearization point relative
to `PRISON_STATE_DYING`, jail attach, child creation and failed creation; check
all callers and MAC hooks. Do not hold a prison reference as the only ownership
mechanism if this prevents its teardown; do not wait for charges under
`allprison_lock`, `pr_mtx`, VM object locks or a page-queue lock. This first
slice may initially test a detached domain until lifecycle design is reviewed.
Ancestor/child simultaneous charging and atomic updates remain unresolved;
do not silently treat a parent domain as the sum of only one child's counters.

## VM ownership decisions before integration

The following are blockers, not choices settled by a counter primitive:

* Charge scope: resident pages versus a Linux-like broader memory domain,
  including page cache, tmpfs, wired pages, page tables, kernel stacks, UMA,
  socket buffers and separately swap. Define exactly what is enforceable.
* Shared objects: whether cross-jail pages use one owner, a set of full or
  proportional owners, or another deterministic model; transfer and retirement
  of charges across mapping, unmap and last user. Never infer a page owner from
  whichever thread most recently faulted it.
* Fault and lifetime mapping: `vm_fault_soft_fast` maps existing pages;
  `vm_fault_allocate`, pager populate/read-ahead, COW and
  `vm_fault_copy_entry` follow different paths. `vm_page_insert`, remove,
  replace, rename and free have separate locking/lifetime behavior. Pager
  insert/remove notifications are not an allocation-denial interface. Work
  out reservation before visibility, all unwind paths and reclaim lock order.
* Jail attach with an existing vmspace; fork/COW; mapping or object migration;
  jail destruction while references survive; memory pages mapped in multiple
  prisons; parent/child hierarchy; swap/reclaim and limit-lowering behavior.
* Actual local reclaim/OOM behavior, visible failure/kill attribution, fairness
  and recovery. VM fault denial cannot be routed into global OOM by accident.

## Verification without exposing a partial capability

Add a `GENERIC-TEST`-only in-kernel exerciser with no production interface and
ATF cases registered through the maintained test build. Exercise concurrent
last-capacity races; zero/unlimited and integer limits; commit/cancel and
failure unwind; lowering with live reservations; close concurrent with users;
reference retirement and a recreated domain identity. Assert exact counters,
no leaked reservations, and that normal behavior is unchanged when unused.
Run on a clean 5BSD two-vCPU guest under INVARIANTS/WITNESS and retain failures,
skips, kernel identity and host-load observations. Add failure injection and
teardown stress before mapping any production charge path.

A later VM slice must explicitly label any partial boundary experimental and
remain unreachable from standard CRI memory limits. Full acceptance requires
native and Linux workloads and shared-memory, vnode/tmpfs, wired/kernel/socket,
swap, hierarchical, reclaim/OOM, pressure, update, restart and teardown tests;
verify overshoot and host/neighbor progress. CRI-O may only lift fail-closed
guards when the complete declared semantics are implemented and end-to-end
qualified. Recheck `/usr/src/usr.sbin/bsd-build/build-bsd.c`, its backend,
staging, verification and tests for any changed build or packaging contracts;
use `/usr/obj`, matching kernel/world and all logical CPUs. Do not install a
host upgrade or reboot as part of this work.
