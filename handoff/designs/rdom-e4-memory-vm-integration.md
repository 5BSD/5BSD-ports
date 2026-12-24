# rdom E4a: memory VM integration

Status: rev 5, 2026-12-13 (answers `reviews/rdom-e4a-design-review-3.md`, NOT
READY, 2 H / 7 M / 5 L, against rev 4; reviews 1-2 answered in revs 3-4; the
1a/1b split was confirmed by review 3).  Revs 1-4 superseded.  Sources:
`/usr/obj/5BSD-src-e4` (dev VM code 33f906dbd77), `kern/rdom-e4-0` fc04213ba87,
`kern/rdom-e2n` (git show; nothing modified).  Not independently reviewed.  No
code or tests exist.  Line numbers are `/usr/obj/5BSD-src-e4/sys` unless named.

## 0. Read this first

### 0.1 User-visible constraint: memory limits need swap off

**A memory limit can be set only while no swap is configured, and `swapon(2)`
is refused while any limit exists.**  A stock install has swap in `/etc/fstab`,
so on such a node every limit set fails until the operator runs:

1. `swapoff -a` and remove swap from `/etc/fstab` and any `swapfile=` rc
   setting, so no boot-time `swapon` can run after pods exist (a boot ordering
   in which rc's `swapon` follows pod creation must not exist);
2. only then can pod limits be set.  Adding swap to a node that has limited
   domains fails until they are gone.  `dumpon` to a swap partition is unaffected
   (it does not call `swapon`).

**Errno (owner to confirm; changed from rev 4).**  Rev 4's `ENODEV` read wrongly
("no such device") and is outside both the rdom error set (EINVAL, EOPNOTSUPP,
EBUSY, EPERM, ESTALE) and `swapon(2)`'s set (ENOTDIR, ENOENT, EPERM, EBUSY,
ENOTBLK).  Rev 5 uses **`EBUSY` in both directions** (limit refused because swap
is configured; `swapon` refused because a limit exists).  Because the limit-below-
usage refusal is also `EBUSY`, E5 does not parse the errno: it reads
`vm.swap_total`/`kern.rdom.nlimited` before the call.  rdom.4, swapon.8 and the E5
contract state this; V8c and V13 pin the errno as ABI.  If the owner prefers a
dedicated errno it must be added to rdom.4's set and E5's contract first.
What E5 and the worker image must do: admission refuses a memory policy with a
message naming "swap is configured"; the worker bootstrap runs `swapoff -a`
before the first limit (kubelet's default `failSwapOn` already refuses to run with
swap on, so a conforming worker has it off; that is the Kubernetes default, not
checked in this repository).  The alternative removing the constraint
(resident-or-swapped accounting) is E4a-2 (section 12).

### 0.2 Conclusion and slicing

All findings of review 3 are answered with a fix; none rebutted.  The review's
main cost finding (the second write-lock round trip) is removed by moving the
mark to an atomic page-aflag bit (3.3), not by accepting it.  The slicing stands:

- **E4a-1a** (merge point 1, knob still EOPNOTSUPP): anonymous memory only, now
  INCLUDING the wired-copy pre-flight (moved ahead of the merge point), the
  fault path, `mem_oomerr`, the swap interlock, equal-owner collapse.  tmpfs, shm,
  memfd, SysV shm, SHM_LARGEPAGE and file-system callers are unowned in 1a.
  1a ships with the gate list of 9.1, not the flip's.
- **E4a-1b**: owners for tmpfs/shm/memfd/SysV, flags and the full site table,
  SHM_LARGEPAGE, then the flip and its gates (9.2).
- **E4a-2** swap present; **E4a-3** cross-owner collapse by a move operation
  (E4-0 amendment); **E4b** vnode pages with reclaim.

1a gives no production behaviour (no knob, no E5 effect, a pod can bypass via
tmpfs/shm/bhyve) and its verdict is "correct accounting under the test setter".
E5 does not plan on memory enforcement before 1b and the flip.

### 0.3 Owner decisions (2026-12-13, unchanged)

E4-0 separate; E4a = swap-backed objects enforced at faults and failable kernel
paths; E4b later; vnode pages uncharged; no reclaim; no OOM kill as enforcement;
refused collapse leaves the chain; tmpfs writer from another domain charges the
creating domain; `mem_oomerr` for E5.

### 0.4 Changelog from rev 4

| Finding | Disposition | Section |
| --- | --- | --- |
| R3-H1 rdom hook refuses the placeholder (SIGSEGV) | pager hook untouched; separate `vm_object_rdom_room()` called only where a NULL is re-asked; credits are the check; refusal is `FAULT_RDOM_REFUSED`/SIGBUS | 3.3, 4.2 |
| R3-H2 failable = not WAITOK is wrong | classify by loop-on-NULL; generator enforces for the grab family; wired pre-flight moved before 1a | 4.3, 4.4, 10 |
| R3-M1 `has_room` is new code | new function in E4a on `mem_charged`, no counters/probe, own unit test; not an E4-0 amendment | 3.3, 4.1 |
| R3-M2 lock claims, zero-fill round trip | mark moved to an atomic `a.flags` bit (`PGA_RDOMCHG`): no object lock, no round trip; refusal uses existing exits; WITNESS test kept | 3.3, 4.2 |
| R3-M3 unclassified = force and log | named safety valve + `kern.rdom.mem_unclassified` asserted 0 by every gate run | 4.3 |
| R3-M4 1a conditions | gate list 9.1, bhyve/md/cuse/sysv objects documented, sizes, C2 split | 0.2, 2, 9, 10 |
| R3-M5 swap interlock | EBUSY; single change point; sysctl `nlimited`; retired-pinned decision; `out:` label | 0.1, 8 |
| R3-M6 owner plumbing | exec reuse reload, one sync mechanism for every attach path, unpin on failed fork, CLONE_VM | 3.2 |
| R3-M7 tests | V4c recipe, spin tests, unwind tests, deterministic V8b | 10 |
| R3-L1..L5 | section 11 | 11 |

## 1. Read facts

- `struct vm_object` (amd64, measured): `resident_page_count` 0x84, 4 bytes
  padding at 0x88, `backing_object` 0x90, size 232.  New: `u_int rdom_pages` in the
  padding (free) and `struct rdom *vm_rdom` appended at the end (+8): size 240.  A
  page insert/remove touches `resident_page_count` and `rdom_pages` on one line
  and `vm_rdom` on another (read only on a charged path); V0 records both offsets
  per architecture.
- `struct vm_page` is 88 bytes.  Its `a.flags` is a `uint16_t` modified with
  atomic operations (`vm_page_aflag_set/clear`), defined bits 0x0001-0x0200
  (vm_page.h:385-394, `PGA_*`); 0x0400 and above are free.  `oflags` has bits
  0x01-0x08 and is read-modify-written under the object lock only.  Allocation
  resets both (`m->oflags` assigned at vm_page.c:2205, 2225, 2426, 2438, 2527,
  2708; `a.flags` reset on allocation, to verify per site).
- Fault shape (vm_fault.c): `vm_fault_allocate` calls
  `vm_pager_can_alloc_page()` before every first-object placeholder allocation and
  returns `FAULT_FAILURE` when it says no (:1380-1383); `FAULT_FAILURE` becomes
  `KERN_FAILURE`, i.e. SIGSEGV (:786-788).  `vm_page_alloc_domain_iter` calls the
  same hook at vm_page.c:2134 for every allocation.  The NOFILL exit
  (:1848-1853) frees `first_m` and calls `vm_fault_unlock_and_deallocate` with
  `fs.object` still locked; zero fill follows `VM_OBJECT_UNLOCK(fs.object)`
  (:1855-1857).  `vm_fault_deallocate` frees `first_m` under
  `VM_OBJECT_WLOCK(first_object)` (:289-293).
- `vm_fault_cow` (:1063): trylock of the first then backing object (:1088-1092),
  rename branch (:1099-1118: `vm_page_remove_xbusy` then `vm_page_replace`), copy
  branch drops the first-object lock before `pmap_copy_page` (:1124-1127) while
  holding `fs->m` busy, `first_m` xbusy, pip on both objects and the map read
  lock.  It returns `void`.
- Loop callers: `vm_page_grab_iter` repeats the allocation on NULL unless
  `NOWAIT|WAITFAIL` is passed (vm_page.c:4871-4890; `VM_ALLOC_NORMAL` is 0 and
  loops); `vm_page_grab_zero_partial` loops in its own `while` (:5153-5157);
  `vm_page_grab_valid_iter` on NULL re-asks `vm_pager_can_alloc_page()` and either
  returns `VM_PAGER_AGAIN` or retries (:5040-5046); `vm_fault_copy_entry` allocates
  with `VM_ALLOC_NORMAL` and on NULL does `vm_wait()` then `goto again` holding
  the destination object lock and the old map lock (vm_fault.c:2432-2441), and
  `vm_wait()` returns promptly when memory is not short.
