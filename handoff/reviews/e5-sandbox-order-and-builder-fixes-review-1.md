# Review 1: k8s/e5-2-sandbox-order (eeab428420e) and k8s/e2e-builder-fixes (178b7c36243)

Reviewer: independent read-only review, 2026-12-16. Nothing built or run; no guests; /usr/obj/5BSD-ports and the e52 worktree untouched.

## Evidence seen and not seen

Seen:
- Patch text and the replay tree /usr/obj/5BSD-e2e-wrk/build/sbo-replay (patch.log: patches applied; the fixed sandbox_run_freebsd.go and rdom_caps.go are in the tree).
- crio-69/result.json: result FAIL, one command: the `cpu-parent-go` tier (`TestFreeBSDPodCPUComposition|TestFreeBSDPodCPUGenerator|TestFreeBSDInfraCPUSetPreflight`, ./server). This is the red.
- ocijail-29b: result PASS, package sha256 matches the claim (18890249...b227f).
- crio69-record/crio-r69-candidate.json (55 tiers, built from the e5int tree).

NOT seen:
- /usr/obj/5BSD-e2e-wrk/build/sbo-go/ does not exist: no summary.txt, no red-old.log, no green-new.log, no full-server-new.json. run-sbo-tests.sh has not run. So there is no green evidence for the fix and no whole-package run.
- crio69-record/crio-r69b-candidate.json does not exist; only make-crio69b-record.py does. The "58 tiers" claim is from the script (55 + 3), not a file. I reviewed the script, not a record.

## Branch 1: k8s/e5-2-sandbox-order

### M1. The reorder changes the _66 error order; the nil guard alone would not
_66 (patch-zzzzzzzzzz-cpu-parent:860) ran `freeBSDPodCPU` after `validatePlatformSandboxSecurityContext` and BEFORE `sbox.SetConfig`. The failing test panicked only because E5-2 made `podSandboxCPU` ask the runtime (sandbox_cpu_freebsd.go:90 -> rdom_caps.go:25). With the nil guard alone, the "unset" case has no resources, caps are irrelevant, the CPU check passes, and SetConfig reports "metadata is nil": _66 behaviour and order exactly preserved. The reorder is therefore not needed for the test and is the part that deviates from _66: a request that is invalid and has an invalid CPU spec now reports the config error first. Practically harmless (kubelet always sends metadata; SetConfig only validates and stores, no side effects), and I accept it, but the commit message should say it is a deliberate change of order, not a pure fix. Alternative: keep _66 order and rely on the guard (smaller diff against the pin). Condition: pick one and state it; if the reorder stays, add a pin for "invalid config AND invalid CPU -> config error" so the order is deliberate and tested.

### M2. Guard is production code for a test-only situation; it does not fail open, but it hides nothing useful either
Fail-open analysis: zero `oci.RDOMCaps{}` is "none enforced", which per internal/oci/rdom_caps.go means every limit the runtime cannot apply stays REJECTED. `freeBSDPodCPUWith` -> `validatePlatformPodResourceInputsWith` rejects quota/period with zero caps. So a nil ContainerServer yields the most restrictive answer: fail-closed, consistent with `Runtime.RDOMCaps` returning zero for an unknown handler (rdom_caps_freebsd.go:66-69). Not a fail-open.
Callers: podSandboxCPU (sandbox_cpu_freebsd.go:90) and Server.rdomCaps (rdom_caps.go:13, used at container_create.go:445, container_update_resources.go:33/52, sandbox_resource_update_freebsd.go:51, sandbox_update_resources.go:23). `Server.ContainerServer` is an embedded pointer set in New; nil only for a bare `&Server{}` in tests. Note `rdomCaps` calls `s.getSandbox` -> `s.GetSandbox` on the embedded nil pointer BEFORE serverRDOMCaps, so the guard does not protect those four callers; a bare Server there still panics earlier. The guard therefore protects exactly one path.
Concern: it makes a production nil dereference silently into "nothing enforced". It is safe only because zero is restrictive. Prefer the test seam that already exists (`serverRDOMCaps` is a replaceable var, rdom_caps_export_test.go): have the bare-Server tests install a stub, or keep the guard but comment that zero caps are the restrictive answer and why. Severity M (design hygiene), not a defect.

### M3. Green evidence missing
The fix is untested in this review's evidence: sbo-go has not run. Required before READY: green `TestFreeBSDInfraCPUSetPreflight` (all three subtests) on the fixed port, red on the old port, and the full ./server package (see D).

