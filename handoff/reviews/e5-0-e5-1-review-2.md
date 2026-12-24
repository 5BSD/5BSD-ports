# Review 2: Kubernetes E5-0 and E5-1 (ports branch k8s/e5-1, HEAD a155c5fae6d)

Reviewer: independent, read-only. Scope: `k8s/e5-1` (a155c5fae6d) on `k8s/e5-0`
(3fa49606d1a on 819b31e2aa7), against `k8s/worker-builders`. Read: the ocijail patch
`sysutils/ocijail/files/patch-zzz...-rdom-e5-1`, `files/rdom/*`, `files/tests/guest-e51.sh`,
`files/tests/rdom-apply.cpp`, the CRI-O patches and tests, the guest logs of runs 8, 9, 10 and 11
(`/usr/obj/5BSD-e51-run-N/serial.log`), the Go mutation logs
(`/usr/obj/5BSD-e51-wrk/logs/go2-*`), and the extracted ocijail tree
(`wrk-real/.../ocijail/create.cpp`). Nothing was modified, no guest was launched, nothing was pushed.
Paths are under `/usr/obj/5BSD-ports-e51/sysutils/` unless stated; "patch" means
`ocijail/files/patch-zzzz...zzz-rdom-e5-1` and "tree" means the built ocijail source under `wrk-real`.

## Verdict: READY WITH CONDITIONS

Review 1's findings are closed: H1, M2, C8 and the listed lows are fixed as described below, with
real-kernel evidence in run 11. Fail-closed gating is sound. What remains is one crash window the new
`jail_less` logic mishandles (M1), a retire failure that leaks a domain with no later sweep (M2),
poststop hooks on a create that never started (M3), evidence taken on the wrong kernel with one flaky
pass (M4, M5), and a few vacuous or unbounded test steps (lows). None of them is a quota that can be
silently dropped.

Conditions before READY:

1. M1: `delete` of a jail-less state must still look the jail up by name (or the jid must be recorded before
   it can matter). Add the crash-after-`jail::create` case to the guest suite.
2. M2: a failed retire on delete must not discard the only record of the domain (keep the state with a
   retire-pending flag, or sweep from somewhere that runs more than once per CRI-O start).
3. M3: do not run `poststop` hooks for a jail-less state.
4. M4: one complete REAL run on a kernel with `kern.rdom.features` exactly 1 (dev E2), and a recorded
   policy for the rate gates on a loaded host (M5).

## Review 1 findings: does the fix close it?

| Finding | Closed? | Evidence and caveat |
|---|---|---|
| H1 poststop on delete | Yes | `delete.cpp` hunk restores `hook::run_hooks(..."poststop"...)` after the unmounts and before the domain block (patch lines 114-118; tree `delete.cpp:119`). Guest `E51_REAL_H1_POSTSTOP_HOOK_RUNS=PASS` (runs 8, 9, 11) writes a file from the hook. No red run against the pre-fix binary is recorded, so "pinned" is by construction only. New problem it exposes: M3. |
| M1 crash windows | Mostly | The fault point exists (`rdom_apply.cpp:408-428`, `create.cpp` patch 147-149), is compiled only with `OCIJAIL_TEST_RDOM_FAULT_POINT`, and is in the shipped-binary scan (`build-ocijail-package.py:75`). Run 11 passes all eight `M1_*` cases. Not covered: the window after `jail::create` and before `state.save()` (M1 below). |
| M2 rollback with no quota | Yes | `update_cpu` fills a `cpu_snapshot` from the kernel's `domain_info` before the change; `restore_cpu` restores from it, verifies by readback, and only then restores the record (`rdom_apply.cpp:268-290, 369-409`). Unit test `test_restore_uses_the_live_values` covers three record shapes. Guest `M2_PLACEMENT_FAILURE_RESTORES_noquota` and `_quota` pass on the real kernel with `cpus:"100"`. One residue: the "remembered period" of a domain created unlimited is whatever the failed update set (not restored); harmless. |
| C8 OCI JSON Go pin never ran | Yes | `TestFreeBSDOCICPUSection` is a plain `func Test`, run by `do-test-oci-json`, and the log shows all three subtests PASS (`go2-base-crio.log`). Mutation C8 (zero quota not mapped) fails the "kubelet unlimited container" subtest. See L-Go for what the mutations do not cover. |
| L2 pod_id 0 | Open | `create.cpp` still leaves `pod_id = 0` when `rdom_id()` is absent, and `create_domain` answers EINVAL for it (`rdom_apply.cpp:159-163`), which is not ESTALE, so the legacy fallback does not apply. Still unpinned by any scenario. |
| L7 rate bands | Not tightened, not widened | See M5: `git diff 1b988743c33..HEAD` of `guest-e51.sh` changes exactly one band line (adds the lower bound 0.2 to `CTR_RATE`). |
| L8 negative-probe cost | Open, recorded | 10 s probe per create when the runtime hangs. |
| L9 sweep exec path unrun | Partly | `ocijail rdom sweep` now runs in the guest; CRI-O's `SweepRDOM` exec and timeout are still unrun. |
| L10 shares 0 neutral | Closed in unit test | `test_the_oci_cpu_sections_crio_generates` checks `"shares":0`. |
| L1 vet/gofmt | Closed | `go2-vet-crio.log`: only pre-existing diagnostics (`container_events.go:66`, copy-lock) on both GOOS; `GOFMT_DONE` with no files listed. |
| L4 boot id | Closed | `open_record_domain` compares both halves and answers ESTALE; unit test checks each half alone. |

