# Review 1: Kubernetes E5-0 and E5-1 (ports branch k8s/e5-1, HEAD 1b988743c33)

Reviewer: independent, read-only. Scope: ports `k8s/e5-1` (7 commits on `k8s/e5-0` 3fa49606d1a,
on 819b31e2aa7), design `kubernetes-e5-runtime-enforcement.md` rev 5, `reviews/e5-design-review-4.md`
F1-F3. Evidence read: `/usr/obj/5BSD-e51-run-6/serial.log`, `/usr/obj/5BSD-e50-run-c1/serial.log`,
`/usr/obj/5BSD-e51-wrk/logs/*`, the extracted and patched ocijail tree under `wrk-real`, and
`/usr/src/sys/kern/kern_rdom.c` for kernel errnos. No worktree, /usr/src or guest was touched.

Paths below are under `/usr/obj/5BSD-ports-e51/sysutils/` unless stated. "Patch" is
`ocijail/files/patch-zzzz...zzz-rdom-e5-1` (line numbers are those of that patch file).

## Verdict: NOT READY

One high finding (a lifecycle hook silently removed) and three mediums that leave safety claims
unproven. The kernel-facing design is sound and most of the requested checks pass; the fixes are small.

## High

### H1. `ocijail delete` no longer runs the OCI `poststop` hooks (patch lines 310-350, `ocijail/delete.cpp`)

The patch hunk at line 314 removes `hook::run_hooks(app_, state["config"]["hooks"], "poststop", state);`
and the replacement block does not call it. In the built tree (`wrk-real/.../ocijail/delete.cpp`)
`grep poststop` finds nothing, while `delete.cpp.orig:107` has the call. The new comment ("the hooks
have run and must not run again on a retry") is therefore false for the normal delete path: the
`poststop` calls that remain are only in `create.cpp` (failure path). Any container with a `poststop`
hook (cleanup, network teardown, CNI-style hooks) now silently skips it on every delete. No test pins
poststop on delete (the guest suite has no hook case; `grep poststop tests/` is empty), so nothing
caught it. This is a behaviour change outside E5-1's scope and violates the project's "pin today's
behaviour" rule.

Fix: restore the call at its original position (after unmount, before the rdom block, with the same
failure semantics as before), and add a guest or unit pin: a bundle with a `poststop` hook that writes
a file; delete; the file exists. Prove it red on the current patch.

## Medium

### M1. The sweep, the intent/crash window and the create-failure paths have no end-to-end proof on the real kernel; CRI-O now calls the sweep at every start

- CRI-O runs `ocijail rdom sweep` at start whenever the runtime enforces cpu.quota
  (`cri-o/files/patch-~~~~~~rdom-e5-1-sweep`, `patch-server_rdom_sweep.go`, `patch-internal_oci_rdom_sweep_freebsd.go:37`).
  A wrong verdict retires a live pod's domain, and a retired domain refuses new members (ESTALE at
  attach), so the stakes are the pod's exec and restart.
- The only real-kernel sweep run is E5-0 `run-c1` (`E50_SWEEP1/2`). It used domains seeded by
  `rdom-conformance seed` and hand-written `state.json` files. The "container has a jail" case
  (`cccc...`) is a fabricated record with members=0 prisons=0 (`E50_TREE_FINAL`), so the protection
  by `members`/`prisons` of a real jail bound by ocijail was never observed. E5-1's guest suite
  (`tests/guest-e51.sh`) never invokes `sweep`.
- Design 3.4 (and the E5-1 test plan) promises a compile-time fault point between RDOM_OPEN and
  jail create (`OCIJAIL_TEST_RDOM_FAULT_POINT`) with two tests (sweep leaves a create in progress;
  kill at that point, then sweep reclaims and removes the state). The name exists only in the
  shipped-binary scan list (`pipeline-ocijail.sh:43`); there is no such code (`grep FAULT_POINT` finds
  only the scan and a comment). The paths it was to prove are new in E5-1 and untested on the real
  kernel: intent record then crash, `state` reporting "create failed" (`state.cpp`, `create_failed`),
  `delete` of a jail-less state (`jail_less`, `delete.cpp`), and retire after a failed `jail::create`
  (`create.cpp` `retire_domain`/`cleanup_setup`).