### L1. Unknown handler now reports CPU error before "runtime handler not found"
`podSandboxCPU` uses `req.GetRuntimeHandler()`; an unknown handler gives zero caps, so a pod with a CPU quota and a typo handler fails "quota unsupported" rather than the handler error (`s.runtimeHandler(req)` is later). Pre-existing from E5-2, not this branch; record it.

### (a) Validation order answer
Order after the fix: infra_ctr_cpuset, sysctls, default sysctls, platform security context, SetConfig, podSandboxCPU. All earlier cheap refusals keep their place; only CPU and SetConfig swapped. See M1. Other tests keep working by inspection: jail_metadata_guard (reserved key refused in validatePlatformSandboxSecurityContext before either), sysctl_guard, server_windows_create (Windows and reserved-image-metadata refused before runPodSandbox's CPU step), image_platform_lifecycle (full Ginkgo server). 

### (d) Other bare-Server tests
Bare `&Server{}` tests that reach runPodSandbox: sandbox_infra_affinity (the failing one), jail_metadata_guard_freebsd_test.go:23, sysctl_guard_freebsd_test.go, server_windows_create_freebsd_test.go:31/51. By reading, all refuse before podSandboxCPU (both before and after the fix, except the affinity test, which was the only one that got far enough). Others use `&Server{}` for non-RDOM methods (CreateContainer guards, addOCIBindMounts, empty_status, inspect). I did not find another test that reaches serverRDOMCaps on a bare Server, but that is by reading only; a whole `./server` run (planned in run-sbo-tests.sh, third command, JSON out) is the real answer and has not happened. The _69 run only ran the cpu-parent-go tier before failing, so the other _69 tiers' status is unknown too (crio-69/result.json stops at the first failing command).

### (c) Patch order and record
- Order: `patch-~~~~~~~~rdom-e5-2-sandbox-order` (8 tildes) sorts after `patch-~~~~~~~rdom-e5-2-pod-quota` (7 tildes + "rdom"; 8th char '~' 0x7e > 'r'). The replay patch.log shows it applied with no rejects. Hunks match the replay tree.
- M4. PORTREVISION stays 69 although the content differs from the e5int tree that the existing crio-r69-candidate.json and crio-69 build used. Two different source sets under one revision/record name is an ambiguity trap. Either delete/supersede r69 (the build FAILED, so it was never a published package) and say so in r69b's status_note, or bump to _70. Condition.
- Record script (make-crio69b-record.py): copies r4 tiers by deepcopy (nothing loosened, including cpu-parent-go with TestFreeBSDInfraCPUSetPreflight required), computes port_inputs from the port dir (so the new patch is pinned), source_files from the sbo-replay tree. Status is SOURCE_ONLY_NOT_COMPILED_NOT_RUN, honest. `baseline_revision` is 66 (acceptable: last qualified).
- Three new tiers vs the Makefile do-test targets (sysutils/cri-o/Makefile:46-64): the test lists and packages match exactly: e5-rdom-features (./internal/oci, 9 tests), e5-resource-cpu (./server, 11 tests), e5-oci-json (./internal/factory/container, 2 tests). Names exist (spot-checked Test5BSDRDOMCapsMatrix, TestRuntimeRDOMCapsUnknownOrEmptyHandler, TestRDOMSweepArgs, TestFreeBSDInfraCPUSetPreflight). Gaps (L2): the tiers carry no `extra_tags`; the Makefile targets use `-tags=test,containers_image_openpgp,containers_image_ostree_stub`, and I could not confirm the gate adds the same default tags (r4 tiers other than m66-cpu-stats-tagged have none, so it presumably does). Check that the gate runs the new tiers with those tags. Also the Makefile has a second `do-test:` aggregation (`do-test-ocicni do-test-rdom-features`, line 90) so rdom-features is in do-test but resource-cpu/oci-json are on a different `do-test:` line; the tiers cover them regardless. The three tiers are not independently proven to run: they require an actual run.
- The record has no independent review of its own beyond this note; generate it after the fix is green and review the file, not the script (the file does not exist yet).

### Verdict branch 1: READY WITH CONDITIONS
Conditions: (1) green sbo-go results (affinity test red-old/green-new, full ./server package no new failures) recorded; (2) M1 decision stated, with an order pin if the reorder stays; (3) M4 revision/record ambiguity resolved; (4) r69b file generated and the new tiers confirmed to run with the Makefile's tags. The code change itself is sound and fail-closed.

## Branch 2: k8s/e2e-builder-fixes (178b7c36243)

Change: Tools/5bsd-cloud/build-ocijail-package.py:216, `wrksrc.parent.parent / 'rdom-header.sha256'` -> `wrksrc.parent / ...`.

Correctness: sysutils/ocijail/Makefile:59 writes `${WRKDIR}/rdom-header.sha256` in post-patch, from `${RDOM_INCLUDE_ROOT}/sys/rdom.h`. The builder derives `headers = wrksrc.parent / 'headers/include'` (line 187), and the Makefile's post-extract writes `${WRKDIR}/headers`, so `wrksrc.parent` is WRKDIR. The fix is right. In ocijail-29b the file exists at workdirs/.../ocijail/work/rdom-header.sha256 and contains 2bd527c6...c1de.

Cannot be satisfied by a stale or wrong file: WRKDIRPREFIX is `work/workdirs` under the per-run directory (line 150) and the old location (parent of WRKDIR) was never written, so no stale file is reachable; the comparison is against `sha(rdom_root / 'sys/rdom.h')`, the private copy staged by `stage_rdom_include`, which is passed to the port as RDOM_INCLUDE_ROOT and which `validate_rdom_include_root` first required to equal /usr/src/sys/sys/rdom.h and live under /usr/obj. Hashes seen: /usr/src/sys/sys/rdom.h, build/ocijail-29b/rdom-include/sys/rdom.h, and WRKDIR/rdom-header.sha256 all 2bd527c6d3d60bb944131510af952c8d2e2eb70b080cc2dd3d4da2692d29c1de; and /usr/obj/5BSD-e2e-wrk/rdom-include-root/usr/include/sys/rdom.h also 2bd527c6...c1de. So the extracted clibs-dev header equals the source tree header and the one the port recorded.

### L3. The check is a recorded-by-the-port claim, not proof of use
The hash is written in post-patch from the file the port was TOLD to use; nothing proves the compiler read it (that depends on `-I${RDOM_INCLUDE_ROOT}` in CXXFLAGS, Makefile:~40, and on no earlier `-I` shadowing rdom.h). The builder compiles the rdom tests with `-I rdom_root` itself (lines 221-232) which adds some direct evidence. A stronger check would compare the hash of the header in the build's dependency output or compile with `-H`/`-MD`. Low: was already the design before the bug; the fix does not weaken it.
### L4. Same-name file only checked for hash, not that a 0-byte or missing RDOM root cannot pass
With `--rdom-include-root` absent the whole block is skipped and the report records 'system (unverified)' (line 159): intended and visible. No change needed.
### L5. No test for the builder path
The off-by-one-directory bug existed because no test exercised this branch. A tiny unit test (fake WRKDIR with the file at the right and wrong level) would pin it. Optional.
### Package PASS
ocijail-29b/result.json: PASS, package pkg/ocijail-0.6.1.20261016_29.pkg, sha256 18890249f52274d8d3d52e277e2d3fc8b6d280d2da6b1fb57ec21585cddb227f matches the claim. Scope string says guest runtime separate: this is a build/test result only.

### Verdict branch 2: READY
(Lows L3-L5 optional.)

---

# Recheck (k8s/e5-2-sandbox-order at c114661abec + c07f1642f0e)

Reviewer: same, 2026-12-16, read-only. Read: git show of both commits, build/pertest/{e66,e52,fix}/results.txt and TestServer.log, build/pertest2/fix2, build/sbo-replay2 (patched tree, patch.log), crio69-record/crio-r69b-candidate.json and its SUPERSEDED note, the E5 reviews.

Changes since review 1: the reorder is dropped (my M1 resolved: _66 order is kept; I confirmed the runPodSandbox hunk is gone from the patch, which now touches only server/rdom_caps.go). c07f1642f0e adds the `s.ContainerServer != nil` guard in `Server.rdomCaps`. Review-1 M3 (green evidence) is now met by pertest2, M4 (record ambiguity) by the SUPERSEDED note plus r69b. L2 (tags) is still unchecked.

## 1. Is the guard fail-closed in production?
Yes.
- Real Servers: `server.go:467-513` builds `containerServer` with `lib.New` (error returned before the struct is built) and stores it in the Server literal; nothing assigns nil afterwards. A nil ContainerServer exists only for a hand-built `Server{}` in tests. The embedded pointer is also dereferenced by the Server's own methods everywhere else (s.Store(), s.ReservePodName, GetSandbox), so a nil one could not run anyway.
- Every consumer of the caps is a rejecting gate, none an enabling one: `validateFreeBSDCPUBandwidth` (resource_cpu_freebsd.go:31/35: `quota > 0 && !caps.CPUQuota` is an error; a non-neutral period without the cap is an error), `validateFreeBSDPodCPUBandwidth` (:52: error unless CPUQuota and CPUNested), through validatePlatformResourceCreateWith, validatePlatformResourceUpdateWith, validatePlatformPodResourceInputsWith/Update and freeBSDPodCPUWith. Callers of `rdomCaps`: container_create.go:445, container_update_resources.go:33/52, sandbox_resource_update_freebsd.go:51, sandbox_update_resources.go:23; of `serverRDOMCaps`: podSandboxCPU. Zero caps keeps every limit rejected, never silently unenforced.
- The one place that treats `!CPUQuota` as "skip" is the sweep, `internal/oci/rdom_sweep_freebsd.go:34`, which asks `r.RDOMCaps` on the Runtime directly. It does not pass through either guard, so the guard cannot make it skip. (A skipped sweep with no enforcement is also correct: nothing was applied.)
- L6 (low): the guard now exists at two levels (serverRDOMCaps and Server.rdomCaps). The first only matters for podSandboxCPU on a bare Server; the second also bypasses the sandbox lookup. Both are consistent; a comment in rdomCaps stating "zero caps are the restrictive answer" would stop a later reader from taking it for a bypass. Optional.
Also: with a nil ContainerServer the sandbox's real handler is not consulted, so a real (non-test) Server could not get a stricter or looser answer than the default handler's; moot because it cannot exist.

## 2. Do the pertest results support "only pre-existing failures"?
Mostly, with one count to correct.
- e66: 80 tests, 1 nonzero (TestServer). e52: 88 tests, 12 nonzero: 11 exit-2 panics (Devices, MountRequestGuard, NormalMount, Hugepage, EmptyResources, FinitePIDLimit, UnlimitedPIDLimit, InfraCPUSetPreflight, NilWindows, SysctlPreflight, RejectTarget) plus TestServer. Matches "11 panics on e5-2".
- fix (guard only, c114661abec): 10 nonzero = TestServer + 9 exit-2 panics (the same list minus InfraCPUSetPreflight and SysctlPreflight). So the claim "8 on guard-only" is off by one: it is 9 panics (10 nonzero including TestServer). The commit message of c07f1642f0e names the nine correctly. Fix the number in the notes.
- fix2 (c07f1642f0e): 88 tests, 1 nonzero (TestServer). 0 panics. Match.
- Each Go test ran as its own process (per-test logs), so one panic cannot mask another. e66 ran 80 tests; the eight extra are E5-2's own.
- L7: results.txt records only exit codes; "pre-existing" for the whole non-Ginkgo set rests on e66 exits 0 for the same names, which I verified for the names that exist on e66.

## 3. Order, apply, record
- The patch is still `patch-~~~~~~~~rdom-e5-2-sandbox-order` (sorts after pod-quota). build/sbo-replay2 patch.log shows it applied; no .rej in the tree; the patched server/rdom_caps.go (sha256 0418c00e...0ec3) shows both guards and is byte-identical to the hash pinned in crio-r69b-candidate.json source_files.
- The record has been regenerated: crio-r69b-candidate.json (11:45, after c07f1642f0e at 11:43) has 58 tiers, pins this exact patch file (56c0ef83...2ea09, equal to the file on disk), and its status_note names c07f1642f0e. So the coordinator's "not yet regenerated" is stale: the file is current. The SUPERSEDED.txt beside r69 still says "generated for ... c114661abec"; stale text, harmless (L8: update it to c07f1642f0e).
- Does the r4 record's device-handler tier fail without the second commit? The r4 record's tier `device-handler` requires TestFreeBSDRejectDevicesBeforeCheckpoint; pertest/fix (guard-only) shows that test exit 2 (panic). So yes: the gate would have failed on c114661abec. The same holds for freebsd-target-pid-handler, freebsd-create-resources, r37-server-resource-safety, r41-windows-config-guard, r42-mount-request-guard (and r43 via NormalMount). That is six existing tiers, which is also the evidence that those _66 gates are the right regression net for this class.
- Still not independently reviewed: the new r69b file's content beyond the above; and L2 (new tiers run with the Makefile's -tags) remains unchecked.