## High

None.

## Medium

### M1. A crash after `jail::create` and before `state.save()` is treated as "create failed, no jail"; `delete` then leaves the jail behind

`create.cpp` (tree 598-617, patch 160-163): `owned_jail = jail::create(jconf);` then
`state["jid"] = ...; state.save();`. The intent record was saved earlier and there is no save between.
A creator killed in that gap (OOM kill, SIGKILL from a supervisor, power loss) leaves: a live persistent
jail named `<id>`, a ready-phase domain bound to it, and a state with `rdom` and no `jid`.

- `state` (patch `state.cpp` hunk) sees `has_record && !state_has_jail && status == "created"`, sets
  `stopped` and `create_failed`, and answers success.
- `delete` computes `jail_less` the same way and skips `checked_container_jail` (patch 288-299), so
  `target` stays empty and the jail is never removed. It then retires the domain (the retire works with a live
  member) and removes the state. The jail, with no process in it yet, stays; its name blocks every later
  create of the same id, and `children.max` of the parent was already raised.
- The sweep is safe here (`prisons != 0` protects the domain, `rdom_runtime.cpp:497-503`); the problem is
  `delete`, which the design treats as the authoritative cleanup.

Not tested: the M1 guest cases kill at the fault point, which is before `jail::create`, so this window is not
reachable by them.

Fix: in the `jail_less` branch of `delete.cpp`, still try `jail::find(id)` (and the parent-qualified name) and,
if a jail of that exact name exists, remove it as the non-jail-less path does (identity check by name only,
since no jid was saved). Or write the jid first: not possible, so use the lookup. Add a guest case: a second
fault point (`OCIJAIL_TEST_RDOM_FAULT_POINT` value or a second define) between `jail::create` and the save,
kill there, `state`, `delete`, assert `jls` shows no jail and `kern.rdom.count` is back.

### M2. A failed retire on delete discards the state, so the domain is orphaned until the next CRI-O start

`delete.cpp` patch 125-157: any retire failure is logged ("left for the sweep"), then
`state.remove_all()` runs. `retire_record_domain` returns non-zero for anything but ENOENT/ESTALE (EINTR,
ENOMEM, EPERM after a privilege change, `/dev/rdom` open failure at lines 148-151). The domain then has no
state file, which is "an orphan by rule", but the only sweep is `sweepRDOMDomains` at CRI-O start
(`server/server.go` hunk; `grep` finds no other caller). The comment in the patch says "the sweep (CRI-O
start, container GC)": there is no container-GC sweep. On a long-lived worker each such failure is one live
domain; `kern.rdom.max_per_uid` is 1024 and `max_per_prison` 256 (run 11 sysctls), after which every create
fails with EDQUOT (`describe_error`).

The reason given for not failing the delete is that poststop hooks would run twice on a retry. That is
solvable: set a `poststop_done` flag in the state before the domain block and skip the hooks when it is set.

Fix: on a retire failure other than ENOENT/ESTALE return an error and keep the state (with `poststop_done`),
so CRI-O's delete retry (and its GC) retries the retire; or have CRI-O run the sweep on a timer. Correct the
comment either way. Add a unit test with a fake device whose retire fails once.

### M3. `delete` of a jail-less state runs `poststop` hooks for a container whose create never reached its hooks

`create.cpp:517-526, 671` is explicit: "Step2 failures roll back setup without poststop"; `poststop_on_failure`
becomes true only after the child is forked, so the create's own failure paths never run poststop before the
`prestart`/`createRuntime` hooks. The new `jail_less` delete path falls through to the unconditional
`hook::run_hooks(... "poststop" ...)` (patch 117-119). For a create that died at the fault point (or in the M1
window), poststop hooks (CNI-style teardown, cleanup) run for a network or mount that was never set up. The
guest case `M1_DELETE_OF_JAILLESS_STATE` has no hook, so it cannot see this.

Fix: skip poststop when `jail_less` (the state has no `pid` and no `jid`). Add a guest or unit case with a
poststop hook that writes a file, killed-at-pause create, delete: the file must not exist.

### M4. Final guest evidence is from a different kernel than the one E5-1 targets, and the last pass is one of two completed runs

- Run 11 prints `kern.rdom.features: 9` (bits 0x1 and 0x8, RDOM_CAP_CPU_NESTED); run 10's kernel string is
  `kern/rdom-e2n-n288604-6393fa741586`, and the README says the guest kernel is the "E2N stage ... a superset of
  dev E2". The gate is `RDOM_CAP_CPU_BANDWIDTH` (0x1) alone, so dev E2 (features 1) is a supported target, and
  there the kernel enforces one quota per chain (EBUSY otherwise). The S10 lines for that behaviour are now
  printed only without the nested bit (`rdom-conformance.cpp` diff), so on the evidence kernel they are not run
  at all, and the suite's pod+container case (limited child under an unlimited pod) was never run on a
  features=1 kernel in the final configuration. The earlier note "conformance 147 lines identical" is now "142
  lines" on a different transcript.