- Static reading of the sweep rules (`rdom_runtime.cpp:498-640` in the source tree, state_probe at
  `:425-495`) found them correct: F1 reuses the existing `state.lock` with explicit `LOCK_NB` and no
  `O_CREAT`, a busy lock is "skip, never wait", a jailed state is left, `members/prisons/children`
  are re-read from the live domain before retire, F2 (pod needs `children == 0`, dry-run accounts
  for would-retire) holds, and even with a wrong `--root` (all states absent) a live container is
  protected by `prisons != 0`. So the risk is untested glue, not a visible rule bug.

Required before ready: add the fault point as the design says (test define only, in the scan) and one
guest case each for: sweep during a paused create leaves the domain; kill at the pause then sweep
retires it and removes the state; `state` and `delete` on the resulting jail-less state; sweep with a
live pod (real jails, real members) leaves everything. Or record in the design and the slice report
that these are deferred and why, and keep the CRI-O start sweep off until they run.

### M2. `ocijail update` placement rollback can be a no-op that reports "CPU quota restored" (patch lines 232-256, `ocijail/update.cpp`)

On a failed `cpuset_setaffinity` after a successful bandwidth change, the rollback rebuilds a
`cpu_request` from `bandwidth_before` (the saved JSON record). `cpu_record_fields`
(`rdom_apply.cpp:127`) writes `quota_us`/`period_us` only when the create request carried them. A
container created with a `cpu` section that has no `quota` (or none at all) has a record without
`quota_us`; `back` is then empty (or period-only), `update_cpu(... back ...)` returns 0 immediately
(`rdom_apply.cpp:254`, `req.empty()`), the code sets `u == 0`, restores the JSON and throws
"(CPU quota restored)" while the kernel still holds the new quota. The same applies to a period-only
back request: the quota is not restored. Fix: take the rollback values from the live `domain_info`
`before` that `update_cpu` already read (return it, or restore inside `update_cpu`), not from the
record. The whole placement-failure branch has no test of any kind (no unit seam in `update.cpp`, none
in the guest); add one (an update with a cpus string the jail cannot take, quota restored and checked
by readback).

Related, smaller: `update_cpu` readback-mismatch rollback is tested only against the fake
(`test_update_verifies_the_readback`); fine, but the fake is validated against the kernel only by the
S10 scenarios, which do not include a tampered readback.

### M3. Test validity: some mutations were killed for the wrong reason, some pins pass on the mutation, coverage of the glue is thin

- **K1 (shares not neutral) is killed by the mutation's own nil dereference.** The mutation replaces
  the neutral shares with `cm.MilliCPUToShares(cpuRequest.MilliValue())`; `cpuRequest` is nil for
  "no resources", so `mut-K1-shares-not-neutral.log` shows `panic: nil pointer dereference` at
  `kuberuntime_cpu_freebsd.go:46`, aborting the package before
  `TestFreeBSDE51SharesAlwaysNeutralAndLimitIsQuota` ever ran. The log therefore proves nothing about
  that test. Re-run with a nil-safe mutation (for example a fixed non-2 value).
- The other Go mutations are killed by the right tests: C1 (three tests), C2 (`Test5BSDRDOMCapsMatrix`
  "kernel lacks the bit"), C3 (the once/cache test), C4, C5, K2 (`SandboxCarriesNeutralCPU`), K3, K4
  (`EventOncePerPod`), K5. Gaps: no mutation for "failures not cached" (C3 removes the whole cache;
  a variant that stores `RDOMCaps{}` on error survives only if the test's second half is weak, so
  add it), none for the sweep argument builder, the neutral `shares==0` acceptance, or the resize
  refusal on `UpdatePodResources`.
- **Guest `E51_*_CTR_RATE` is vacuous.** It asserts `charged <= 0.75` only; under the mutation build it
  reads 0.000 and passes (`E51_MUT_CTR_RATE=PASS`). Enforcement in the pod case is carried only by
  `CTR_LIMITED` (readback) and the `Q_*` single-container rate checks. Add a lower bound or a busy
  upper bound (guest busy with the limited sibling stopped).
- `E51_MUTATION_PROOF` greps one line (`MUT_Q_RATE_ENFORCED=FAIL`) plus the REAL pass. It cannot tell
  a right-reason failure from any other, though the MUT log shows the right reason (charged 0.000,
  busy 4.000). Acceptable, but say so; also the mutation only stubs `apply_quota`: the update
  rollback restore and `clear_cpu` bypass it (by design), so they are unmutated.