## 4. The two TestServer failures and the Ginkgo coverage
- Failures on fix2: "RunPodSandbox should fail with relative log path" (AfterEach: gomock missing call) and "PodSandboxStatus should succeed with already stopped sandbox" (sandbox_stop_test.go:27, "missing infra directory"). Both appear in the e66 log with the same specs and the stopped-sandbox error text verbatim. Neither goes near rdom caps (a storage-mock expectation and a missing infra directory).
- Caveat 1: the e66 TestServer.log ends mid-run: "Will run 242 of 242 specs", dots and S's, then nothing; no "Ran N of M" line, no summary, no PASS/FAIL. The run was cut off (exit status 1 recorded, cause not recorded; no panic text). So _66 baseline for TestServer is only the specs that ran before the cut: it shows those two failures and nothing else, but e66 cannot prove the absence of other _66 failures later in the run. That weakens "pre-existing" only for failures that might exist on _66 too; it hides nothing on e5-2.
- Caveat 2: on e52/fix2 the run is complete: "Ran 234 of 249 specs", 232 passed, 2 failed, 15 skipped, 0 pending. Nothing ended early; 249 = 242 + 7 E5 specs. The 15 skipped are Ginkgo Skip()s, which I located by source: CRIU checkpoint/restore (container_checkpoint_test.go:24, container_restore_test.go:31, "Check CRIU" when criu is missing), "should run as root" (container_restore_test.go:402, sandbox_run_test.go:32), and "requires cgroup v2" (container_update_resources_test.go:95). Specific skipped spec names are not listed in the log (Ginkgo prints only S marks), so I cannot say which individual specs were skipped, only the five skip sites. None is an E5 spec by name; E5's are Go tests plus the extra specs counted above. Because the harness runs as non-root in the pertest (the sandbox_run skip site is rootless-guarded), E5-relevant RunPodSandbox specs that need root would be skipped in both e66 and e5-2: coverage gap, not a regression.
- L9: the "relative log path" failure's message differs: e66 and e52 report missing `CreatePodSandbox`, fix2 reports missing `DeleteContainer`. In the test (sandbox_run_test.go:120) both are expected in order, so on every run both are missing and gomock shows one of them; the shown one looks like a random map order (e52, fix2 and e66 differ with different seeds), not a behaviour change. Unconfirmed: ask for the full gomock output (or run with -ginkgo.seed from e66) to close this; if CreatePodSandbox did run on fix2, the E5 change moved this spec's path, which I doubt (the request has no namespace options and fails the platform check first).

