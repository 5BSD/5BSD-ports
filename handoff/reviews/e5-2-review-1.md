# Review 1: Kubernetes E5-2, pod-level CPU quota (ports branch k8s/e5-2, HEAD 387b0d2c2f4)

Reviewer: independent, read-only. Scope: `git diff k8s/e5-1..k8s/e5-2` in `/usr/obj/5BSD-ports-e52` (23 files; e5-1 is
at 3e28a95e0ea and was merged as 387b0d2c2f4), the E5-2 ocijail, CRI-O and kubelet patches, the worker bootstrap
script, `guest-e52.sh` and `/usr/obj/5BSD-e52-run-7/serial.log` (E2N stage kernel, `kern.rdom.features: 9`, which is the
right kernel for this slice). Nothing was modified, launched or pushed.

## Verdict: READY WITH CONDITIONS

The gating is correct and fail-closed at every layer, and the guest run proves pod quotas bind on a nesting kernel. The
conditions are about evidence that does not exist for the merge tip, an E5-2 rate test that is weaker than the one E5-1
had to adopt after review, and 24 MB of committed core files.

## What is right

1. **Bits and gating.** `caps_for_features` (`rdom_runtime.cpp`): `cpu_nested = cpu_quota && (features & NESTED)`, so
   0x8 alone enables nothing; `features_for_kernel` lists `cpu.nested` only then; `needed_bits("cpu.nested")` is 0x9, so
   `ocijail rdom check` fails a runtime that lists it on a kernel without both. CRI-O `capsFromRDOMFeatures` needs
   `Enforces("cpu.quota") && Enforces("cpu.nested") && KernelHas(0x9)`; the matrix test has seven rows (both bits; all bits;
   runtime does not list; kernel without 0x8; 0x8 alone; nested listed without quota; no rdom; old runtime), and the
   label script uses `need=9` for `5bsd.io/cpu-quota-nested=enforced` with the same `kernel_features == sysctl` cross
   check, printing "0" in `--pod-quota` mode for every reason it prints no label.