- Run 10 was killed (`qemu.log`: "terminating on signal 2 from pid 74090 (sh)", no `E51_` lines). Run 8 failed 4
  (handshake, fixed); run 9 failed 2 (rate bands, below); run 11 passed. So after the handshake fix, 1 of 2
  completed REAL runs passed. That is not a pass rate; it is a flaky gate (M5).

Fix: one full REAL plus MUT run on a features=1 kernel (dev E2), and record the run list including aborted
runs next to the verdict.

### M5. Rate bands: not widened, but loose, and run 9 shows an unexplained gap between charged and busy

Verified from the diff: between 1b988743c33 and HEAD the only band change is `CTR_RATE` gaining the lower
bound 0.2 (a tightening); no upper bound was raised. The bands themselves are `Q_RATE_ENFORCED` busy in
[0.2, 1.0] for quota 0.5 (2x over, 0.4x under), `Q_CHARGED` [0.2, 0.75], `U_RATE_RAISED` busy in [1.4, 2.6]
for quota 2.0, `CTR_RATE` charged [0.2, 0.75]. They separate "enforced" (about 0.6) from "not enforced" (4.0)
with a wide margin, which is what the mutation twin needs. They do not establish accuracy.

Run 9 (host load 20-47, TCG) is informative and unexplained:

- quota 0.5: charged 0.673, guest busy 1.011 (fails at 1.0 by 0.011)
- quota 2.0: charged 1.395, guest busy 2.963 (fails above 2.6)

Charged is the kernel's own accounting for the domain; busy is `kern.cp_time`. The gap (0.34 and 1.57 CPUs) is
either work outside the domain (the measuring `sh`/`awk`/`sysctl` and `ocijail resources` calls under a
starved guest) or the kernel charging less than it lets run. The run 9 note attributes it to host load; no
measurement separates the two, and `usage` is read twice per window with `date +%s` granularity (up to 10% error
on a 20 s window). Run 11: 0.570/0.502 and 2.057/2.005 are tight; run 8: 0.611/0.481 and 2.287/1.947.

Fix: do not claim rate accuracy from this suite. Record the candidate causes and run the same suite on a quiet
bhyve host; until then make the gate fail only on the property it proves (busy of the limited container below a
fraction of the unlimited run in the same guest, e.g. below 0.5 of NCPU-unthrottled) rather than absolute
numbers, or add a bounded retry that reports the first failure. A reported pass that needed a re-run should
say so.

## Low

### L-Sweep. `SWEEP_LIVE_POD_KEPT` and `M1_SWEEP_LEAVES_CREATE_IN_PROGRESS` can pass without the sweep doing its job; `--keep` is not exercised live

`guest-e51.sh` runs `ocijail rdom sweep` with no exit-status check and asserts only "domain count unchanged"
(plus no `"retired"` string, or the state directory exists). A sweep that exited early (bad argument, device
open failure) leaves the tree untouched and passes. In run 11 the sweep is shown to work by the crash cases in
the same run, so there is no present false pass, but the live-pod case does not assert that the pod and
containers were judged "skipped: container has a jail" nor that the sweep returned 0. `--keep <pod>` (what CRI-O
actually passes) is not used in any guest case, so the one argument that distinguishes the CRI-O invocation is
only unit-tested (`TestRDOMSweepArgs`, mutation C7).

Fix: assert exit 0 and that the report contains the expected `skipped` reasons for the pod and both
containers; add a second sweep with `--keep $POD` and with a deliberately wrong keep list.

### L-Handshake. The bounded fault-point handshake has one unbounded step

`guest-e51.sh`: `timeout 60 dd bs=1 count=1 of=/dev/null 2>/dev/null < "$DB/fault.$F.reached"`. The `<` is
applied by the shell to the `timeout` command before it runs, so the blocking `open(O_RDONLY)` of the fifo is not
under the 60 s bound. It blocks only if the writer never opens, which cannot happen once `wait_fifo` sees the fifo
(ocijail makes it just before opening for write) unless the creator dies in that instant; the effect is a hang up
to the run deadline instead of a FAIL. The `go` write is correctly inside `timeout sh -c`. The cases cannot pass
vacuously: each branch requires the fifo to appear and the post-state to match (domain count, state content,
directory presence), and a fault point never reached is a FAIL.

Fix: `timeout 60 sh -c 'dd bs=1 count=1 of=/dev/null 2>/dev/null < "$1"' sh "$DB/fault..."`.

### L-Mutation. The mutation twin is real; `CTR_RATE` fails for a proxy reason

`OCIJAIL_TEST_SKIP_RDOM_POLICY` replaces the body of `apply_quota`, the single place a finite quota reaches the
kernel (`rdom_apply.cpp:62-70`), with a message and `return 0`; every validation, the domain, the state and the
readback code still run. The MUT log confirms the right reasons: readback shows `quota_us:-1`, busy 4.000,
`nr_throttled=0`. The shipped-binary scan forbids the strings. `E51_MUT_VERDICT=FAIL failed=16` with the right
lines failing. Two caveats:

- `CTR_RATE` fails in the MUT run because charged is 0.000 (an unlimited domain is not accounted), not because a
  throttle is missing. A build that sets the quota but fails to throttle would charge above 0.75 and fail the other
  way; the check is a fair proxy but depends on the kernel not charging unlimited domains. `Q_RATE_ENFORCED`
  (guest busy 4.0 versus 0.6) is the only independent enforcement signal. The `E51_MUTATION_PROOF` line greps
  `Q_RATE_ENFORCED=FAIL` only, which is the right line, but it should also require `CTR_LIMITED=FAIL`
  (kernel readback) so a measurement-only failure cannot satisfy it.
- `restore_cpu` and `clear_cpu` call the client directly (by design) and are not mutated; the M2 guest cases run
  against the real build only.

### L-Go. The OCI CPU Go pin: exact JSON, but only the unlimited row is killed by a mutation

`TestFreeBSDOCICPUSection` compares the marshalled `Config.Linux.Resources.CPU` with an exact map for unlimited
(`quota -1`), limited (`quota 20000`, `period 100000`, `shares 2`) and infra (`quota -1`, `period 100000`) via
`SpecSetLinuxContainerResources`. It would catch an added or dropped field (DeepEqual on the full JSON object).
Mutation results (logs `go2-mut-*`): C1 (3 tests), C2 (`Test5BSDRDOMCapsMatrix`), C3 and C6
(`...ProbesOnceAndDoesNotCacheFailure`), C4, C5, C7 (`TestRDOMSweepArgs`), C8 (the new test, unlimited row only),
K1 (7 subtests of `...SharesAlwaysNeutralAndLimitIsQuota`; the nil-pointer panic of review 1 is gone: 0 matches),
K2, K3, K4, K5, K6: each fails for a meaningful reason. Gaps: nothing kills a mutation of the limited or infra
rows (for example dropping the period or multiplying the quota), and the infra row calls
`SpecSetLinuxContainerResources`, whereas the real sandbox path is `freeBSDPodCPU` then `applyFreeBSDPodCPU`
(`TestFreeBSDPodCPUGenerator` pins the same triple, so the strings agree, but the JSON test does not exercise that
path). The ocijail test carries the same three strings by copy (`rdom-apply.cpp`), and its comment cites a CRI-O
test named "writes the OCI CPU section the runtime accepts"; the test is `TestFreeBSDOCICPUSection`. Nothing links
the two copies mechanically; say so in the comment.

### L-Legacy. `ESTALE` fallback and `pod_id == 0` (L2 of review 1, still open)

`create.cpp` patch 118-131: a container under a pod whose infra jail reports no `rdom_id` gets
`pod_id = 0` and `create_domain` returns EINVAL; only ESTALE starts the container unlimited. Pin with a
conformance scenario or a unit test of the real branch.

### L-Misc

- `delete` retire logging on a missing `/dev/rdom` is at info level only; combine with M2.
- `fault_point` makes its fifos in the state database root; a leftover `fault.*.go` from a killed run is
  recreated by `mkfifo` (EEXIST ignored) and reused: harmless in a fresh guest.
- The M1 cases drive a separate `ocijail-fault` binary for `create`; `state`, `delete` and the sweep run on the
  shipped build. The create under test differs from the shipped one by the define only; state it in the README.
- The 100-cycle leak case does not measure the headroom (`max_per_uid` 1024) design 3.4 asked for.
- The 50 s `sleep 5` after create before sampling has no readiness event; a slow guest can start the window
  before the spinners run (run 9 may have been one such).

## Checks requested

1. M1 crash-window cases: they test what they claim for the window they target (before `jail::create`); each requires
   the paused state (domain count +1, `fault.*.reached` read), and the post-conditions are state content, count and
   directory presence, so a vacuous pass is not possible except in L-Sweep's two sweep assertions. Missed: the
   post-`jail::create` window (M1 above).
