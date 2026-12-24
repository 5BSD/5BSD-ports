# Kubernetes prison memory controller design

Status: design proposal, 2026-11-30. No kernel code changed, compiled, or
tested by this document. This is a prerequisite for advertising finite
Kubernetes memory limits as enforced on 5BSD.

## Problem and current behavior

CRI memory limits ultimately need a kernel admission mechanism. The current
`RACCT_RSS`/RCTL path is not one: `RACCT_RSS` is marked reclaimable in
`sys/kern/kern_racct.c`; `vm_swapout.c` samples each process's resident pages
during pageout and may deactivate pages after the sampled use is over a rule.
An allocation can already be resident before that observation, and refusing a
later accounting update cannot undo it. Signalling a process after the fact
does not provide a hard memory ceiling. CRI-O must therefore keep rejecting
positive memory limits until a kernel primitive with the contract below is
implemented and exercised through CRI CreateContainer.

Linux `memory.max` is a cgroup boundary with reclaim and OOM behavior. A
5BSD implementation must state its accounting scope explicitly; charging only
private anonymous resident pages would not be equivalent because kernel
allocations, page cache, socket buffers, stacks, shared pages, wired pages and
swap are also observable parts of a container's pressure behavior.

## Required externally visible contract

1. A finite jail/pod limit is an admission limit, not a delayed notification.
   Two concurrent charges cannot both consume the same final capacity. The
   operation either reserves the charge before the resource becomes usable or
   fails with a documented allocation error; there is no successful
   over-limit allocation followed by asynchronous kill as the normal path.
2. The configured unit and scope are stable for the lifetime of the jail
   instance. Destroying a jail releases controller state only after all
   charged objects and in-flight reservations have retired. Reusing a jail
   name never inherits a prior instance's accounting.
3. A physical page shared by processes in one jail is charged once to that
   jail. For a page mapped across jail boundaries, policy must be explicit and
   deterministic; an implementation must not silently charge it to whichever
   process faults it last or allow an uncharged mapping to bypass the limit.
4. COW creates a distinct charge before the private copy becomes visible.
   Removing mappings, exiting, swapping, truncating backing objects, or
   reclaiming a page releases exactly the charge that was acquired.
5. Limit lowering has a defined synchronous/asynchronous contract. It must
   never report enforcement complete while usage exceeds the new hard limit.
6. Allocation and reclamation must preserve host and neighbor-jail progress.
   Failure of one jail's allocation must not deadlock global VM/pageout locks
   or turn into an unbounded reclaim loop.
7. Every supported resource path has visible tests. Unsupported paths are
   rejected by CRI-O/ocijail before container side effects, not accepted with
   weaker semantics.

## Candidate architecture to review

Introduce a refcounted memory-controller object owned by a prison instance,
not by a jail name or a transient `prison_racct` proxy. It holds an immutable
instance identity, configured hard limit, charged and reserved byte counters,
reclaim/OOM state, and a sleepable event channel for limit changes and
waiters. Prison teardown closes admission, drains or invalidates outstanding
reservations, waits for page/object references to retire, then releases the
controller. Rename and RACCT proxy replacement must not change controller
identity.

The charge API should be a two-phase reservation: reserve against the jail's
controller under its own admission synchronization before making a page
resident or publishing a newly allocated kernel object; commit when ownership
is attached to the resource; cancel on any failure. Do not hold a VM object,
pmap, vnode, prison-list, or global page-queue lock while sleeping for reclaim.
Lock ordering and interrupt-context callers must be mapped before choosing
where reservations can block. If a path cannot safely sleep, it should fail
fast or enqueue a bounded reclaim request and retry through an established VM
mechanism.

Page ownership needs explicit metadata with a lifetime independent of the
faulting process. The design review must decide whether a page can have one
controller owner, a set of jail owners with proportional charges, or a parent
owner plus bounded descendant shares. That decision determines fork/COW,
shared-memory, vnode-cache, tmpfs, and cross-jail mapping behavior. A simple
`vm_page_alloc_domain_iter()` hook is insufficient by itself: it serves pager,
kernel and background allocations without a jail context, and ownership is
often established only when an object page is mapped or made resident.

### Current source-level hook assessment (2026-11-30)

The source confirms two tempting shortcuts do not provide the required
accounting:

- `vmspace_resident_count()` in `sys/vm/vm_map.c` returns
  `pmap_resident_count(vmspace_pmap(vmspace))`. It is per address space, not a
  prison counter. Summing it across processes double-counts shared mappings;
  a shared `vmspace` also makes process ownership an unsuitable allocation
  identity.
- `vm_page_alloc()` and `vm_page_alloc_iter()` in `sys/vm/vm_page.c` receive a
  `vm_object` and page index, not the faulting process or prison. The allocator
  is also used for non-container pager/kernel work. Charging there based on
  current thread credentials would misattribute asynchronous page-in and
  shared-object pages.

`vm_fault` has both the faulting map and the resident page at the point where
it installs a mapping, but that is later than page allocation and may map an
existing page into another address space. A candidate implementation therefore
needs to separate allocation reservation from mapping ownership and answer
whether charging follows page residency, mappings, or a distinct memory
object. For a page shared by several processes in one jail, charge-on-first
mapping and release-on-last-mapping can work only if the implementation tracks
jail ownership per page, handles concurrent map/unmap transitions atomically,
and resolves cross-jail sharing. Those transitions must be tied to every
`pmap_enter`/remove and object/page replacement path, not just the anonymous
fault fast path.

This assessment narrows the next kernel investigation: map all calls that add
and remove managed mappings, vm_page insertion/replacement/removal, and
unmanaged/wired allocation paths; identify which layer can reserve before a
page becomes visible without sleeping under a forbidden lock. Do not start
with a `vm_page` prison pointer field until the ownership and shared-page
contract has survived that audit.