- E4-0 (kern_rdom.c, e4-0): the read-only pass of `rdom_mem_charge_chain`
  (:1207-1250) exists only when `rd->parent != end`, is `static`, and bumps
  `mem_failcnt` and fires the refuse probe on a refusal (:1213-1225).  So it is
  not reusable as a stateless test.
- Anonymous creators (the only callers of `vm_object_allocate_anon` and
  `vm_object_shadow` outside vm_object.c): `vm_fault.c:2352`, `vm_map.c:2708`,
  `:4836`, `:5550`, `:5578`, and `vm_object.c:1482` (split).  Objects made by
  direct `vm_object_allocate(OBJT_SWAP)` or `vm_pager_allocate` are NOT among them:
  bhyve guest memory (`dev/vmm/vmm_mem.c:242`), md(4) swap disks
  (`dev/md/md.c:1663`), cuse, `sysv_shm.c:782`, linuxkpi shmem (callers from
  review 3).
- For 1a, the callers of the five name families that can reach an anonymous owned
  object are exactly (review 3's re-grep): `vm_fault_allocate` (:1384),
  `vm_fault_copy_entry` (:2432), `swap_pager_swapoff_object` (swap_pager.c:2042),
  swap read-ahead `vm_object_prepare_buf_pages` (vm_object.c:2257/2279),
  `vm_page_reclaim_run`'s replacement (vm_page.c:3115), and the collapse/split
  renames.
- Swap: device published and `nswapdev++` at swap_pager.c:2905-2915, before any
  refusal could happen; `nswapdev--` after `swap_pager_swapoff()` has paged
  everything in (:3049-3068).  `rdom_faultinj_mem_repair()` stores the limit
  directly (kern_rdom.c e4-0:1758-1766).  A retired domain keeps its
  `kern.rdom.max` slot while pinned (kern_rdom.c:455-480 e4-0).
- Return mappings: `vmspace_fork` returns NULL after `vmspace_alloc`
  (vm_map.c:4776-4778), whose caller yields ENOMEM (:5388-5390); `vm_mmap` maps
  `KERN_RESOURCE_SHORTAGE` to ENOMEM for mprotect (vm_mmap.c:780) and `mlockall`
  (:1286; other failures are EAGAIN, so X-lock asserts ENOMEM specifically).
- `reserved[1]` after `members` is free on dev, e2n, e4-0; `rdom_state` sizes are
  256 (dev, e2n) and 272 (e4-0); E4a adds `mem_oomerr_foreign` to make 280 (the
  CTASSERT conflicts three ways; merge order E2N, E4-0, E4a, sizes put in the
  brief).

## 2. Scope of v1

Charged: resident pages of objects with `OBJ_SWAP`: anonymous memory, COW shadows
of file mappings, and from 1b tmpfs data, SysV/POSIX shm and memfd.  POSIX
`SHM_LARGEPAGE` (`OBJT_PHYS`) is owned and charged for the physical object's
lifetime (3.4), including mappings that outlive the descriptor.  SysV
`shm_use_phys=1` remains unowned and is a qualification gap until its separate
physical allocation/accounting path is covered.

Precondition: no swap while a limit exists (0.1).  With no swap nothing leaves
memory except by being freed, so resident == charged.

Not charged, documented in rdom.4: vnode pages (page cache; dq served roots and
fusefs write caches too), kernel allocations, socket/pipe buffers, page tables,
swap space, device/fictitious pages, the kernel object, `OBJ_UNMANAGED` objects,
objects created by a process with no domain or a kernel thread, **and objects
created by direct `vm_object_allocate(OBJT_SWAP)`/`vm_pager_allocate`: bhyve guest
RAM (the largest item for a pod running a VM), md(4) swap disks, cuse, SysV shm
until 1b, linuxkpi shmem**.  Owning bhyve guest memory is a later slice (a
`vm_object_set_rdom()` call in `vmm_mem.c` charging the VM's domain in bulk).  A
limit does not bound vnode cache; lowering below usage is `EBUSY` for ever without
reclaim (in-place downsize needs E4b).

## 3. Owner, mark, lifetime

### 3.1 Rule
The owner of a page is the owner of the object it is resident in, fixed at object
creation; a shared object charges its creator whoever touches it.

### 3.2 Owner source and plumbing
`struct vmspace` gains `struct rdom *vm_rdom` (a pin, placed before `vm_pmap`).
- Set from the exec'ing process's domain in `vmspace_alloc`; **and reloaded in the
  exec path that reuses a single-process vmspace** (`vmspace_exec`/
  `exec_new_vmspace` with `vm_refcnt == 1`, which keeps the old `vm_rdom`
  otherwise) under the map lock it holds.  `vmspace_fork` copies the parent
  vmspace's pointer under the old map lock and takes its own pin; **a failed
  `vmspace_fork` after `vmspace_alloc` drops that pin through `vmspace_free`**
  (checked by the unwind test X-forkfail).
- Creation sites take the owner explicitly (`vm_object_allocate_anon()` and
  `vm_object_shadow()` gain an `owner` parameter, borrowed, the object pins its
  own): `vm_fault_copy_entry` (destination map's owner), `vm_map_entry_back` (the
  map's), the `vmspace_fork` shadow at vm_map.c:4836 (the OLD map's owner),
  `vm_map_lookup` :5550/:5578 (the map's), `vm_object_split` (the SOURCE's).
  Helper `vm_map_owner(map)`: `vm_rdom` for a user map, NULL for a system map.
- Objects not created through a map (tmpfs node, `shm_open`, memfd, `shmget`; all
  1b) read `p_rdom` under `PROC_LOCK` (recursive; `P_SYSTEM` gets NULL) and pin
  it; WITNESS cases for each are in 1b's gate.  In 1a no such site exists.
- **Join, one mechanism for every attach path.**  `rdom_move_commit()` (the only
  place `p_rdom` changes: kern_jail.c:3433 and kern_rdom.c:1745 on e4-0) schedules
  an AST on the thread (the tree's `ast_register`/`ast_sched` mechanism, to
  verify; otherwise a thread flag tested in `userret`) whose handler runs
  `rdom_vmspace_sync(td)` with no lock held: read `p_rdom` under `PROC_LOCK`,
  `vm_map_lock`, swap the pin if the vmspace is not shared by another process,
  unlock, drop the old pin.  A future caller of `rdom_move_commit` cannot forget it
  because the AST is set inside the commit, and no `allprison_lock -> vm map`
  edge exists.  Objects created between commit and sync belong to the old
  (ancestor, deepen-only) domain.
- A vmspace shared by processes (vfork, `RFMEM`, Linux `CLONE_VM` without
  `CLONE_THREAD`) keeps the owner of its creator for life: a `CLONE_VM` process
  that joins a container charges the old domain.  Documented in rdom.4; V7b
  (vfork) and V7c (`CLONE_VM`) pin it.  The runtimes of E5 (ocijail, CRI-O) use
  fork/exec and are not expected to be affected.

### 3.3 The mark, the tally, the removal primitive, the charge

`struct vm_object`: `struct rdom *vm_rdom`, `u_int rdom_pages` (atomic).
`struct vm_page`: unchanged; a new aflag `PGA_RDOMCHG` (0x0400) in `a.flags`.

**Why an aflag and not `oflags` (R3-M2).**  `oflags` is a byte that other writers
read-modify-write under the object write lock, so setting a bit at a keep point
would force a first-object write lock at zero fill and COW copy (a round trip per
zero-filled page, shared by all threads of a process, and a blocking relock while
holding the busy backing page, `first_m`, the pips and the map read lock, where
upstream only ever `TRYWLOCK`s that object).  `a.flags` is already modified
atomically by lock-free code (`vm_page_aflag_set/clear`), so the bit is set and
cleared with no object lock, and `rdom_pages` is updated with an atomic add.
The "provisional mark under the allocation's lock" alternative was rejected: it
needs a second state bit and the same RMW at keep time.  The mark is read only
where a page leaves an object (page xbusied, object write-locked), so it needs no
lock to read.

Invariants (KASSERT on INVARIANTS, counted in production at destroy):
(1) a marked page is in an owned object and has charged `PAGE_SIZE` to its owner
and counted 1 in `rdom_pages`; (2) only `vm_page_rdom_charge()` sets the bit and
only `vm_page_rdom_uncharge()` clears it; (3) `rdom_pages == 0` at destroy, else
`kern.rdom.mem_misuse` (production) or panic (INVARIANTS).

**Single removal primitive.**  `vm_page_remove_radixdone(m, bool keepcharge)`:
existing callers pass false (uncharge a marked page); `vm_page_iter_rename` and
rename-COW pass true and move the mark with `vm_page_rdom_move(m, from, to)`
(equal owners: the two object tallies change, no domain operation, cannot refuse).
`vm_page_reclaim_run` (:3040, :3109): the assertion becomes `(m->oflags &
~...)`-free of the mark (the mark is in `a.flags`, so `m->oflags == 0` still holds),
and the replacement page takes the mark (`vm_page_aflag_set` on the new page,
clear on the old) in the same object: no domain counter moves.

**Two-phase charge.**  *Credit*: `rdom_mem_add(owner, PAGE_SIZE)` (lock-free, no
sleep, legal under any object lock per E4-0) at the keep decision, held in the
faultstate (`fs->rdom_credit`) and unwound by `rdom_mem_sub` if the fault ends
without keeping the page.  *Mark*: `vm_page_rdom_charge(m)` sets `PGA_RDOMCHG`
and `rdom_pages++`, consuming the credit; it needs no object lock.

**Allocation primitives** (`vm_page_alloc_domain_iter`,
`vm_page_alloc_contig_domain`) for an owned object: charge before allocating
(credit and mark in one step) unless the caller passes `VM_ALLOC_RDOM_DEFER`
(the first-object placeholder, uncharged) or `VM_ALLOC_RDOM_FORCE` (cannot fail,
`mem_overcommit`, SDT probe `rdom:::mem-force`); a failed allocation or insert
unwinds the charge in the same function.  A refusal returns NULL.

**The refusal hook (R3-H1).**  `vm_pager_can_alloc_page()` is NOT changed: it stays
the pager's advisory method, called by the fault before every placeholder (vm_fault.c
:1380) and by every allocation (vm_page.c:2134), and must keep saying yes for the
placeholder.  The rdom test has its own entry, `vm_object_rdom_room(object)`
(false only for an owned object whose owner chain has no room for one page), and is
called in exactly one place: `vm_page_grab_valid_iter` after a NULL allocation,
beside the existing `vm_pager_can_alloc_page()` re-ask (:5042), turning a refusal
into `VM_PAGER_AGAIN` (the `ENOSPC` of `uiomove_object_page`) instead of
`goto retrylookup`.  The charge in the primitive is the authority; the room test
only prevents a retry loop.  Because the fault never calls it for the placeholder
and never fails on a stale test, a read fault through a shadow at the limit gets
its data with no signal, and a refused keep is `FAULT_RDOM_REFUSED`, never
`FAULT_FAILURE` (so SIGBUS `BUS_OOMERR` with the refusal bit, never SIGSEGV).
`vm_object_rdom_room()` calls `rdom_mem_has_room()` (4.1).

### 3.4 Lifetime
- The pin is dropped in `vm_object_destroy`/`vm_object_zdtor` (vm_object.c:180-206
  check `vm_rdom == NULL` and `rdom_pages == 0`).
- Bulk termination (`vm_object_terminate_pages`, vm_object.c:907-925; frees through
  `vm_radix_reclaim_callback`, zeroes `resident_page_count`): per page the callback
  clears the mark and counts n (no per-page atomic); once at the end
  `rdom_mem_sub(n * PAGE_SIZE)` and `rdom_pages -= n`.  `OBJ_PG_DTOR` frees through
  the normal removal and uncharges there; the final subtract uses the remaining
  tally.  Surviving (wired/held) pages (`vm_object_terminate_single_page`,
  :889-898) have their mark cleared and are uncharged although the memory remains
  until the last reference: transient, documented.
- POSIX SHM_LARGEPAGE (1b): its OBJT_PHYS object pins the creator's domain.
  Each superpage's bytes are reserved before the contiguous allocation, with a
  failed allocation rolling the reservation back (`ENOMEM` on refusal). The
  successful allocation increments the object's `rdom_pages` tally; these
  physical pages are not marked individually. The physical pager destructor
  releases the tally and owner pin after removing its wired pages. This follows
  the object through mappings after the last shmfd closes. SysV
  `shm_use_phys=1` is not covered by this rule.
- A retired domain pinned by a surviving object keeps counting against
  `kern.rdom.max`, `max_per_uid` and the prison count and keeps `nlimited` raised
  (8).  `rdom_delete` succeeds; usage stays visible in `RDOM_NEXT`.  Decision:
  accepted and documented: a leftover tmpfs file of a deleted pod blocks adding swap
  and holds a slot (default 1024 per uid) until it is removed; E5 must not leave
  such files; `kern.rdom.nlimited` is exposed and swapon's EBUSY message names it.
- Lock order: the last unpin takes `rdom_lock` with a VM object write lock held
  (`object -> rdom_lock`), plus `allprison_lock -> object -> rdom_lock` for jail
  removal (1b); both in the WITNESS gate.

## 4. Charge points

### 4.1 Interface
E4-0's counted interface as committed.  **New in E4a (not an E4-0 amendment, so
E4-0's reviewed tip is untouched):** `rdom_mem_has_room(rd, n)` in kern_rdom.c: a
read-only walk of the chain testing, at every level, `n > RDOM_MEM_MAX - c ||
c + n > limit` on `mem_charged` (which includes E1 token reservations, not
`mem_counted`), with no counter, no probe, for every chain shape including a single
level.  It is a stateless advisory test (a racing charge can only turn "room" into
a later refusal, which the caller handles as NULL and the retry converges when the
state is stable).  A unit test sits beside the E4-0 cases in `rdom_mem_test.c`
(room at the boundary, a parent limit, `mem_failcnt` untouched).  A later move
operation is E4a-3.

### 4.2 Fault path
Only for an owned first object.
- The placeholder is allocated with `VM_ALLOC_RDOM_DEFER` (uncharged) and the
  fault's up-front `vm_pager_can_alloc_page()` is unchanged (3.3): a read fault that
  finds its data in a backing object frees the placeholder with no accounting, so
  concurrent read faults at the limit cannot refuse each other.
- **Zero fill.**  The credit is taken in `vm_fault()` before
  `VM_OBJECT_UNLOCK(fs.object)` (:1855), i.e. with `fs.object` still locked, so a
  refusal takes the existing shape of the NOFILL exit (:1848-1853): free `first_m`
  when `first_object == object`, `vm_fault_unlock_and_deallocate(&fs)`, return
  `KERN_RESOURCE_SHORTAGE` with the refusal bits.  No new status type reaches
  `vm_fault_zerofill()` (it stays `void` and `vm_fault_deallocate` frees the
  placeholder under its usual lock).  On success zerofill marks the page with
  `vm_page_rdom_charge` (atomic, no lock).  There is no extra write-lock round
  trip per zero-filled page.
- **COW.**  `vm_fault_cow` becomes `bool` (kept / refused): its two branches decide
  where the credit goes.  Rename-COW (both objects write-locked):
  equal owners: `vm_page_remove_xbusy` with `keepcharge`, `vm_page_replace`,
  `vm_page_rdom_move` (no domain operation, cannot refuse); different owners:
  credit the new owner first (lock-free), on refusal clear `rename_cow`, unlock the
  backing object and take the copy branch (which credits again and so refuses the
  fault); on success uncharge the old owner, mark in the new, consume the credit;
  owned first and unowned backing: credit, nothing to uncharge; owned backing and
  unowned first: uncharge only (unreachable from user space: join only deepens, so
  a first object cannot be less owned than its backing object; KASSERTed).  Copy
  branch: credit before `pmap_copy_page`, then mark after the copy; **no object
  lock is taken for the mark** (atomic), so the busy `fs->m`, `first_m`, pips and
  map lock are not held across any new blocking acquisition.  A refusal returns
  false to the call site (:1887), which uses the region's existing
  `vm_fault_unlock_and_deallocate` exit.
- A page allocated in a non-first owned object happens only when its pager might
  hold the page (never for `OBJ_SWAP` with swap off); if it does the default
  failable path applies.
- A refusal ends the fault (no `FAULT_RESTART` after it), so the only
  `mem_failcnt` increment is the refusing add itself.

### 4.3 Allocation sites: classify by the loop; generated check; honest valve
A caller of `vm_page_alloc*`, `vm_page_grab*`, `vm_page_insert*`,
`vm_page_iter_rename`, `vm_page_replace*` that can reach an owned object is
classified **by whether a NULL/AGAIN result leaves the function**, not by flags
(R3-H2):
- *exits*: the NULL/AGAIN returns to the caller (`NOWAIT`/`WAITFAIL`, a grab with a
  return code, a primitive whose caller returns an error): needs no more;
- *loops*: it retries on NULL.  All of `vm_page_grab*` without `NOWAIT|WAITFAIL`
  (including `VM_ALLOC_NORMAL`, which is 0), `vm_page_grab_zero_partial`, and
  `vm_fault_copy_entry` (`vm_wait` then `goto again`) are *loops*.  A loop caller
  must pass `NOWAIT`/`WAITFAIL` and handle the return, or be pre-flighted (4.4),
  or pass an explicit `VM_ALLOC_RDOM_FORCE`/`VM_ALLOC_RDOM_UNOWNED_OK`.
The classification is `sys/vm/rdom_sites.txt` (file, function, exits|loops,
decision, errno).  The generator (`tools/rdom/vmsites.sh`, run by C0 and by the ATF
case `sites`) greps the five families over `sys/` and fails on: a caller with no
row; a row with no caller; a row marked *exits* whose call is in the known looping
set (`vm_page_grab*`) without `NOWAIT|WAITFAIL` in its flags argument.  The loop
property of the raw `vm_page_alloc*` callers is a human classification the
generator only forces to be written down.  **From 1a** it must pass for every
caller that can reach an owned anonymous object (the list in 1), so the table is
enforced from the first merge, not from 1b.

Production default for an unclassified caller on an owned object (the safety
valve, stated honestly): the page is force-charged, the first time per caller a
log line prints the caller and a **stack id** (a hash of the saved stack, so a
second site is never hidden by the rate limit), and `kern.rdom.mem_unclassified`
increments; INVARIANTS panics.  Every guest gate run asserts
`mem_unclassified == 0`, and the flip is blocked unless it is 0 across the whole
gate; it is a separate counter from `mem_overcommit`, so v1's statement "no forced
charge" is "`mem_overcommit == 0` and `mem_unclassified == 0` in every gate case".

Table (1a rows first; 1b rows follow):

| Caller | Class | Decision |
| --- | --- | --- |
| `vm_fault_allocate` first object | exits | deferred (placeholder), 4.2 |
| `vm_fault_copy_entry` (vm_fault.c:2432) | loops | pre-flight credit in 1a (4.4); the allocation consumes it and cannot refuse |
| `swap_pager_swapoff_object`, `vm_object_prepare_buf_pages` (swap only) | exits/loops | charge normally; no limit can exist while swap is configured, so no refusal (8) |
| `vm_page_reclaim_run`, `vm_page_iter_rename`, `vm_page_replace*` | n/a | keepcharge/transfer, 3.3 |
| 1b: `uiomove_object_page` (uipc_shm.c:350) | exits | `ENOSPC` via `vm_object_rdom_room` (3.3) |
| 1b: `kern_exec.c:1408`, `kern_sendfile.c:412`, `vfs_vnops.c:2183`, `vfs_bio.c:3182, 5491` | exits | allocate only for a hole; existing grab errors |
| 1b: `vm_page_grab_zero_partial` | loops | allocates only when the pager has the page (swapped): unreachable with swap off, KASSERT; if reached FORCE |
| 1b: `vm_page_grab_pages{,_unlocked}` family | exits | returns fewer pages |

**1b site audit (2026-12-21).** `exec_map_first_page` uses
`vm_page_grab_valid_unlocked`, whose allocation path sets WAITFAIL and returns
`VM_PAGER_FAIL` on refusal; its exec caller returns EIO. `sendfile_swapin`
uses `vm_page_grab_pages_unlocked`, which sets WAITFAIL (or NOWAIT for
`SF_NODISKIO`) and returns a bounded prefix; sendfile proceeds with that prefix
and therefore cannot allocate beyond the domain limit. Both rows are now
classified as exits, and the generator records those helper contracts.
`vfs_bio_getpages`, `vfs_vmio_extend`, and `vn_read_from_obj` operate on
standard vnode-pager objects; tmpfs keeps its owned `tn_aobj` and reads it
through its own pager/VOP paths. Their rows remain unowned with that distinction
made explicit. This source classification still requires the E4a guest gates;
it is not runtime proof.
| linux aio/vdso/linuxkpi, kcov, dq, `vm_glue.c`, hwt, xen, sgx | n/a | unowned objects; `vm_page_insert_lookup` KASSERTs `vm_rdom == NULL` (INVARIANTS only; internal rename/replace exempt) |
| `madvise(WILLNEED)`, truncate-up | n/a | allocate nothing |

### 4.4 Wired copies: pre-flight, in 1a
`vm_fault_copy_entry` loops on NULL holding locks, so at a refusing limit it would
hang `fork` and `mprotect` of wired private memory.  The pre-flight is therefore
part of 1a (commit C4), before the merge point.
- `vmspace_fork` (old map locked): sum the size of the entries that
  `vm_map_copy_entry` passes to `vm_fault_copy_entry` (wired and writable);
  `rdom_mem_add(owner, total)` once as a credit; refusal fails the fork with
  `ENOMEM` (`vmspace_fork` returns NULL; the caller yields ENOMEM,
  vm_map.c:4776-4778, 5388-5390) with the pin dropped by `vmspace_free`.  Each
  copied page consumes credit and is marked (the allocation passes
  `VM_ALLOC_RDOM_DEFER` plus the credit); the unused remainder is subtracted at
  the end.
- `vm_map_protect` (returns an int; the shortage maps to ENOMEM, vm_mmap.c:780): the
  same pre-flight for wired private entries gaining write.
No forced charge is taken on the pre-flight itself.  The one forced charge on these paths is the L1 case: a copy page the pre-flight did not credit (a wired entry that gained write after the pre-flight) is allocated with `VM_ALLOC_RDOM_FORCE`, counted in `mem_overcommit`, so the copy loop never spins on a refusal.  `PREFLIGHT_OFF` restores the refusing loop for the red twin.

### 4.5 Free, exit, exec, join
`vm_page_remove_radixdone(m, false)` uncharges marked pages (batched in the iter
free loops and `vm_object_page_remove` if the measured cost needs it, 7).  Exec:
stack/args copy-out is a kernel-mode copyout (EFAULT), and past the point of no
return the process exits with SIGABRT/SIGKILL (kern_exec.c:1350-1360), never SIGBUS;
`mem_oomerr` unchanged.  Join: objects keep their owners; new ones take the
vmspace's; the old domain keeps paying until the pages are freed.

### 4.6 Wiring and prefault
`mlock(2)`, `MAP_WIRED`, `MAP_PREFAULT_READ` of untouched anonymous memory fault
pages in; a refusal returns `ENOMEM` for `mlock`/`mlockall` shortage (vm_mmap.c:1286;
other failures are `EAGAIN`, so the test asserts `ENOMEM` exactly) and counts no
`mem_oomerr`.  `mmap`, `brk`, `munmap`, `madvise` and shrinking `ftruncate` never
fail because of the limit.

## 5. At the limit

| Operation | Outcome |
| --- | --- |
| user touch / COW / zero fill | SIGBUS `BUS_OOMERR`, catchable (never SIGSEGV) |
| read of already-present data (shadow read) | succeeds |
| kernel-mode copyin/copyout | `EFAULT`; `mem_oomerr` unchanged |
| `mlock`, `MAP_WIRED`, `MAP_PREFAULT_READ` | `ENOMEM` |
| fork with wired entries, `mprotect` of wired COW | `ENOMEM` (pre-flight, 1a) |
| 1b: tmpfs write, hole instantiation by exec/sendfile/read | `ENOSPC`/existing errno, bounded time |
| 1b: SHM_LARGEPAGE | `ENOMEM` |

No OOM kill as enforcement; the global OOM killer untouched; no reclaim.

### 5.2 Collapse, bypass, split
Collapse/bypass (`vm_page_iter_rename`, vm_object.c:1551/1737) only when both
objects have the same owner (pointer compare under both locks); the rename uses
`keepcharge` and `vm_page_rdom_move`.  Different owners: skipped.  `vm_object_split`
inherits the source owner.  Dead-memory bound (fork + join + no exec: a zygote):
every page COW-copied stays resident in the original (counted in A while A is owned,
uncounted if A is unowned) as well as the live copy in B, bounded by the bytes
written to COW-shared pages between the fork and the process's exit; the usual
fork-join-exec flow leaves only the few pre-exec pages.  Documented in rdom.4,
pinned by V10c; fix is E4a-3.  Chain depth: one extra level per deepening join
between a fork and the COW, at most `RDOM_DEPTH_MAX` per lineage; unproven across
repeated fork/exit.

## 6. E5 interface: `mem_oomerr`

Meaning: SIGBUS `BUS_OOMERR` posted by the trap handler to a user process because a
charge was refused for that process's fault (posted whether the process blocks,
handles or ignores it).