2. **Failure modes are loud, never dropped.** CRI-O `validateFreeBSDPodCPUBandwidth` rejects a finite pod quota without
   both caps, on create (`podSandboxCPU`, asks the REQUEST's runtime handler, tested with a handler-specific fake) and on
   update (the sandbox's own handler, tested); overhead CPU is refused whatever the caps; pod weight, NUMA, ranges and
   the explicit period on create are unchanged. ocijail `create_domain` refuses a container quota under a limited pod
   on a kernel without nesting before any domain is made (EBUSY with a message), and the kernel's depth bound
   (`RDOM_CPU_NEST_MAX` 4, EBUSY at level 5; guest S11 shows 4 ok, 5th and the level above EBUSY) is explained by
   `describe_policy_error`. The kubelet rejects pod-level `spec.resources` CPU unless the gate is on AND the
   `PodLevelResources` feature gate is on (otherwise the limit would be read as absent and dropped).
3. **kubelet gate.** `KUBELET_FREEBSD_POD_CPU_QUOTA` is exactly "1" (test over "", "0", "yes", "true", "1"); the rc script
   computes it with the same check as the labels, passes it explicitly through `/usr/bin/env` (never inherited), and
   falls back to 0 on any failure. The sandbox gets the declared-all aggregate only when enabled and the aggregate is
   positive (`applySandboxCPUPolicy`), shares are always the CRI minimum, and a resize stays refused with the gate on.
4. **Readback.** `cpu.chain` (container first, then the pod) and `cpu.effective` (least quota/period rate by 128-bit
   cross-multiplication, innermost on a tie) are unit-tested and exercised in the guest (`EFFECTIVE_IS_THE_POD`,
   `EFFECTIVE_IS_THE_CONTAINER`); `rethrow_attach_error` now looks at the chain, read only on the EPERM path.
5. **Guest evidence (run 7).** `E52_REAL_VERDICT=PASS`, MUT `failed=12`, `E52_MUTATION_PROOF=PASS`, 171 conformance lines
   identical, S11 nesting scenarios (pod 1 CPU over a 4-CPU container: pod rate 1.005; raise to 3: 3.034; lower to 0.2:
   0.201; clear: the container's own 4-CPU quota binds, 2.603).

## Findings

### M1. The merge tip was never built, unit-tested or guest-run

Run 7 predates the merge of the E5-1 review-2 changes. `387b0d2c2f4` was only patch-applied
(`merge-e52-patch.log` ends at "Applying FreeBSD patches", no compile). Both branches edit `rdom_apply.cpp`,
`rdom_apply.h`, the E5-1 patch (the delete block, the `create_domain` call now with `rdom_caps`, the new fault stages)
and `rdom-apply.cpp`. The merge was clean textually; whether it compiles, passes the 252 unit checks plus E5-2's, and
whether `guest-e51.sh` (new M1/M2/M3 cases that drive the delete path of a build that now also reads the chain on EPERM)
and `guest-e52.sh` pass on it is unknown.

Condition: build the port at the merge tip; run all `rdom-*` unit tests, the Go suites for CRI-O and kubelet, and both
guest suites (e5-1 on a features-1 kernel and on E2N; e5-2 on E2N, REAL and MUT).

### M2. E5-2's rate tests measure the domain's own charge only, with one-sided gates that pass on zero

`guest-e52.sh` takes every rate from rdom's `usage_ns` (`pu`, `rate`); it never reads `kern.cp_time`. E5-1's review 2
showed that this accounting can read below the machine's busy time (run 9: charged 1.395 vs busy 2.963 at quota 2.0)
and E5-1 added the guest-busy reading for that reason. E5-2 repeats the absolute-band form E5-1 had to abandon
(`POD_RATE_ENFORCED` in [0.4, 1.5]; `RATE_AFTER_OUTER_CLEARED` >= 1.5; `CTR_BELOW_POD_RATE` in [0.2, 0.75]). Two of the
gates are upper bounds only: `CTR_ABOVE_POD_BOUND` (`le a 1.5`) and `POD_RATE_LOWERED` (`le r3 0.45`) both PASS on the
mutation build (`E52_MUT_CTR_ABOVE_POD_BOUND=PASS ... uses 0.000`, `E52_MUT_POD_RATE_LOWERED=PASS pod rate 0.000`),
because an uncharged domain reads 0. In the REAL run they are paired with lower-bound rows (`POD_RATE_RAISED`,
`POD_RATE_ENFORCED`), so the verdict is not wrong, but those two rows carry no information. The mutation proof greps one
line and is satisfied by `POD_RATE_ENFORCED=FAIL`, which in the MUT run fails because charged is 0.000, not because a
rate was observed above the quota. There is no independent measurement that a 12-spinner pod actually ran near 1 CPU
(the guest was not shown to be busy about 1.0 rather than the 3 or 4 it would be without the pod quota).

Condition: add the guest-busy reading (`kern.cp_time`) and use the E5-1 relative gates (pod-limited busy well below the
unlimited run in the same guest; charged not above busy by more than 0.2; ordering 0.2 < 1 < 3 CPUs); add lower bounds
to the two one-sided rows; make `E52_MUTATION_PROOF` require a busy-based failure plus a readback failure.

### M3. 24 MB of core files are committed

`git ls-files` shows `sysutils/ocijail/files/rdom/t-rdom-runtime.core` and `sysutils/ocijail/files/tests/t-rdom-runtime.core`
(12,312,576 bytes each), added in `744f8d139bf` and `bc04447be3b`. A test binary crashed during development and its core was
`git add`ed. The cores carry process memory and host paths, bloat the ports tree, and a crash of `t-rdom-runtime` that
produced them should be explained (the final unit run is said to pass, but the crash cause is not recorded).

Condition: remove both files from the branch history of this slice (before it is merged), and name the crash.

### M4. The negative paths exist only in the fake and in Go unit tests

E5-2 on a kernel with features 1 (nesting absent) was not run against the real kernel: the guest comment says "the
negative case is the unit suite's (fake without the bit) and CRI-O's". The message promised for "container quota under a
limited pod without nesting" is built from `c.info(pod).cpu_quota`, and `describe_policy_error` reads
`info.capabilities`; neither was exercised on a real features-1 device. Also not run: a features-1 pass of the full
E5-1 suite with the E5-2 binary (the E5-2 binary changes `create_domain`, `update_cpu` errors, the readback JSON and
the attach error path that E5-1's suite covers).

Condition: one guest run on the features-1 kernel (`test/sched-s0-pins`) of the E5-1 suite plus a pod-quota negative
case (pod with a quota created through the fake-gated path is impossible there, so: a container quota under a pod
quota made by hand with `rdom-conformance`, then through ocijail), and one E2N run of E5-1's suite with the E5-2
binary.

### M5 (medium, design). A stale gate or a downgrade turns every Guaranteed pod into a failed sandbox

The kubelet reads the gate once at start. After a CRI-O restart with a different runtime, a runtime downgrade, or a
kernel without the bit, every pod whose containers all declare limits (the declared-all aggregate is positive) is sent
with a pod quota and CRI-O refuses it loudly: availability loss, not a silent drop. That is the right direction for the
fail-closed rule, but nothing tells the operator. The label is also set at kubelet registration and not re-evaluated.

Fix: have CRI-O's `RunPodSandbox` error name the missing capability and the node label (it names "nested CPU quotas
(RDOM_CAP_CPU_NESTED in the runtime and the kernel)", which is good); document in the worker page that the kubelet must be
restarted after a runtime or kernel change, and consider the kubelet reacting to that specific CRI error by logging the
gate state.

### Lows

- L1. Every Guaranteed pod now has a nested chain (pod level plus container levels) even when the pod quota equals the
  sum of the containers' quotas and can never bind first. Cost of an extra level per CPU accounting call is unmeasured
  (the E5-1 headroom measurement is still deferred).
- L2. `build_readback` `chain` reports each level's `period_us` as `cpu_period/1000` and `effective` compares rates, which
  ignores the burst allowance of a longer period; for mixed periods the "effective quota" is a rate, not a CFS-style
  per-period quota. State it in rdom.4 / the manual or rename the field.
- L3. `ocijail update` of an infra container whose pod domain predates E5-1 fails with "recreate it"; for a running pod
  that is correct and loud, but `UpdatePodSandboxResources` then fails after CRI-O's own validation; nothing
  unpublishes the CRI-side desired state beyond what the existing test ("does not publish a pod quota the runtime
  refused") pins.
- L4. The kubelet's declared-all aggregate for pods with init containers and sidecars is the kubelet's own
  (`calculateSandboxResources`); E5-2 tests it (`TestFreeBSDE52SandboxCarriesTheDeclaredAllQuota`) but not an init
  container limit larger than the sum of the app containers.
- L5. The real kubelet to CRI-O to ocijail path is unrun for E5-2, as for E5-1: no pod with a pod-level quota through a
  kubelet, no `critest`, no lab limits pod, no live restart-sweep with a limited pod.

## Fail-closed checklist (as requested for the stack)

| Item | Result |
|---|---|
| Memory, weight, realtime, idle, burst still rejected | Unchanged from E5-1 (ocijail `parse_*`, CRI-O create/update validators); E5-2 only adds the pod quota form. |
| Only 0x9 enables pod quota | Yes, at runtime (`cpu_nested`), CRI-O (`CPUNested`), the label (`need=9`) and the kubelet gate (derived from the label check). |
| Overhead CPU | Refused in every case (`freeBSDPodCPUWith`, kubelet `validateFreeBSDOverheadIntent`). |
| Pod resize | Still refused with the gate on (kubelet test). |
| Container quota under a pod without nesting | Refused before any domain exists (ocijail), and the kernel refuses (EBUSY) as a backstop. |

## Conditions to READY

1. M1: build and run everything at the merge tip (both suites, features 1 and E2N as above).
2. M2: independent busy measurement and two-sided gates in `guest-e52.sh`.
3. M3: remove the two core files and record the crash.
4. M4: features-1 evidence for the E5-2 binary.
5. Record M5 in the worker page and keep the real-path run (L5) as the first acceptance test of the stack.

---

# Final pass (k8s/e5-2 54f909e9d84; contains k8s/e5-1 090d46ed552)

Read: `git log 387b0d2c2f4..HEAD`, the diffs of `guest-e52.sh`, the worker page, the cores' history, the evidence logs
under `/usr/obj/5BSD-e52-wrk/evidence` (`red1-ocijail-runtime.log`, `pipeline-ocijail.log`, `guest/run9-e2n-final-serial.log`,
`guest/runf1-features1-serial.log`) and `rdom-runtime.cpp`. Nothing modified or launched.

## Verdict: READY WITH CONDITIONS

Four of the five conditions are closed. One part of M4 was not done, and two recorded lows remain. The conditions are
small and are about evidence, not code.

## Condition by condition

### M3 cores: tree clean, crash is a test abort, history still holds the blobs

- `git ls-files | grep .core` is empty at the tip; `2994b4b5e3b` deletes both files.
- The branch history still carries them: both blobs were added by `bc04447be3b` and `744f8d139bf` and are only removed by
  a later commit, so the 24 MB stay in `git log` of any clone. I asked for removal "before it is merged"; the history was
  not rewritten. If the branch is pushed as is, the blobs go with it. Squash or rebase those two commits before the push
  (the user's no-history-rewrite rule applies to pushed history, and this is not pushed).
- The crash is real and is the test's: `red1-ocijail-runtime.log` line 2 is "Terminating due to uncaught exception
  json.exception.type_error.302 type must be string, but is null". It comes from the red-first run of `rdom-runtime.cpp`
  (`rb["cpu"]["chain"][0]["key"].get<std::string>()` on a readback that, with the feature absent, has no `chain`): the
  test calls throwing `.get<>` on a key the old product never wrote. The product does not parse a readback; it builds one from
  kernel domain info (`build_readback`), and its parsing sites of the state document are try/catch-wrapped in `state.cpp`.
  So this is not an uncaught product throw on a missing key. Low: make the tests use `.value()` or `is_string()` checks so
  a red run reports a failure rather than aborting and dumping 12 MB, and set `ulimit -c 0` in the red scripts.

### M5 docs: closed
`README.worker-pod-cpu-quota` has the section "Restart the kubelet after any runtime or kernel change". It states what
fixes the gate and the label, the triggers, both stale directions (gate 1 with lost nesting: every Guaranteed pod gets
`FailedCreatePodSandBox`, loud, nothing unlimited; gate 0 on a node that now nests: E5-1 rule, label absent) and that
CRI-O's refusal is the authority. Accurate against the code.

### M2 rate gates: closed, with the same limit as E5-1
- Relative and two-sided: `POD_BUSY_THROTTLED` (busy at pod quota 1.0 <= 0.4 of the unthrottled run, in the same guest),
  `POD_RATE_ENFORCED` (charged >= 0.4), `POD_RATE_RAISED` (0.2 < 1.0 < 3.0 and 3x gives >= 1.5x), `POD_RATE_LOWERED` (busy
  <= half of the 1.0 run and charged >= 0.05, which removes the old pass-on-zero), `CTR_ABOVE_POD_BOUND` (charged >= 0.1,
  <= busy + 0.2, busy <= half the unthrottled), `CTR_BELOW_POD_RATE` (charged >= 0.05), `CHARGE_NOT_ABOVE_BUSY`, and the
  tick-qualified `POD_CHARGE_NOT_BELOW_BUSY_*` (FAIL when the gap is > 0.2 and ticks >= 0.9; WARN otherwise).
- E5-1 form: the agent copied the form of d56e18325bd; between d56e18325bd and 090d46ed552 only the E5-1 patch changed
  (`git diff --stat`: one patch file, +4/-1), and `guest-e51.sh` is identical, so the E5-2 copy equals the 090d46ed552 form.
- The E5-2 throttle bound is 0.4 of unthrottled (1.6 CPUs for a 1.0-CPU pod), looser than E5-1's 0.25 because a 1.0 quota
  on 4 CPUs cannot use 0.25. It tolerates a 60% overrun; the charge-not-below-busy gate and the readback rows carry the
  precision, and in a healthy guest the gap was 0.04 to 0.08 (run 9).
- Mutation proof: `E52_MUTATION_PROOF=PASS` requires `MUT_POD_BUSY_THROTTLED=FAIL`, `MUT_POD_QUOTA_READBACK=FAIL` and
  `REAL_POD_BUSY_THROTTLED=PASS` (read from `guest-e52.sh`). Run 9 MUT: busy 4.000/4.000/4.000, charged 0.000, readback
  `quota_us:-1`, ticks 0.968 to 1.007 so the under-charge rows FAIL rather than warn; `failed=18`. It does not require
  REAL's readback row, but REAL's verdict is PASS as a whole, so that is covered.
- Starved guest: the same hole as E5-1. With ticks < 0.9 a real under-charging gap becomes `PASS ... WARN ... not judged` plus a
  `E52_*_UNDERCHARGE_WARN_*` line, and `E52_REAL_VERDICT=PASS` has no count of unjudged points. Run 9's first gate
  (pod 1.0) had ticks 0.958, close to the line. Same recommendation: print the number of unjudged points in the verdict.
  Not blocking.

### M1 merge tip built and run: closed for ocijail; E5-1's suite on the E5-2 binary was not run
- Unit tests (apply 372, client 128, runtime 282) and `PIPELINE_OCIJAIL_PASS` with the shipped-binary scan clean and the
  mutation build marked, at the final tip (`pipeline-ocijail.log`). I did not re-run them; the SHA256 lines tie the guest
  binaries to that pipeline.
- Go suites: the last two merges (`b9f04de6bed`, `54f909e9d84`) change only ocijail files, the E5-1 patch, tests and READMEs
  (`git diff 387b0d2c2f4 54f909e9d84 -- sysutils/cri-o sysutils/kubelet` is empty, and the d56e/090d deltas touched no Go). So
  a Go replay that predates them is not stale. Confirmed ocijail-only.
- Gap: I asked for the E5-1 guest suite to run with the E5-2 binary (the E5-2 binary changes `create_domain`, the
  `update_cpu` errors, the readback JSON and the attach error path that E5-1's suite exercises). No `E51_REAL_VERDICT`
  exists in the E5-2 evidence directory. The E5-1 suite passes on the E5-1 binary (run 16), and the E5-2 suite passes on the
  E5-2 binary, but the combination is unproven.

### M4 features-1 run: closed for the negative paths
`runf1-features1-serial.log` (features 1, `E52_REAL_VERDICT=PASS`, 11 PASS lines): ocijail lists `cpu.quota` and not
`cpu.nested`; a container quota under a limited pod is refused naming RDOM_CAP_CPU_NESTED with no domain and no state left;
the update form is refused with the container still unlimited; a pod quota over a limited container is refused naming the
same capability with the pod still unlimited. Those are the paths a nesting-less kernel can reach.

### E2N run 9 (features 9): confirmed
`E52_SYSCTL: kern.rdom.features: 9`, `E52_REAL_VERDICT=PASS`, MUT `failed=18`, `E52_MUTATION_PROOF=PASS`; readback rows, S11
depth (4 ok, 5th EBUSY) and the relative gates pass as quoted above.

### Run noise (VM_NOT_CLEAN of the features-1 run)
The failing cases are `sys/kern/rdom_test:*` compiled from `/usr/obj/5BSD-src-e1/tests/sys/kern/rdom_test.c` (24 of 32
failing, e.g. `rdom_test.c:238 child failed`, `:862 create 0 under a limit of 4: Disc quota exceeded`) running against the
`test/sched-s0-pins` kernel. These are kernel tests built from a different source checkout than the kernel's, not code E5-2
touches (the slice has no kernel or `rdom_test` changes), and the shutdown devfs/tmpfs reversal is the recorded known-LOR
family. Plausibly a stage issue as claimed, but unproven: nobody ran the same `rdom_test` binary on the E2N kernel or built it
from the matching checkout, so "stale test against a newer kernel" is an inference. It does not affect the E5-2 verdicts (the
suite's own lines pass) but the run cannot be cited as VM_CLEAN.

## Remaining conditions

1. Run the E5-1 guest suite with the E5-2 ocijail binary once (features 1 and features 9); the combination was never run.
2. Squash the two commits that add the core files before the branch is pushed, so the 24 MB blobs are not in the pushed
   history (tree is already clean).
3. Record in the evidence note that the features-1 VM_NOT_CLEAN comes from a mismatched `rdom_test` stage, ideally by a
   rerun of the matching test binary, and add the unjudged-point count to both suites' verdict lines.

Lows: red-first runs should not abort with a core (use non-throwing accessors); the E5-2 throttle bound of 0.4 allows a 60%
overrun; the real kubelet to CRI-O to ocijail path and the live restart sweep are still unrun.

---

# Final recheck (k8s/e5-2)

State of the worktree: `k8s/e5-2` is `f4bc4bd3376` (one README commit on top of `b75df39a597`, which the request named);
the backup ref `backup/k8s-e5-2-before-core-rewrite` keeps the old history. `k8s/e5-1` is at `72088903800`: the
`090d46ed552` I passed plus one later commit ("count the unjudged gates in the verdict line"), merged into e5-2 as
`523ec40f5cf`. Read: `git rev-list --objects`, the e5-2 diff since the backup ref, both guest scripts, `rdom_check.h`, the
README note and the two new serial logs. Nothing was run, launched or pushed.

## Verdict: READY WITH CONDITIONS

Two of my three conditions are closed. The third (the features-1 VM_NOT_CLEAN note) is closed as documentation but the
inference stays unconfirmed. The remaining conditions are bookkeeping, not code, and none blocks merging the slice.

## 1. The E5-1 suite on the E5-2 binary: closed

| Stage | Result in the serial log |
|---|---|
| E2N (`kern.rdom.features: 9`) | `E51_REAL_VERDICT=PASS unjudged=0`, `E51_MUT_VERDICT=FAIL failed=18 unjudged=0`, `E51_MUTATION_PROOF=PASS`, 171 conformance lines identical |
| features 1 | `E51_REAL_VERDICT=PASS unjudged=0`, `E51_MUT_VERDICT=FAIL failed=18 unjudged=0`, `E51_MUTATION_PROOF=PASS`, 173 lines identical |

Both stages show the shipped build passing and the mutation build failing 18 (the same count as the E5-1 runs 15 and
16), so the E5-2 changes to `create_domain`, the update errors, the readback JSON and the attach error path did not
disturb any E5-1 behaviour on either kernel. The 171 and 173 line counts equal the E5-2 suite's own transcripts on the
same kernels (9 and 1), i.e. the fake still matches `/dev/rdom` there.

I did not see the E2N run's VM_CLEAN verdict in the serial log (it is a harness result outside the file); I take the
README's statement for it, and the log shows `KYUA_VM_DONE`.

## 2. The core blobs are gone from k8s/e5-2's history: closed

`git rev-list --objects k8s/e5-2 | grep -E 't-rdom|\.core'` finds no `t-rdom-runtime.core` blob (the only `.core`
named object is an unrelated `korean/unfonts-core/distinfo.core-ttf`). The backup ref still holds both (two
`t-rdom-runtime.core` paths in its object list), as intended. `git ls-files` has no core files. The e5-2 history was
rewritten (e.g. `dc475274f88` replaces the old `bc04447be3b`), and `k8s/e5-1`'s history was not: its tip still contains
`090d46ed552` and `d56e18325bd`, and the merge base of e5-1 and e5-2 is e5-1's tip `72088903800`, so e5-2 sits on the
unmodified e5-1. Anyone who pulled the old e5-2 must use the new one; the backup ref is the only place the 24 MB survive.

## 3. Evidence and verdict honesty

- **Unjudged counts:** closed, and better than I asked. Both suites now end `PASS unjudged=0`, `UNJUDGED unjudged=N (every
  judged gate passed; the rest ran on a starved guest)` or `FAIL failed=N unjudged=M`. A starved guest therefore no longer
  prints a bare PASS: the verdict token itself is a third state. (guest-e51.sh lines 506-508, guest-e52.sh 222-224; the E5-2
  negative suite prints `PASS unjudged=0` at line 291, which is correct because it has no rate gates.) Consumers that
  match `=PASS` alone will read an UNJUDGED run as not passing, which is the safe direction; make sure any script that waits
  for `VERDICT=PASS` treats UNJUDGED as "rerun on a quieter host", not as a failure of the product.
- **Non-throwing accessors:** closed. `rdom_check.h` adds `jstr()` (returns "<missing>" for a non-string) and `jint()`
  (INT64_MIN for a non-integer), and `rdom-runtime.cpp` and the other tests were moved to them (the diff since the backup ref
  touches `rdom-runtime.cpp` and `rdom_check.h`), so a red-first run on a build lacking the feature fails a check instead of
  aborting with a core. I did not re-run a red build.
- **VM_NOT_CLEAN note:** closed, written honestly. `README.ocijail-rdom-client` says the features-1 run "WAS VM_NOT_CLEAN AND
  CANNOT BE CITED AS VM_CLEAN", reports 8/32 for `rdom_test` (24 failed) and the devfs/tmpfs reversal, names
  `/usr/obj/5BSD-src-e1` as the checkout the test binary came from, and labels the mismatch "the INFERRED cause ...
  unconfirmed". The README also notes that the E52_* and E51_* lines are the verdicts of the extra script only. That is the
  right wording.

## Should the features-1 VM_NOT_CLEAN block anything?

No. The failing cases are `sys/kern/rdom_test:*`, kernel tests this slice does not touch (the diff has no kernel or
`rdom_test` change), run from a different source checkout than the booted kernel; the E51 and E52 lines in the same runs are
the evidence for this slice and they pass with the unjudged count at 0. The shutdown devfs/tmpfs reversal is outside the
slice too, though it is still an unmatched report on that stage's known-lor list and belongs in the issues list. What the
VM_NOT_CLEAN does block is any claim that the features-1 stage is a clean kernel baseline; the README now says so.

## Remaining conditions (none blocks the merge)

1. Run the matching `rdom_test` binary (built from the kernel's own checkout) once on the features-1 stage, to turn the inferred
   cause into a shown one, or record the stale-stage cause as an issue so the stage is rebuilt; and record the unmatched
   devfs/tmpfs shutdown reversal in `/home/koryheard/5bsd-issues/`.
2. State in the evidence note that the guest binaries of runs `run-e51s-*` were built from `cd2c5727570`'s ocijail sources
   (the `f4bc4bd3376`/`b75df39a597` commits are README-only), by quoting the SHA256 lines of the pipeline log next to the
   serials, so the claim "E5-1 suite on the E5-2 binary" is tied to a binary rather than to a branch name.
3. Unchanged from the first review: the real kubelet to CRI-O to ocijail path, the live restart sweep and the quiet-host
   measurement are unrun for both slices; they stay the first acceptance test of the stack, not a condition of this branch.