2. Mutation twin: real, and it fails the enforcement lines for the right reason (L-Mutation).
3. Go pin: exact JSON; mutation coverage as in L-Go.
4. Fail-closed gates: confirmed by reading `parse_create_resources`/`parse_update_resources`: with the capability only
   `quota`, `period` and shares 0 or 2 are consumed; `realtimeRuntime`, `realtimePeriod`, `idle`, `burst`, any other
   shares, `mems` non-empty and every non-CPU section hit the final `throw`. Only `caps.cpu_quota` (kernel bit 0x1 and
   the runtime's `cpu.quota` list) opens the branch. CRI-O: `validateFreeBSDCPUBandwidth` is the only changed rule;
   memory, swap, OOM, hugepages, unified and cpuset-mems are still rejected by `validatePlatformResourceCreateWith`
   and `...UpdateWith`; a pod-level quota or non-default period is rejected by
   `validatePlatformPodResourceInputs` (and `freeBSDPodCPU` always emits the neutral triple). A finite quota with the
   domain off, the device unreachable, a key over 64 bytes, or a container with no domain on update is refused.
   Guest: `U_BAD_REFUSED` (burst, shares 1024, memory) and `CREATE_REFUSED` pass.
5. Unit conversion, keys, intent, lock, readback: unchanged and correct since review 1 (x1000, clamp at max, key_fits
   1..64 bytes; the intent record is saved before the first kernel call; the probe takes `LOCK_EX|LOCK_NB` on the
   existing file with no `O_CREAT`). `--keep` against a live pod: protection holds by rule (jail present, `prisons`,
   `children`), proved in the guest only without `--keep` (L-Sweep).
6. Untested on the real path: kubelet to CRI-O to ocijail has not run; no `critest`, no limits-pod on a lab worker, no
   live CRI-O start sweep (CRI-O's exec of `ocijail rdom sweep`, the keep list built from `ListSandboxes`, the
   60 s bound), no NRI adjustment with a quota, no run where CRI-O's real `config.json` (after NRI, annotations and
   the pod path) reaches ocijail with `--root` equal to the sweep's root, no idle-pod run of the delete/CRI-O
   garbage-collection path against retire failures (M2), and the evidence kernel is E2N, not dev E2 (M4). The CRI-O
   start sweep is safe by the rules read (a wrong `--root` still protects live containers by `prisons != 0`), but it
   is unproven end to end; it can stay enabled given the guest `M1_SWEEP_*` and `SWEEP_LIVE_POD_KEPT` evidence, with
   the L-Sweep strengthening.

---

# Re-review (k8s/e5-1 HEAD 3e28a95e0ea; code 5497065f4b0, guest copy 2a381baf5ae, README 3e28a95e0ea)