Carrier: thread bits `TDP2_RDOM_REFUSED` and `TDP2_RDOM_FOREIGN` (free in
`td_pflags2`), set at the refusal point, cleared at the start of each
`vm_fault_trap()`.  Other `KERN_RESOURCE_SHORTAGE` sources (vm_fault.c:986
in-transition entry; vm_map.c:5545 swap reserve failure) never set them.

Count site: the user-mode branch of the amd64 (trap.c ~:937), arm64 (:446) and riscv
(:274) handlers calls `vm_fault_rdom_signal(td)` before returning to post the
signal; kernel-mode faults (EFAULT) and `PT_IO` (maps to ENOMEM) never reach it.
Under `PROC_LOCK(p)` it reads `p->p_rdom` and `atomic_add_64`s `mem_oomerr` of that
domain only (never walked up) when `REFUSED && !FOREIGN`, else
`mem_oomerr_foreign`.  `FOREIGN` is `!rdom_below(vm->vm_rdom, owner)`; a faulter in
the root domain touching an owned object is FOREIGN by definition.  A shared
vfork/`CLONE_VM` fault is counted in the FAULTER's `p_rdom` (the process that took
the signal) while the owner is the vmspace's: pinned by V3d.  A residual false
"foreign" (the refusing level is a shared ancestor of a foreign owner) errs toward no
false OOM report.  Storage: `mem_oomerr` in `reserved[1]`; `mem_oomerr_foreign`
appended (state 256/272 -> 280).  rdom.4 defines `mem_oomerr`,
`mem_oomerr_foreign` and `mem_failcnt` (all refused charges including chain probes;
`has_room` touches none).