## 5. Do E5-1 and E5-0 need the same whole-package run?
Yes. The panics came from `Server.rdomCaps`, introduced by E5-1 (d58806bf4b6); the nine tests that broke are _66 pins (device, mount, resources, windows, target). E5-0 added no server hook (internal/oci, probe and accessor), so it only needs the internal/oci package and whatever depends on it. E5-1 was reviewed READY (e5-0-e5-1-review-2.md, final verdict READY at line 392; e5-2-review-1 READY WITH CONDITIONS) with the nine pins broken: both reviews' gates were named test lists (the do-test targets and the new E5 tiers plus guest suites), not the _66 record tiers or ./server as a whole. The first run of the _66 tiers against an E5 tree was the _69 build, which is how this was found. What it says about the gate: a named-test gate only proves the new behaviour and the tests the author thought of; it cannot see collateral damage in tests that share a type (here a bare `Server{}` used as a validation harness). Condition for the process: any change to a shared server method (here `Server.rdomCaps`, called from CreateContainer) must run (a) every _66 record tier and (b) the whole `./server` package once per-test as pertest did, in the READY criteria of the E5 reviews. E5-1 itself is fixed by this branch (the guard lives in the E5-2 patch file, which is applied after E5-1's); I recommend a note in the E5-1/E5-2 reviews' history, not a re-review of E5-1.