Read: `git diff a155c5fae6d..HEAD` (6 files), the extracted tree's `create.cpp` and `delete.cpp`, `rdom_runtime.cpp`
(sweep rules), run 12 and run 13 serial logs, the Go mutation logs C8-C11. Run 13 (kernel
`test/sched-s0-pins`, `kern.rdom.features: 1`, 147 conformance lines) has `E51_REAL_VERDICT=PASS`,
`E51_MUTATION_PROOF=PASS`, MUT `failed=16`. Run 12 (same kernel, delete fixes reverted) fails exactly
`M1_DELETE_REMOVES_THE_ORPHAN_JAIL`, `M1_ID_REUSABLE_AFTER_DELETE`, `M3_NO_POSTSTOP...`,
`M2_FAILED_RETIRE_KEEPS_THE_STATE`, `M2_RETRY_RETIRES...` and nothing else: a real red twin. No new Go change is in
the delta; C9 (limited quota doubled), C10 (infra unlimited becomes 0) and C11 (period dropped) are new mutations of
the existing test and each fails the intended rows (`go2-mut-C9/C10/C11`), so the limited and infra rows are now
pinned (closes L-Go's mutation gap).

## Verdict: READY WITH CONDITIONS

The five conditions are implemented and proven on the right kernel. Two new defects come from the fixes themselves
(R-M1, R-M2) and the rate gates are honest about what they cannot see but are weaker than before (R-M3). Small, local
fixes; none changes the design.

## Condition by condition

| Condition | Result |
|---|---|
| M1 jail by name | Implemented (`delete.cpp` else-branch, patch lines 306-317) and proven: stage `post` fault point after `jail::create`, kill, `delete` removes the jail, retires the domain, removes the state, and the id is created again (run 13 `M1_POST_JAIL_CRASH_*`, `M1_DELETE_REMOVES_THE_ORPHAN_JAIL`, `M1_ID_REUSABLE_AFTER_DELETE`). Red in run 12. Safety of the removal: R-M1. |
| M2 retry | Implemented: `retire_for_delete` counts `retire_attempts` in the record, returns retry/gave_up; delete saves the state and throws on retry; `poststop_done` is persisted before the retire so a retry does not rerun hooks. Proven with an injected one-shot failure (`OCIJAIL_TEST_RETIRE_FAIL_ONCE`, test build only) in `M2_FAILED_RETIRE_KEEPS_THE_STATE` and `..._RETRY_RETIRES_WITHOUT_RERUNNING_HOOKS`. Residues: R-M2. |
| M3 poststop | Implemented (`!jail_less && !poststop_done`); `M3_NO_POSTSTOP_FOR_A_JAILLESS_STATE` has a hook that writes a file and requires it absent; red in run 12. The M1-window state (jail exists, no jid) also skips poststop, which is right: create never ran its hooks. |
| M4 kernel | Closed. Run 13 is features 1; the dev E2 EBUSY probes run again (147 identical lines). Run 10's abort is mentioned in the README? No: the README lists runs 6, 8, 9, 11 only. Say so (L-R3). |
| M5 rate | Gates changed, not widened: see R-M3 and the answers below. The README and `E51_*_GAP` line are honest. |
| L-Sweep | Closed: exit status, `skipped` count >= 3, `--keep <pod>` ("kept"), and a wrong keep list are asserted (`SWEEP_LIVE_POD_KEPT`, `SWEEP_KEEP_POD`, `SWEEP_WRONG_KEEP_STILL_SAFE` pass in run 13). |
| L-Handshake | Closed: all five handshakes now `timeout 60 sh -c 'dd ... < "$1"'`. The new cases also arm the fault by environment (`OCIJAIL_TEST_RDOM_FAULT=pre|post`), which does not exist in the shipped binary (define-only). |
| L-Mutation | Closed: the proof now also requires `MUT_CTR_LIMITED=FAIL` and `REAL_CTR_LIMITED=PASS`. |
| L-Go | Closed (C9-C11). The stale comment naming a non-existent CRI-O test is still in `rdom-apply.cpp` (L-R3). |

## Review questions

### Are the relative rate gates honest? Can they pass vacuously or fail on host load?

- Not vacuous in the MUT run: `Q_RATE_ENFORCED` (busy 4.000 vs unthrottled 4.000), `U_RATE_RAISED` (4.000/4.000/4.000),
  `Q_CHARGED` and `CTR_RATE` all fail; so does the mutation proof. They are relative inside one guest, so a host load
  that scales every reading does not move them; the run 9 readings (busy 1.011 and 2.963, charged 0.673 and 1.395)
  pass `Q_RATE_ENFORCED` (1.011 <= 2.0), `U_RATE_RAISED` (1.011 < 2.963 < 4.0, ratio 2.9 >= 1.5), `Q_CHARGED` (ratio 2.1)
  and `CHARGE_NOT_ABOVE_BUSY`. They can still fail under load in one way: `RB_UNL` is clamped at NCPU (4.0), so a
  starved guest cannot raise it, and `b >= 1.5 a` needs the quota-2.0 window to be at least 1.5x the quota-0.5 window;
  compression from a starved window is unlikely but possible.
- They are weaker than the gates they replaced. `Q_RATE_ENFORCED` asks busy <= 0.5 x unthrottled, i.e. <= 2.0 CPUs for a
  0.5-CPU quota (the old gate was 1.0). A 3x over-allowance passes. The quota's value is protected by the readback
  rows (`Q_READBACK`, `CTR_LIMITED`, `Q_THROTTLED`) not by the rate rows.
- `charged <= busy + 0.2` is a sound check for over-charging and says nothing about under-charging. It hides exactly the
  run 9 shape (charged 1.395, busy 2.963): the gate asks only that charged not exceed busy, and the gap is printed but
  not gated. If the kernel charges less than it lets run, the quota is exceeded by the gap and no row fails. The README
  states this plainly ("not a gate", candidates (a)-(c)); the cause is still unseparated. This is an honest limit, not
  a hidden one, but the suite must not be cited as evidence that the enforced rate equals the quota.

### Does the jail lookup-by-name delete path remove a live container's jail?

Not by the normal flows, but the guard is thin (R-M1). The path runs only when the state has an rdom record and no
`jid`, after `state.lock()` is taken, so a live creator (which holds the lock until the jail and jid exist) cannot be
racing it, and a started container always has a jid. A foreign jail of the same name is the exposure.

### Is retry-5-then-sweep sound?

Mostly, with two holes (R-M2).

## Findings

### R-M1 (medium). Removal by name has no ownership check

`delete.cpp` patch 306-317: `jail::find(parent.id or id)` then `target->remove()`, with no check that the jail is the
one this create made. Scenario: an operator (or another runtime) has a jail named `<id>`; `ocijail create` of that id
fails at `jail::create` with EEXIST after the intent record was saved (guest case d); `cleanup_setup` normally removes
the state, but when any cleanup step throws ("create setup cleanup incomplete; preserving state", tree
`create.cpp:560`) the state stays with an rdom record and no jid. A later `delete` of that id then removes the
foreign jail. The window is narrow (a name collision plus a failed cleanup) and the jail is removed with its
processes.

Fix: only remove the jail when it is bound to this container's domain: read the jail's `rdom_id` (`jail::rdom_id()`
exists) and compare with the id of the domain at the record's key path (`open_record_domain` gives it; for an intent
record read it by key path), or with `record["id"]` when the phase is ready. Skip and log otherwise. Add a guest case
with a stray same-name jail and a state preserved by a forced cleanup failure.

### R-M2 (medium). A kept state keeps its `jid`, so the sweep never reclaims it; two paths still lose the domain

- `delete` removes the jail first, then on a failed retire saves the state unchanged (patch 380-386) and throws. The
  state still has `"jid": N`. `judge_owner` (`rdom_runtime.cpp:526`) treats any state with a positive `jid` as "container
  has a jail" and skips it. If CRI-O never calls delete again (container removed from its store, CRI-O state wiped, or
  an operator `rm -rf` of its database but not the root), the state and the domain stay forever and the CRI-O start
  sweep will not retire them. Before this change the state was removed and the sweep did reclaim the domain, so this is
  a regression in the abandoned-retry case.
- The retry bound of 5 is counted across deletes, then the state is removed and the domain is left to the sweep. That
  part is as designed. The path `open_real_device == null` or an exception in the block (`outcome` unset) removes the
  state without counting (patch 372-384), so a transient `/dev/rdom` failure (EMFILE, EACCES during a privilege change)
  still orphans the domain until the next CRI-O start; the comment says a retry would change nothing, which is not
  known for a transient error.