## 7. Cost

- Unowned object: one NULL test per insert/remove/fault.
- A member of any domain, limit or not, pays the E4-0 chain add/sub per page (no
  unlimited fast path: one read-only pass, a CAS and a `seq_cst` fence per level,
  then counted adds, kern_rdom.c:1207-1252, :1360-1366), the pod level one contended
  line.  Accepted: the books are always kept so a limit set later on a populated
  domain is exact.  The zero-fill write-lock round trip of rev 4 no longer exists
  (3.3); what remains is two atomics (aflag set, `rdom_pages`) per kept page.
- Possible optimisations, only if measured to be needed: a Dekker-safe "no limit in
  chain" path (an E4-0 amendment) and batching the subtract in the iter free loops.
- **Measured before merge point 1a, not only at the flip:** 1a ships this cost for
  every member of a domain, so its own gate (9.1) records fault, exit and free cost
  for no domain / unlimited domain / pod-container chain on a quiet bhyve host, and
  the owner approves the numbers; under TCG only correctness runs.

## 8. Swap interlock

State: `rdom_nlimited` (domains with a limit; sysctl `kern.rdom.nlimited`) and
`swapon_pending`, both atomic.
- **Single change point for the limit.**  Every store of a domain's limit, including
  `rdom_faultinj_mem_repair()` and the test driver's setter (which write it
  directly today), goes through one helper `rdom_mem_limit_store(rd, new)` under
  `rdom_lock`, which maintains `nlimited` (+1 unlimited to limited, -1 limited to
  unlimited) and is also called by `rdom_unlink_locked` (-1 when a limited domain is
  reclaimed; retire alone does not change it).  Domain creation starts unlimited.
  An INVARIANTS recount walks the domain list and compares; V8c covers each
  transition and the repair helper.