- No mutation of the ocijail unit tests (`rdom-apply.cpp`, `rdom-runtime.cpp`) was run: unit
  conversion, readback mismatch, intent/retire ordering, key_fits are pinned only by their own
  passing run.
- Nothing weakened that I could find. The kubelet intent test flips (`cpu_intent_freebsd_test.go`:
  requests and limits now admitted; resize message changed to "in-place resource resize is
  unsupported") follow the design, and are backed by new tests (`TestFreeBSDE51SplitIntentChecks`,
  `...NoResizeLoopForAnyQoSClass`). The removal of the old per-quantity resize rejection
  (`kuberuntime_container_freebsd.go`) is replaced by an unconditional refusal of any resize action,
  which is stricter (memory resize is now refused too); tested by K3.

### M4. No CRI-O to ocijail to kernel path was run; the OCI shape CRI-O emits is assumed

The guest suite drives `ocijail` directly with hand-written bundles (`mkbundle`:
`"cpu":{"shares":2,"quota":50000,"period":100000}`). Neither CRI-O nor kubelet ran in a guest. In
particular: kubelet sends `CpuQuota=0` for an unlimited container (test table: best-effort gives
quota 0, period 100000) and `quota 0, period 0` for the sandbox (`neutralizeSandboxCPU`). With the
capability on, ocijail create REJECTS `cpu.quota` 0 ("not valid, use -1", `update_resources.h`
`parse_cpu_bandwidth_key`, creating), so correctness depends on CRI-O omitting a zero quota (or
mapping it) when it writes the OCI spec; the pod sandbox path normalises through `freeBSDPodCPU`
(patch-zzzzzzzzzz-cpu-parent), the container path was not traced here. Pre-E5-1 ocijail also rejected
quota 0, so existing pods prove the omission, but no E5-1 evidence covers the new accepting path
(shares neutral, quota -1, period 100000 for every container). Request: one guest run, or at minimum a
unit test, of the exact OCI JSON CRI-O generates for kubelet's unlimited and limited containers and for
the infra container, fed to `parse_create_resources` with the capability on.

## Low

- L1. **Linux build stubs unverified.** `rdom_caps_other.go`, `resource_update_other.go`,
  `platform_guards_linux.go` look right by reading (every symbol the untagged `server/rdom_caps.go`
  and `server/rdom_sweep.go` call is defined for both platforms), but no `GOOS=linux go vet/build`
  appears in any log, and `gofmt` was never run (`logs/gofmt.err`: "gofmt: command not found"). Run
  both.
- L2. **Legacy-pod fallback only tolerates ESTALE** (`create.cpp` patch line 133). The kernel answers
  ESTALE for a missing pod key with an expected id (`kern_rdom.c:758-766`), so the pod-predates case is
  right. But a `pod_id` of 0 (jail without `rdom_id`, `create.cpp` patch lines 118-122) gives EINVAL
  from `create_domain` (`rdom_apply.cpp:159`) and fails an unlimited container. I could not confirm
  what `rdom_prison_id` returns for a jail with only the default domain. Pin it with a conformance
  scenario ("container under a pod whose infra jail has no domain").
- L3. `create_domain` ignores the result of the retire it does after a failed quota apply
  (`rdom_apply.cpp:188`); a failure leaves an orphan for the sweep. Documented as the fallback; log it.
- L4. A record's boot id is stored but never compared with the current boot
  (`open_record_domain`); a stale record from a previous boot resolves by key path and id. Practically
  harmless (ids and container names do not recur), but design 3.4 says an old boot id is "already
  gone": implement or amend.
- L5. At the ocijail level a finite quota on an infra container (pod key) is applied to the pod domain;
  only CRI-O's gate (`TestFreeBSDPodQuotaStaysRejectedInE51`) and the kernel's nested refusal (EBUSY)
  stop it. The header claim "the pod domain is never limited here" (`rdom_apply.h:58`) is true only
  through CRI-O. Either reject it in ocijail (design: nested stays rejected) or reword.
- L6. Leak test is 10 create/delete cycles checking `kern.rdom.count` only (`LEAK_CYCLES`); design 3.4
  asks for 100 cycles plus the headroom measurement in separate pinned/unpinned phases. State it as
  deferred. A domain is now made for every container on a kernel with the bit
  (`create.cpp` `want_domain`), so `max_per_uid` 1024 becomes the node's container ceiling; not
  measured (design decision 9 says measure first).