## Recheck verdict: READY WITH CONDITIONS
Code: sound and fail-closed; the revised scope (no reorder) preserves the _66 order. Conditions: (1) correct "8" to 9 in the notes and the L8 SUPERSEDED text; (2) close L9 (full gomock message or same-seed rerun) or state it as unconfirmed; (3) record that the e66 TestServer run was cut off, so the two failures are "seen on _66 before the cut"; (4) confirm the new tiers run with the Makefile's -tags (L2); (5) add the whole-package per-test run and the _66 tiers to the E5 gate (item 5). None blocks the port patch itself.

---

# Review of f40f5ffb981 (k8s/e2e-builder-fixes, cri-o builder file-scoped step)

Reviewer: same, 2026-12-16, read-only (no builds, no guests). Read: git show f40f5ffb981, Tools/5bsd-cloud/build-crio-package.py in e2efix, the patched tree build/sbo-replay2, crio69-record/crio-r69{b,c}-candidate.json, build/run-crio-c.sh, build/crio-69c/{builder.py,crio_full_source_gate.py,result.json}.

The change is one line: `server/resource_cpu_freebsd.go` is added to the `go test` file list at build-crio-package.py:187.

## 1. Right and complete?
Right for what the step is. Complete only for the update/create validators, not the pod variant.
- Same tests as _66: the step still names resource_update_freebsd.go and resource_update_freebsd_test.go, i.e. TestValidatePlatformResourceUpdate (20 subtests, the only test in that file). Unchanged selection; the added file only supplies the symbols E5-1 moved out (`validateFreeBSDCPUBandwidth`, `validateFreeBSDPodCPUBandwidth`, constants, at resource_cpu_freebsd.go:21-55).
- Catches a broken update validator: yes. `validatePlatformResourceUpdateWith` ends in `validateFreeBSDCPUBandwidth(..., caps, false)` (resource_update_freebsd.go:46), the test calls `validatePlatformResourceUpdate` with zero caps, and the subtests "finite CPU quota" and "nondefault CPU period" expect a reject; a nil-returning validator flips them. This matches the agent's mutation.
- Pod variant: NO. TestValidatePlatformResourceUpdate never calls a pod function; `validateFreeBSDPodCPUBandwidth` is reached only via `validatePlatformPodResourceInputsWith` (resource_update_freebsd.go:82), which this test does not call. A nil-return mutation of the pod validator passes this step. The agent's mutation proof therefore does not cover it, and the commit message does not claim it does. The pod validator is covered by the record tiers (e5-resource-cpu: TestFreeBSDPodCPUBandwidthRule, TestFreeBSDPodCPUWithNestedQuota, TestFreeBSDPodUpdateValidationWithNestedQuota), which passed. So no coverage hole in the build overall; this step is a pre-build smoke check and was never meant to be the gate. Finding L1: say so in the step's `resource_validation_scope` text, or add a pod case to the file-scoped step later (that needs adding resource_update_freebsd_test.go-side cases or running resource_cpu_freebsd_test.go as a fourth file; optional).
- Also note: with zero caps the step exercises only the "no capability" rejections, not the E5 positive paths (those are the tiers').

## 2. Layout dependence
- Compile-level: a file-scoped `go test a.go b.go c_test.go` compiles those files as one synthetic package. A moved or newly needed symbol fails loudly with "undefined: ..." (this is exactly how the bug showed). It cannot pass vacuously. It will break again whenever E5 or a later change moves a symbol this trio uses into yet another file (e.g. a split of resource_update_freebsd.go's helpers, or a new import of server-package types). It fails loudly then, after all 58 tiers and ~the cost of a full tier run: a late and expensive failure (L2: run the file-scoped steps before the tiers, or derive the file list with `go list -deps`/`go vet` on the package instead).
- Silent skip (M1): every file-scoped step is guarded by `next(wrkdir.glob('cri-o-*/<file>'), None)` followed by `if x is not None:` (lines 182, 201, 218, 236, 256). If the anchor file is renamed or removed, the whole step is silently skipped, with no `resource_*_validation` key in the report and `result: PASS` still possible. Layout changes can therefore turn validation OFF without failing. The report keys are absent when skipped, but nothing checks for them. Recommend failing when the anchor is missing (or at least recording `skipped`).
- Other file-naming spots: lines 201-272 (cpuset, config, guard/transaction, lib spec) name internal/oci/resource_cpuset_freebsd.go, resource_config_freebsd.go, resource_update_guard_freebsd.go, resource_update_transaction.go, internal/lib/resource_spec_freebsd.go (+ _test files): all exist on the replay tree, and none of the E5-1/E5-2 patch headers I listed touches them (the E5-2 pod-quota patch touches server/resource_cpu_freebsd.go, resource_update_freebsd.go, sandbox_* and internal/oci/rdom_caps*; the sweep patch touches server/server.go). Line 319: `container_create_freebsd.go` must exist exactly once and contain "linprocfs": present on the tree (1 occurrence); it was not run through the builder, so it is unverified by execution, but the file is untouched by the E5 patches listed. crio_full_source_gate.py names no .go files (the tiers come from the record).
- Helper identity is checked loudly: the builder refuses to run if build-crio-package.py, crio_full_source_gate.py or package_runtime_dependencies.py differ from the record's `qualification_helpers` (lines 120-124, 154, 166), so a stale builder is impossible.

## 3. Record r69c
- crio-r69c-candidate.json sha256 recomputed: bf92c916c56a16ca5359cfe0fd1a8fccbfc258c08cd9c9438dd4e6cba32c94a4 (equal to the claim and to the --candidate-record-sha256 in run-crio-c.sh).
- Field-by-field diff against r69b: only `candidate_update.status_note` (adds "supersedes crio-r69b-candidate.json (builder file-scoped step fixed, e2efix f40f5ffb981)") and `qualification_helpers['build-crio-package.py']` (4760ad3f... -> aebdf6af12758d52f46b35e2bd8a6b41724123be94fe42e36af1f97ec6179701). Nothing else differs (tiers, port_inputs, source_files unchanged).
- `sha256 Tools/5bsd-cloud/build-crio-package.py` in the e2efix worktree = aebdf6af...9701, the worktree is clean (git status empty), HEAD = f40f5ffb981, so the hash is of the committed file. crio_full_source_gate.py (2158745f...) and package_runtime_dependencies.py (a4acf6bb...) are identical in e2efix and e5sbo, and match the record's helper entries.
- L3: the status_note still says "Written by build/make-crio69b-record.py" and the r69b SUPERSEDED note exists; harmless. make-crio69c-record.py is the actual writer.

## 4. Is crio-69c running the right inputs?
Yes, by inspection of the launch script and the work dir:
- run-crio-c.sh: `cd /usr/obj/5BSD-ports-e2efix/Tools/5bsd-cloud && python3.12 -B build-crio-package.py --ports /usr/obj/5BSD-ports-e5sbo ... --candidate-record .../crio-r69c-candidate.json --candidate-record-sha256 bf92c916... --work .../crio-69c`, under the heavy-build lockf. The builder is the e2efix one (f40f5ffb981) and the ports tree is e5sbo (HEAD c07f1642f0e for the cri-o port; verify HEAD is still c07f1642f0e when the run starts).
- The work dir crio-69c already exists and is RUNNING: result.json shows PORTSDIR=/usr/obj/5BSD-ports-e5sbo and the e5sbo cri-o port path; its copied builder.py hashes to aebdf6af...9701 and crio_full_source_gate.py to 2158745f...; checksum/patch logs and config/server-go tier outputs are present. So it is not merely queued; the lock was acquired and the build is underway. Do NOT dequeue/kill it: it is the right run, and the record/builder checks will make it fail early if anything differs.

## Findings
- M1: file-scoped steps silently skip when the anchor file is absent (build-crio-package.py:182,201,218,236,256). Not caused by f40f5ffb981; this is the layout hazard the question asks about.
- L1: the step's mutation evidence does not cover the pod validator (covered by tiers instead).
- L2: the file-scoped steps run after ~58 tiers; failures are loud but late.
- L3: stale "Written by make-crio69b-record.py" text in r69c's status note.
- (carried) linprocfs source check not exercised through the builder on the E5 tree.

## Verdict: READY (the commit and the r69c record); with M1 and L1-L3 recommended as follow-ups, not conditions
The fix is correct for the failure observed, the helper hash and record are exact, and the 69c build uses the right builder and tree. Let crio-69c run (do not dequeue). After it finishes, check its result.json for `resource_validation: PASS` and that the cpuset, config, ordering and snapshot keys are all present (to prove none was silently skipped).

---

# Review of 7b3f93ae629 + bc660b94a47 (k8s/e2e-builder-fixes, worker base repository link)

Reviewer: same, 2026-12-16, read-only (no builds, no guests). Read: both diffs, worker_base_repository.py and build-worker.py in e2efix, the callers, test-worker-base-repository.py, build/worker-input/{builder.json,builder.tar}, build/worker-build/vm.sh. I did not run the 9 tests.

## 1. Is it a security weakening?
No material one. What the receipt binds is unchanged and verified identically for both links:
- the receipt is a regular, non-symlink file under /usr/obj; schema and record `system-packages`; ABI `FreeBSD:16:amd64`;
- `source_provenance_sha256` equals the sha of the staged source provenance (re-hashed in the call), and the receipt's `source_identity` equals the staged identity (source_root, git_commit, git_branch, worktree, status/tracked-diff/untracked hashes), so the base must have been built from exactly the source being staged;
- `generation` is a bare name, the chosen link must resolve to `<REPO_PARENT>/<generation>`, and `repository_root` equals that resolved path;
- every catalog file (meta, meta.conf, packagesite.pkg, data.pkg) hash, the 5BSD-set-base archive hash, and that archive's manifest name/version/ABI.
The only thing the link name selects is which symlink in REPO_PARENT must point at the receipt's generation. Nothing after that line depends on the link. The code path is the same lines for both (diff: only the three error strings and the path). `link_name` is validated against a closed tuple in the function AND by argparse `choices` (two layers).
Could candidate-built get a stale published base past the check? The "stale for latest-built" refusal exists to catch a receipt whose generation is not the current published one. With `candidate-built` the same refusal applies against that link, so a receipt passes only if candidate-built points at its generation. A stale published receipt could pass only if someone points candidate-built at the old generation, and even then the receipt's source identity must still equal the staged source (the stale base was built from a different commit, so it fails "source identity does not match staged base"). The links live in the same /usr/obj directory under the same user as latest-built, so the trust level is unchanged: whoever can move candidate-built could equally move latest-built. This is acceptable and is the intended use (unpublished candidate, latest-built must not move). The result is no longer "the published base", and that must be visible:
- M1 (visibility): the evidence returned (receipt, generation, repository_root, package_set_identity, catalog_files) and recorded in the worker image report does not say which link was used. A worker image built from an unpublished candidate is indistinguishable in its recorded evidence from one built from the published base, except by comparing generation names. Add `'link': link_name` to the returned dict (and so to `base_repository` in the build report, build-worker.py:211). Small, and it makes the choice auditable.
- L1: docstring first line ("Pin latest-built (or, when asked, candidate-built)") fine; the module's local variable is still named `latest`, and the help text of `--base-repository-provenance` still says "for latest-built" (build-worker.py:56). Cosmetic.

## 2. Default and other callers
Default is `latest-built` both in the function signature and the argparse default; the 7b3f93ae629 diff leaves every existing invocation unchanged. Callers: `verify_base_repository` is called once, build-worker.py:102 (grep of Tools/5bsd-cloud finds no other caller). Other references to build-worker.py are tests and READMEs (test-worker-boot-config.py invokes it with an invalid configuration and `--base-repository-provenance /tmp/not-read-base.json`; the option is optional, so those still run) and the transfer manifest (build-worker.py lists itself and worker_base_repository.py in BUILDER_INPUTS, so the transfer pin changes, see item 4). The only run script that sets the new flag is build/worker-build/vm.sh:78 (the candidate). Any other vm.sh or driver still omits it and gets latest-built. I did not look inside other runs' scripts outside build/worker-build.

## 3. Tests
- test_candidate_built_link_is_matched_only_when_asked: candidate-built -> generation, latest-built -> another generation `16.other` (bc660b94a47 creates the directory, so latest-built resolves and the failure is the intended "receipt is stale for latest-built", not "missing"). Asserts `stale for latest-built` with the default call, then OK with `link_name='candidate-built'`. This pins "matches only when asked" and the default (the first assertion is a default call failing).
- test_rejects_unknown_link_name: `link_name='latest'` -> 'unsupported base repository link'. Pins the function-level refusal. The argparse `choices` layer has no test.
Missing (L2): (a) candidate-built pointing at a DIFFERENT generation than the receipt ("stale for candidate-built" refusal) and a missing candidate-built link ("generation is missing"): the candidate link's own refusals are untested; (b) a test that candidate-built does not skip the remaining checks (e.g. source identity mismatch or catalog hash mismatch still refused with `link_name='candidate-built'`); (c) argparse rejects `--base-repository-link bogus` and the default is latest-built. (a)-(c) are cheap; (b) is the one that matters for item 1.

## 4. builder.tar and the pin
- build/worker-input/builder.tar sha256 equals `archive_sha256` in builder.json; the tar holds the 12 BUILDER_INPUTS. I extracted it into the scratchpad and compared each file with Tools/5bsd-cloud in the e2efix worktree: all 12 sha256 match (build-worker.py b72a3fbd...a1, worker_base_repository.py fde3481b...b81592, the rest unchanged from the earlier archive), and `git status` of e2efix is clean at bc660b94a47, so the archived files are the committed ones. The two changed files carry mtime 21:46, the commit time.
- builder.json lists the same 12 inputs and `inputs_sha256` 36685980e657c9fad6fec113175af21f2a98aaf24def3882bc9bb4797b73ec4b. I did not recompute that value (it is produced by the transfer tool, per README.worker-stage-transfer; I could not locate and run its formula read-only); what I did verify is that its inputs (the per-file records) equal the committed files.
- vm.sh:78 passes `--base-repository-link candidate-built --base-repository-provenance .../16.snap20261216084634/system-packages-provenance.json`. Consistent with the candidate generation the coordinator named.

## Findings
- M1: record the link used in the verified evidence/report (auditability of "unpublished candidate").
- L1: help text/variable names still say latest-built.
- L2: missing tests (candidate link's own refusals, other checks still applied with the candidate link, argparse).

## Verdict: READY WITH CONDITIONS
Not a weakening: same receipt binding, same verification, same trust, closed link set, safe default. Conditions are small and none need block the queued worker build: M1 (record the link) and the L2 (b) test should land before this is relied on for a published image. Do NOT stop the queued worker build: its builder is the committed and correctly pinned one, it uses the intended candidate generation, and the receipt must still match the staged source identity and all catalog hashes, so it cannot silently build from a wrong base.