- **Setter** (unlimited to limited): `atomic_add(nlimited)`, `seq_cst` fence; if
  `swap_pager_nswapdev() + swapon_pending != 0`, `atomic_sub(nlimited)` and return
  `EBUSY`; else apply.
- **swapon** (`kern_swapon_priority`, after permission checks, before the device is
  built): `atomic_add(swapon_pending)`, fence; if `nlimited != 0`, drop pending and
  `EBUSY`.  After `nswapdev++` at the publication point (still under `sw_dev_mtx`)
  drop pending.  **Every failure path after the add leaves through a single `out:`
  label that drops pending exactly once.**  The setter sums both counters, so there
  is no window in which a published device is invisible; the two cannot both pass
  (the Dekker pair).
- `swapoff(2)` is not blocked.  Owned objects whose pages were swapped out before any
  limit existed (the books are kept always) are paged back through the primitives,
  which charge normally and cannot refuse because no limit can exist while swap is
  configured; the setter requires `nswapdev == 0`, true only after the last page is
  back (swap_pager.c:3049-3068).  The gate does not exempt swapoff:
  `mem_overcommit` and `mem_unclassified` stay 0.
- A retired domain pinned by a leftover object keeps `nlimited` raised and blocks
  `swapon` (3.4); `kern.rdom.nlimited` and swapon's message expose it.

## 9. Gates

### 9.1 Merge point 1a (anonymous memory; knob EOPNOTSUPP)
Because 1a changes the fault, fork, exec, exit and collapse paths for the whole
system and adds always-on cost for every member of a domain:
- GENERIC-NODEBUG build; GENERIC-TEST (INVARIANTS+WITNESS) runs of the whole VM
  test directory plus the rdom suites, GENERIC-TEST-NODEBUG, real GENERIC-NODEBUG;
- a paired dev-vs-branch run of the VM suites touched;
- the no-domain cost measured (a pointer test) and the in-domain cost measured
  (7), numbers approved by the owner;
- the generated site check, `mem_unclassified == 0`, `mem_overcommit == 0`,
  `mem_misuse` unchanged in every case;
- WITNESS cases of the fault path (the aflag removes the blocking relock; a WITNESS
  case with a failed first-object trylock plus busy pages still exercises the copy
  branch) and arm64/riscv64 compile checks.
### 9.2 The flip (after 1b)
Everything of 9.1 plus: the 1b WITNESS cases (tmpfs create, `shm_open`, memfd,
`shmget`, jail removal freeing the last object of a retired domain); the arm64
Dekker M7/M8/M9 and V9 on real arm64 hardware (blocks the flip if unavailable; TCG
on a TSO host proves conservation only); swap-interlock cases; per-architecture
sizeof/offsets; X-lock ENOMEM/EAGAIN.  Guest slots through
`/usr/obj/dq-guest-slots/fair-slot.sh`, own objdir, heavy-build lock, 20 GB free,
pids in `/usr/obj/5BSD-e4-logs/pids.txt`.  No build-bsd change (kernel-only); the
test-options ledger gains the new `debug.rdom.*` names, mutation switches and pause
points.

## 10. Commit plan and tests

Hooks are always on for owned objects whatever the knob; production gates only the
setter.  Tests set limits through the E4-0 test driver (`RDOM_TEST_MEM`) and run the
same code as production.  Each red twin is a named mutation (`RDOM_MUT_VM_*`, test
option `RDOM_FAULT_INJECTION`): green case and twin run in one suite and the twin
passes only if the check notices.

| Commit | Content | Tests added | Est. lines |
| --- | --- | --- | --- |
| C0 | skeleton `tests/sys/kern/rdom_mem_vm_test.c`, Makefile rows, ledger, I1 walk sysctl, failpoints/pause points, mutation switches, `rdom_sites.txt` and generator (enforcing from 1a) | I1 walk fails on a skewed counter; V0; `sites` | 500 |
| C1a | `rdom_mem_has_room` + its unit test; `vm_rdom`/`rdom_pages`/`PGA_RDOMCHG`, `vm_page_rdom_charge/uncharge/move`, `keepcharge` removal, reclaim_run, bulk terminate | V11b, X-term, has-room unit | 450 |
| C1b | vmspace owner, owner parameter at the six creators, exec-reuse reload, one AST sync for every attach path, unpin on failed fork | V7, V7b, V7c, X-execreuse, X-forkfail, V12 | 450 |
| C2a | fault charge: zero fill, COW copy, refusal bits, placeholder deferral | V1, V2, V2b, V9, V11, V15d, SIGBUS-not-SIGSEGV | 350 |
| C2b | rename-COW with the four-owner rule | V4, V4c | 300 |
| C3 | `mem_oomerr`/`_foreign`, three arch handlers, rdom_state, rdom.4 | V15a-c, V3b, V3d | 250 |
| C4 | wired pre-flight (`vmspace_fork`, `vm_map_protect`), `mlock` paths | X-wired-fork xN, X-wired-mprotect, X-lock, spin bound | 300 |
| C5 | swap interlock (`rdom_mem_limit_store`, pending, `nlimited`, EBUSY, sysctl) | V8, V8b, V8c, V8d | 250 |
| C6 | equal-owner collapse and split | V10, V10c | 200 |
| **merge point 1a** (knob EOPNOTSUPP; 9.1) | | | |
| C7 | tmpfs/shm/memfd/SysV swap-object owners, POSIX SHM_LARGEPAGE object-lifetime charge, flags, 1b rows of the site table | V3, V6, X-exec, X-sendfile, V5, owner survives shmfd close until mapping release | 600 |
| C8 | manuals (rdom.4, swapon.8, swapoff.8, vm_object.9), flip, performance record | V13, V14, X-retire, X-storm | 250 |

