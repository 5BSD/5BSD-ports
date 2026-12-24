# Kubernetes E5: runtime enforcement of CPU quota and memory limits (design and audit)

Status: **rev 5**, 2026-12-13; section 16 (2026-12-24) records the E5-3 implementation's review 1 fixes, decisions and named follow-ups (no design change). (section 15 is the rev 4 to rev 5 changelog, answering `reviews/e5-design-review-4.md`: READY, F1-F3 and L1-L6 applied; it also records the E5-0 implementation findings and the one merged list of what is unverified). Rev 4 (section 14 is the rev 3 to rev 4 changelog) answered `reviews/e5-design-review-3.md`: NOT READY 0 H, 5 M, 6 L. Rev 3 answered `reviews/e5-design-review-2.md` (NOT READY, 2 H, 5 M, 6 L; section 13 is the rev 2 to rev 3 changelog) after rev 2, which answered `reviews/e5-design-review-1.md`
(NOT READY, 2 H, 10 M, 8 L). Design and audit only: no code, build, guest or
push; nothing in `/usr/src` or the e2n/e40/e4/s0 worktrees was opened (dev
objects read through `git show`). Not yet re-reviewed. Section 12 is the
changelog from rev 1 and the list of what is still unverified.

Owner decision 2026-12-13 (option 1): Kubernetes v1 enforcement is QUOTA AND
MEMORY ONLY. CPU weight (E3, `rdom-e3-cpu-weight.md`) is dropped from the k8s
path. A separate new scheduler is planned later; nothing here depends on it.

Slice E5 of `kubernetes-enforcement-plan-2026-12-05.md`: ocijail
create/exec/update/cleanup, CRI-O create/update/status/restart with rollback
and readback, then kubelet admission. "Remove the fail-closed gates only here."

## 0. Sources, and which checkout each claim is about

| Input | Where | Claims about it |
| --- | --- | --- |
| CRI-O **port**, PORTREVISION 66, patch stack | `/usr/obj/5BSD-ports/sysutils/cri-o/files/` (branch `k8s/worker-builders`, `e362d3b7e62`) | the audit (section 1): gates are patch files, referenced by **patch file plus hunk or function name**, never by line (patch lines move on every re-roll) |
| CRI-O **source checkout** | `/usr/obj/5BSD-kubernetes-upstream/cri-o`, branch `freebsd-wip-1.37.0` at `ae93464` (grafted, **not** the r66 pin) | only the OOM file test (`internal/oci/runtime_oci.go`, the block that stats `<bundlePath>/oom`; `server/container_status.go`, `case cState.OOMKilled`). Whether r66 has the same code is **unverified**; the r53/r66 versus 1.37-wip question (decision 11) must be settled before the first guest run, and no guest result on one counts as evidence for the other |
| ocijail port, PORTREVISION 26 | `/usr/obj/5BSD-ports/sysutils/ocijail/files/` | audit rows O1-O6 |
| kubelet port, PORTREVISION 36, fork `dfr/kubernetes` tag `edf7be819240b65fd16808e216d17f89a3b849eb` (`v1.36.1-5bsd.1`) | `/usr/obj/5BSD-ports/sysutils/kubelet/files/` | the fork itself was not read, only its port patches; upstream behaviour fetched at v1.34.0 (rev 1) and cited by the reviewer at v1.36.1 |
| cri-tools 1.36.0 (`88d8ad9d40f82726fda53c2d271e6172b4c619c9`) | `/usr/obj/5BSD-ports/sysutils/cri-tools/work/cri-tools-88d8ad9d.../pkg/validate` (the patched work tree, read-only) | section 2.3 critest claim, section 6.2 |
| rdom ABI on dev | `git show dev:sys/sys/rdom.h`, `dev:share/man/man4/rdom.4`, `dev:sys/kern/kern_rdom.c`, `dev:sys/kern/kern_rdom_cpu.c` | sections 2-4 |
| Designs | `rdom-e1-memory-counter.md` rev 4, `rdom-e2-cpu-quota.md` (rev 3, E2N section 000), `rdom-e4-memory-vm-integration.md` rev 1 | |

## 1. AUDIT: every fail-closed gate that rejects a resource limit today

Referencing rule (review M2): patch file name plus function or hunk name.
"Depends" names the tests that pin the behaviour and must change in the same
commit as the gate. The tests are listed per row so a gate flip never leaves an
orphaned assertion.

### 1.1 kubelet (`sysutils/kubelet/files/`)

| # | Patch file, function | Rejects | Error | Depends | Becomes |
| --- | --- | --- | --- | --- | --- |
| K1 | `patch-...-cpu-admission`, `validateFreeBSDCPUIntent` (container part) | any non-zero CPU request or limit on a container (init and ephemeral included: `validateFreeBSDPodCPUIntent` loops `Spec.Containers` and `Spec.InitContainers`) | `FreeBSD CPU requests and limits are unsupported` | `kuberuntime_cpu_freebsd_test`, `cpu_intent_freebsd_test` (`TestFreeBSDCPUIntentBeforeCreateAndResize`) | REMOVED for requests and limits on all container kinds, **after splitting the function** (see K1/K8 coupling below). A request is admission-only (section 2.3); a limit becomes quota. |
| K1/K8 coupling | same patch: `validatePlatformPodResize` and `validatePlatformContainerResize` call `validateFreeBSDPodCPUIntent` first | so deleting K1 as one function also re-opens the resize check | | `TestFreeBSDMultiContainerResizePreflight`, `TestFreeBSDLegacyCPUResizePreflightBeforeCRI`, `TestFreeBSDPodResizeRejectsQuantizedCPUIntent` | Split into `validateFreeBSDContainerIntent` (removed), `validateFreeBSDOverheadIntent` (kept) and `validateFreeBSDResizeIntent` (new: **any** resize action touching CPU or memory is rejected, whether or not the quantities are non-zero). A pin test asserts the three behaviours separately. |
| K2 | same patch, pod part of `validateFreeBSDCPUIntent`: overhead CPU, `pod.Spec.Resources` CPU | `FreeBSD pod CPU overhead is unsupported`, `FreeBSD pod CPU requests and limits are unsupported`; `generateContainerResources`, `applySandboxResources`, `generateUpdatePodSandboxResourcesRequest` return before CRI | | same tests | pod-level CPU resources: E5-2 (needs nested quota); overhead CPU stays rejected in v1 (3.3). |
| K3 | `patch-pkg_kubelet_cm_resource_policy_freebsd.go`, `validateFreeBSDResourcePolicies`: `PodPidsLimit > 0` | `pod PID limits are unavailable` | | `TestFreeBSDResourcePolicies` | STAYS. |
| K4 | same, `ReservedSystemCPUs` | `reservedSystemCPUs is unavailable` | | same; staged-out `TestFreeBSDStaticCPUAdmissionToJailAffinity` | **STAYS in v1** (E5-4 deferred, 5.2). |
| K5 | same, `CPUManagerPolicy` other than none, policy options | `CPU manager policy %q is unavailable` | | same | **STAYS in v1.** |
| K6 | same, topology policy, scope, options | `topology manager ... unavailable` | | same | STAYS. |
| K7 | same, memory manager policy, `MemoryManagerReservedMemory` | `memory manager ... unavailable` | | same | STAYS (NUMA pinning, not a limit). |
| K8 | `patch-...-cpu-admission`, `validatePlatformPodResize` / `validatePlatformContainerResize` (resize) and `patch-...-freebsd-no-in-place-resize-upstream-tests`, `-resize-contract-test` (`TestFreeBSDInPlaceResizeRemainsUnsupported`) | CPU resize; the platform allocation check denies in-place resize | | tests above | STAYS, rewritten as `validateFreeBSDResizeIntent`. |
| K9 | `patch-pkg_kubelet_kuberuntime_kuberuntime_container_freebsd.go`, `toKubeContainerResources` (`CpuShares > cm.MinShares` decode) | decode rule, not a gate: shares <= 2 is "no request" | | `TestFreeBSDMinimumSharesStatusIsNotPositiveRequest` | STAYS. With the kubelet translating shares to 2 (2.3), status shows no request: honest (nothing is enforced). G-K8 must be a pre-merge test (2.3 item 6). |
| K10 | `patch-zzzz...-freebsd-aggregate-headroom` (`summary_sys_containers_freebsd.go`, `summary_test.go`) and `patch-pkg_kubelet_eviction_eviction__manager.go` (nil-safe `UsedBytes` for emptyDir limit eviction) | not gates: the pods summary drops `Memory.AvailableBytes` "until such a domain can be measured" and the test asserts it nil | | `summary_test.go` expectations | **E5-3 dependency**: with a measurable domain, per-pod and per-container `AvailableBytes` = domain limit minus `mem_committed` when a limit exists (absent when there is none); the patch hunk is reverted for that case and its test changed. The eviction patch stays. |
| K11 | `patch-zzzz...-freebsd-resize-contract-test`, the allocation-manager check | in-place resize denied by platform | | | STAYS. |

What the kubelet sends today once K1 is gone (from `patch-zzzzzzzzzz-cpu-parent`,
`calculateFreeBSDResources`): for every container `CpuShares =
MilliCPUToShares(request)` (min 2, 102 for 100m), `CpuQuota = MilliCPUToQuota
(limit, period)` when `cpuCFSQuota` (0 for no limit; `milli*period/1000` us with
a 1000 us minimum), `CpuPeriod` (100000, or 1000..1000000 with the
`CPUCFSQuotaPeriod` gate), `MemoryLimitInBytes` only when non-zero. No
hugepages, swap, OOM score or unified map (Linux-only
`generateLinuxContainerResources`; v1.34.0 confirmed for upstream, fork patches
read directly). **After E5 the kubelet sends shares 2 always** (2.3).

### 1.2 CRI-O port (`sysutils/cri-o/files/`)