- L7. Guest rate bands are wide: busy in [0.2, 1.0] for quota 0.5 (observed 0.631, 26 percent above,
  at host load 38-42 under TCG), charged in [0.2, 0.75], raised quota busy in [1.4, 2.6]. They kill the
  mutation (busy 4.0) but would not catch a 2x over-allowance or a 2.5x under-allowance. Tighten
  after a quiet-host (bhyve) run; do not claim rate accuracy from this run.
- L8. A failing CRI-O capability probe is not cached by design (correct per the brief) but runs
  `ocijail features` (10 s timeout) and logs a warning on every create and update; a hung runtime adds
  10 s to each. Consider a short negative cache with expiry, or document it.
- L9. `gofmt`/`go vet` aside, `SweepRDOM` is exercised only through `rdomSweepArgs`
  (`TestRDOMSweepArgs`); the exec and timeout path (60 s) are unrun.
- L10. `shares == 0` is newly accepted as neutral under the capability (`neutral_shares`); previously
  only 2. Intended (kubelet never sends 0 after E5-1) but untested in the guest.

## Checks requested, with results

| Check | Result |
|---|---|
| Intent record before kernel calls | Yes. State saved with `phase:intent` (create.cpp patch 126-128) before `create_domain`; `open_root` and `rdom_id` reads precede it and change nothing. |
| Retire on failure | Yes for create paths that reach `cleanup_setup` (`retire_domain` after `owned_jail->remove()`); `create_domain` retires its own domain on a quota failure (result ignored, L3). Untested on the real kernel (M1). |
| Readback verification, rollback on update mismatch | `update_cpu` compares both fields after `info`, restores previous values, reports both; tested on the fake; real mismatch not producible. Placement-failure rollback is flawed (M2). |
| Units us to ns, clamps | `quota_us_to_ns`/`period_us_to_ns` exact x1000, clamp at `RDOM_CPU_QUOTA_MAX`, bounds 1000 and 1000..1e6; kernel conformance (S10) shows 50000us to 50000000ns, 999 refused, huge clamped. OK. Record keeps requested value, not the clamped one; fine. |
| 64-byte keys | `key_fits` (1..RDOM_KEY_MAX, no `/` or NUL); longer pod or container name starts without a domain and without a quota; finite quota refused with a clear message (patch 85-96). Covered by `test_key_fits` only (d5c5f6e178b): the create.cpp branch has no test. A container id over 64 bytes inside a pod inherits the pod domain: unlimited, uncharged separately, no record: acceptable and logged. |
| `state.lock` and LOCK_NB | Probe uses the existing lock, `LOCK_EX|LOCK_NB`, no `O_CREAT`, `O_NOFOLLOW`, regular-file check, takes `.ocijail-state.lock` blocking only briefly. Correct (F1). |
| Sweep `--keep` | `--keep` repeated, `expected(-1)`; keep applies to pod domains only; containers judged by lock/state/members. A pod not in keep is still protected by its infra jail state and by `children`/`prisons`. Correct, not exercised live (M1). |
| Pod identity | `jail_get rdom_id` of the infra jail passed as `expected_id`; ESTALE if the key names another domain (S10: "another domain's identity -> ESTALE", unissued id -> EINVAL). OK; L2 for id 0. |
| Gate removed only for CPU quota when `RDOM_CAP_CPU_BANDWIDTH` present | Yes in both layers. CRI-O: `validateFreeBSDCPUBandwidth` (`resource_cpu_freebsd.go`) is the only rule that changed; memory, hugepages, cpuset, pids, shares above 2, NRI quota (`nri_adjustment`) remain; pod quota rejected (`freeBSDPodCPU`). ocijail: `caps.cpu_quota` gates only `quota`, `period`, neutral `shares`; `realtime*`, `idle`, `burst`, `memory`, `mems`, other sections rejected (`test_the_other_gates_stay`; guest `burst`, `shares:1024`, memory update refused). Kernel without the bit: `caps_for_features` false, `features` lists no enforce, CRI-O `capsFromRDOMFeatures` false, E5-0 behaviour. |
| CRI-O capability probing | Per path, once, success cached, failure not cached and reports no capability, unknown or empty handler is no capability, `present` false (old runtime) cached as none. Unit tests plus C2 and C3 mutations. See L8. |
| Start-time sweep correctness | Rules read correct (M1). Runs after `restore`, before the server binds; failures only logged; 60 s bound. Cannot retire a live pod's domain by rule (jail state, lock, `prisons`, `children`); live proof missing. |
| kubelet shares=2 / neutral sandbox | `CpuShares = cm.MinShares` always; sandbox neutral triple 2/0/0; pinned by tests; K2 and K5 kill, K1 does not (M3). |
| Resize refusal | Any resize action refused, including `UpdatePodResources`; K3 kills. |
| Event dedupe | One Normal Event per pod UID, set capped at 4096 and cleared; K4 kills. Event is sent after the overhead check passes, once. |
| `d5c5f6e178b` | Correct as read. Covered only by `test_key_fits`; see key-fit row. |
| Unproven claims | M1, M4, L6, L7, and any claim that CRI-O/kubelet integration works: not run. "Node-label advertising" (`kubelet-rdom-labels.sh`) is unchanged from E5-0 and untested with `enforce=cpu.quota`. |