Quiescent point and I1: all faults finished, no placeholder or credit outstanding,
no thread inside the VM; per domain `mem_counted` equals `PAGE_SIZE` times (sum of
`rdom_pages` of its objects (including POSIX largepage object tallies);
per object `rdom_pages`
equals the number of resident pages with `PGA_RDOMCHG`; resident unmarked pages in
owned objects are reported (0 except wired survivors).  Walk is test-kernel only.

| Id | Case | Red twin |
| --- | --- | --- |
| V0 | sizeof/offsetof table per architecture (both `rdom_pages` and `vm_rdom` offsets); `vm_page` 88 | |
| V1 | after recording `mem_counted`, touch N more: exactly floor((L-baseline)/PAGE_SIZE) succeed, next SIGBUS | `NO_LIMIT_CHECK` |
| V2 | limit 0: first new page SIGBUS; mmap/brk succeed | |
| V2b | read fault through a shadow at exactly the limit returns the data, no signal, nothing charged; a refused write fault delivers SIGBUS not SIGSEGV with the refusal bit set | `HOOK_REFUSES_PLACEHOLDER` (puts has-room back into the placeholder path) |
| V3 (1b) | shared tmpfs: creator charged, other-domain writer refused ENOSPC; unowned object bypasses | `OWNER_FROM_TOUCHER` |
| V3b | cross-domain refusal raises `mem_oomerr_foreign`, not `mem_oomerr`; root-domain faulter foreign | `FOREIGN_AS_OWN` |
| V3d | fault in a `CLONE_VM`/vfork shared space is counted on the faulter's domain | |
| V4 | fork then write: COW pages charged to the writer's shadow owner | |
| V4c | rename-COW recipe below; I1 after each | `RENAME_UNCHARGES`, `RENAME_NO_CREDIT` |
| V5 | exit, exec, munmap, madvise(FREE), shrinking ftruncate retire every charge | `SUB_SKIPPED` |
| V6 | spin bounds: wired fork/mprotect at the limit completes or fails within a time and CPU bound (the `vm_fault_copy_entry` loop); 1b adds tmpfs write ENOSPC and `grab_zero_partial` | `PREFLIGHT_OFF` (restores the loop) |
| V7 | join of a running process while a sibling thread faults; `PT_IO` into an untouched debuggee range creates objects owned by the debuggee's space | `OWNER_FROM_CURPROC` |
| V7b/V7c | vfork child joins: parent unchanged; `CLONE_VM` process joins: stays charged to the old domain | |
| V8 | lower below usage EBUSY; equal ok; raise lets a blocked process continue | |
| V8b | swapon vs limit setter: deterministic via pause points `RDOM_FI_SWAPON_AFTER_PENDING` and `RDOM_FI_SETTER_AFTER_NLIMITED` forcing both interleavings: never both succeed; `NO_PENDING` twin makes both succeed deterministically; `NO_FENCE` is reasoned (proved only by the arm64 hardware gate and the argument), no probabilistic twin is claimed | `NO_PENDING` |
| V8c | `nlimited` lifecycle: set, clear, retire with limit, reclaim, jail-bound, `rdom_faultinj_mem_repair`; recount equals counter; EBUSY both ways pinned as ABI | `STORE_BYPASS` (a direct store) |
| V8d | swapoff after a limit-free period with swapped owned pages: counters unchanged, then a limit can be set | |
| V9 | N threads race faults; conservation; variant with a racing limit lowering; TCG proves conservation only | `VALIDATION_OFF` |
| V10 | collapse equal owners collapses and `rdom_pages` follows; different owners: none; split inherits owner | `TRANSFER_ATTEMPT` |
| V10c | zygote: fork, join, write all pages, exit parent: dead-page bound as predicted | |
| V11 | credit unwound when a fault ends without keeping the page (relookup restart after zero fill or copy); a SIGKILL in the credit-to-mark window via a pause point | `NO_UNWIND` |
| V11b | imbalance: an unmarked removal / extra charge makes destroy count `mem_misuse` or panic | `DETECT_OFF` |
| V12 | no-domain process: counters 0, as dev | |
| V13 | knob EOPNOTSUPP and feature 0 before the flip; after: accepted, EBUSY with swap on | |
| V14 | E0/E1/E2/E4-0 suites unchanged | |
| V15a | refused user touch raises own `mem_oomerr` once, handled or not; parent pod's unchanged | `WALK_UP_CHAIN` |
| V15b | pod-limit refusal of a container's fault raises that container's, not the sibling's | |
| V15c | plain `kill(SIGBUS)`, `raise(SIGBUS)`, a `BUS_OBJERR` fault, a refused kernel-mode copyout (EFAULT), `PT_IO`: counters unchanged | `COUNT_IN_TRAP` |
| V15d | `vm_map_lookup` swap-reserve failure and an in-transition entry do not set the bits | |
| X-execreuse | exec of a single-process vmspace after a join charges the new domain | |
| X-forkfail | `vmspace_fork` failure after alloc leaves no pin and no charge | |
| X-wired-fork / X-wired-mprotect / X-lock | ENOMEM (exactly, not EAGAIN) at the limit; fork xN never exceeds; no `mem_oomerr` | |
| X-exec, X-sendfile, X-term, X-retire, X-storm | as rev 4 (1b/flip items) | |

**V4c recipe** (rename branch needs a backing anon object with `ref_count == 1`,
`shadow_count == 1`, no handle, page xbusied): parent P in domain A touches page
set S (object O owned by A) and forks child C; C joins deeper domain B (its
vmspace owner becomes B after the sync); P exits (O's reference count drops to the
shadow's one backing reference); C writes a page of S: `vm_map_lookup` creates the
shadow S_c owned by B over O, then `vm_fault_cow` takes the rename branch with
backing owner A and first owner B (case: different owners).  Equal-owner case: C
does not join.  Unowned backing: P in no domain, C joins B (case: owned first,
unowned backing).  Refused different-owner case: same with B at its limit.  "Owned
backing, unowned first" cannot be built from user space (join only deepens) and is
covered by a KASSERT and a unit-level test through the test driver.  Each case's
rename vs copy outcome is checked through `vm.stats.vm.v_cow_optim` movement.

## 11. Low findings

L1 placement wording corrected (1).  L2 the generator is enforced from 1a (4.3).
L3 the unclassified log carries a stack id (4.3).  L4 V3d pins the CLONE_VM
attribution (6).  L5 `rdom_state` sizes 256 (dev, e2n) -> 272 (e4-0) -> 280 (E4a),
merge order E2N, E4-0, E4a, in the brief.

## 12. E4a-2 (later): swap present
Resident-or-swapped accounting following the tmpfs precedent
(`tmpfs_page_inserted/removed`, tmpfs_subr.c:262-299): a page keeps its charge while
it has a swap block; page-in finds the charge held; freeing a swap block
(`swap_pager_freespace`, object death, `swp_pager_meta_free`) uncharges pages not
resident.  Needs swap-pager hooks and a swapoff policy; removes the constraint of 0.1.

## 13. Unproven and unverified (updated)

Verified by reading in rev 5: PGA bits free from 0x0400 and the aflag being a
uint16 modified atomically (vm_page.h:208-215, 385-394); the NOFILL exit shape and
zero-fill lock state; the can_alloc call sites that would refuse the placeholder
(vm_fault.c:1380-1383, vm_page.c:2134); the looping callers; the non-reusable
chain pass in E4-0 (`static`, multi-level only, counts a failure).

Not verified:
- That `a.flags` is reset on every allocation path (checked for `oflags`, not for
  `a.flags`), that no path rebuilds `a` by assigning a whole `vm_page_astate_t`
  (queue ops use `fcmpset` over the full word and must preserve unknown bits), and
  that `PGA_RDOMCHG` collides with no use of the 16-bit word.  If any fails the mark
  falls back to the `oflags` plan with its first-object lock (rev 4 section 3.3).
- That the region around vm_fault.c:1887 has an existing `vm_fault_unlock_and_deallocate`
  exit usable after a refused COW credit with the right locks held, and the exact
  state of `fs->object`/pip at the zero-fill credit point.
- The AST mechanism (`ast_register`/`ast_sched`) in this tree for the vmspace sync;
  `vm_refcnt` as the test for a shared vmspace; the six creator signatures;
  `exec_new_vmspace` reuse shape.
- That `vmspace_fork` has a clean NULL-return point before the wired pre-flight
  and that the sum matches what `vm_map_copy_entry` will actually copy.
- The rest of review 3's caller lists (bhyve, md, cuse, sysv, linuxkpi), accepted
  from the review and settled only by the generator.
- Whether PROC_LOCK at tmpfs/shm/memfd/shmget creation is WITNESS-clean (1b cases
  listed, not run).
- `rdom_mem_has_room` is new code: its unit test and its racy-advisory argument.
- Zero spin in `vm_page_grab_valid_iter` between a stale room test and the charge:
  bounded by contention in argument, V6 measures one configuration.
- The dead-memory bound and chain depth bound of 5.2 under repeated fork/exit.
- Arm64/riscv64 trap handlers (verified by review 2/3 reading, not by me),
  weak-memory behaviour on real hardware, per-architecture sizeof.
- Cost: nothing measured (the aflag and counted atomics replace rev 4's lock; the
  in-domain per-page cost is still to be measured on a quiet bhyve host).
- `EBUSY` for both swap refusals is a choice for the owner; the errno ABI is pinned
  by V8c/V13 only once confirmed.

## 13a. Implementation notes, 2026-12-14 (E4a-1a, branch kern/rdom-e4a)

Verified by review 4 and no longer unverified: the aflag reset on every allocation path, whole-word assignment of `a`, the AST mechanism. Implemented differently from the text: charge and mark are one step at the keep point (no credit to unwind, so V11's pause point is dropped; the allocation-failure-after-charge path is exercised by `debug.rdom.vm_alloc_fail_hits`); vmspace sharing is found by scanning allproc at join; `vm_page_alloc_contig_domain` is proven unreachable for owned objects (KASSERT; OBJT_PHYS/device/kernel only) and does not charge; equal-owner rename-COW is not reachable from user space (the parent's exit collapses the shadow, pinned by p8), so V4c covers different owners and unowned backing. Still unproven: V8d, V10c, per-arch layout beyond the LP64 static asserts.

## 13b. Evidence, 2026-12-14 (branch kern/rdom-e4a-split, commits 87f0de85775..5dd6a10da39)

Gates run (guests direct under the owner's waiver, one at a time):
- `rdom_mem_vm_test` on GENERIC-TEST (INVARIANTS+WITNESS): 52/52 VM_CLEAN (br1, chain 8); at the tip with `rdom_mem_test`: 99/105, 0 failed, 6 tier skips, VM_CLEAN (br3), which includes `zz_gate_mem_unclassified` (`kern.rdom.mem_unclassified == 0`) and `p20_zygote_dead_pages` (V10c).
- GENERIC-TEST-NODEBUG: 102/105, 0 failed, 3 skips (c4b, m12 panic cases; m11 needs a kernel without the driver), VM_CLEAN (tn1), which runs the production-tier cases c4c, m5c, c4d.
- Regression suites on the branch (br2, 258/269) against the baseline kernel 7ac953abb1c (base1, 208/216): the differences were `m10_no_policy_pin` (an E1 pin whose 0 was the pre-VM-integration behaviour; updated, 'red on the branch, green on the baseline' by construction) and CPU-bandwidth timing cases. Repeats at low load: `c13_migration` 8/8 on both kernels; `c1c` 3/3 on both; `r17t` 3/3 on both (it failed once on the baseline); `n11_nested_stress` fails about as often on the baseline (6/8) as on the branch (5/8), at lines 1983 (`members == 0`) and 1994/1984 (`parked == 0`) on both: pre-existing, cause not diagnosed (E4a changes no line of kern_rdom_cpu.c).
- Builds: GENERIC-NODEBUG and GENERIC-TEST-NODEBUG at the tip (-Werror kernel flags), arm64 GENERIC and riscv64 GENERIC cross builds at the tip: compile only.

Implementation notes and departures (see 13a): charge and mark are one step; the owner of a vmspace follows a joining process by an AST and is frozen while shared (found by scanning allproc); contig allocation is proven unreachable for owned objects (KASSERT); equal-owner rename-COW is unreachable from user space (the parent's exit collapses the shadow), so V4c is exercised for different-owner and unowned-backing; the swapon pause point sits after the limit check; the DETECT_OFF mutation frees an object with a zeroed tally so the zone's own assertion does not panic the twin.

What the post-fork tests teach (kept in the test comments): memory a process made before it joined a domain belongs to its old owner, including objects split at fork; a process that forks after joining copies a few dozen pages of its own stack and data, which are the domain's, so limit-at-usage cases warm the signal path and measure relative to a baseline.

Unproven: V8d (swapoff of swapped owned pages; needs real pageout or a driver hook for the swap pager); weak-memory behaviour of the swap interlock on real arm64 hardware (blocks the flip); in-domain and no-domain cost (not measured; quiet bhyve host, owner-held); arm64/riscv64 beyond compiling; the multi-NUMA failcnt over-count of the per-domain retry in vm_page_alloc_iter.

## 13c. Review 1 (reviews/rdom-e4a-1a-review-1.md): disposition

Fixed on kern/rdom-e4a (commit 5573186ae19): M1 (the refusal branch of `vm_fault_allocate` is for a non-first object only; a failed deferred placeholder is a physical shortage and takes the wait and restart; pin `p21`, twin `rp21` with the mutation `DEFER_REFUSES` restoring the old test, injection `debug.rdom.vm_defer_fail_hits`); M4 (`rdom_swapon_end` releases, the setter reads pending with acquire before `nswapdev`; arm64 hardware still unrun); L1 (an uncredited copy page is charged by force, counted in `mem_overcommit`; `PREFLIGHT_OFF` still restores the refusing loop); L4/L5 (p12b samples the count while the forked process lives and requires the copy charged and no overcommit; p13 requires the base exactly; p13b's upper band replaced by no refusal and no overcommit; p11 within two pages); L6 (atomic tally update); L3 (m10 comment says it pins counting without a limit).

Pins for the owner's decisions, written as expected failures that flip when the behaviour is chosen: M2 `p15b_coalesced_mapping_is_charged` (a new mapping adjacent to a pre-join object is charged to the new owner; p15's MAP_NOCORE hides the case and goes when M2 is decided); M3 `p22_madv_free_returns_the_charge` (MADV_FREE returns the charge; V5 wording needs the decision).

Recorded, not changed: L2 (the vmspace owner sync is one-shot, so a vmspace shared at the join stays on the old owner after the sharing ends; the scan skips PRS_NEW; a later re-arm at the sharer's exit would close it); L7 (the test walk's `TAILQ_NEXT` after dropping the list mutex: objects are type stable and never leave `vm_object_list`, as vm_object.c's own sysctl walk relies on, so no change); L8 (`TDA_RDOMVM` shifts the TDA_MOD* values: in-tree modules are rebuilt with the kernel, no version bump before 1.0; the grab family `vm_page_grab_pages*` has no valve, 1b must classify them before tmpfs and shm get owners; a separate counter for imbalances returned at destroy would let the NODEBUG gate check `mem_misuse == 0`).

### 13c addendum: owner decisions on M2 and M3 (2026-12-14)

- **M2: coalescing across owners is refused.** `vm_map_insert` does not extend an adjacent object whose `vm_rdom` differs from the map's owner; the new mapping gets its own object (owned by the map's owner when first touched). An entry without an object still extends (the object is made later with the current owner). Pins: `p15b_coalesced_mapping_is_charged` (green, real); twin `rp15b_coalescing_across_owners` (mutation `COALESCE_ANY`); `p15` no longer needs `MAP_NOCORE`. rdom.4 says so. Consequence for join-without-exec processes (kubelet-style helpers, runtimes that move a long-lived process): memory mapped after the join is charged, as for exec.
- **M3: MADV_FREE is a documented v1 difference, no kernel change.** Validation row V5 is corrected: exit, exec, munmap and shrinking truncation retire every charge; `madvise(MADV_FREE)` and `MADV_DONTNEED` of dirty pages do not (the pages stay resident and charged until the page daemon frees them, which happens only under pressure, and a limit exists only without swap). Pod runtimes that purge with MADV_FREE (Go, jemalloc) may reach their limit earlier than on Linux; reclaim comes with E4b. Pin: `p22_madv_free_keeps_the_charge` (real, passing) asserts the count is unchanged after MADV_FREE and after a dirty MADV_DONTNEED. rdom.4 documents it.

### 13d. Evidence at the final tree (kern/rdom-e4a b7d8c5c8c41, tree = kern/rdom-e4a-split 2a86a709098), 2026-12-14

Kernels built from one tree, one objdir each family (`/usr/obj/5BSD-e4a-obj-br`); run directories `/usr/obj/5BSD-e4a-run-<name>`, logs `/usr/obj/5BSD-e4a-logs/run-<name>.out`. No check was loosened.
- br5, GENERIC-TEST (INVARIANTS+WITNESS), test tier, `rdom_mem_test rdom_mem_vm_test rdom_test rdom_member_test`: 178/184 passed, 0 broken, 0 failed, 6 skipped, VM_CLEAN. The 6 skips are DEFERRED_PANIC_RUN (c4b, m12) and DEFERRED_PRODUCTION_KERNEL_TIER (c4c, c4d, m11, m5c). `zz_gate_mem_unclassified` passed (`kern.rdom.mem_unclassified == 0`); p15b, p21, p22 ran as real passes.
- tn3, GENERIC-TEST-NODEBUG, test tier, `rdom_mem_test rdom_mem_vm_test`: 107/110, 0 failed, 3 skipped (c4b, m12 panic cases; m11), VM_CLEAN.
- gn3, GENERIC-NODEBUG (production configuration), main tier: 70/184, 0 failed, 114 skipped, VM_CLEAN. 112 skips are DEFERRED_TO_TEST_KERNEL_TIER (the driver cases need the test kernel) and 2 are DEFERRED_TO_PANIC_RUN. Only the cases that make sense without the test driver ran; this is a production-config confirmation of boot and the existing rdom suites, not of the VM driver cases.
- pr3, panic run (GENERIC-TEST, KYUA_VARS rdom_mem_panic=1): `c4b_over_subtract_panics` panicked as designed: "rdom 2: counted charge change of 101 bytes, 100 counted". VM_NOT_CLEAN, expected for a panic run. The guest ended there, so m12 did not run in that guest.
- pr4, m12 alone (GENERIC-TEST, same variable): `m12_double_release_panics` panicked as designed: "rdom charge 0xffffffff8250eb50: release in state 0", from `rdom_charge_end()` via `rdom_faultinj_mem_ioctl()`. VM_NOT_CLEAN, expected.

Per review-1 finding (evidence at b7d8c5c8c41):
- M1 deferred failure is not a refusal: p21 green, twin rp21 (mutation DEFER_REFUSES) red-by-design; both in br5/tn3. Not proven against an old-code kernel (the injection knob exists only in the new kernel; the mutation stands in).
- M2 coalescing across owners refused: p15b green, twin rp15b (COALESCE_ANY) in br5/tn3.
- M3 MADV_FREE keeps the charge (documented v1 difference): p22 green.
- M4 swapon release/acquire ordering: swap cases s1-s3/rs2 green on x86; arm64 hardware ordering is reasoned, not run.
- L1 forced charge for an uncredited copy page: p12b/p13/p13b/p11 with the tightened bands green; PREFLIGHT_OFF twin restores the refusing loop.
Still unproven: V8d, in-domain and no-domain cost, real arm64 hardware, the `n11_nested_stress` flake (pre-existing, same rate on the baseline).

### 13e. Re-review conditions (2026-12-14)

- R1: the setter now reads `rdom_swapon_pending` with `atomic_load_acq_int` in its own statement, then `swap_pager_nswapdev()` (the operands of one expression are unsequenced). `rdom_swapon_end` keeps its release subtract. The evidence is in the final report of this round.
- s1-s3 and rs2 ran on x86 only. They pin the logic (EBUSY both ways, the pause points) and not the memory ordering; arm64 ordering is reasoned from the acquire/release pairing and is unrun.
- m10 and the member cases in gn3's 70 passes: `rdom_mem_test:m10_no_policy_pin` passed in gn3, and the `rdom_member_test` cases that need no test driver passed (x12_last_reap_frees_retired, x13_stress, x14, x15, x16_*, x17-x21 and others); those needing the test driver (x10, x11, x12_last_member_paused) skipped DEFERRED_TEST_KERNEL_TIER. No extra GENERIC-NODEBUG run was needed.
- p22 carries a comment that its pinned count is expected to change when reclaim lands (E4b).
- Pod note: Go and jemalloc pods that purge with MADV_FREE keep the pages charged until the page daemon frees them (only under pressure, and a limit exists only without swap), so they may reach the memory limit earlier than on Linux. Stated in rdom.4 (MADV_FREE paragraph), design 13c addendum and `~/Desktop/5BSD-Kubernetes-Handoff.md`.
- R1 run (sw1, GENERIC-TEST at 4e11fea8daa, test tier): s1_swap_and_limits_exclude, s2_swapon_first_then_setter, s3_setter_first_then_swapon, rs2_no_pending: 4/4 passed, 0 failed, 0 skipped, VM_CLEAN (x86 only).

### 13f. E4a-1b review 1 fixes (2026-12-24, kern/rdom-e4a-1b; `reviews/rdom-e4a-1b-review-1.md`)

The 4.3 "1b site audit (2026-12-21)" paragraph was wrong on two rows; this section supersedes it.
- **H1** `vm_page_grab_pages()` now ends its range at a page the object cannot have (`vm_page_alloc_refused()`: the pager refuses, as a full tmpfs does, or the owning domain has no room), as `vm_page_grab_valid_iter()` answers `VM_PAGER_AGAIN`. No valve and no forced charge are needed there: the grab cannot spin, and every caller (sendfile, zfs, vfs_bio, kexec) handles a short count or works on unowned objects. The same exit fixes an upstream spin: sendfile of a hole of a size-limited tmpfs that is full (pin p27, red on dev). `sendfile(2)` returns `SENDFILE_NOPAGE_ERROR` (ENOSPC, owner question "Kubernetes 9", 2026-12-23 packet) after sending the data before the hole; with SF_NODISKIO a busy page or a memory shortage stays EBUSY. Row `kern_sendfile.c sendfile_swapin` and the vmsites.sh helper list now state the real contract (the valid grabs and grab_pages exit by their own contract; zero_partial is not on the list).
- **H2** `vm_page_grab_zero_partial()` passes `VM_ALLOC_RDOM_FORCE`: it allocates only for a swapped page, a swapped page means a swap device, and no limit exists while one does (section 8); KASSERT on that. Rows tmpfs_partial_page_invalidate and shm_partial_page_invalidate are *loops*. Pin p30 drives it through two new driver ops (RDOM_TEST_VM_SWAPOUT, RDOM_TEST_VM_ZERO_PARTIAL) on an md(4) swap device.
- **M1** vm_imgact_hold_page is *exits*. **M3** p25: ENOMEM with a moved mem_failcnt fails; without it DEFERRED_GUEST_SETUP; no large page size fails.
- **M2 tests added:** p26 X-sendfile (shm, shm SF_NODISKIO, tmpfs; bounded by `SPIN_BOUND_MS`, a quarter of the case timeout, after which the limit is lifted and the case fails), p27, p28 X-exec, p25b largepage refusal, p25c/rp25c physical failure undo (`debug.rdom.vm_contig_fail_hits`, twin NO_UNWIND, which `vm_object_rdom_uncharge()` now honours), p29 named shm outliving close and unlink while mapped, p24 adds UMTX_SHM_CREAT. Left out: a red twin OWNER_FROM_TOUCHER (p23 is red on dev already, and the mutation would put a test branch into the per-page charge path).
- **Lows** L1 SysV owner by object type; L2 the largepage allocation no longer sleeps under the charge (the NOWAIT policy's wait is `vm_wait()` after the uncharge); L3 vm_rdom.c comment; L4 p23 fixed mount and no fake root return; L5 per-object results; L6 rdom.4; L7 p23 cross-domain write charges the creator. **L8 recorded, not changed:** a refused WAITFAIL allocation can still wait in `vm_wait_doms()` under a global shortage before the room test; harmless (the wait ends with the shortage, the answer is the same), and skipping it needs the domainset iterator to learn a refusal reason.
- **Review 2 (`reviews/rdom-e4a-1b-review-2.md`, CODE-READY) lows taken:** L1 the grab_pages comments say "without retrying" (a pager refusal can still wait once in `vm_wait_doms()` under a global shortage, as L8); L2 sendfile.2 and the full-tmpfs issue file say that a tmpfs without `size=` now answers ENOSPC at memory-plus-swap exhaustion instead of waiting or spinning (unpinned: p27 covers `size=1m` only); L3 `vfs_vmio_extend()` and `kern_kexec_load()` assert a full grab, and the grab_pages comment names the object kinds that can return short (OpenZFS's vnode-object caller is left as upstream has it); L4 the SWAPOUT driver op frees the page only after `vm_page_try_remove_all()` (EBUSY when a wiring appeared). L7 noted: `shm_dotruncate_largepage` now checks `sig_intr()` before the NOWAIT policy's wait, so a pending signal returns EINTR without waiting first (upstream waited, then the same check); both are errors of an interrupted growth.
- **Merge note (review 2 L6):** test/rdom-followups rewrites the same single `RDOM_FAULT_INJECTION` row of sys/conf/test-options (it adds `debug.rdom.member_mutate` and friends; this branch adds `debug.rdom.vm_contig_fail_hits`) and also extends sys/sys/rdom_faultinj.h and kern_rdom_faultinj.c. The second branch to merge takes the union of the row's sysctl list and rechecks the test-kernel proof ledger. Op numbers do not collide (`RDOM_TEST_VM_SWAPOUT` 18 and `RDOM_TEST_VM_ZERO_PARTIAL` 19 here are RDOM_TEST_VM ops; `RDOM_TEST_MEM_DEAD_DRAIN` 18 and `RDOM_TEST_MEM_MEMBER_DROP` 19 there are RDOM_TEST_MEM ops).