| # | Patch file, function | Rejects | Error | Depends | Becomes |
| --- | --- | --- | --- | --- | --- |
| C1 | `patch-server_resource_create_freebsd.go`, `validatePlatformResourceCreate`: memory limit | negative, positive memory limit | `negative FreeBSD memory limit`, `FreeBSD hard memory limits are unsupported`; called from the `server/container_create.go` hunk in `patch-zzzz...-resource-failclosed` | `TestFreeBSDCreateHugepageAndUnifiedGuard` ("positive memory", "negative memory") | negative stays; positive enforced via rdom when `RDOM_CAP_MEMORY`, else still rejected (per-bit gating, 10.5). |
| C2 | same function, `MemorySwapLimitInBytes != 0` | `memory-swap limits are unsupported` | | cases "memory swap", "unlimited memory swap" | STAYS (swap not limited; and note critest's OOM spec sets it, 6.2). |
| C3 | same, `OomScoreAdj != 0` | `OOM-score adjustment is unsupported` | | "oom adjustment" | STAYS. |
| C4 | same, `CpusetMems != ""` | `NUMA memory-node affinity is unsupported` | | "memory node affinity" | STAYS. |
| C5 | same, `CpuShares` (invalid range, `> 2`) | `invalid FreeBSD CPU shares`, `FreeBSD CPU weight enforcement is unsupported` | | "CPU weight", "CPU shares one invalid" | **STAYS, unchanged and strict** (2.3): CRI-O rejects any shares other than 0 or 2, for every client. |
| C6 | same, `CpuQuota < -1`, `CpuQuota > 0` | `invalid FreeBSD CPU quota`, `FreeBSD CPU quota enforcement is unsupported` | | "CPU quota" | positive quota enforced when `RDOM_CAP_CPU_BANDWIDTH`. |
| C7 | same, `CpuPeriod` not 0 and not 100000 | `FreeBSD CPU period enforcement is unsupported` | | "CPU period" | any 1000..1000000 us accepted with an enforced quota. |
| C8 | `patch-server_resource_update_freebsd.go`, `validatePlatformResourceUpdate` | Windows, OOM score, hugepages, unified, `MemoryLimitInBytes != 0`, swap, `CpusetMems`, shares not in {0,2}, quota < -1 or > 0, period not in {0,100000} | the eleven `fmt.Errorf` strings of that function | `patch-server_resource_update_freebsd_test.go`; `patch-server_container__update__resources.go` (called before and after NRI) | same transitions as C1-C7 (shares unchanged); the rest stay. |
| C9 | same file, `validatePlatformPodResourceInputs` | pod-level variant of C8 (memory deliberately not rejected) | same strings | `TestFreeBSDPodCPUComposition`, Ginkgo "FreeBSD pod CPU ancestor updates" (in `patch-zzzzzzzzzz-cpu-parent`) | same transitions. |
| C10 | `patch-internal_factory_container_resource_spec_freebsd.go`, `SpecSetLinuxContainerResources` | second line of defence: memory > 0, swap, OOM, mems, hugepages, unified | `FreeBSD hard memory limits are unsupported` etc. | `..._resource_spec_freebsd_test.go` | memory > 0 allowed under capability; others stay. |
| C11 | `patch-zzzzzzzzzzzzz-cri-zero-quota-unlimited` and `-cri-zero-quota-test` (in `container.go`, `SpecSetLinuxContainerResources`) | not a gate: maps CRI quota 0 to -1 because ocijail rejects a zero quota | | the two patches' tests | KEPT; pinned in the flip list. |
| C12 | `patch-zzzz...-resource-failclosed`: hugepage and unified hunks, `checkNRIHugepages` | hugepage limits, unified map | `hugepage resource limits are unsupported on FreeBSD`, `unified cgroup resources are unsupported on FreeBSD` | `TestFreeBSDCreateHugepageAndUnifiedGuard`, `nri_adjust_test.go` | STAY. |
| C13 | **`patch-server_nri_adjustment_freebsd.go`, `validateFreeBSDNRIAdjustment` / `validateFreeBSDNRIResources`** (read this round) | NRI memory: any of limit, reservation, swap, kernel, kernelTcp, swappiness, disableOomKiller, useHierarchy; NRI CPU: shares != 2, **quota != -1**, **period != 100000**, realtime; OOM score, devices, cgroup path, NUMA policy, scheduler, io priority, RDT | `NRI memory controls are unsupported on FreeBSD`, `NRI CPU weight enforcement is unsupported on FreeBSD`, `NRI CPU quota enforcement ...`, `NRI CPU period enforcement ...` | `patch-server_nri_resource_freebsd_test.go` | NRI quota/period and memory **limit** pass the same validator as CRI (`validatePlatformResourceUpdate` semantics) and the same transaction; NRI shares stay strict (2); all other NRI fields stay rejected. |
| C14 | `patch-internal_config_cgmgr_memory_validation_freebsd.go` (`VerifyMemoryIsEnough`) | below `containerMinMemory` | `set memory limit %d too low; should be at least %d bytes` | `..._memory_validation_freebsd_test.go` | STAYS (a minimum, not an enforcement gate). |
| C15 | `patch-zzzzzzzzzzzzzzzzzzzzzzzz-pid-limit-failclosed`, `validatePlatformPIDLimit` | `pids_limit != -1` | `FreeBSD container PID limit %d cannot be enforced` | `pid_guard_freebsd_test.go`, `resource_create_pid_freebsd_test.go` | STAYS. |
| C16 | `patch-zzzzzzzzzz-cpu-parent`, `freeBSDPodCPU` | forces the pod CPU to the neutral triple, **silently drops a requested pod quota**; rejects cpuset/NUMA; sums overhead memory | `pod aggregate NUMA/cpuset enforcement is unsupported`, `invalid pod CPU shares`, `invalid pod CPU quota/period`, `finite pod quota requires explicit period` | `TestFreeBSDPodCPUComposition`, `TestFreeBSDPodCPUGenerator` | **No silent drop** (review M1, 3.3): a non-zero pod quota is either applied (needs `RDOM_CAP_CPU_NESTED`) or rejected with an explicit error; the kubelet never sends one before E5-2 (3.3). |
| C17 | same patch, `applyPlatformPodResourceUpdate` | pod memory change | `pod RSS limit resize is unsupported by the selected resource transaction` | the Ginkgo specs | becomes a pod domain update (4.2). |
| C18 | `patch-zzzzzzzzzzz-cpu-unknown`, `knownNilPodResource` and the two errors in `applyPlatformPodResourceUpdate` | a pod update when acknowledged resources or overhead are unknown | `cannot update pod overhead: acknowledged pod resources unavailable`, `cannot update pod resources: acknowledged pod overhead unavailable` | `patch-zzzzzzzzzzzz-cpu-state-fixture` | KEPT (it is the guard that keeps a partial pod update from resetting controls); extended: the acknowledged state now includes quota, period and memory. |
| C19 | same patch family, `runPodSandbox`: `infra_ctr_cpuset` | `infra_ctr_cpuset is unsupported on FreeBSD: infra jail is the pod CPU ancestor` | | `TestFreeBSDInfraCPUSetPreflight` | STAYS. |
| C20 | `patch-server_container_rss_freebsd.go`, `patch-internal_oci_runtime_rss_freebsd.go` (`validatePlatformResourceLimits`), `patch-internal_oci_rss_features_freebsd.go` (`requireRSSRuntime`, `validateRSSFeatures`) | the whole present memory path: limit -> annotation `io.5bsd.resources.rss.max` -> RCTL sampled RSS; requires ocijail to advertise it | `FreeBSD hard memory limits are unsupported (requested %d bytes)`, `negative FreeBSD memory limit` | `*_rss_freebsd_test.go` | REPLACED (E5-3) by the rdom path; no sampled-RSS fallback. |
| C21 | `patch-internal_lib_resource_spec_freebsd.go`, `isolateResourceUpdateSpec` | not a gate: copies the `Spec` branches an update writes so snapshots are not shared | | `patch-internal_oci_resource_update_transaction_freebsd_test.go` | **Must grow with the fields E5 writes** (`Resources.CPU.Quota`, `.Period`, `Resources.Memory.Limit` and any annotation map); new code assigns **fresh** pointers and never writes through a copied pointer; a pin test mutates the new fields and checks a held snapshot is unchanged. |
| C22 | `patch-internal_oci_resource_update_guard_freebsd.go`, `..._update_transaction.go`, `..._resource_config_freebsd.go` | not gates: serialising guard, apply/persist/publish transaction, config persistence | | transaction tests | KEPT, extended (4.2). |
| C23 | `patch-server_container__status.go`, `patch-internal_oci_resource_status_freebsd.go` (`ResourceStatus`) | not gate: readback reads only the jail cpuset | | status specs | extended to full readback (4.3). |
| C24 | `patch-internal_config_cgmgr_memory_racct_freebsd.go` (+ `.zz-racct`), `patch-internal_config_jail_stats.go`, `patch-internal_lib_statsserver_memory_metrics_freebsd.go` | not gates: container/pod memory stats from RACCT RSS | | `*_racct_*_test.go`, `..._memory_usage_freebsd_test.go` | stats switch to rdom `mem_committed` (E5-3). |

### 1.3 ocijail (`sysutils/ocijail/files/`)

| # | Patch file, function | Rejects | Error | Depends | Becomes |
| --- | --- | --- | --- | --- | --- |
| O1 | `patch-ocijail_update_resources.h`, `create_cpu_mask` | any `linux.resources` section other than `cpu` at create (empty `memory` tolerated) | `unsupported OCI create resource: <section>` | the 63-case resource test (builders review; `files/tests`) | `memory.limit` accepted; all other sections stay. |
| O2 | same, `create_cpu_mask`, cpu keys | keys other than `cpus`, `mems==""`, `shares==2`, `quota==-1`, `period==100000` | `unsupported OCI create resource: cpu.<key>` | same | `quota`, `period` enforced; `shares` other than 2, realtime, idle, burst, mems stay rejected. |
| O3 | same, `update_cpu_mask` | at update: any section other than `cpu`; cpu keys other than `cpus`, `mems==""` | `unsupported resource update: <section>` / `cpu.<key>` | `update.cpp`, same test | `quota`, `period`, `memory.limit` accepted. |
| O4 | `patch-ocijail_resource.h` (`rss_limit`, `rss_rule`, `add_rss_rule`, `remove_rss_rule`), `patch-ocijail_rss-delete`, `create.cpp` hunks | the RCTL `memoryuse:sigkill` sampled-RSS path (recorded overshoot ~137 MiB for 64 MiB) | `RSS limit must be ...`, `installing RSS rule` | `delete.cpp` `rss_rule` state | REMOVED in E5-3; `delete` still removes a pre-upgrade container's `rss_rule`. |
| O5 | `patch-ocijail_features.cpp` | advertises `annotations["io.5bsd.resources.rss.max"]` | | CRI-O `validateRSSFeatures` | replaced by `io.5bsd.resources.rdom` with the supported field list and `kern.rdom.features` bits. |
| O6 | `patch-ocijail_update.cpp` | not a gate: "Update container CPU affinity", jail identity check, only cpuset applied | | | gains rdom application (4.2). |
| O7 | `process.oomScoreAdj` (CRI-O sets `PodInfraOOMAdj` on the infra) | not read by ocijail (unverified): a silent accept of an OCI field | | | E5-0 task: read `ocijail` process setup; either reject non-zero `oomScoreAdj` loudly or document the ignore in ocijail(8) and `features`. Decide with the finding, not by assumption. |

### 1.4 Other layers

conmon carries no resource policy (not read in detail: unverified). containerd
on the Linux control plane is unaffected. There are no other wrappers.

## 2. Mapping OCI/CRI resource fields to rdom (v1: quota and memory only)

### 2.1 rdom ABI used (dev, `rdom.h` / `kern_rdom*.c`)

- `/dev/rdom` ioctls `RDOM_ROOT` (PRIV_RDOM_CREATE; refused to a jailed or
  capability-mode caller: ocijail runs on the host as root), `RDOM_OPEN`
  (create or open a child by key, 1..64 bytes, `key` **zero-padded after
  `key_len`**, `boot` = the boot identity, optional `expected_id`, all
  `reserved` zero), `RDOM_INFO`, `RDOM_NEXT`, `RDOM_RETIRE`, `RDOM_POLICY`;
  `version = RDOM_VERSION`, `size = sizeof` on every request.
- Domain **creation errors**: `ENOSPC` (`kern.rdom.max`, depth) and `EDQUOT`
  (`kern.rdom.max_per_uid`, `max_per_prison`) from `rdom_op_open`; `ESTALE`
  (retired, identity gone, wrong boot), `EINVAL` (identity never issued),
  `EPERM`, `ENOENT`.
- Jail parameter `rdom_fd` (set only at creation or while no process and no
  child jail; domain must be the parent jail's or below, else `EPERM`);
  read-only `rdom_id` (via `jail_get`).
- `RDOM_KNOB_CPU_BANDWIDTH`: `value` quota ns, `value2` period ns; quota 1 ms ..
  2^39 ns, period 1 ms .. 1 s; clear = `value RDOM_CPU_UNLIMITED` **with
  `value2 0`** (else `EINVAL`); same pair a no-op. `EBUSY` for a non-timeshare
  member thread **at activation** (`rdc_scan`) and for nesting beyond the
  rules; `EOPNOTSUPP` non-ULE.
- Jail attach and `rdom_join` into a chain with a quota: **`EPERM`** for a
  process that has a non-timeshare (idprio/rtprio) thread
  (`rdom_cpu_member_ok_locked`), and the class gate refuses a later rtprio
  change inside a limited domain (4.1).
- `RDOM_KNOB_MEMORY` (E4a flips it; `EOPNOTSUPP` today): `value` bytes,
  `value2` must be 0; `RDOM_MEM_UNLIMITED` clears; lowering below
  `committed + reserved` is `EBUSY` (possibly spurious, E1 doc).
- `rdom_state`: `cpu_quota`, `cpu_period`, `cpu_usage_ns`, `cpu_nr_periods`,
  `cpu_nr_throttled`, `cpu_throttled_ns`, `cpu_overdraw_max_ns`, `mem_limit`,
  `mem_committed`, `mem_reserved`, `mem_failcnt` (**reservations this domain's
  own limit refused**: a refusal is counted at the refusing level only),
  `members`, `prisons`.
- Feature bits: `RDOM_CAP_CPU_BANDWIDTH` 0x1, `RDOM_CAP_CPU_WEIGHT` 0x2 (never
  used by k8s), `RDOM_CAP_MEMORY` 0x4 (E4a), `RDOM_CAP_CPU_NESTED` 0x8 (E2N).
- `kern.rdom.max` 16384, `kern.rdom.max_per_uid` 1024, `kern.rdom.max_per_prison`
  256. ocijail is root on the host, so every domain counts against root's real
  uid.
- `sys/rdom.h` **is installed by the world** (`include/Makefile`, `copies:` runs
  `$i/*.h` for every directory in `LDIRS`, which includes `sys`). What matters is
  that the ocijail build uses headers matching the kernel it runs on (7).
  (The comment block at the top of `rdom.h`, "Version 1 enforces nothing ...
  `RDOM_CAP_*` stays 0", is stale since E2; recorded, not part of E5.)

### 2.2 Field table

"Enforced" = takes effect in the kernel. "Rejected" = loud error before any side
effect. "Not enforced": none of the CPU weight fields is "accepted-and-ignored"
in the runtime any more (2.3); the kubelet translates the request and the runtime
sees only the neutral value.

Quota/period are microseconds in CRI/OCI and nanoseconds in rdom. Conversion is
multiplication by 1000 with overflow check, exact (no rounding).

| Field (OCI / CRI) | rdom op | Disposition | Detail |
| --- | --- | --- | --- |
| `cpu.quota` > 0 (CRI `cpu_quota`) | `RDOM_POLICY` CPU_BANDWIDTH, `value = quota*1000` | **Enforced** | Domain: the container's. `quota < 1000` us rejected `EINVAL` at CRI-O (kubelet minimum is 1000). `quota*1000 > RDOM_CPU_QUOTA_MAX` is **clamped** to the maximum: 549 s of CPU per period exceeds `period * ncpus` on any real machine, so it never throttles on either side. **The clamp is recorded** (container annotation `io.5bsd.resources.cpu.quota.clamped=1`, a warning, and readback says so rather than showing a silently different value) (review L3). |
| `cpu.quota` = -1 | `value = RDOM_CPU_UNLIMITED, value2 = 0` | **Enforced** (clears) | The kernel then forgets the period; the last requested period is kept in the container state for readback. |
| CRI `cpu_quota` = 0 | none | no change | CRI zero is unset. CRI-O maps it to -1 on create (C11). On **update** 0 is "no change" and is resolved inside ocijail (4.2). |
| `cpu.period` (us), with quota | `value2 = period*1000` | **Enforced** | 1000..1000000 us else `EINVAL`. `period 0` with `quota > 0`: create rejects at CRI-O (explicit); update uses the live period. `period` alone applies to the live quota. |
| `cpu.shares` 0 or 2 | none | neutral, accepted | What the translating kubelet sends (2.3). |
| `cpu.shares` any other value | none | **Rejected** | By CRI-O (C5) and ocijail (O2), for every client, including the sandbox, NRI (C13) and `unified cpu.weight`. The Burstable value the kubelet would have sent for a 100m request is 102; it never reaches the runtime. |
| `cpu.cpus` / `cpuset_cpus` | `cpuset_setaffinity` on the jail (existing) | **Enforced** (placement only) | Not exclusivity (5.2). |
| `cpu.mems`, `realtimeRuntime`, `realtimePeriod`, `idle`, `burst` | none | **Rejected** | `burst`: rdom has none. |
| `memory.limit` > 0 | `RDOM_POLICY` MEMORY `value = bytes` | **Enforced** once `RDOM_CAP_MEMORY` | No rounding in the ABI; usable pages = `floor(limit / PAGE_SIZE)`. Values beyond a sane multiple of physical memory (> 2^62, which reads as unlimited) are rejected loudly rather than accepted (review L5). Below `containerMinMemory`: rejected (C14). |
| `memory.limit` 0 / -1 | clear | **Enforced** (clears) | CRI 0 on create is unset; on update 0 is "no change". -1 is OCI unlimited. |
| `memory.reservation`, `memory.swap`, `memory.kernel`, `memory.kernelTCP`, `memory.swappiness`, `memory.disableOOMKiller`, `memory.useHierarchy` | none | **Rejected** | Non-default values; swap because a paged-out charged page leaves the counter (E4 5), `disableOOMKiller` because there is no per-domain OOM killer. |
| `pids`, `blockIO`, `devices`, `rdma`, `network`, `hugepageLimits`, `unified` (any key) | none | **Rejected** | As today (O1, O3, C12, C15). |
| `process.oomScoreAdj` | none | O7: decide in E5-0 | |
| `linux.cgroupsPath` / `cgroup_parent` | key source | used as a name only | Never interpreted as a cgroup file system. |

### 2.3 The key design question: cpu.shares from the kubelet (revised)

**Facts.** The 5BSD kubelet always sends `cpu_shares` (min 2, 102 for 100m)
(`calculateFreeBSDResources`). Three layers reject it today (K1, C5, O2), so a
pod with `requests.cpu: 100m` cannot start at all. The owner dropped weight.

**Review H2, accepted.** Rev 1 made CRI-O accept valid shares under a config key
(`freebsd_cpu_weight=ignore`, shipped on). That is a silent accept with log
lines: the CRI call returns success for `cpu_shares=1024`. That contradicts the
rule "unsupported knobs are rejected loudly, never silently accepted".
**Rev 2 withdraws it.**

**Design (primary).**

1. `cpu.shares` is a *Linux encoding of a request*, and the encoding lives in the
   kubelet. **The 5BSD kubelet translates**: in `calculateFreeBSDResources` and in
   the sandbox path it sends `CpuShares = 2` always (neutral), and treats the CPU
   *request* purely as the scheduling and admission quantity it is (the scheduler
   and the kubelet's admission already fit requests to allocatable). The request
   is still visible in the API as `spec.containers[].resources.requests`.
2. **CRI-O and ocijail stay strict** (C5, C8, C9, C13, O2, O3 unchanged): any
   shares other than 0 or 2 is rejected, for every direct CRI client, NRI plugin
   and `unified cpu.weight`. A user or tool that talks to the runtime and asks for
   weight gets a loud error. No config key, no policy mode, no tested-versus-shipped
   mismatch.
3. **Where it is stated to the user:** (a) a kubelet Normal Event per pod with a
   CPU request at creation (`CPURequestAdmissionOnly`: "CPU requests are used for
   scheduling and admission only on this node; there is no CPU weight") through
   the kubelet recorder in `applyPlatformSpecificContainerConfig`, plus one kubelet
   log line. **Deduplicated** (review N7): that function runs on every create
   including restarts, so the Event is emitted **once per pod UID** (an in-memory set
   of pod UIDs in the runtime manager, entries dropped when the pod is removed;
   a kubelet restart may emit it once more, which is accepted), and only when at
   least one container has a CPU request; (b) node labels set from the kubelet
   command line (no code):
   `5bsd.io/cpu-weight=none`, `5bsd.io/cpu-quota=enforced`,
   `5bsd.io/memory-limit=enforced-swap-backed`, set by the worker bootstrap **only
   after** the kernel feature bits are present (a worker whose kernel lacks a bit
   must not advertise it: bootstrap checks `kern.rdom.features` and fails or omits
   the label; the kubelet itself cannot see runtime feature bits, 10.5). Labels
   are static kubelet arguments: the bootstrap **re-evaluates on every kubelet
   start**; a later downgrade of CRI-O or ocijail between starts is outside that
   check and is caught only by the CRI-O handshake (loud rejection) (review N12);
   (c) the manual (`rdom.4` Kubernetes paragraph and the worker documentation page).
4. **What a Guaranteed pod gets in CPU:** its quota ceiling and nothing else
   (5.1, 5.2). The document must not call that a guarantee of CPU time.
5. **critest claim, verified this round** (review: "verify yourself, not only
   `container.go`"). `grep` of the patched work tree
   `cri-tools-88d8ad9d.../pkg/validate` (every file, not only `container.go`)
   for `CpuShares|CpuQuota|CpuPeriod|MemoryLimitInBytes|UpdateContainerResources|
   LinuxContainerResources|OomScoreAdj|CpusetCpus|HugepageLimits`: the **only**
   hit is `container_linux.go:317-318`, the OOM spec's
   `MemoryLimitInBytes: 15 MiB, MemorySwapLimitInBytes: 15 MiB`. `CpuShares`
   appears nowhere in `pkg/validate` (only in `cmd/crictl/container.go` and the
   vendored API). So rev 1's claim that a strict runtime would break critest is
   **false** for shares and for resource updates; the kubelet-translation design
   needs no CRI-O accommodation. The only resource-bearing spec is the OOM one
   (6.2).
6. **G-K8, a pre-merge test (not a post-hoc watch), over every class** (review
   N7): with `InPlacePodVerticalScaling` enabled in the test, a unit test drives
   `computePodActions` for **BestEffort; Burstable with a request only; Burstable
   with request and limit; Guaranteed (request == limit); and a pod with init
   containers (each shape)**, with the runtime status reporting shares 2, and asserts
   (a) no resize action and no error loop (the fork's `currentContainerResources`
   decode, K9, feeds it); (b) the API status `resources.requests.cpu` equals the
   spec (upstream defaults the status to the allocated resources; the tail of
   `convertContainerStatusResources` was not read, so this is asserted, not assumed);
   (c) the actuated-state checkpoint stores what the kubelet **sent** (shares 2),
   not a value echoed back. Upstream
   v1.36.1 `computePodResizeAction` compares the kubelet's actuated state, not
   runtime shares (reviewer's read; the fork was not read: unverified), so a loop is
   not expected; the test proves it for the fork.
7. K1 is removed *together with* the shares translation and the quota path, so
   there is no release in which the kubelet accepts a CPU request and the runtime
   rejects it.

**Alternatives, rejected.**

- *CRI-O accepts valid shares and warns* (rev 1's `freebsd_cpu_weight`,
  "accept-and-warn"): a silent accept (one channel is a log line); makes the shipped
  default differ from the code default and from the tested default; three more
  entry points (sandbox, NRI, `cpu.weight`) need the same exception; and it was
  justified by a critest claim that is false. If the owner wants a runtime policy
  anyway it must be an **explicit, named exception to the rejection rule**, not
  presented as consistent with it. Rejected.
- *Reject all CPU requests*: breaks every standard pod. Rejected.
- *Make CPU weight real (E3)*: dropped by the owner.

## 3. Domain topology, jails, lifecycle

### 3.1 Topology

```
root domain (never charged, never limited)
 `- "5bsd-cri"                 runtime root, one per CRI-O instance (key from crio.conf)
     `- <sandbox id>           pod domain, key = 64 hex = RDOM_KEY_MAX; infra jail bound here
         `- <container id>     container domain, key = 64 hex; container jail bound here
```

Depth 3, at most 3 limited levels on a chain (container, pod, runtime root if ever
limited) within E2N's nest bound of 4. The runtime root is never limited in v1.
Container jails are children of the infra jail (`parent_jail` state;
`<parent>.<id>`), so "a child jail's domain is the parent's or below" holds. A
container exec attaches the process to the jail's domain; ocijail never calls
`rdom_join`. Key = container id: a restart is a new container id and a new domain
under the same pod domain, so keys are never reused for a different container, and
**a new domain starts with `mem_failcnt` 0** (this matters for 3.5).

### 3.2 ocijail owns every rdom client path (revised, M3)

ocijail is the only rdom client: Go (CRI-O) has no ioctl wrapper and needs neither
`PRIV_RDOM_CREATE` nor host presence. The interface CRI-O sees is subcommands
(each a read-only or self-contained operation, JSON on stdout):

- `ocijail create/update/delete` (existing, extended).
- `ocijail resources <id|pod-key>` read-only readback (container **or pod**
  domain, so the pod-unlimited test of 6.3 step 5 can read the pod domain). After a
  retire it returns the **last persisted readback** (written by `delete`, 3.4),
  not an error.
- `ocijail rdom sweep --keep <sandbox-id>...`: lists `5bsd-cri/*`, retires every
  domain not in the keep list and not holding a live reference, per the rule in
  3.4. CRI-O invokes it at start, **after** the runtime binaries are confirmed
  present (CRI-O already probes `ocijail features` at start; sweep runs only if
  that probe succeeded; if ocijail is missing, CRI-O fails to start the runtime
  handler, which is the existing behaviour), and again from its periodic container
  GC. It is the only thing that removes domains it did not create.

If `linux.resources` has no quota and no memory limit, ocijail still creates the
domain (membership and accounting for stats and eviction ranking; cost with no
limit is a pointer test) unless `io.5bsd.resources.rdom=off`.

### 3.3 Pod-level limits (M1 resolved)

Linux's pod cgroup is `ResourceConfigForPod` (declared-all); the CRI sandbox
field is `PodLimits` (sum of the limits that exist; v1.34.0
`kuberuntime_sandbox_linux.go`, `calculateSandboxResources`). On 5BSD the infra jail
**is** the pod aggregate (`freeBSDPodCPU`), so applying the CRI sum would throttle
an unlimited sibling. The pod domain therefore takes its limits only from the
kubelet's declared-all aggregate.

Rev 1 left a gap: from E5-1 until E5-2 every limited pod's sandbox quota would be
accepted and discarded by `freeBSDPodCPU` (C16). Rev 2 closes it with this
**interim rule, enforced and tested in E5-1**:

1. The kubelet change (declared-all aggregate for the sandbox) is part of **E5-1**,
   not E5-2. The kubelet classifies each pod for **CPU and, separately, for
   memory** (rev 3, review N4):

   | Pod shape (per resource) | Sandbox value E5-1 sends | Why |
   | --- | --- | --- |
   | every container (and init container) declares a limit, no pod-level `spec.resources`, no overhead | **0** (unset) | redundant: the aggregate equals the sum and the container domains already bound the pod |
   | **mixed**: at least one container declares a limit and at least one does not, no pod-level resources | **0** (unset) | Linux's declared-all rule (`ResourceConfigForPod` sets no pod limit unless every container declares one); the CRI sum of the limits that exist **must not** be applied: it would throttle the unlimited sibling. Pinned by a pod test (6.3 step 5) |
   | no container declares a limit | 0 | nothing to apply |
   | pod-level `spec.resources` limit for that resource | **fails sandbox creation** (not an admission handler: an error returned by `applySandboxResources` while the kubelet syncs the pod, shown as a `FailedCreatePodSandBox` event and retried with backoff) until E5-2 (CPU) / E5-3 (memory) | cannot be applied yet; K2 stays |
   | **overhead CPU** | fails sandbox creation the same way, **in v1 throughout** (E5-2 does not accept it) | K2/item 5: the aggregate cannot be split from the infra process |
   | **overhead memory** | **accepted, not newly rejected** (rev 4; see item 5) | today `freeBSDPodCPU` adds overhead memory only to a limit that exists and otherwise ignores it; Linux does the same (overhead enters the pod limit only when every container declares a limit) |

   The same table is the **memory** rule in E5-3 (rev 2 stated it for CPU only):
   after E5-3 a mixed pod's CRI sandbox memory is the sum of the limits that exist
   (`PodLimits`), and a pod domain limited to it would fail the unlimited sibling at
   the sum, the same defect. So the kubelet sends **0** pod memory for a mixed pod,
   the declared-all aggregate only when every container declares a memory limit and
   the E5-3 mirror rule is on (or 0 when elided), and CRI-O `freeBSDPodCPU`/C17 sum
   overhead memory only into a pod limit that exists. New rows: **K12**
   (`calculateSandboxResources` FreeBSD override, patch
   `...-cpu-parent` `applySandboxResources` hunk) and **C25** (`freeBSDPodCPU`
   memory composition and the RSS-annotation replacement, E5-3).
2. CRI-O (C16) never silently drops: a **non-zero sandbox quota without
   `RDOM_CAP_CPU_NESTED`** is a loud error at `RunPodSandbox` (the kubelet cannot
   send one in E5-1, so this is the backstop for direct clients).
   **Dependency, stated precisely (rev 3, review N3): E5-1 never applies a pod
   quota** (the pod domain is created and unlimited; the container domain under it
   carries the quota), so it needs **dev E2 only**: exactly one domain on each
   chain has a quota, which is the one-quota-per-chain rule dev enforces. No E2N
   call is made in E5-1: `RDOM_OPEN` (depth 3, no nesting rule involved),
   `RDOM_POLICY` on the container domain (`rdom_cpu_claim`: no limited ancestor, no
   limited descendant: true on dev) and `jail_set rdom_fd`. I found no call that
   fails on dev for lack of E2N; if the E5-1 guest run finds one it is recorded here
   and the dependency is restored then. **E2N gates E5-2 only** (a pod quota above a
   container quota is `EBUSY` on dev).
3. E5-2 (needs E2N) lets the kubelet send the real declared-all aggregate, applies
   it to the pod domain, and accepts `spec.resources` pod-level CPU. Rev 1's
   "mirror Linux vs elide redundant" choice (decision 10.3) is restated: elision
   is the **E5-1 interim**; E5-2 mirrors Linux (pod limit set) unless the nested-draw
   cost, to be measured on a quiet bhyve host, argues for keeping elision.
4. Init and ephemeral containers are covered by K1 removal
   (`validateFreeBSDPodCPUIntent` loops `InitContainers`; the aggregate uses
   `max(init, sum)` as upstream does).
5. **Overhead** (review round 3 M5, text made consistent): overhead CPU stays
   rejected in v1 (K2; sandbox-creation failure, E5-2 does not change it). Overhead
   memory is **not** rejected: it is added to a pod memory limit when one exists
   under the table above (E5-3) and otherwise has no effect, exactly as
   `freeBSDPodCPU` does today (it only adds overhead to a positive limit) and as
   Linux's `ResourceConfigForPod` does. So rev 3's "overhead memory rejected until
   E5-3" was a **tightening that is withdrawn**: no test for overhead-memory-only pods
   changes except the new pin that they still start and that the pod domain stays
   unlimited.
6. **Pod-level resources and the API server (review L5, unverified).** The pod-level
   resources feature (`PodLevelResources`) is accepted or refused by the API server of
   the Linux control plane, not by the 5BSD kubelet; if the cluster enables it, a pod
   carrying `spec.resources` reaches a 5BSD node and fails at sandbox creation until
   E5-2/E5-3, so the rejection path can be exercised often. The worker documentation
   says so and the lab test (6.3 step 5) drives it; the gate state of the target
   cluster was not checked this round.

### 3.4 Lifecycle, crash windows and the sweep (M3, M5)

Create (CRI-O -> conmon -> `ocijail create`):

1. CRI-O validates (section 1 transitions) before any image, storage or runtime
   side effect, and probes `ocijail features` for `io.5bsd.resources.rdom` and the
   bits (per-bit gating).
2. ocijail validates the whole `linux.resources` before any syscall.
3. **Intent first** (crash window, review M3): ocijail writes the state file with
   `rdom: {boot, root, key_path, phase:"intent"}` **before** `RDOM_OPEN`, then fills
   in the identity. A crash between `RDOM_OPEN` and the state write leaves an intent
   record that points at the domain (keyed by path; `RDOM_OPEN` open-only finds it),
   so the sweep or the next `delete` can retire it. A domain with no record at all
   (crash before the intent write cannot create one) does not exist.
4. `RDOM_ROOT`; `RDOM_OPEN` create `5bsd-cri` (once), then the pod key, then the
   container key. A container opens the pod key with
   **`expected_id` = the `rdom_id` of the infra jail**, read by `jail_get` of the
   parent jail (read-only parameter), so a retired-then-recreated key can never be
   opened by mistake; a mismatch is `ESTALE`, reported as "pod domain does not
   match the infra jail". The infra container itself creates the pod key.
   Creation failure errnos: `ENOSPC` (`kern.rdom.max`, depth), `EDQUOT`
   (`max_per_uid`, `max_per_prison`) with the sysctl named in the message, `ESTALE`,
   `EPERM`.
5. Set CPU policy then memory policy on the new domain (4.1).
6. `jail::create` gets `rdom_fd`. Failure after the domain exists: retire it
   (identity match) before the existing state cleanup.
7. State gets the final record `{boot, id, key_path, quota_us, period_us,
   mem_limit, clamped}`.

Start/exec: no rdom call; the process attaches to the jail's domain.
**Attach can fail with `EPERM`** (4.1); ocijail maps it to a message naming the
class gate.

Stop / delete: unchanged kill and wait. `ocijail delete`:

1. last readback written to `<bundle>/rdom-final.json` (quota, period, usage,
   failcnt of the container and each ancestor up to the pod),
2. jail removed as today,
3. `RDOM_RETIRE` of the container domain (identity match; `ESTALE` and `ENOENT`
   are success). The infra container's delete retires the pod domain after its
   children (retire is recursive but the order keeps diagnostics clear).

A retired domain with a **charged shared page** stays pinned until the page is
freed (rdom.4: freed when the last reference goes). Shared tmpfs and shm pages
charge the *creator's* domain forever (E4 3.1); memory-backed `emptyDir` is the
normal sharing route, so an **init container that writes into it is the creator**:
its domain stays pinned after it exits and is retired, holding a uid slot and its
key until the volume is deleted. The pod aggregate carries the charge (correct); a
sibling that later writes to that file is bounded by the creator's limit and is
counted at the creator's domain (3.5). Retire tolerates a pinned domain without
error; the 100-cycle test includes this shape (6.3 step 6) or `kern.rdom.count` will
not return to baseline.

**The create lock (rev 5: the existing state lock, review 4 F1).** ocijail already
takes a per-container exclusive lock for create: `runtime_state::create()` opens
`<state dir>/<id>/state.lock` with `O_RDWR|O_CREAT|O_EXCL|O_EXLOCK|O_CLOEXEC|
O_NOFOLLOW`, the creator holds it through the state writes, `jail::create` and
`fork_child`, and unlocks only after the child is forked; the descriptor is
`O_CLOEXEC` and is not kept by the container (`patch-zz-lifecycle`,
`patch-zzz-create-channel`). That is exactly the semantics the sweep needs (held
from the state write to jail creation, released by the kernel when the holder
dies, not inherited), so **no new lock file exists** (rev 4's `<id>.create.lock` is
withdrawn: its location was ambiguous because the per-container directory does not
exist before create, it needed its own cleanup, and the fork-inheritance question
was already answered). The intent record is written under this lock.
`state_init_lock` (an `flock` on `<root>/.ocijail-state.lock`) is taken only around
mkdir/open of the lock file and never held across a wait or use, so it does not
conflict; conmon takes no `flock` on ocijail's state (not read in full:
unverified). The existing `lock()` opens with `O_NONBLOCK` and then `flock`s
`LOCK_EX` (blocking); the sweep's probe therefore passes **`LOCK_NB` to `flock`
explicitly** and opens the lock file **without `O_CREAT`** (a missing state
directory or lock file is "no holder", never created by the sweep). A lock held by
`ocijail state`, `kill`, `update` or `delete` is indistinguishable from a create and
is treated the same way (skip, never wait): the sweep errs toward leaving a domain
for the next pass.

Sweep rule (`ocijail rdom sweep --keep`), one rule for pod and container domains:
a domain is an **orphan** iff **all** hold:

1. it is not in the keep list (the sandbox ids CRI-O knows; a container domain is
   judged by 2 and 3 alone, because CRI-O does not list containers whose create
   failed);
2. the owning container's **existing state lock can be taken with an explicit
   `LOCK_NB` `flock`** (a held lock is a live create or another operation on that
   container: skip, never wait; a missing state directory or lock file is no
   holder). The owner is the container whose id is the
   domain key (for a pod domain, the infra container);
3. that container has **no state file, or its state is jail-less** (phase `intent`
   or no `jid`): an intent record is a state file, and **that case is exactly the
   crash orphan**, so the intent record does not protect the domain once nobody
   holds the lock;
4. `members == 0 && prisons == 0`;
5. **(pod domain only, review 4 F2)** `children == 0`: `RDOM_RETIRE` is recursive
   and a retired domain refuses new members (`ESTALE` at jail attach), so a pod
   domain with live child domains is never retired as a whole. Its children are
   judged first by rules 1-4 (rule 1 for a container domain: judged by 2-4 alone);
   a child with members, a held lock or a jailed state is logged and left, which
   keeps the pod domain. After the children that qualify are retired the pod domain
   is re-read, and is retired only if `children == 0` then. This makes the safety
   argument local instead of depending on CRI-O never deleting the infra state early.

Then the sweep deletes the leftover state and retires the domain (`RDOM_RETIRE`
with identity match). A domain with members, or whose state is `jailed`, is left and
logged, never killed. There is **no age condition** (rev 3's "60 s / id below the
highest id of the previous sweep" is dropped: it had no clock; the lock removes the
need). This closes the leak the review found: a CRI-O or ocijail crash during
`RunPodSandbox` leaves an intent state and a free lock, so the next sweep (CRI-O
start, then periodic GC) reclaims the pod domain and its uid slot, although no one
calls `ocijail delete` for a sandbox CRI-O never knew. A fault point in the test
build (compile-time define only, 6; part of the shipped-binary scan) pauses `create`
between `RDOM_OPEN` and the jail create while holding the state lock; the test runs the sweep there and requires the domain to survive; a second
test kills ocijail at that point (lock released by the kernel) and requires the next
sweep to retire the domain and remove the state. `ocijail state`/`delete` on a
jail-less state (CRI-O calls them on a failed create): `state` reports `stopped`,
status "create failed"; `delete` retires the domain by key and removes the state
without trying to remove a jail.

A domain pinned by shared pages (`charges`, `mem_committed` > 0) with no members is
retired (its key frees) and its pages keep it alive in the kernel. Ids are never
reused, so a later create of the same key cannot confuse an old pinned identity.
**Counting rule for the 100-cycle test (review rounds 2 and 3):** no sysctl exposes
retired-but-unfreed domains, so no equality on their number is claimed. The test
asserts (i) `kern.rdom.count` (registered, ALIVE entries) returns to baseline; and
(ii) the uid headroom, measured by creating domains as root until `EDQUOT` in the
**dedicated guest only** (it consumes `kern.rdom.max` and `max_per_uid` for live
pods, so never in a lab that runs pods) and then retiring exactly what the
measurement made, in **two separate phases (review 4 L3)**: **phase U** runs only the
*unpinned* shapes (no memory-backed `emptyDir` written by a container) for the
100 cycles and asserts the headroom shrank by **exactly 0**; **phase P** runs the
*pinned* shapes and asserts a shrink of **at most the number of pinned shapes run**
and a return to the baseline after the volumes are deleted. A leak in an unpinned
shape is therefore never hidden by a pinned one. That is falsifiable without a new
kernel knob. (A GENERIC-TEST sysctl for
the retired-unfreed count would make it an equality; it is a kernel request, not
part of E5.)

Reboot: domains vanish with the kernel; a state file with an old boot id is
treated as "already gone". CRI-O crash: containers keep running, readback reopens
by key and `expected_id` from the state.

### 3.5 The memory limit as the container sees it, and what k8s shows (H1 redesigned)

E4/E4a design (not yet built): **no OOM kill**. At the limit:

| Operation | Outcome |
| --- | --- |
| user fault (first touch, COW, page-in) | `SIGBUS` with `si_code BUS_OOMERR` (a handler may catch and continue) |
| `copyin`/`copyout` to a page that cannot be charged | `EFAULT` |
| tmpfs write | `ENOSPC` |
| `shm_open`+`ftruncate`, `SHM_LARGEPAGE` | `ENOMEM` |
| `mmap`, `brk`, `munmap`, `madvise(FREE)` | never because of the limit |
| vnode (page cache) pages, kernel memory, socket/pipe buffers, swap | not charged |

**What the runtimes then do** (different from rev 1, which assumed signal death):
C and Python die by the signal (conmon exit status `128 + 10` = 138; FreeBSD
SIGBUS is 10, which on Linux is SIGUSR1); **Go** converts SIGBUS to a fatal runtime
error and exits 2; the **JVM** handles SIGBUS and aborts (134 plus an `hs_err`
file); a shell entrypoint reports its child's death as an ordinary exit 138.
conmon reports `128 + WTERMSIG` for a signalled child and the exit code otherwise;
CRI-O sees only the number. So "terminated by SIGBUS" is not observable.

**How CRI-O reports OOM (verified in the `freebsd-wip-1.37.0` checkout, not the
r66 port; r66 unverified).** `internal/oci/runtime_oci.go`, in the exit-file
handling block, sets `c.state.OOMKilled = true` only if the file
`<bundlePath>/oom` exists; `server/container_status.go` turns
`cState.OOMKilled` into `Reason: OOMKilled`; the NRI path
(`server/nri-api.go`) reads the same flag; on Linux conmon creates `oom`. The
kubelet takes the reason and exit code verbatim from CRI. Nothing else decides it.

**The rule is scoped in time (rev 3, review N1; refined in rev 4).**
`mem_failcnt` is a monotonic counter at the refusing domain (2.1) and the pod
domain lives for the whole pod, so a rule on its absolute value would mislabel
every later non-zero exit of every container in a pod after one refusal, and every
kubelet-initiated stop after a handled `ENOSPC`.

> A container is `OOMKilled` iff **all** hold:
> 1. it exited **non-zero**;
> 2. **it was not stopped on request**: the ocijail state records no
>    `stop_requested` (see "Stop persistence" below), or CRI-O's in-memory
>    stopping flag is not set;
> 3. the memory evidence is positive. **Option A (working assumption, with E4a's
>    counter):** `delta(mem_oomerr, container domain) > 0`, the count of
>    `BUS_OOMERR` SIGBUS deliveries to processes of **this container's own
>    domain** since its start. **Option B (interim, owner's choice, 10.4):** for
>    some domain `d` on the chain (container domain and every ancestor up to the pod
>    domain), `delta(mem_failcnt, d) > 0` since this container's start.

**`mem_oomerr` is counted on the faulting process's own domain, not walked up
the chain (review M2).** A SIGBUS is delivered to a process, hence to one domain;
that already covers a refusal by any ancestor's limit (the pod limit refused this
container's fault: the count rises on **this container's** domain). Walking the
chain for it would re-import the sibling attribution (a sibling's SIGBUS raises
the pod's count) that the counter exists to remove. The chain walk is for the
interim `mem_failcnt` rule only, which has no such counter. Placement: for E4a,
`rdom_state` has exactly **one spare word** left (`reserved[1]` after `members`
in `rdom.h`); `mem_oomerr` may use that spare word **or append** at the tail (rev 5, review 4 L1:
E2 and E4-0 both appended, the size CTASSERTs move each time pre-1.0, so appending is
the normal path and the spare slot is a convenience); placement is left to the E4a
review. **Delivery site (review 4 L4, a requirement of the E4a request):** the count
is made where `vm_fault_trap` maps `KERN_RESOURCE_SHORTAGE` to `SIGBUS`/`BUS_OOMERR`,
attributes to the **faulting process's own `p_rdom`**, and counts only `BUS_OOMERR`
deliveries to a user process; a signal sent by `kill(2)`/`sigqueue(2)` with the same
`si_code` must **not** count (a test in the E4a request).

- **Baselines.** `ocijail create` records `rdom.baseline = {<key>: {failcnt,
  oomerr}}` for every domain on the chain in the state file and **refreshes it at
  `start` before the container process is released** (before the start token/FIFO
  write, review L1: otherwise a refusal in the first milliseconds, for the pod
  domain, would be absorbed into the baseline). The container's own domain baseline
  is 0 (fresh) and is not refreshed.
- **What counts toward the delta (review L2, decided).** Everything that runs in the
  container's domain between start and exit counts, **including `ocijail exec`
  processes** (probes, `crictl exec`, `kubectl exec`): they are members of the
  container's domain and their faults at the limit are the container's faults. A
  failing probe at the limit therefore counts, which is right for the pod's memory
  accounting; the document says so. Init-container runs are separate containers with
  their own domains.
- A zero exit is never `OOMKilled`; a handled SIGBUS that exits 0 stays clean.
- **What this still gets wrong (the honest description).**
  *Option A:* a SIGBUS the program survived (handler, or a thread that died while the
  process went on) followed by an unrelated non-zero exit; a probe process that took
  the SIGBUS while the main process later crashed for another reason.
  *Option B, in addition:* (i) a handled `ENOSPC` (tmpfs) or `ENOMEM` (shm,
  `madvise`) during this run followed by an unrelated non-zero exit of the same
  container; (ii) a **sibling's** refusal at the pod limit **during this container's
  run** followed by this container's unrelated non-zero exit (partly right, since
  the pod was at its limit); (iii) a cache that backs off after a refusal and later
  crashes for another reason. *Neither option* reports: restarts of a pod that once
  refused (baseline), a sibling refusal **before** this container's start,
  kubelet/CRI-O-initiated stops, exit 0.
- **Stop persistence (review M3).** In the CRI-O checkout the `stopping` flag is set
  only by `SetAsStopping()`, called only from `StopContainer` (`runtime_oci.go`); it is
  never reset, has no public accessor and is memory-only. (`StopPodSandbox` and
  `RemoveContainer` reach `StopContainer`; a container that dies by itself while
  `StopContainer` is racing is correctly unflagged.) So after a CRI-O restart a
  container stopped earlier looks unstopped and, with a positive delta, would be
  mislabelled when its status is re-read on restore. Rev 4 records the stop where it
  survives: **`ocijail kill` sets `stop_requested` (signal, time) in the state file
  under the state lock, only when the signal is actually delivered (rev 5, review 4
  F3)**: the record is made only when the kill found the container running with its
  jail present and the signal reached it (`kill(2)` returned 0), never for `ESRCH`, a
  signal-0 probe or a container that is already stopped. A container that has just
  died of a `SIGBUS` while CRI-O's `StopContainer` is racing (its `Living()` check
  passed just before the exit) therefore leaves no record and a true OOM is not
  suppressed; this is the same treatment the in-memory flag already gives the racing
  case. CRI-O's `StopContainer` runs `runtime kill`, so ocijail sees every stop, and the final
  readback in `state` (below) includes the record. CRI-O's in-memory flag stays as the fast path; the in-block test is
  "flag set **or** `stop_requested` in the readback". Two CRI-O patches, listed:
  a one-line **accessor** (`Container.Stopping()`), and the `oom` test guard.
  (A kill that is not a stop, for example a user `crictl exec ... kill`, goes through
  the container process, not `ocijail kill`; a `kubectl delete pod` or a probe-failure
  restart reaches `ocijail kill` through `StopContainer` and is correctly suppressed.)

**The exact trigger (review N2).** CRI-O's order in `UpdateContainerStatus`
(`internal/oci/runtime_oci.go`, checkout `freebsd-wip-1.37.0`): (1) `runtimeCmd
("state", id)`; (2) if stopped, wait for the exit file; (3) `state` again; (4) read
the exit file; (5) `os.Stat(<bundlePath>/oom)` and set `c.state.OOMKilled`. `ocijail
delete` runs only later, from `DeleteContainer`; nothing in this block calls
`resources`. So neither rev 2 writer had run when the file is tested. The design
now names the trigger and does not depend on `delete`:

- **`ocijail state` performs the final readback.** The first time `state` reports
  `status: stopped` for a container (the state file records that this has happened;
  the operation is **idempotent**: the first stopped report writes it, later ones
  reread it), ocijail, under its state lock, reads `RDOM_INFO` for the chain,
  computes the memory half of the rule against the stored baseline, writes
  `<bundle>/rdom-final.json` (readback, baseline, deltas, the decision) and, if the
  memory half is true, creates `<bundle>/oom`. **The write side effect never turns a
  `state` into a failure** (review L4): the common case (container still running or
  already finalized) is a single flag read; a failed write returns the state
  normally and logs the error, because a `state` failure is read by CRI-O as "container
  vanished" (the exit-255 path); if the write failed, the next `state` retries the
  finalization. Both calls (1) and (3) are `state`
  calls, so the file exists before step (5). `delete` re-writes
  `rdom-final.json` if it is missing (state was never queried) and then retires.
- **The non-zero-exit and stop-initiated halves sit in the same CRI-O block**
  (a small FreeBSD patch at step (5)): `c.state.OOMKilled` is set only if the `oom`
  file exists **and** the exit code just read is non-zero **and** no
  stop was requested (CRI-O's in-memory flag via the new accessor, or `stop_requested` in
  the readback, which survives a CRI-O restart); otherwise the `oom` file is ignored (and removed so a later
  status read cannot resurrect it). The same flag drives CRI-O's `MetricContainersOOM*`
  as upstream; no parallel mechanism.
- **The early-return branch** (the first `state` call fails: the jail or the state
  vanished, the "exit 255" path that never reaches step (5)): CRI-O records the
  container as exited with the code it has and `OOMKilled` false, and logs
  `ocijail state failed: ...; OOM status unavailable`. If `rdom-final.json` exists
  from an earlier successful `state` (the container's stop was already seen), the
  block reads it and applies the rule from the file (non-zero exit and no stop in
  progress still checked). A vanished jail with no final readback therefore reports a
  plain exit, never a guessed OOM; this is stated in the worker documentation.

**Cost of the trigger.** One extra `RDOM_INFO` per chain element at the first
stopped `state` (three ioctls); no polling.

**What the kubelet shows.** `containerStatuses[].state.terminated`:
`reason: OOMKilled`, `exitCode` = the real number (138 for C/Python, 2 for Go,
134 for the JVM, 1 for a handled error), **never faked to 137**. Restart policy,
backoff and `lastState` behave as for any non-zero exit; the new container (a new
domain) restarts at failcnt 0. This differs from Linux in the exit code and in
the classes above and is stated in the worker documentation.

**critest.** The suite has one OOM spec, `container_linux.go`
("should terminate with exitCode 137 and reason OOMKilled": `dd bs=20M` under
a 15 MiB limit with `MemorySwapLimitInBytes` 15 MiB, then asserts reason
`OOMKilled` and exit 137). It is `_linux.go`, so **it is not compiled into the
native critest**; the Linux control run includes it. It could not pass unmodified
on 5BSD in any case: the swap field is rejected (C2) and the exit code is 138.
Catalogue entry for the native run, and a maintained FreeBSD sibling spec
(`container_freebsd.go`: same container without the swap field, asserts reason
`OOMKilled` and a **non-zero** exit code) is added in E5-3 (dated catalogue entry,
reviewed; the catalogue is a list of named differences, not a deletion mechanism,
6.2).

## 4. Errors, atomicity, update with rollback and readback

### 4.1 Application order and partial failure

CPU then memory, both before the jail exists, so the container never runs
unlimited by a half-applied state. The operation that can fail late (memory
below usage) goes last and the always-reversible one first.

At create there are no members, so neither knob can fail for usage reasons. They
can still fail with `EINVAL`, `EOPNOTSUPP`, `EBUSY` (nesting, until E2N) and
`ESTALE`/`EPERM`.

**Errno table that was incomplete in rev 1 (review M4):**

| Where | Errno | Cause |
| --- | --- | --- |
| `RDOM_POLICY` CPU set on a domain with members | `EBUSY` | a non-timeshare member thread (`rdc_scan` at activation) |
| jail attach (`ocijail start`, `ocijail exec`) into a limited chain | **`EPERM`** | the attaching process has a non-timeshare thread: conmon or the CRI-O service started under `idprio`/`rtprio` (`rdom_cpu_member_ok_locked`) |
| `rtprio(2)`/`sched_setscheduler` inside a limited domain | `EPERM` | class gate (E2 D-E2-1) |
| `RDOM_OPEN` create | `ENOSPC`, `EDQUOT` | `kern.rdom.max`, `max_per_uid`, `max_per_prison` |

Hence "limits set at create cannot fail" is withdrawn: `ocijail start/exec` can
fail at attach, and ocijail maps `EPERM` to `process has a realtime or idle
scheduling class; a CPU quota forbids it`. Test: conmon started under `idprio`
(6.1). Realtime-class workloads fail the pod start loudly; not silently
throttled.

### 4.2 Update (UpdateContainerResources, UpdatePodSandboxResources)

Serialised by `resourceUpdateGuard` (C22), outside `opLock`, never across NRI
callbacks (C13). Sequence:

1. CRI-O validates the request (C8 with the new transitions), then sends
   **only the request fields** to `ocijail update <id> --resources -` (the OCI
   update is field-wise). **No "resolved target" is computed in CRI-O** (review
   M7).
2. ocijail, under its **state lock**: jail identity check (existing); open the
   domain by key and `expected_id`; `RDOM_INFO` -> `before`; **resolve** "no change",
   "period alone", "quota alone" and "memory 0 = unchanged" against `before`
   (the live values, not a stale CRI-O readback); compute the target.
3. Apply CPU if it differs, then memory if it differs. Memory lowering `EBUSY`:
   **three immediate retries, no sleep** (E1: EBUSY can be spurious), then fail with
   the live `mem_committed` in the message. On any failure after CPU changed,
   re-apply the CPU `before` pair (clearing and re-setting a finite quota always
   succeed).
4. `RDOM_INFO` -> `after`; compare **every field** to the target; a mismatch is an
   error naming both. Quota clear: `RDOM_CPU_UNLIMITED` and `cpu_period == 0`.
5. ocijail returns the readback JSON. CRI-O persists to `config.json`
   (extends `persistCPUConfigAndAnnotations`: quota, period, memory limit, clamp
   flag), then publishes to the in-memory spec using `isolateResourceUpdateSpec`
   with the new fields (C21). Persist failure after a successful kernel apply:
   the live kernel state wins; CRI-O publishes the readback and reports the update
   failed, so the next status tells the truth.
6. Races: a stopped container's update is refused before any kernel call; ocijail
   re-checks under its lock. A domain retired by a late sweep returns `ESTALE`.
7. Pod-level update (`applyPlatformPodResourceUpdate`): same procedure on the pod
   domain keyed by the infra container; `knownNilPodResource` stays (C18). Lowering
   a pod memory limit under the pod's `mem_committed` is `EBUSY` by the kernel.
8. NRI uses the same transaction (`updateContainerResourceState`) and the C13
   validator.

### 4.3 Readback / ContainerStatus

`ocijail resources <id|pod-key>`: JSON `{cpu:{quota_us, period_us, usage_ns,
nr_periods, nr_throttled, throttled_ns, clamped}, memory:{limit, committed,
failcnt, chain:[{key, failcnt, failcnt_baseline, oomerr, oomerr_baseline}, ...]},
cpus}`: the chain is the container domain plus every ancestor to the pod, **each
with the baseline recorded at this container's start** (review N10) so the OOM
rule (3.5) is computed from deltas and a reader can see why (`oomerr` is read from the container domain only; ancestors carry `failcnt` for option B). `stop_requested` is included. CRI-O `ResourceStatus()` (C23) fills `ContainerStatus.Resources.Linux` with
`CpuQuota`, `CpuPeriod` (the remembered period if unlimited), `MemoryLimitInBytes`,
`CpusetCpus`, `CpuShares` = 2. For exited containers the last persisted readback
(`rdom-final.json`) is returned. A failed call fails `ContainerStatus` with the
error (the cpuset path's existing behaviour), never stale data presented as live.
Stats: `usage_ns` to the CPU usage, `mem_committed` to the working set; `AvailableBytes`
restored when a limit exists (K10). `nr_throttled`/`throttled_ns` to the CRI-O
metrics.

### 4.4 Atomicity

Create: all or nothing (domain retired on failure, existing cleanup). Update: not
atomic in the kernel across CPU and memory; atomic at the runtime level by order,
rollback and verified readback; a failed rollback (someone else changed the domain,
since root can) is reported with both states. Multi-container pod update is not
atomic across containers (as Linux); in-place resize is unsupported anyway (K8).

## 5. Kubelet admission, QoS, CPU manager, allocatable, eviction

### 5.1 QoS classes

| QoS | CPU | Memory | Admission |
| --- | --- | --- | --- |
| Guaranteed | quota = limit (ceiling) per container **and the pod domain keeps its declared-all quota** (E5-2): a Guaranteed pod is throttled at the pod level too; NO weight; no exclusivity (5.2) | hard limit per container; pod = sum + overhead | kubelet fits requests to allocatable |
| Burstable | quota only for containers with a CPU limit; shares sent 2 (request 100m -> would have been 102) | hard limit for containers with one; unlimited containers share the pod's pages uncapped | same |
| BestEffort | none; shares 2 | none | same |

QoS still orders eviction and scheduling; it no longer decides CPU priority.

### 5.2 Static CPU manager and reserved CPUs: DEFERRED (E5-4 out of v1)

Review M6 accepted. Nothing in the kernel enforces cpuset exclusivity:
`ocijail update` applies `cpuset_setaffinity(CPU_LEVEL_WHICH, CPU_WHICH_JAIL)` to
the one container jail (`patch-ocijail_update.cpp`) and nothing keeps any other
jail or host process off those CPUs; reserved CPUs are excluded only from the pool
the kubelet writes into *other* containers' cpusets, and only after the reconcile
loop ran. I cannot show otherwise, and exclusivity would also not escape the pod
quota (a Guaranteed pod's pod-domain quota still throttles an "exclusive" pod,
since the kubelet only disables the **container** quota with
`DisableCPUQuotaWithExclusiveCPUs`). Owner scope is quota and memory only.

So K4, K5 **stay rejected in v1**; `cpuManagerPolicy: static` and
`reservedSystemCPUs` fail kubelet start with the existing error, the staged-out
`TestFreeBSDStaticCPUAdmissionToJailAffinity` stays staged out, and the plan's
"restore at E5" note is amended: restore when exclusivity has a kernel mechanism.
If the owner later wants placement only, it must be shipped as an explicitly named
node feature with the label `5bsd.io/cpu-exclusivity=placement-only` and a kubelet
startup warning, with a test that a second jail pinned by hand to the "exclusive"
CPUs is **not** prevented (the limitation as a tested fact) and a test of
pod-level quota with exclusive containers. Not in this slice.

### 5.3 What the worker advertises

- CPU allocatable: `NumCPU - reserved` (cadvisor). Requests are admitted against
  it; **oversubscription of limits is possible, of requests is not**. Requests give
  no contention protection.
- Memory allocatable: `capacity - kubeReserved - systemReserved - evictionHard`.
  Page cache and ZFS ARC, kernel memory, socket buffers and page tables are not
  charged and there is no per-domain reclaim, so the node needs a larger reserve
  than a Linux node. **The "25% or 1 GiB" systemReserved of rev 1 was a guess:
  it appears in the lab bootstrap config only, and not in the shipped worker
  package until G-EV is measured** (review M9), together with the ARC cap and
  `evictionHard`.
- `enforceNodeAllocatable: ["none"]` (the FreeBSD container manager has no cgroup
  manager).
- Ephemeral storage, hugepages, pids: out of scope.

### 5.4 Eviction and memory.available

- A limited pod at its limit gets SIGBUS and CrashLoopBackOff exactly as on
  Linux, but node `memory.available` does not change, so **node-pressure eviction
  never helps a pod that hits its own limit**; say so in the docs (review M9).
- A pod **without** a limit is unbounded and competes for global memory; at global
  exhaustion the FreeBSD pageout OOM killer acts by its own heuristic unless
  `memory.available` crossed the kubelet threshold first.
- Eviction needs the per-pod working set (rdom `mem_committed`, E5-3) and the
  pod-level `AvailableBytes` (K10: restored only for a pod or container with a
  limit). Node `memory.available` on FreeBSD (does it exclude ARC, inactive,
  laundry?) is **unverified**; G-EV (6.3) measures it before any threshold is
  published.
- Swap off (`failSwapOn` default): a paged-out charged page leaves the counter,
  so with swap a container can exceed its limit in total.

## 6. Tests

Red-first where possible. E5-0 adds no behaviour, so its tests are **green-first**
(stated). Gate-flip tests (the existing `...Guard` tests assert rejection) are
red-first. Kernel-behaviour tests (quota actually throttles, memory actually
refuses) can fail only in a guest; each is **mutation-checked**: run the same
test with an ocijail built with a **compile-time test define only**
(`-DOCIJAIL_TEST_SKIP_RDOM_POLICY`; never an environment or command-line switch:
a runtime knob that disables enforcement would be a security-relevant control) and
require the test to fail. A static check on the **shipped** binary (symbol and
string scan) fails the build if the define's code is present (review N8). **The scan
covers every test-build define, including the E5-0 additions (review 4 L5):**
`OCIJAIL_TEST_RDOM_FAULT_POINT` (the pause between `RDOM_OPEN` and the jail create),
`OCIJAIL_TEST_SKIP_RDOM_POLICY` (E5-1 and later), and **the fake kernel backend**
(`fake_device`, `OCIJAIL_TEST_FAKE_RDOM` reserved): the fake is linked only into test
programs and is not in the shipped `SRCS`, so there is no runtime selector for it at
all; a symbol or string of any of them in the shipped binary fails the candidate
(implemented in `build-ocijail-package.py` `scan_shipped_binary`, E5-0). Guests only (never the host), through
`/usr/obj/dq-guest-slots/fair-slot.sh`, capability plane on.

### 6.1 Unit and conformance tests

| Layer | Tests |
| --- | --- |
| ocijail (C++) | `rdom.h` helper with an injectable backend: key path (64-byte keys), request hygiene (**zero padding after `key_len`, `reserved` zero, `version`, `size`**: review L2), the ioctl sequences; unit conversion table (quota 999/1000/549755813/above, -1, period 999/1000/1000000/1000001, period 0 with quota); `parse_resources` accept/reject matrix for every row of 2.2 (extends the 63-case test, which is **rewritten**, not just grown: counted in the estimate); order and rollback; intent-first crash window (kill between `RDOM_OPEN` and the state write, sweep retires it); `expected_id` mismatch; delete tolerates `ESTALE`; old `rss_rule` state; `VALIDATION` mode fails before any syscall; `EPERM` at attach mapped to the class message; `oomScoreAdj` decision (O7). |
| **Fake-versus-kernel conformance** (review M8) | one suite runs the **identical helper call sequences** against the fake and against `/dev/rdom` in a `GENERIC-TEST` guest and **diffs** results (errno and order: `EBUSY` vs `EPERM` at M4, clear forgets the period, key padding, `ENOSPC`/`EDQUOT`, same-pair no-op). Without it the unit layer proves nothing about the kernel. |
| CRI-O (Go, `-tags=test`) | gate-flip matrices per 2.2 (shares strictly 0/2 including sandbox, NRI, unified); quota 0/-1/unset on create/update; period-only update; transaction tests (apply failure leaves published state unchanged; persist failure re-reads the kernel); `isolateResourceUpdateSpec` pin (C21); sandbox quota: non-zero without `CPU_NESTED` rejected, never dropped; pod domain from declared-all; OOM classification table over the rev 4 rule: non-zero exit AND no stop requested (CRI-O flag via the new accessor, or `stop_requested` from the ocijail state) AND the memory evidence (option B: chain `mem_failcnt` delta; option A: **own-domain** `mem_oomerr` delta) > 0; **two timings, two cases**: a sibling refusal at the pod limit **before this container started**, then an unrelated exit 1: NOT reported (baseline, both options); the refusal **during its run**: reported under option B, not under option A; **a kubelet/CRI-O-stopped container after a handled ENOSPC is NOT reported, including after a CRI-O restart (stop_requested record)**; baseline refreshed before the start token; exec processes counted; state write failure leaves `state` successful; exit 0 never; `oom` file with exit 0 or stop in progress ignored and removed; first `state` failure (early return) reports a plain exit; idempotent first-stopped `state` readback; sweep during create (pod and container) leaves the domain; intent-phase state with no jid; capability gating per bit; `ocijail resources` after retire returns the persisted readback. |
| kubelet (Go) | K1 split (container removed, overhead kept, resize `validateFreeBSDResizeIntent` pinned separately); **shares always 2** for BestEffort, Burstable, Guaranteed and the sandbox; the Event; declared-all aggregate and the zero-sandbox-quota-when-redundant rule; init containers; **G-K8** (2.3 item 6); `TestFreeBSDResourcePolicies` unchanged (static still rejected); K10 headroom test changed. |
| Static invariant | fails if the `io.5bsd.resources.rss.max` / RCTL `memoryuse` path is reintroduced. |

### 6.2 CRI suites

- **critest 1.36.0** full suite on the 5BSD worker (native) and on the Linux
  worker (control). Fact checked this round: apart from the OOM spec
  (`container_linux.go`, Linux-only build, so absent from the native build and
  failing nowhere on it), **no spec in `pkg/validate` sets shares, quota, period or
  a memory limit**; the native run therefore cannot be broken by strictness. Add the
  maintained FreeBSD sibling OOM spec (3.5). Failures that are Linux-cgroup
  specific are kept in a **dated, reviewed catalogue of named differences**, never
  deleted or filtered silently. Gate: no failure outside the catalogue on both runs.
- **Node conformance subsets**: kubelet `test/e2e_node` is cgroup-read heavy; a
  maintained subset that does not read cgroup files (restart, requests and limits in
  status, memory-backed emptyDir), kept under `Tools/5bsd-cloud` (path unverified).
- Both with `kern.rdom.features` showing the bits of the slice.
- CRI-O revision: results on `freebsd-wip-1.37.0` are not evidence for the r66
  port and vice versa (0, decision 11).

### 6.3 Limits-pod end to end on the lab

Lab layout from the Handoff (run 29 onward: Linux control plane and a 5BSD worker
under QEMU, joined by `join-worker.py` from ports branch `k8s/worker-builders`,
bounded API retries and failed-stage reporting in `result.json`, evidence under
`/usr/obj/5BSD-k8sbase-evidence/`): see the Handoff sections "run 29" and
"Update 2026-12-11". Pids and ports are deliberately not repeated here (they go
stale; review L7). The control plane is fragile under host load; runs happen on a
quiet host or are marked load-limited and do not count. The worker image carries
the E2N/E4a kernel, built through the build-bsd path.

Pod set `limits-e2e` (namespace `cloud-test`, native-built images from the
loopback registry; one small image `native-resource-tools` with CPU burner and
memory hog modes in **C, Go and Java** variants):

1. **Admission**: `requests.cpu: 100m`, `limits.cpu: 200m`, `limits.memory: 64Mi`
   is admitted and Running (red today). The runtime saw shares 2.
2. **CPU burner against quota**: Guaranteed `cpu: 500m`, `2*ncpu` spinning threads,
   60 s window via the domain's `cpu_usage_ns` and in-pod `rusage`: charged CPU =
   0.5 CPU-s per s (30 over 60 s) within the measured overshoot band (the E2
   contract `N*quota + B`, `B = cpu_overdraw_max_ns`), not "equal to Linux"; an
   unlimited neighbour pod keeps >= 90% of its solo rate. Mutation check as above.
3. **Quota update through CRI**: `crictl update --cpu-quota ...`, verified by
   `ContainerStatus` and measured rate; failing updates (period 999; memory
   lowering below usage) check rollback and readback. (`kubectl patch` of limits does
   not reach the runtime: in-place resize is unsupported, K8.)
4. **Memory hog** (C, **Go and Java**), Guaranteed 64Mi, allocates and touches
   96 MiB. Expected: `mem_committed <= 64Mi` (page granularity), `mem_failcnt > 0`;
   the container exits **non-zero** (C 138, Go 2, Java 134); `kubectl get pod`
   shows `Terminated`, `Reason: OOMKilled`, the real exit code; restart count
   increments, CrashLoopBackOff; a sibling meanwhile allocates 50 MiB unharmed.
   Variants (all under the rev 4/5 delta rule of 3.5): a SIGBUS handler that exits 0 ->
   **not** OOMKilled; tmpfs `emptyDir{medium: Memory}` write beyond the limit with an
   exit-1 program -> with `mem_oomerr` **not** reported (ENOSPC is not SIGBUS),
   without it a documented false positive; a pod-level refusal (two containers fill
   the pod limit): the starved container whose fault was refused is reported
   OOMKilled (option B: via the ancestor failcnt delta; option A: via
   `mem_oomerr` of **its own domain**, which a pod-limit refusal of its fault raises).
   **Each variant below is deterministic: the hog and the crasher signal readiness
   and "step done" through files in a shared emptyDir (an ordering barrier), and the
   refusal is produced by a known allocation, so every expectation can fail:**
   (a) **refusal before the start**: container X is started *after* a sibling filled
   the pod limit (barrier: X waits on a file the sibling writes after its refusal), X
   then exits 1 for an unrelated reason: **not reported (both options)**;
   (b) **refusal during the run**: X is running (barrier: X has signalled ready), the
   sibling then fills the pod limit and takes its SIGBUS, and X exits 1: **option B:
   reported** (documented class (ii)); **option A: not reported** (X's own domain
   `mem_oomerr` did not rise); the test asserts the option the build is in;
   (c) **a container stopped by the kubelet after a handled ENOSPC** (SIGTERM timeout,
   exit 137/143): **not reported (both)**; also repeated **after a CRI-O restart**
   between the stop and the status read (reported false before the `stop_requested`
   record exists: red-first); (d) **a restart of a crashing container in a pod whose
   pod domain once refused**: not reported (baseline); (e) an `exec`'d probe that takes
   the SIGBUS while the main process later exits 1: reported (L2: exec counts),
   asserted.
5. **Pod-level** (E5-2): limited + unlimited container, no pod-level resources: the
   **pod domain is unlimited** (read through `ocijail resources <pod-key>`: pins
   the 3.3 audit finding; **E5-1, dev E2 suffices**); the same pod for **memory**
   (E5-3): one container with `limits.memory`, one without: the pod domain's memory
   limit is **unlimited** and the unlimited sibling allocates past the sum (N4); a
   fully limited pod: pod domain limit per the table of 3.3. With pod-level
   `limits.cpu: 1` (E5-2, needs E2N), two container burners are capped at 1 CPU
   (red until E2N). Overhead CPU rejected with the K2 error.
6. **Delete and leak**: pod delete retires every domain (`RDOM_NEXT` under
   `5bsd-cri` empty after sweep, `kern.rdom.count` at baseline). **100
   create/delete cycles in two phases** (3.4, review 4 L3): **U**, unpinned shapes
   only: `kern.rdom.count` returns to baseline and the uid headroom shrinks by exactly
   0; **P**, including a memory-backed emptyDir written by an init container (pinned
   retired domain, M5): headroom shrink at most the number of pinned shapes, back to
   baseline after the volumes are deleted. The headroom measurement runs only in the
   dedicated guest and retires what it created.
7. **Crash and restart**: restart CRI-O mid-run (containers keep running, readback
   works, quota still enforced; sweep keeps live pods); kill ocijail between
   `RDOM_OPEN` and the state write (intent record, sweep retires); reboot the worker
   (stale state deleted without error); conmon started under `idprio` (attach
   `EPERM`, clear message).
8. **G-EV**: measure node `memory.available` under ARC and cache load, and the
   eviction path, before publishing thresholds (5.3).

**Mixed-worker run** (plan gate): one Linux and one 5BSD worker, one Deployment on
both, same manifest, results per node; critest on both; run-29 connectivity checks.

### 6.4 Kernel evidence E5 waits for

E5-1 needs **dev E2 only** (3.3: it never applies a pod quota); E5-2 needs E2N
(`RDOM_CAP_CPU_NESTED`); E5-3 needs E4a with `RDOM_CAP_MEMORY` **and the
`mem_oomerr` counter** (option A, the working assumption; under option B the counter
is not a prerequisite and E5-3 ships on the failcnt rule with a follow-up slice, 10.4);
all on `GENERIC` (NODEBUG, timing) and `GENERIC-TEST`
(INVARIANTS+WITNESS).

## 7. Build and packaging

- **Ports policy** (`check-5bsd-ports-before-freebsd-pkgs`): 5BSD ports tree only
  (`PORTSDIR=/usr/obj/5BSD-ports`, `https://github.com/5BSD/5BSD-ports.git`); never
  replace ocijail, CRI-O, kubelet or the CNI with FreeBSD builds; not
  `5bsd-hardware-ports`. New ports branch off `k8s/worker-builders`; PORTREVISION
  bumps with the builder's candidate record and a fresh `make patch` replay.
  Gate-removal edits are made **in place** in the existing patch files; new patches
  take later suffixes.
- **Header** (decision 10 changed): `sys/rdom.h` **is already installed by the
  world** (`include/Makefile`, `copies:` over `LDIRS` containing `sys`); no world
  change. The ocijail **build** must use headers matching the kernel it runs on:
  the port builder takes the staged-world include root (like kube-proxy's
  `--pf-include-root`, here `--rdom-include-root`) and records the header's hash in
  the candidate record; a stale header is refused. `kern.rdom.features` is the
  runtime check.
- **build-bsd frontend (AGENTS.md) and the feature check (rev 3, review N6).** A
  build cannot read `kern.rdom.features` of a kernel it did not boot (the value is
  a constant in `kern_rdom.c`, `rdom_features`, exported only as a sysctl; it is
  not a header macro or a symbol with a stable name, and I do not claim to read it
  from the kernel object). Method, in order of strength, each reported by its own
  name and never as another:
  1. **boot check (the gate)**: the worker image gate boots the built image in a
     guest (the same guest that runs the E5-1 smoke) and compares
     `sysctl kern.rdom.features` with the bits `ocijail features` advertises
     (`io.5bsd.resources.rdom` list); mismatch fails the gate. Reported as "boot
     check: kern.rdom.features = X, ocijail needs Y".
  2. **runtime check (always on)**: the worker bootstrap does the same comparison
     on every boot before kubelet starts and withholds the node labels and the CRI-O
     handler's resource capability on mismatch (2.3). Reported as "runtime check".
  3. No build-time claim about the kernel's bits is made.
  Where this lands: the worker image builder (ports tools,
  `build-worker.py`/boot verification), **not** `build-bsd`, because the worker image
  is a ports-tool artifact and E5 changes no world, kernel, staging, signing or
  publication input. **Unverified:** whether the worker image is also a
  `build-bsd` target; E5-0 checks that first. If it is, `build-bsd.c`, its backend
  target, the verification helper, `bsd_build_test` and the manual are updated in
  the same change and the `bsd_build_test` case names "boot check", never "kernel
  verified". Bundle signing and verified boot wording stay untouched (this slice
  adds neither; plans and results report only the checks performed). The AGENTS.md
  per-turn check was made for this revision: no build input changes, so no
  build-bsd edit now.
- **Worker bootstrap values**: `kubelet` config (`enforceNodeAllocatable: none`,
  node labels only when the bits are present, **no systemReserved number in the
  shipped package**), `kern.rdom.max_per_uid`: **leave the default 1024 until the
  100-cycle test measures** (review M3; rev 1's "~340 pods" arithmetic was
  unexplained and the infra shares the pod domain, so a pod costs 1 + containers
  domains, and the likely exhaustion is retired-but-pinned domains, M5).
- **Docs**: `rdom.4` Kubernetes paragraph and difference list, ocijail pkg-message,
  a worker documentation page "what is enforced", and a Handoff update after each
  merge.

## 8. Dependencies, ordering, slices and gates

| Needs | State | Blocks |
| --- | --- | --- |
| E0a/E0b, E1, E2 | merged on dev (`RDOM_CAP_CPU_BANDWIDTH`) | E5-0 |
| E2N (nested, `RDOM_CAP_CPU_NESTED`) | `kern/rdom-e2n`, in review | **E5-2 only** (rev 3, N3: E5-1 never applies a pod quota, so dev E2 suffices) |
| E4-0, E4a | `kern/rdom-e4-0` in review; E4a design only | E5-3 |
| header include root for the ocijail builder | solved by builder change (7) | E5-0 (build) |

Slices (each ends with a ready review and guest runs):

| Slice | Content | Starts | Gate |
| --- | --- | --- | --- |
| **E5-0** (green-first, no behaviour change) | ocijail `rdom.h`, fake backend, **conformance suite**, `ocijail resources`/`rdom sweep` (read-only and sweep), `features` advert, CRI-O `requireRDOMRuntime` handshake, intent-first state, **the existing per-container state lock (`LOCK_NB` probe, 3.4) held from the intent write to jail creation**, `ocijail kill` `stop_requested` record, CRI-O `Stopping()` accessor, the `oomScoreAdj` decision (O7), boot-check/runtime-check of the feature bits (7: build-bsd only if the worker image is a build-bsd target); no gate removed | NOW | unit and conformance suites; fresh `make patch` replay |
| **E5-1** (CPU quota, container level, **with** the kubelet shares translation and sandbox rule) | create/update/delete with quota; shares translation and Event; K1 split; kubelet declared-all aggregate and zero-when-redundant sandbox quota; C16 loud rejection; readback; sweep; C21 | after E5-0; **needs dev E2 only** (no pod quota is ever applied in E5-1, 3.3) | limits-pod 1-3, 6, 7 (CPU); critest native and Linux; mutation checks |
| **E5-2** (pod-level quota, pod-level resources) | pod domain quota from declared-all; K2 pod `spec.resources` | after E5-1 | limits-pod 5 |
| **E5-3** (memory) | rdom MEMORY at create/update/readback; OOM rule and the FreeBSD critest sibling; stats from `mem_committed`; K10 headroom restored; C1, C8, C13 memory transitions; RCTL path removed (O4, C20, C24). Implemented on ports k8s/e5-3-memory (ocijail r31, CRI-O r71, kubelet r40, cri-tools r7) except the follow-ups named in 16.2 | needs E4a and `RDOM_CAP_MEMORY`; **option A (working assumption): also the `mem_oomerr` counter on E4a, own-domain, 3.5**; option B (owner's choice, 10.4): ships on the failcnt rule and a follow-up slice adds the counter; pod memory sandbox rule (3.3, K12/C25) | limits-pod 4, 6 (emptyDir shape), 8 |
| **E5-4** | **deferred** (static CPU manager, 5.2) | | |
| **E5-5** | worker config values (after G-EV), docs, mixed-worker run | after E5-3 | plan gate: CRI suites native and Linux, mixed run |

"Gates removed only in E5" holds: no gate is removed outside these commits, and
each is removed only for the bit the test kernel has, with CRI-O keeping the old
rejection for a missing bit. The kubelet cannot see runtime bits, so the loud
failure is at CRI-O `CreateContainer`/`RunPodSandbox`, and the worker bootstrap
withholds the node labels (2.3) for a kernel lacking the bit.

Can proceed now: E5-0, and E5-1 on dev E2. Must wait: E5-2 for E2N, E5-3 for E4a plus `mem_oomerr`.

## 9. What remains unproven, and the honest size

Unproven (nothing here was built or run): E2N and E4a themselves; whether r66
CRI-O has the same `oom` file code as the 1.37-wip checkout; conmon's exit-file
details; kubelet fork resize decode (G-K8) and event recorder availability in
`applyPlatformSpecificContainerConfig`; cadvisor `memory.available` semantics; the
`mem_oomerr` counter does not exist; overshoot and nested-quota cost, fairness at
many CPUs (a quiet bhyve host); ocijail `oomScoreAdj` handling; realtime pods;
`max_per_uid` accounting at free; mapped-file working sets are free (E4 Q1); ZFS
ARC and dirty data against pods.

Size (production plus tests; review L8: +30% on ocijail and CRI-O over rev 1 to
cover the sweep, the `cpu-unknown`/NRI paths, rewriting the 63-case ocijail test,
the conformance suite, the headroom patch and the optional conmon-free OOM hook;
guest verification, not code, is the schedule driver. Rev 4 adds the create lock and sweep rewrite, the `ocijail kill` stop record, the CRI-O accessor and the K12/C25 memory aggregate, about 100-250 lines, now in the rows below rather than inside the +30%):

| Slice | ocijail | CRI-O | kubelet | Tests | Scripts/docs |
| --- | --- | --- | --- | --- | --- |
| E5-0 | 950-1200 | 250 | 0 | 1300-1650 (incl. conformance, create-lock and sweep tests) | 100 |
| E5-1 | 350-500 | 450-650 | 170-290 | 1100-1500 | 200 |
| E5-2 | 70 | 200-320 | 120-250 | 400-650 | 60 |
| E5-3 | 250-400 | 380-560 | 90-160 | 1000-1450 (rule tests in both forms) | 200 |
| E5-5 | 0 | 0 | 0 | 0 | 300 |
| **Total (rev 4)** | ~1620-2190 | ~1280-1830 | ~380-700 | ~3800-5250 | ~860 |

## 10. Owner decisions (rewritten; recommendation first)

1. **CPU shares: the kubelet translates (sends 2); CRI-O and ocijail stay strict**
   (2.3). CPU requests are admission-only, announced by an Event, node labels and
   docs. Recommend yes. (Not rev 1's CRI-O accept-and-warn; keeping that would be an
   explicit exception to the rejection rule, not recommended.)
2. **Who owns rdom**: ocijail, including `resources` and `rdom sweep` (3.2).
   Recommend yes.
3. **Pod-level limit** (CPU and memory): the kubelet sends the declared-all
   aggregate or **0** (3.3 table: redundant and mixed pods send 0; pod-level
   resources are rejected until E5-2/E5-3; overhead CPU is rejected throughout v1; overhead memory is not rejected, 3.3 item 5); CRI-O rejects a non-zero
   sandbox quota without `CPU_NESTED` loudly. **E5-1 needs dev E2 only; E2N gates
   E5-2** (rev 3 corrects rev 2). E5-2 mirrors the Linux pod cgroup. Recommend yes.
4. **OOM reporting: the owner's decision; the design works on option A.** The
   rule (3.5): `OOMKilled` iff exit non-zero AND no stop requested (CRI-O flag or the
   ocijail `stop_requested` record) AND the memory evidence is positive since this
   container's start; set through the existing `<bundle>/oom` interface triggered by
   the first stopped `ocijail state` (idempotent); real exit code kept
   (138/2/134/1, never faked 137).
   - **(A) E5-3 waits for the E4a `mem_oomerr` counter, counted on the faulting
     process's own domain** (**working assumption, recommended**; rev 4 slice table
     and 6.4 assume A). The remaining wrong answers: a SIGBUS the program survived
     followed by an unrelated non-zero exit; a probe/exec process that took the
     SIGBUS. The counter may use the spare word of `rdom_state` or append (3.5, rev 5).
   - **(B) E5-3 ships on `mem_failcnt` deltas along the chain, with a follow-up
     slice** when the counter arrives: the owner must accept these examples as
     reported `OOMKilled`: a **handled `ENOSPC`/`ENOMEM`** (tmpfs full, shm,
     `madvise`) followed by an unrelated non-zero exit of the same container; a
     **sibling's refusal at the pod limit during this container's run** followed by
     this container's unrelated non-zero exit; a cache that backs off after a refusal
     and crashes later for another reason. Not reported under either: restarts of a
     pod that once refused, a sibling refusal before this container's start,
     kubelet/CRI-O-initiated stops (also after a CRI-O restart), exit 0.
   Recommend **A**. The answer drives the slice table (section 8): under A,
   E5-3 waits for E4a plus `mem_oomerr`; under B, E5-3 starts when E4a lands without
   it and the unit and lab tests for the rule run in **both forms** (the failcnt form
   always exists for B; the oomerr form for A).
5. **Gate removal granularity**: per feature bit, loud rejection at CRI-O for a
   missing bit, node labels withheld by the bootstrap. Recommend yes.
6. **Quota above the kernel maximum**: clamp, recorded in annotation and readback.
   Recommend clamp.
7. **Static CPU manager: NOT in v1** (deferred; K4/K5 stay rejected). Any later
   placement-only feature is named as such with a label and a tested limitation.
   Recommend defer.
8. **Node allocatable none, swap off**; reserve numbers lab-only until G-EV
   measures them; ARC cap and thresholds published after G-EV. Recommend yes.
9. **`kern.rdom.max_per_uid`: measure first** (the 100-cycle test with a pinned-domain
   shape), then decide the value; do not raise to 4096 now. Recommend measure.
10. **build-bsd / header**: `sys/rdom.h` is already installed by the world (no world
    change); the ocijail port builder takes a staged include root with a header hash;
    the feature check is a **guest boot check** in the worker image gate plus an
    always-on **runtime check** in the bootstrap (7), reported under those names;
    no build-time kernel claim; `build-bsd` is changed only if E5-0 finds the worker
    image is a build-bsd target (then its test case names "boot check").
    Recommend yes.
11. **CRI-O revision**: settle the r66 port versus the `freebsd-wip-1.37.0` checkout
    before the first guest run; evidence for one is not evidence for the other.
    Recommend resolving first.
12. **Kubelet changes** as patch files on the port, fork pin unchanged. Recommend yes.

## 11. Findings answered (index)

H1 section 3.5, 6.3 step 4; H2 section 2.3; M1 3.3, 8; M2 1 (K1/K8, K10, C11, C13,
C18, C21, C24, patch/function references); M3 3.2, 3.4, 2.1; M4 2.1, 4.1; M5 3.4,
6.3; M6 5.2; M7 4.2; M8 6; M9 5.3, 5.4; M10 7; L1 2.2; L2 2.1, 6.1; L3 2.2; L4 3.4
(a stopped container's tmpfs file pins pages); L5 2.2; L6 O7; L7 6.3; L8 9.

## 12. Changelog rev 1 -> rev 2, and what is still unverified

Changed:

- **H1**: OOM rule rewritten (non-zero exit AND failcnt on container or any ancestor
  to the pod; no baseline, no signal test); hook point stated (`<bundle>/oom` file,
  exit-file block, readback after the exit-file wait, `rdom-final.json`); Go, Java,
  C, Python exit statuses stated; critest OOM spec facts; optional `mem_oomerr`
  kernel counter; false positives named for owner acceptance; kubelet display
  stated (real exit code).
- **H2**: CRI-O `freebsd_cpu_weight` withdrawn; the kubelet translates (shares 2),
  runtime strict, Event plus labels plus docs; critest claim verified by grep of all
  of `pkg/validate` (false: no spec sends shares); G-K8 made a pre-merge test;
  accept-and-warn kept only as a rejected alternative.
- **M1**: sandbox quota drop closed (kubelet aggregate in E5-1, zero when redundant,
  CRI-O rejects non-zero without `CPU_NESTED`); (**superseded**: rev 2 said "E5-1 now needs E2N"; since rev 3 E5-1 needs dev E2 only and E2N gates E5-2, section 13); init and ephemeral
  containers covered.
- **M2**: audit gaps added (cpu-unknown, `isolateResourceUpdateSpec`, NRI validator
  quota/period, eviction and aggregate-headroom patches and the `AvailableBytes`
  dependency, K1/K8 split, zero-quota patches, RACCT stats patches); references are
  now patch file plus function or hunk.
- **M3**: ocijail sole rdom client with `resources` and `rdom sweep`; intent-first
  state; `expected_id` from the infra jail's `rdom_id`; sweep rules for pod and
  container domains; `ENOSPC`/`EDQUOT`; `max_per_uid` measure-first.
- **M4**: errno table (attach `EPERM` vs activation `EBUSY`; idprio/rtprio start/exec).
- **M5**: shared tmpfs/emptyDir charge ownership and retired-domain pinning stated and
  tested (init-container shape).
- **M6**: E5-4 static CPU manager deferred; the exclusivity and pod-quota facts.
- **M7**: update target resolved inside ocijail under its state lock; EBUSY retry is
  three immediate retries.
- **M8**: fake/kernel conformance suite; E5-0 green-first stated; mutation checks;
  Go and Java hogs; pod-key readback; catalogue rules; CRI-O checkout caveat.
- **M9**: eviction facts and the pod-at-limit/node-eviction point; systemReserved
  lab-only.
- **M10**: `sys/rdom.h` already installed (decision 10 moot); builder include root
  and hash; build-bsd check decided in E5-0.
- **L1-L8**: Burstable shares row, key padding and reserved fields, clamp recorded,
  stopped-container pinning, oversized memory limit rejected, `oomScoreAdj` (O7),
  stale ids removed from the doc, size +30%.
- Section 10 rewritten: 1, 4, 7 are not the old recommendations; 9, 10 changed.

Still unverified (carried; **superseded by the single list in section 15.4**):

1. Whether CRI-O r66 contains the `oom` file code of the 1.37-wip checkout; the same
   for every other CRI-O claim made from the checkout.
2. The kubelet fork `edf7be8` itself (only its port patches and upstream were read):
   resize decode, Event recorder at `applyPlatformSpecificContainerConfig`, G-K8.
3. conmon's exit-file and signal reporting beyond `128 + WTERMSIG`; whether a conmon
   patch would be wanted for the signal.
4. E2N and E4a behaviour as built (designs only); `mem_oomerr` does not exist.
5. cadvisor `memory.available` on FreeBSD (G-EV).
6. ocijail `oomScoreAdj` handling and exec/start paths beyond the `jail`,
   `resources`, `update` patches.
7. `kern.rdom.max_per_uid` accounting at free; the pinned-domain count behaviour.
8. Quiet-host quantities: overshoot, nested-draw cost, fairness at many CPUs.
9. Node conformance subset location (`Tools/5bsd-cloud`) and contents.

## 13. Rev 2 -> rev 3: review 2 answered, changelog, cross-check

Index (finding -> where):

- **N1** 3.5 (rule scoped in time: per-chain baseline recorded at create/start,
  no-stop-in-progress condition, honest false-positive description, `mem_oomerr` an
  explicit E5-3 requirement), 4.3 (baseline in the JSON), 6.1/6.3 tests, 10.4.
- **N2** 3.5 "The exact trigger": the first stopped `ocijail state` (called twice
  in CRI-O's block) performs the final readback, writes `rdom-final.json` and
  `<bundle>/oom`, idempotent; the non-zero-exit and stop-in-progress halves are a
  CRI-O patch at the `oom` test; the early-return (first `state` fails) branch
  reports a plain exit unless an earlier `rdom-final.json` exists.
- **N3** 3.3 item 2, 6.4, 8, 10.3: E5-1 needs dev E2 only; E2N gates E5-2. No call
  that fails on dev for lack of E2N was found (stated, with the calls listed).
- **N4** 3.3 table: mixed-pod rule for CPU and for memory (zero sandbox value),
  new rows K12 and C25, test in 6.3 step 5.
- **N5** 3.4 sweep: pod rule consults the infra intent record under the create lock
  (non-blocking), plus a minimum age; fault-point test; intent-phase state with no
  jid handled by `state`/`delete`.
- **N6** 7 and 10.10: boot check (guest) plus runtime check; no build-time kernel
  claim; `build-bsd` only if the worker image is a build-bsd target (unverified).
- **N7** 2.3 item 6 (G-K8 for BestEffort, Burstable request-only and
  request+limit, Guaranteed, init containers; assertions a-c), item 3 (Event once
  per pod UID).
- **N8** 6 intro: compile-time test define only, static check on the shipped binary.
- **N9** 3.4: what `kern.rdom.count` and the uid headroom each assert.
- **N10** 4.3. **N11** 10.4 rewritten with the examples. **N12** 2.3 item 3(b):
  labels re-evaluated on every kubelet start; downgrade outside the check.
- **N13** cross-check done: C-numbers are those of section 1.2 as of rev 2 (C11
  zero-quota, C13 NRI, C16 `freeBSDPodCPU`, C17 pod memory, C18 `cpu-unknown`, C21
  `isolateResourceUpdateSpec`, C22 guard, C23 status, C24 RACCT stats) and the
  section 11 index entries match them; new rows K12 and C25 are defined in 3.3.

Changed decisions in section 10: 3 (E5-1 needs E2 only), 4 (rewritten, with
options A and B and their examples), 10 (boot check/runtime check, build-bsd
conditional).

Still unverified after rev 3 (**superseded by section 15.4**):

1. How the retired-but-unfreed domain count is read by the 100-cycle test (no
   sysctl for it is known; a GENERIC-TEST knob may be needed).
2. Whether CRI-O r66 has the stop-in-progress state used by the rule's second
   condition under the name assumed (checkout `freebsd-wip-1.37.0` only).
3. Whether the worker image is a `build-bsd` target (E5-0 checks).
4. That `ocijail state` is called in the order CRI-O's block assumes on r66, and that
   conmon does not remove the bundle `oom` file.
5. The tail of upstream `convertContainerStatusResources` and the fork's resize
   decode (asserted by G-K8, not assumed).
6. E4a delivering `mem_oomerr`; until then option (B) of decision 10.4 is the only
   shippable choice.

## 14. Rev 3 -> rev 4: review 3 answered, changelog

Index (finding -> where):

- **M1** 3.4 "The create lock": per-container `flock` held from the intent write
  to jail creation (crash-released by the kernel), one orphan rule for pod and
  container domains (not in keep list; lock free; no state or jail-less state;
  members and prisons zero); the 60 s age is **dropped** (no clock); tests: sweep
  during create, kill at the fault point then sweep reclaims; listed in E5-0.
- **M2** 3.5: `mem_oomerr` counted on the faulting process's own domain, never
  walked up; one spare word left in `rdom_state`, consumed (ABI step noted); chain
  walk only for the interim failcnt rule; 4.3 JSON.
- **M3** 3.5 "Stop persistence": `ocijail kill` records `stop_requested`; the final
  readback carries it; CRI-O accessor patch listed; flag-or-record test; test (c)
  repeats across a CRI-O restart.
- **M4** 6.1 and 6.3 step 4: two sibling timings as two deterministic cases with
  ordering barriers (no conditional expectation); the retired-but-unfreed equality is
  **dropped** and replaced by a falsifiable headroom measurement (3.4); the shipped
  binary scan runs in the port's `do-test`/candidate record (compile-time define only).
- **M5** 8 / 6.4 / 10.4: option A is the working assumption, decision 4 is the
  owner's, recommend A, slice table conditional; 3.3: overhead CPU rejected in v1
  throughout, overhead memory **not** rejected (the rev 3 tightening is withdrawn,
  reason in 3.3 item 5), and "rejected at admission" reworded to the exact effect
  (sandbox-creation error, `FailedCreatePodSandBox`, retried with backoff).
- **L1** baseline refreshed before the start token (own-domain baseline stays 0);
  **L2** exec/probe processes count, decided and documented; **L3** section 12's
  "E5-1 needs E2N" marked superseded; **L4** `state` write side effect never fails
  the call, single flag read in the common case; **L5** the API-server behaviour for
  pod-level resources is unverified and stated (3.3 item 6); **L6** size table
  updated.

Decisions changed in section 10: 4 (the owner's, A working assumption, B with named
consequences); no other decision text changed.

Still unverified after rev 4 (**superseded by section 15.4**):

1. Whether `PodLevelResources` is enabled on the target control plane (L5).
2. That `ocijail kill` is the only path CRI-O's `StopContainer` uses to signal
   (kill via a different path would not record `stop_requested`); E5-0 reads it.
3. That the per-container create lock does not conflict with conmon's own
   locking of the bundle or the existing `state_init_lock` ordering.
4. The uid-headroom measurement by creating domains until `EDQUOT` leaves no
   side effect on a running guest beyond the retired domains it creates and removes.
5. Whether the E4a design accepts one more `rdom_state` field with the spare word
   consumed (a kernel-side decision).

## 15. Rev 4 -> rev 5: review 4 answered, E5-0 implementation findings, one unverified list

Answers `reviews/e5-design-review-4.md` (READY; F1-F3 and L1-L6). Rev 5 changes no
decision in section 10.

### 15.1 Changelog (finding -> where)

- **F1** 3.4 "The create lock", sweep rule item 2, slice table row E5-0: the sweep
  reuses ocijail's existing per-container state lock (`runtime_state::create()`'s
  `O_EXLOCK|O_CLOEXEC`, held through jail creation and `fork_child`), probed with an
  **explicit `LOCK_NB` `flock`** and **without `O_CREAT`**; no `<id>.create.lock`.
  Implemented as `state_probe` (`rdom_runtime.cpp`); the probe takes the existing
  root-level `state_init_lock` file briefly (it never waits on a container lock).
  This answers carried unverified item 3 (conflict with `state_init_lock`) for ocijail;
  conmon's locking is still unread (15.4).
- **F2** 3.4 sweep rule item 5: a pod domain is retired only with `children == 0`;
  its container children are judged first by rules 1-4, a child with members, a held
  lock or a jailed state keeps the pod. Implemented in `sweep()`; a dry run counts the
  children it would retire so its report equals the real run.
- **F3** 3.5 "Stop persistence": `stop_requested` is recorded only when the signal was
  delivered (`kill(2)` returned 0) to a container found with its jail present, never
  for `ESRCH`, a signal-0 probe, or a kill aimed at another pid than the container's
  main process. Implemented as `record_stop_if_delivered` and its call in `kill.cpp`;
  a failure to record never fails the kill.
- **L1** 3.5: `mem_oomerr` may use `reserved[1]` **or append**; **L4** 3.5: the E4a
  counter's delivery site and the `kill(2)`-with-the-same-`si_code` test are stated as
  requirements of the E4a request. **L2** decision 10.3 and 6.3 step 4 text corrected.
  **L3** 3.4 counting rule and 6.3 step 6: unpinned and pinned shapes are separate
  phases (shrink exactly 0, then at most the pinned count and recovery), run only in
  the dedicated guest. **L5** section 6 intro: the shipped-binary scan covers the new
  defines and the fake backend. **L6** this section's 15.4 merges the unverified lists
  of sections 12, 13, 14 (they are marked superseded in place).

### 15.2 What E5-0 implemented, and what it deliberately did not

Implemented (all default-off or read-only; no gate removed, no limit applied):

- **ocijail rdom client** (`files/rdom/rdom_client.{h,cpp}`): a `device` interface (the
  six ioctls and `close`) with the real `/dev/rdom` implementation, request builders
  that fix the version, size, zero padding after `key_len` and zero `reserved`, the
  unit-conversion table of 6.1 (quota 999/1000/549755813/549755814 clamp, period
  999/1000/1000000/1000001, -1), key-path parsing, `client` (root, open, open path with
  `expected_id` on the last component, info, next, children, retire, CPU and memory
  policy). The header is the world's `sys/rdom.h` (built against the staged copy, below).
- **Fake backend** (`files/tests/fake_rdom.h`, test programs only): an in-process
  emulation of dev's `kern_rdom.c`/`kern_rdom_cpu.c` (validation order, identities never
  reused, recursive retire, reclaim of an unreferenced retired domain, one quota per
  chain, `kern.rdom.max`/`max_per_uid`, depth, test controls for members, jails and
  charged pages). **Conformance suite** (`rdom-conformance diff`): the same scenario
  sequences against the fake and `/dev/rdom`, normalised transcripts compared line by
  line (S1 root, S2 keys and request hygiene, S3 listing, S4 retire and reclaim, S5 CPU
  policy and the other knobs, S6 the two limits, S7 depth, S8 bad descriptors).
- **`ocijail resources [--pod] <id>`** (read only, no lock: `state.json` is replaced
  atomically): the readback JSON of 4.3 (schema `version` 1: `source` live/final/gone,
  `domain`, `cpu`, `memory.chain` with `failcnt_baseline`/`oomerr`/`oomerr_baseline`
  present, `cpus`, `stop_requested`). `oomerr` and the baselines read `null` until the
  kernel counter (E4a) and the E5-1 baseline write exist; a container with no domain
  record (every container today) gets a well-formed readback with `domain.present`
  false. After a retire the last persisted readback (`rdom-final.json`) is returned.
- **`ocijail rdom sweep --keep <id>... [--dry-run]`**: rules 1-5 of 3.4, JSON report;
  never waits; a retired-but-pinned entry is listed by the kernel and skipped; a state
  directory that holds more than `state.json`/`state.lock` (mounts of a create that died
  after its mount step) is left for `ocijail delete`, which unmounts first, while the
  domain (the leak that matters) is reclaimed; a kernel without `/dev/rdom` reports
  `"rdom":"unavailable"` and exits 0.
- **Intent record and orphan rule**: the `rdom` record in `state.json` (phase
  `intent`/`ready`, `key_path`, `boot`, `id`, `baseline`, `oom_rule`, `final`) with its
  helpers and tests. **Nothing writes the record in E5-0** (create is unchanged: it makes
  no domain), so the sweep, `state` and `resources` meet it only in tests and, from E5-1,
  in production. The jail-less-`state`/`delete` behaviour of 3.4 (report `stopped`,
  "create failed") is E5-1, with the create-side code that can produce such a state.
- **First-stopped `state` trigger** (`state.cpp`): one test of the record when there is
  none; with a record, the idempotent final readback, `rdom-final.json`, and the `oom`
  marker only on positive memory evidence; any failure is logged and the report is
  returned unchanged; it is retried on the next `state`. Memory evidence is option A
  (`oomerr`, never true while the counter does not exist) unless the record says
  `oom_rule: "failcnt"` (option B), so the owner's decision 10.4 is not pre-empted.
- **`stop_requested`** in `kill.cpp` (F3). **`ocijail features`**: the
  `io.5bsd.resources.rdom` annotation (version, client operations, `enforce` empty,
  `ignored`, `readback_version`, the host's `kernel_features`); the `rss.max` annotation
  stays. **`ocijail rdom check`**: key=value report, non-zero only if an enforced control
  needs a kernel bit the kernel lacks (never while `enforce` is empty).
- **CRI-O** (port revision 67): `rdom_features_freebsd.go` (parser and `features` probe
  of the new key; **no caller yet**, so no behaviour changes), `container_stopping.go`
  (`Container.Stopping()`, a read accessor of the flag `SetAsStopping` sets; no caller
  yet). The `oom` test guard is behaviour and stays with E5-3.
- **Worker boot/runtime check** (kubelet port revision 37): `kubelet-rdom-labels`,
  run by the rc script on every kubelet start: it reports (to the kubelet log) and
  prints a `--node-labels` argument only for a control the runtime says it enforces on a
  kernel whose `sysctl kern.rdom.features` has the bit and agrees with the runtime's own
  reading. With `enforce` empty it prints nothing, so the command line is unchanged.
  **Node-label scaffolding is withheld** when the bit is missing (tested).
- **Builder** (`build-ocijail-package.py`): `--rdom-include-root` (default the staged
  world include root): its `sys/rdom.h` must equal the source tree's or the build is
  refused as stale; only that one header is copied into a private include directory
  (no other staged header shadows the host's); the port records the hash of the header it
  used and the builder checks it; the shipped-binary scan (6 intro).

Deliberately not done in E5-0: creating a domain, any policy call from `create`/`update`,
removing any gate, calling the CRI-O probe or accessor, the CRI-O `oom` guard, writing the
record, the jail-less `state`/`delete` handling, node-label values other than "none yet".

### 15.3 Findings of the E5-0 work (answers to questions the design left open)

1. **The worker image is not a `build-bsd` target (7, unverified item 3 of rev 3).** The
   worker image is built by `Tools/5bsd-cloud/build-worker.py`, which consumes a
   `build-bsd` private worker stage and its system-packages provenance
   (`bsd-build.8`: "a fresh private worker stage ... receipt so worker-image builders can
   verify the exact staged files"); `build-bsd.c`, `bsd-build.sh` and the manual name no
   kubelet, ocijail or CRI-O. E5-0 changes no world, kernel, staging, signing, packaging
   or publication input (it adds files to ports only), so **no `usr.sbin/bsd-build`
   change is needed** and none is proposed (no patch file is needed in this design). The
   boot-check wording rule stands for the later slice that adds the guest boot check to the
   worker image gate: its `bsd_build_test` case, if any, is named "boot check". Plans and
   results of this slice report only the checks they performed (below); nothing here is a
   claim about bundle signing, verified boot or protection against a compromised root.
2. **CRI-O revision (decision 11) is settled for the port at revision 66/67.** The port
   pins `GH_TAGNAME=ae934645818a4fbdc23769d60a9cd5de0fe79c84` and the upstream checkout
   `/usr/obj/5BSD-kubernetes-upstream/cri-o` is at `ae934645818a4fbdc23769d60a9cd5de0fe79c84`:
   the checkout is the port's base commit, so the claims made from it (the `oom` file test,
   `SetAsStopping`, `StopContainer`) hold for the port's base. The port's patches were not
   re-read line by line for these functions; the Go tests of section 6 run on the patched
   tree.
3. **O7 (`process.oomScoreAdj`) decided: ocijail ignores it, and says so.** ocijail's
   source has no reference to `oomScoreAdj` (grep of the patched tree): it is silently
   ignored today. Rejecting a non-zero value would fail at least every infra container (CRI-O
   sets `PodInfraOOMAdj` on it, as O7's own row says; whether it sets one on other
   containers was not checked), and FreeBSD has no per-process OOM score.
   The ignore is now stated, not silent: `ocijail features` lists `process.oomScoreAdj`
   under `ignored` in the new annotation. (ocijail(8) does not exist in this port; the
   worker documentation page of E5-5 carries the sentence.)
4. **`kern.rdom.features` can be read by ocijail directly** (`sysctlbyname`), so the
   runtime reports the kernel's bits itself and the rc check compares them with the
   sysctl; this is the "runtime check" of 7 as implemented.
5. **The sweep's lock probe is conservative by construction**: `ocijail state`, `kill`,
   `update` and `delete` also hold the state lock, so a sweep that meets one skips the
   domain; it is reclaimed on a later pass. The probe, once it holds the lock, keeps it
   through the retire, so a create that starts afterwards waits instead of racing.

### 15.4 Still unverified, in one list (sections 9, 12, 13, 14 and this slice)

1. Whether conmon takes any `flock` on ocijail's state or removes the bundle `oom` file
   (not read in full); that `ocijail state` is called in the order the `oom` block assumes
   on this CRI-O (from the checkout, which is the port's base commit).
2. The kubelet fork `edf7be8` itself (only its port patches and upstream were read):
   resize decode, the event recorder at `applyPlatformSpecificContainerConfig`, G-K8, and
   the tail of upstream `convertContainerStatusResources`.
3. conmon's exit-file and signal reporting beyond `128 + WTERMSIG`.
4. E2N and E4a behaviour as built; the `mem_oomerr` counter does not exist (option B is
   the only shippable choice until it does); whether the E4a design takes one more
   `rdom_state` field (spare word or append, 3.5).
5. cadvisor `memory.available` on FreeBSD (G-EV); the uid-headroom measurement leaves no
   side effect beyond the retired domains it makes and removes; `kern.rdom.max_per_uid`
   accounting at free for pinned domains.
6. Quiet-host quantities: overshoot, nested-draw cost, fairness at many CPUs; whether
   `PodLevelResources` is enabled on the target control plane; node conformance subset
   location (`Tools/5bsd-cloud`) and contents.
7. That `ocijail kill` is the only path CRI-O's `StopContainer` uses to signal a
   container's main process (read in review 4 on the checkout; the port's patches were not
   re-read); kills made by other tools than CRI-O to the container's main process would
   also be recorded as stop requests.
8. That the fake matches the kernel beyond the scenarios of the conformance suite (it is
   the suite's job to widen as slices add calls); member/jail/charge states are set by
   test controls in the fake and are not produced by processes in the conformance run
   (the kernel's own `rdom_test`/`rdom_member_test` cover them).
9. **E5-0 evidence not obtained** is listed in the E5-0 report to the owner's reviewer
   (builds, runs and their verdicts), not here: this list is about the design's claims.

## 16. E5-3 implementation, review 1 fixes (2026-12-24)

Ports branch `k8s/e5-3-memory`, answering `reviews/e5-3-review-1.md` (NOT READY,
H1-H3, M1-M4, L1-L10). Code only: nothing built or run; no guest evidence for any
memory behaviour exists, so the honest claim stays "fail-closed when
`RDOM_CAP_MEMORY` is absent" until the owner's bit flip and the guest runs.

### 16.1 Decisions taken in the fix round

- **Option A counts both kernel counters.** The E4a kernel counts each
  `BUS_OOMERR` delivery to a process of the domain in exactly one of
  `mem_oomerr` (object owned by a domain containing the process) and
  `mem_oomerr_foreign` (object another domain owns: a shared object at the pod
  limit) (`kern_rdom.c` `rdom_mem_oomerr`). Both are this container's processes
  taking the signal, so option A's evidence is their saturating sum, read from
  the own domain only (3.5). A fresh container domain is the baseline 0; ocijail
  records no other baseline under option A. Consequence (review 2 L-4):
  `OOMKilled` means "a process of this container took a memory-refusal SIGBUS",
  not "this container reached its own limit": a fault on a shared object (for
  example a tmpfs file) owned by another pod's domain at that domain's limit is
  reported on the faulting container. The worker documentation says so.
- **H2 option (b): pod memory is applied.** The infra container's OCI
  `memory.limit` is the composed pod aggregate (C25), so the pod domain carries
  it; pod updates send it (or -1 to clear where memory is enforced). The kubelet
  sends the declared-all aggregate only where `KUBELET_FREEBSD_POD_MEMORY_LIMIT=1`
  (K12, set by `kubelet-rdom-labels --pod-memory`); a pod-level
  `spec.resources` memory limit is refused without it or without
  `PodLevelResources`.
- **K10.** The pods summary's `AvailableBytes` is the sum of the pods' own only
  when every pod reports one; CRI-O fills a pod's from the pod domain and a
  container's from its own domain, on both CRI stats paths.
- **RCTL path (O4/O5/C20).** ocijail refuses the `io.5bsd.resources.rss.max`
  annotation at create and no longer advertises it; delete still removes a
  pre-E5-3 container's recorded rule; CRI-O refuses a spec carrying it and a pod
  update of a pod that has it. Static invariant: ocijail
  `tests/rss-path-removed.sh`.
- **Mutation define.** `OCIJAIL_TEST_SKIP_RDOM_POLICY` skips both policy calls;
  guest-e51.sh section 6 is the memory enforcement check that must fail on that
  build.
- **C14** was already enforced on FreeBSD at create (`cgmgr_freebsd.go`); the
  test now pins it.

### 16.2 Named follow-ups (not in this round, with the reason)

- **C13 (NRI memory limit)**: NRI memory adjustments stay rejected (fail-closed);
  the NRI path needs the same pod/container transaction and its own tests.
- **critest revision 7 qualification**: `build-cri-tools-package.py` pins
  revision 6's exact source map and inventory; it must be re-pinned (prior69 plus
  the one FreeBSD OOM name) before critest evidence from revision 7. The
  difference catalogue must record the spec's refusal on a node without the bit.
- **Burner start handshake (review 1 L8)**: replacing the 15 s
  `--memory-delay-ms` with a FIFO handshake changes the binary, so it needs image
  r4 and a new registry pin; KP2 runs on the pinned r3, so it waits for the first
  combined run. The `/dev/shm` default goes with it.
- **The early-return wiring**: `UpdateContainerStatus` calls one tested function
  (`platformOOMKilled`) on both paths; the two call lines themselves are covered
  only by the guest OOM cases.
- **Guest evidence** (section 6.3 step 4, guest-e51.sh section 6, conformance
  S12): all need an E4a stage kernel with `RDOM_CAP_MEMORY`.
- **OOM negatives in a guest (review 2 L-3)**: not reported after a kubelet stop,
  after exit 0, or across a CRI-O restart (6.3 step 4 variants (c), (d) and the
  zero-exit case). The unit tables cover them; neither guest suite has them yet.
  They are on the E53_GREEN marker's list (the limits driver's prerequisite) and
  must be run before that marker is written.
- **Stats cost (review 2 L-5)**: both CRI stats paths spawn one `ocijail
  resources` per running container and one per pod on every poll, under the
  container's resource-update lock. Recorded with the performance items for the
  quiet-host measurement (no change before it is measured).

### 16.3 Review 2 fixes (2026-12-24)

- **M-A**: the mutation build skips the memory readback comparison too
  (`memory_limit_reads_back`), so its memory-limited containers run unlimited
  instead of failing create with EIO; `tests/rdom-mutation.cpp` (built with the
  define, against the fake) pins it; guest-e51.sh prints both MEM verdicts on
  every path.
- **M-B**: CRI-O's memory statistics report "not enforced" (RACCT) only when it
  is known: a cached successful probe that reports no memory limits and a spec
  without a limit. A probe error or an unresolved runtime withholds the
  numbers; a container whose spec carries a limit is enforced whatever a probe
  says.
- **L-1**: the limits driver's combined profile checks `kubelet-rdom-labels
  --pod-memory`, the kubelet's `KUBELET_FREEBSD_POD_MEMORY_LIMIT=1` and the pod
  domain's memory limit.