## Run 2 killed by SIGINT

`/usr/obj/5BSD-e51-run-2/qemu.log` reads "qemu-system-x86_64: terminating on signal 2 from pid 14195
(sh)", with `qemu_exit=0 forced=0 guest_poweroff=0` and VM_NOT_CLEAN. That is a host-side signal sent
by a shell process, so it is not the guest or `ocijail` (nothing in a guest can signal the host's
QEMU; the guest never ran past `PHASE_DUMP_BEGIN step=baseline`, before the E5-1 script). The harness
paths I read do not send SIGINT to qemu: `vm-provider.sh:1595` uses `kill "$qpid"` (SIGTERM),
`vm-monitor.py:350` uses SIGTERM, `fair-slot.sh` only traps INT/TERM/HUP and kills its own waiter with
the default signal, and `run-heavy-build.py` has no signal use. The most likely source is an
interrupt delivered to the foreground process group of an interactive or tool-launched shell (`Ctrl-C`
or a tool timeout) whose group included the `sh run-guest-e51.sh` and its child QEMU, since
`drive-e51.sh` runs them as ordinary children. pid 14195 is gone and no audit trail was available, so
this is inference. Mitigation: launch guest runs with `setsid`/detached from the controlling terminal
(the run that passed, run 6, evidently was), and record the signal sender's pid and command in
vm-provider's QEMU exit report.

## What was verified OK

- Evidence is the shipped code: the staged `ocijail` source in `wrk-real` is byte-identical to the
  branch files (`rdom_apply.*`, `rdom_runtime.cpp`, `rdom_client.cpp`, `rdom_cmd.cpp`), and the guest
  script in `guest-extra-dir` equals `tests/guest-e51.sh` at HEAD. Run 6: VM_CLEAN, 32/32 rdom kyua
  tests, conformance 147 lines identical fake vs `/dev/rdom`, `E51_REAL_VERDICT=PASS` (no FAIL lines),
  `E51_MUT_VERDICT=FAIL failed=15`, `E51_MUTATION_PROOF=PASS`; shipped binary scan clean of the test
  strings, mutation binary marked.
- Enforcement is measured independently of rdom accounting: the guest's own `kern.cp_time` (not the
  domain's `usage_ns`), with 4 spinners at quota 0.5 reading about 0.63 CPUs and 4.0 unthrottled, and
  a neighbour in the same pod not throttled.
- F1, F2, F3 of design review 4 are implemented as specified (state lock probe, children rule with
  dry-run accounting, `record_stop_if_delivered`).
- Kernel errno facts used by the client match `kern_rdom.c` (ESTALE for a missing key with an
  expected id, EINVAL for an unissued id, ENOENT only without one).

## Required to reach READY

1. H1: restore the `poststop` hook in `delete.cpp` and pin it (red on the current patch).
2. M2: fix the placement-failure rollback to use live values; test it.
3. M1: add the fault point and the real-kernel sweep, crash-window and jail-less state/delete cases,
   or defer them explicitly and keep the CRI-O start sweep disabled until they run.
4. M3: re-run K1 with a nil-safe mutation; make `CTR_RATE` non-vacuous; add the cache-failure mutation.
5. M4: show the exact CRI-O-generated OCI resources parse with the capability on (unit test or one run).
6. Run `GOOS=linux go vet`/build of the CRI-O and kubelet patches and `gofmt` (L1).

The Lows may be recorded as follow-ups.