Fix: when saving the state for a retry, erase `jid` (the jail is gone) so the sweep judges it jail-less; or make the
sweep check that `jail::find` of the name still exists. Treat a missing device like a retire failure (count and
retry) rather than a silent removal.

### R-M3 (medium, test honesty). Q_RATE_ENFORCED now tolerates 4x

See above. Fix: tighten to `RB_HALF <= 0.25 * RB_UNL` (1.0 on this guest) and report run 9's shape as a recorded
failure of the gate, or add the one-sided under-charge row as an informational WARN line that the suite summary
prints with the verdict. Do not describe the suite as measuring rate accuracy anywhere (the README already says so).

### Lows

- L-R1. `fault_point` / `retire_for_delete` test hooks (`OCIJAIL_TEST_RDOM_FAULT`, `OCIJAIL_TEST_RETIRE_FAIL_ONCE`) are
  compiled under `OCIJAIL_TEST_RDOM_FAULT_POINT` and the strings are in the shipped-binary scan; the unit checks
  (`rdom-apply`, 252 checks per the report) include three `retire_for_delete` mutations. I did not re-run them.
- L-R2. `retire_attempts` is stored inside the `rdom` record; a retry that succeeds needs no cleanup, but a record
  copied to `rdom-final.json` carries it. Cosmetic.
- L-R3. The README lists the runs without the aborted run 10; the comment in `rdom-apply.cpp` still cites a CRI-O test
  name that does not exist; L2 (pod_id 0 / EINVAL for a jail without a domain id) is still unpinned.
- L-R4. The fault build now serves ordinary creates (it pauses only when the environment variable names a stage), which
  is right, but `M1` creates under test still use that build, not the shipped one. State it in the README (it says the
  binary "differs from the shipped one by the define only", which is accurate).

## Conditions to READY (re-review)

1. R-M1: ownership check before removing a jail by name, with a test.
2. R-M2: erase `jid` when keeping the state for a retry (or make the sweep check the jail), and count a missing device
   as a retry.
3. R-M3: tighten `Q_RATE_ENFORCED` to the old 1.0 equivalent or document the weaker gate in the verdict line, and keep
   the under-charge gap visible in the summary.

---

# Final pass (k8s/e5-1 090d46ed552)

Read: `git diff 3e28a95e0ea..HEAD` (patch, `rdom_apply.cpp/.h`, `guest-e51.sh`, README), the extracted
`main.cpp` (`check_status`, state JSON), `update.cpp`, `state.cpp`, `rdom_runtime.cpp` sweep rules, and runs 14, 15 and
16. All three run on `kern.rdom.features: 1`.

## Verdict: READY

R-M1, R-M2 and R-M3 are closed. What remains is recorded as lows below; none is a reason to hold the slice.

## 1. R-M1: ownership check before removing a jail by name

- Code: the jail found by name is kept as `target` only if `jail_belongs_to_record` is true: the jail's `rdom_id` (read
  from the jail) must equal the id of the domain opened at the record's key path (`open_record_domain`, which also checks
  the boot id and, for a ready record, the expected id). Every failure answers "not ours" (no jail domain id, domain
  gone, device unreachable, lookup error, other boot), logs why, and leaves the jail.
- Paths that could still remove a live container's jail: the by-name branch is reached only when the state has an
  rdom record and no `jid`, after the state lock is taken, so a live creator or a started container (always has a
  `jid`) never gets here; the old `checked_container_jail(jid)` branch is unchanged. A jail that is "ours" by this test is
  bound to this container's own domain at its own key, so the only way to hit it is the state of the container that made
  it. A name collision with a jail that was made inside our domain is not a realistic input. I found no path that removes a
  live other-container jail.
- The guest case is realistic enough for what it tests: a create killed at the pre-jail fault point leaves exactly the
  state (intent record, no jid, domain made) a failed create that preserved its state leaves, and a jail of the same name
  made afterwards is indistinguishable, to the check, from one that existed before. It does not reach the real
  "create fails with EEXIST and cleanup is incomplete" path (the state is produced by the kill instead), so the case proves
  the decision, not the route to it. Both directions are pinned: the post-jail case removes a jail bound to the domain
  (`M1_DELETE_REMOVES_THE_ORPHAN_JAIL`), the foreign case leaves one (`R_M1_FOREIGN_JAIL_LEFT_ALONE`, red in run 14: kept=no).
- Low: when the device is unreachable or the domain is gone the jail is left AND the state is then removed, so a genuinely
  orphaned jail of ours stays with its name blocking the id and no state points at it. Conservative by design; it is only
  logged. Record it.

## 2. R-M2: `jid` erased and `status` stopped in the retry state

Consumers of a stopped, jid-less state, checked against the source:

| Consumer | Behaviour |
|---|---|
| `check_status` (`main.cpp`) | returns before touching `jid` or `pid` when the status is not created/running: this was the run 15 failure (`state_.at("jid")`); `status=stopped` fixes it. |
| `delete` retry | `jail_less` is now true (record, no jid): the jail lookup by name finds nothing (ENOENT tolerated) or fails the ownership check; poststop is skipped (also `poststop_done`); `finalize_first_stop` is skipped but was already written on the first attempt; the retire runs again and the attempt count continues. |
| `state` | status stopped with a record: `finalize_first_stop` is idempotent; the `create_failed` branch needs status "created" so it is not taken; the OCI state output guards `contains("jid")`. |
| `ocijail resources` | `rdom_cmd.cpp` reads `jid` only under `state_has_jail`. |
| sweep | no jid means jail-less: with the jail gone, `members/prisons` are 0, so the domain is retired (run 16 `R_M2_SWEEP_RECLAIMS_A_RETRY_STATE`; red in run 14: "skipped: container has a jail"). |
| `update`, `exec`, `start`, `kill` | check the status first and refuse a stopped container before reading `jid` (`update.cpp:36-38` runs `check_status` then the status test; `exec.cpp:74-75`). `update` and `exec` fail with "must be created or running", fail-closed. |

The missing-device bound: an unusable `/dev/rdom` now calls `note_retire_failure` (retry up to 5, then `gave_up`, state
removed, domain left to the sweep). Safe: the count lives in the record on disk, each retry is one CRI-O delete, and the
worst case after five failures is the pre-fix behaviour (a domain left for the next CRI-O start sweep), which is
reclaimable. A permanently absent device (a nested jail without it) therefore costs five failed deletes before the state
goes; acceptable and bounded.

Low: `R_M2_SWEEP_RECLAIMS_A_RETRY_STATE` asserts the count and the "retired" action but not that the state directory is
gone, and the final `delete --force` of the case is unchecked. `cleanup_state` removes `state.json` and the directory
only if nothing but `state.lock` remains; whether a started container's directory leaves other files was not checked, so
an abandoned retry state may leave a directory without `state.json`. Harmless to the kernel, but assert it.

## 3. R-M3: the `kern.cp_time` under-charge gate

- What it does: `RT = ticks / (stathz x ncpu x seconds)` from the same two `kern.cp_time` samples. `busy - charged > 0.2`
  is a FAIL when RT >= 0.9; below 0.9 it prints `PASS ... WARN ... not judged` and an `E51_*_UNDERCHARGE_WARN_*` line.
  `Q_RATE_ENFORCED` is back to busy <= 0.25 of the unthrottled run (1.0 on 4 CPUs, the old absolute value). Runs 14, 15
  and 16 show RT 0.96 to 1.012 and gaps 0.056 to 0.089, so under-charging is not seen when the guest is undisturbed; in the
  MUT run the gap is about 4 and fails.
- Can a starved guest turn a real under-charging bug into a pass? Yes. With RT < 0.9 the case line is still `PASS`, no
  case fails, and `E51_REAL_VERDICT=PASS` carries no warning count, so a run on a loaded host where the guest got < 90% of
  its ticks reports a clean verdict even if the kernel under-charges (run 9's shape: 0.34 and 1.57 gaps). The WARN line is
  greppable but nothing aggregates it. The gate is also only as good as the tick ratio's honesty: `stathz` is parsed
  from `kern.clockrate` with a 127 fallback and the window is `date +%s` (about 5% on 20 s), so 0.9 is a sound margin but
  not tight.
- Recommended (low, not blocking): print `E51_*_UNDERCHARGE_WARNS=<n>` before the verdict and make the verdict line read
  `PASS (n unjudged under-charge points)` when n > 0, and make the suite refuse to claim the under-charge direction in
  any report with n > 0. The README already says the suite does not measure accuracy; the verdict text should say what
  was not judged.

## 4. Red-proof coverage of the run 15 bug

The retried delete (`M2_RETRY_RETIRES_WITHOUT_RERUNNING_HOOKS`) is pinned by a case that fails without the
`status=stopped` line. Evidence: run 15 (binary d56e18325bd, jid erased, status not changed) fails exactly that case with
`[json.exception.out_of_range.403] key 'jid' not found` (exit 1, state kept), and run 16 (090d46ed552) passes it. Run 14
(the red binary with the R-M1/R-M2 changes reverted) is not that proof: with the jid kept the retried delete passes
there, as it should. The two proofs are different binaries and together cover everything: run 14 pins R-M1 and R-M2's
jid erase and the sweep case; run 15 pins the retry-state status. The three new cases were otherwise cascading failures
in run 15 (counts 2 and 3 left over from the failed delete), which is why run 15 reports `failed=3` and run 14 exactly
the three new names.

## Lows to record

1. Foreign-jail case reaches the decision by a kill, not by a real EEXIST create plus an incomplete cleanup.
2. Jail left and state removed when the device is unreachable (name stays blocked).
3. `R_M2_SWEEP_*` does not assert the directory is gone and ignores the last delete's result.
4. Under-charge gate unjudged on a starved guest, with no aggregate in the verdict line (above).
5. Still open from before: L2 (pod id 0), the CRI-O real path, quiet-host measurement of the charged versus busy gap.