### Independent kernel source audit (2026-11-30)

Two read-only audits confirmed the absence of a single safe admission hook and
identified an important scope boundary:

- `vm_fault()` has the faulting process, but the resident paths split among
  zero-fill, pager page-in/readahead, COW, prefault, and the soft-fast mapping
  path. The slow path's `pmap_enter()` is after object unlock because it may
  sleep; the soft-fast path maps existing pages without allocation. Charging
  only `vm_page_alloc()` misses mappings and lacks prison context.
- `vm_page_alloc()`/`vm_page_alloc_iter()` do not know the prison. The central
  `vm_pager_page_inserted()`/`vm_pager_page_removed()` notifications run with
  object locking and are void callbacks: they may help maintain accounting,
  but are not by themselves a safe place to reject an allocation or perform
  reclaim/OOM work.
- `pmap_enter()` is too low-level for admission: it takes architecture-specific
  pmap/PV locks and can sleep. Mapping removals, object replacement, COW rename,
  and actual page free each have distinct lifecycle paths; `vm_page_wire()`
  knows physical wire references but not the owning process or prison.
- Jail attach changes process credentials while retaining its vmspace/maps.
  A cached owner on a vmspace or backing object therefore needs an explicit
  attach/migration policy. Shared vnode cache, shared memory and tmpfs pages
  also outlive individual mappings and may be used across prisons.
- `RACCT_MEMLOCK` covers wired memory separately; `RACCT_SWAP` follows swap
  reservations via saved credentials, not resident memory. Kernel stacks,
  page tables, UMA/slab allocations and mbufs/socket buffers are outside
  vmspace RSS and have no complete prison charge path. Therefore an
  implementation limited to private anonymous or resident user pages is not
  Linux cgroup-v2 `memory.max` equivalent and cannot be presented as the final
  Kubernetes memory feature.

The staged implementation order should be: define the prison-scoped controller
identity and cross-jail shared-page contract; implement pre-reserved,
deduplicated resident charges across anon, COW, shared memory and tmpfs with
exact release; integrate vnode cache and readahead attribution; then add
reclaim/OOM and limit-lowering semantics. In parallel, design and account for
swap as a distinct resource and kernel-memory categories (stacks, page tables,
UMA/slab and mbufs). Each stage needs its own exact boundary and tests; the
final promotion gate remains the full required memory scope. Do not relabel an
intermediate stage as full enforcement.

The first implementation should define a deliberately supported boundary and
instrument every excluded allocation class. It must not call that boundary
Linux `memory.max` compatible if kernel memory, socket buffers, wired memory,
or other material classes remain outside it. If exact whole-container
accounting is too invasive for one change, ship a clearly named interim
controller and continue rejecting the Kubernetes resource field until the
full required scope passes.

## Required source and concurrency audit

Before coding, trace charge acquisition and retirement for at least:

- anonymous faults, fork, COW, shared mappings, `mmap`, `mprotect`, and
  `munmap`;
- vnode/page-cache reads, writes, truncation, reclaim, and pager errors;
- tmpfs, POSIX/System V shared memory, and memfd-like Linux ABI objects;
- wired pages, locked mappings, kernel stacks, UMA allocations, mbufs and
  socket buffers;
- swap-in, swap-out, compressed/backing-store paths if present, and pageout;
- jail attach/detach, child jails, prison rename/removal, process exit, and
  jail-name reuse;
- limit increase/decrease concurrent with allocation and jail teardown.

For each path identify the exact point at which the allocation becomes
observable, the lock held there, the controller reference acquired, and all
failure/unwind points. Prove no reservation leaks and no page becomes usable
without a committed charge. Review under INVARIANTS and WITNESS, including
failure injection and VM object teardown.

## Test plan and promotion gate

Kernel tests must include atomic concurrent allocations just below and over a
limit; shared-page deduplication; cross-jail shared mappings; COW/fork; vnode
cache; tmpfs and shared memory; wired/locked pages; swap/pageout; unmap/exit
races; jail removal and same-name recreation; limit lowering; and host/neighbor
survival. Run repeated stress under INVARIANTS/WITNESS and check controller
charge/reservation counters return to zero after teardown.

Then run an end-to-end CRI-O/ocijail guest test: create a sandbox/container
with a finite memory limit, allocate concurrently past it, verify allocation
fails within the declared contract, verify the measured overshoot bound, and
verify another jail and the host remain responsive. Exercise restart, cleanup,
and failed CreateContainer unwind. Test both native and Linux ABI workloads.
Record kernel identity, guest configuration, resource counters, observed
errors, and whether the guest used TCG or bhyve.

Only after these gates should CRI-O stop rejecting positive limits. The port
must set the controller before process entry, handle update/removal safely,
and propagate a jail-scoped controller identity rather than trust user
annotations. Add the integration to the maintained kernel/build workflow and
tests: review `build-bsd` plus the maintained backend, staging, validation,
signing, and publication helpers in the same kernel change. Build with the
standard `/usr/obj` tree and all logical CPUs; do not install or reboot the
host as part of qualification.

## Evidence available when drafted

- Current kernel source marks `RACCT_RSS` reclaimable and updates it from
  sampled `vmspace_resident_count()` in `vm_swapout.c`.
- The separate source audit found no VM page-charge controller or prison
  ownership metadata that can provide this contract.
- Existing RCTL/RSS stress evidence includes missed fast allocations and
  ineffective `memoryuse` denial; it is evidence against treating the current
  mechanism as a hard cap.
- The current ports candidate rejects positive CRI memory limits. Preserve
  that fail-closed behavior until the end-to-end promotion gate passes.
