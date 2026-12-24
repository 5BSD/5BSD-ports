# Review 2: Kubernetes E5-3, memory limits in the runtime (ports k8s/e5-3-memory 6972d210b25..ad9bae8824b) and the driver k8s/limits-e2e a7d2fbb354e

Reviewer: independent, read-only, 2026-12-24. Scope: the five review-1 fix commits in `/usr/obj/5BSD-ports-e5lab`:

- `9d0121428cc` ocijail r31
- `78af7fa0d85` CRI-O r71
- `6cf871ce62b` kubelet r40
- `08714462787` cri-tools r7
- `ad9bae8824b` worker tools

The driver branch `k8s/limits-e2e` (`7939a8e1f8d..a7d2fbb354e`, `Tools/5bsd-cloud/e2e/run-limits-e2e.sh`) is in
`/usr/obj/5BSD-ports-k8se2e`. Previous review: `e5-3-review-1.md`. Kernel interface: `/usr/obj/5BSD-src-e4a1b`
(29ac16544b0), `sys/sys/rdom.h`, `sys/kern/kern_rdom.c` (`rdom_mem_oomerr`, `rdom_mem_set_limit`) and
`sys/vm/vm_fault.c` (`vm_fault_rdom_signal`).

What I did: I read the commit diffs and the resulting files. For the patched sources I read the final patch files under
`files/` and the whole files under `files/rdom` and `files/tests`. I checked the kernel side of the OOM counters and the
swap rule. Nothing was built, run or modified, no guest was started and no patch was applied. Both worktrees were clean.
Line numbers refer to the files in the worktrees, and for CRI-O and kubelet to the patch files.

## Verdict: NOT READY (0 High, 2 Medium, 6 Low)

The three product Highs of review 1 are fixed correctly:

- **H1:** the OOM counters are read, so option A can fire.
- **H2:** the pod limit reaches the pod domain, both at create and at update.
- **H3:** the rollback restores each knob independently, saves only what the kernel holds, and reports both
  outcomes.

M3 and M4 are done, and so are most of the lows.

Two Mediums remain:

- **M-A:** the memory half of the mutation proof added for M2 cannot pass, even on a correct implementation.
- **M-B:** one CRI-O stats path still falls back to RSS on a node that enforces memory, without a correct message.
  That is the exact rule M1 set.

The driver needs the memory gate and a pod-domain check before its combined profile can serve as evidence (L-1).

## What is right

1. **H1, the OOM counters.**
   - The kernel struct has both counters: `rdom.h:111,147`, copied at `kern_rdom.c:631-632`.
   - `to_info` copies them (`rdom_client.cpp`).
   - `read_path_chain` sets `oomerr` on the first entry only, as the saturating sum of the two
     (`rdom_runtime.cpp:387-398`).
   - Ancestors stay null, so a sibling's or the pod's SIGBUS is never this container's evidence.
   - `vm_fault_rdom_signal` counts each BUS_OOMERR delivery once, on `p->p_rdom` and never on the ancestors, in
     exactly one of the two counters (`vm_fault.c:313-330`, `kern_rdom.c:1658-1665`). So the sum is the number of
     deliveries to this domain's processes.
   - The baseline of a fresh own domain is still 0 (`apply_baseline`). That is right because each start makes a new
     domain.
   - The E5-0 null pin is flipped (`tests/rdom-runtime.cpp:266-295`).
   - `test_finalize_option_a` drives `finalize_first_stop` through the fake. It runs once with the own counter and once
     with the foreign counter, and checks that the pod domain's count gives no marker. Both cases are red on the old
     code.
2. **Counting foreign refusals.** The choice to sum the foreign counter is defensible: the container's own process
   took SIGBUS from a memory refusal and died. Design line 1494 records it. See L-4 for one consequence that should be
   written down.
3. **H2, the pod limit.**
   - Create: `applyFreeBSDPodCPU` now calls `g.SetLinuxResourcesMemoryLimit` for a positive composed limit. The
     infra container's domain is the pod domain, so ocijail's `create_domain` sets it there (`rdom_apply.h:77-87`).
   - Update: the legacy RSS comparison is gone. `podMemoryUpdate` sends the composed limit, `-1` (clear, and a no-op
     when the live value already matches; `update_memory` at `rdom_apply.cpp:560`) where the runtime enforces memory,
     or nothing where it does not. A pod that still carries the removed annotation is refused.
   - Kubelet: K12 sends the declared-all aggregate only with `KUBELET_FREEBSD_POD_MEMORY_LIMIT=1`. The rc script sets
     it from `kubelet-rdom-labels --pod-memory`, which uses the same test as the memory label.
   - Pod-level `spec.resources` memory is refused without the gate, or without PodLevelResources, at sandbox creation.
     It is never accepted and dropped.
   - A positive limit with a CRI-O lacking the memory cap is still refused in the composition.
   - With overhead and the gate off, the result is 0, because overhead is added only to a positive limit.
4. **H3, the rollback** (`rollback_update`, `rdom_apply.cpp:655-722`; `update.cpp` patch).
   - Memory and CPU are restored separately, and each keeps its own result and message. The message names both
     outcomes.
   - The record is saved as `record_before` only when both restores succeed.
   - If a restore failed, the domain is read again. The record takes the failed knob's live value, including the
     clamp flag reasoning, and is saved.
   - If even that read fails, the state file is left alone and the message says so.
   - `restore_memory` has the three immediate EBUSY retries, and its message carries the live committed and reserved
     bytes.
   - Both `update.cpp` failure paths (the failed update and the failed placement) use the helper.
   - The guest M2 cases grep the new texts.
   - The fake now uses committed + reserved, and models the first-limit swap rule as `rdom_mem_set_limit` does
     (`kern_rdom.c:1819-1850`). The unit cases cover both partial failures.
5. **OOM guard in CRI-O** (`oom_platform_freebsd.go`).
   - The decision is one function, `platformOOMKilled`.
   - A marker the rule rejects is removed (L5).
   - The state-failed path applies the rule to an existing `rdom-final.json` and never guesses.
   - The non-FreeBSD version keeps upstream's behaviour.
6. **M1, mostly.**
   - Both stats paths call `applyRDOMMemory` before `ss.ctrStats` is stored, so the two no longer disagree.
   - Pod stats come from the infra container, which is the pod domain.
   - A failed readback withholds the numbers with a Warn.
   - The empty `runtimePath` finding is real, and `rdomTarget` fixes it. It takes the handler's path and root, so
     `--root` is passed (L7).
   - ResourceStatus runs only where memory is enforced, and maps unlimited to 0.
   - Lock order: resourceUpdate, then opLock. That is the order the existing ResourceStatus uses.
7. **M3.**
   - `build-worker.py` removes the receipt, the image, `root.ufs`, the sidecar and the old `inputs.json` before it
     writes the new inputs. It writes `image-receipt.json` atomically, with a file and directory fsync, after `mkimg`.
   - The verifier checks:
     - the receipt's schema, inputs hash, image hash and kernel digest;
     - the image root's kernel and the staged kernel;
     - the sidecar's file name.
   - The revision pins move to `--require-revision`, and the profile passes them.
8. **M4 and the RCTL path.**
   - ocijail refuses the annotation at create.
   - `features` no longer advertises it.
   - `delete` still removes a pre-E5-3 rule.
   - `tests/rss-path-removed.sh` runs in `do-test` and in the builder.
   - CRI-O removed `requireRSSRuntime` and refuses the annotation.
   - K10 sums the pods' headroom only when every pod has a limit.
   - The cri-tools OOM sibling touches memory in user space, avoiding the EFAULT trap.
   - What is left (C13, re-pinning cri-tools r7, burner r4) is named in design 16.2.
9. **M2, the scan.** `FORBIDDEN_IN_SHIPPED` keeps the old memory define, and `test_every_test_define_of_the_port_is_scanned`
   finds every `OCIJAIL_TEST_*` name in `files/rdom`, `files/patch-*` and the Makefile.
10. **Lows 1-3 and 6-10** are addressed as their commits describe: README, comment, gofmt folding, the zero-context
    hunk, the swap EBUSY text, the fake semantics and the conformance S12 rows.

## Medium

### M-A. The memory mutation proof can never pass: the mutation build fails create at the readback instead of running unlimited

`9d0121428cc` makes `OCIJAIL_TEST_SKIP_RDOM_POLICY` skip `apply_memory` too ("one MUT build proves both").

`create_domain` reads the limit back after `apply_memory` and turns a mismatch into EIO (`rdom_apply.cpp:302-316`,
line 306). It then retires the domain and fails the create. On the mutation build `apply_memory` returns 0 without
setting anything, so the readback sees `RDOM_MEM_UNLIMITED != 67108864`, and every memory-limited create fails with EIO.
`update_memory` does the same at line 585 ("memory limit did not read back"). The CPU path has no readback on create,
which is why the CPU mutation worked.

Effect in `tests/guest-e51.sh` section 6, once the kernel has the bit:

- On MUT, `up` fails.
- Only `MEM_LIMIT_ENFORCED FAIL "create failed..."` is printed (line 551), and `MEM_OOM_EVIDENCE` is never printed.
- The proof at lines 596-605 needs `E51_MUT_MEM_OOM_EVIDENCE=FAIL`, so it prints `E51_MEMORY_MUTATION_PROOF=FAIL` on a
  correct implementation.

And if the grep were loosened, the mutation would still prove nothing about enforcement. It would show that the
readback check catches a skipped call, which is a different property from "the guest checks fail when the limit is not
enforced".

**Fix:** choose one.

- (a) Under the define, also skip the memory readback comparison in `create_domain` and `update_memory`, so that the
  MUT binary really runs with no limit. The string then completes, failcnt stays 0 and no marker appears. Keep the
  define out of the shipped binary as now.
- (b) Make the memory mutation a separate define that skips the call and the readback.

Either way:

- Make section 6 print both MEM verdicts on every path.
- Add a unit-level check, built with the define against the fake, that a memory-limited `create_domain` succeeds and
  leaves the fake unlimited. Without that check the guest proof is the first place this shows up, and that is after
  the owner flips the bit.

### M-B. A failed caps probe still gives RSS memory statistics on a memory-enforcing node, with a misleading warning

`applyRDOMMemory` and `applyRDOMPodMemory` (`patch-~~~~~~~~~~~rdom-e5-3-stats-helper.go:47-58, 66-79`) leave
`containerCRIStats`' RSS/RACCT numbers in place whenever `enforced` is false and `err` is nil.
`rdomMemoryStatus` (`patch-~~~~~~~~~~~rdom-e5-3-memory-status.go:26-31`) returns exactly that in two cases.

1. **The caps probe fails.** `rdomCapsForPath` (`patch-internal_oci_rdom_caps_freebsd.go:49-53`) logs
   "...failed; CPU limits stay rejected" and returns empty caps. A failure is not cached, so the next poll probes again.
   A transient failure of `ocijail features` (fork pressure, a runtime being replaced) therefore puts RSS samples into
   a series of committed bytes, for a container whose limit the kernel is enforcing. The warning talks about CPU
   limits, not memory statistics.
2. **`t.path` is empty.** This happens when the container has no platform path and `getRuntimeHandler` fails, for
   example after a configuration reload drops the handler. The result is RSS with no message at all.

That breaks M1's stated rule: "a failed readback withholds the numbers... never mixed". The kubelet's eviction and
summary read these values (design 5.4).

**Fix:** decide "enforced" per container from something that does not change between polls. Options:

- the container's recorded rdom record (`ocijail resources` already says `domain.present`);
- caps cached at create.

Treat a probe error or an unresolved runtime as a failed readback: withhold the numbers with a Warn that names memory
statistics. Add the two cases to the `updateSandbox` fixture test (probe error, unknown handler), each expecting
withheld memory, not RSS.

## Low

- **L-1. The driver's combined profile does not prove the pod memory path** (`run-limits-e2e.sh:393-432, 528-573`).
  - `stage_gate` checks `--pod-quota` and `KUBELET_FREEBSD_POD_CPU_QUOTA=1`, but neither
    `kubelet-rdom-labels --pod-memory` = 1 nor `KUBELET_FREEBSD_POD_MEMORY_LIMIT=1` in the kubelet's environment. The
    gate grep at line 399 selects only the CPU variable.
  - `stage_memory_pod` reads only the container domain (`domfield "$mct" ...`). It never checks that the pod domain
    carries the 128 MiB aggregate (`domfield "$msb" limit --pod`), which is the end-to-end proof of review 1 H2
    ("limits-pod step 4").
  - A run with the gate off would pass every J_ verdict while the pod domain stays unlimited.

  Add G_POD_MEMORY_CHECK, G_POD_MEMORY_ENV and J_POD_MEMORY_LIMIT_READBACK (combined profile only). This is Low only
  because the driver has not run.
- **L-2. The driver's comment at line 75 says "memory-capable r2 burner".** The pinned digest `fe8078fd...` is the r3
  image (`probe-registry.py:17`). Text only.
- **L-3. The OOM negatives of review 1 condition 6 have no guest case in either suite.** The case should show OOM is
  not reported after a kubelet stop, after exit 0, or across a CRI-O restart. The unit table covers them; the guest
  evidence still owes them. Add them to the E53_GREEN marker's list, or to the driver.
- **L-4. A foreign refusal is reported as this container's OOMKilled although its own limit was not reached.** An
  example is a shared tmpfs object owned by another pod's domain at that domain's limit. That is the chosen semantics,
  but design 3.5 should say in one sentence that OOMKilled means "took a memory-refusal SIGBUS", not "hit its own
  limit", so a reader of the pod status is not misled.
- **L-5. The stats cost on every poll.** Both stats paths now spawn one `ocijail resources` per running container,
  plus one per pod, under the container's resourceUpdate lock. Record it with the perf items for the quiet-host
  measurement. No change is needed now.
- **L-6. The worker receipt binds the image to the staging root's kernel, not to the image's contents.** The verifier
  hashes `work/root/boot/kernel/kernel`, but nothing compares the image bytes with that root. The receipt and the
  image are written by the same builder, so this is the accepted trust boundary of review 1 M3. Say so in the
  module's docstring.

## Conditions to reach READY

1. Fix M-A, with the fake-backed mutation check, and make section 6 emit both MEM verdicts on every path.
2. Fix M-B, with the two fixture cases.
3. Fix L-1 in the driver before any combined-profile run counts.
4. Still owed from review 1: guest evidence on an E4a stage kernel with the memory bit. That covers create, update,
   rollback, OOM with the negatives (L-3), stats, and the pod domain limit.

   Until the owner flips the bit, the honest claim stays "fail-closed when the bit is absent". k8s/kp7-fixes must be
   rebased onto ad9bae8824b (see `kp7-fixes-review-1.md`). The r71 CRI-O candidate record must be refreshed after
   that rebase, because 8d8aaa7fbf5 changes the builder hash.

A re-check of the M-A and M-B fixes is enough; no full round is needed.

---

## Re-check 1 (2026-12-24): k8s/e5-3-memory 4f008a4f113 and k8s/limits-e2e 2976c1cd0c4

Reviewer: same, read-only. Commits checked:

- `4505a437de2` (M-A)
- `6b0a226f68e` (M-B)
- `4f008a4f113` (L-6 text)
- the driver `2976c1cd0c4`, which is rebased onto 4f008a4f113 with the three earlier driver commits re-hashed

Nothing was built or run, and both worktrees were clean. The tests named below were read, not run.

### Verdict: READY (code review)

M-A, M-B and L-1 are fixed. The remaining conditions are evidence conditions: guest runs with the memory bit, and the
OOM negatives (L-3). Neither is a code finding.

### M-A: fixed

- `memory_limit_reads_back()` (`rdom_apply.cpp:98-112`) returns true under `OCIJAIL_TEST_SKIP_RDOM_POLICY` and compares
  in the shipped build. `create_domain` (:323) and `update_memory` (:602) use it. So the MUT binary creates and updates
  a memory-limited container that runs unlimited: the string completes, failcnt stays 0 and no marker appears.
- The shipped binary carries no new define string. The function name is not in `FORBIDDEN_IN_SHIPPED`, and does not
  need to be: it is not a test switch, and its MUT body exists only under the define.
- The update-mismatch restore path also calls `apply_memory`, which is a no-op under the define. That is harmless.
- **New `tests/rdom-mutation.cpp`.** It refuses to build without the define (`#error`). Against the fake it checks
  three things: a CPU+memory create succeeds, the domain stays unlimited and unthrottled, and a memory update succeeds
  and leaves the domain unlimited.
  - It prints `PASS N rdom mutation checks` (`rdom_check.h:40`). The builder requires `rdom mutation checks`, and the
    Makefile runs it in `do-test`.
  - It is red on the round-1 code, where `create_domain` returned EIO.
  - The define reaches only this test program and the MUT build, never the shipped binary.
- **`guest-e51.sh`:**
  - Both MEM verdicts are now printed on every path: success, create failed (:553-554), and the DEFERRED lines
    (:559-560).
  - The proof first refuses a MUT create failure as "failed the create instead of running unlimited" (:603-604), then
    needs MUT FAIL on both verdicts and REAL PASS on both.
  - The grep `E51_MUT_MEM_LIMIT_ENFORCED=FAIL create failed` matches `verdict`'s `E51_${LABEL}_$1=$2 $3` format
    (:53-54).

### M-B: fixed (by the spec rather than the domain record; acceptable)

`rdomMemoryStatus` (`patch-~~~~~~~~~~~rdom-e5-3-memory-status.go`) now works as follows.

1. A stopped, spoofed or stateless container is "not enforced". That is the same as before: no readback, and nothing
   to mix.
2. An empty `t.path` is a failed readback: enforced true, with an error that names the handler.
3. A container whose acknowledged spec carries a positive memory limit is enforced without consulting the probe. CRI-O
   accepts such a spec only with the capability, so this is a per-container fact that does not change between polls.
   It uses the spec rather than the domain record. The spec read (`Container.Spec()`, `metaLock`, nil-safe) does not
   nest the opLock.
4. Otherwise `rdomCapsProbe` decides: an error is a failed readback; a successful "no memory" (cached) is the only
   "not enforced" answer.

`applyRDOMMemory` and `applyRDOMPodMemory` withhold on an error. RSS is used only when it is known that nothing
enforces memory for that container. The admission path keeps the old fail-closed wrapper, and its warning now names
memory too.

`TestRDOMMemoryStatusNeverFallsBackOnAnUnknown` covers four cases: unresolved runtime, probe error, known-not-enforced,
and a limited spec with a failing probe whose readback succeeds. It is in `do-test-resource-memory`, and the first two
cases are red on the round-1 code.

- **Re-check Low RC-1.** A container with no own limit inside a limited pod (only the pod domain is limited), on a
  node where the probe keeps failing, has its numbers withheld on every poll, with one Warn per container per poll.
  That is correct by the rule, but noisy. Rate-limit the warning, or log only the first failure until a success.
  Optional.
- **Re-check Low RC-2.** The infra container's spec carries the pod limit only when the pod was created with one. A
  limit added later by a pod update reaches the domain, but not necessarily the stored spec, so the probe path decides
  for that pod. That is correct while the probe works, and withheld otherwise. No change needed; noted so that no
  later reader takes "spec" to mean "domain".

### L-1 (driver): fixed

- The gate records `--pod-memory` and both `KUBELET_FREEBSD_POD_*` variables in `gate.txt`.
- With `PROFILE=combined` it requires two things: G_POD_MEMORY_CHECK (`--pod-memory` = 1) and G_POD_MEMORY_ENV
  (`KUBELET_FREEBSD_POD_MEMORY_LIMIT=1` in the kubelet's environment). A failed gate stops the pod stage, as before.
- `stage_memory_pod` saves `resources --pod $msb` and requires J_POD_MEMORY_LIMIT_READBACK, the pod domain's
  `memory.limit` = 134217728. That value is the declared-all aggregate of the one 128 MiB container with no overhead;
  if a RuntimeClass with overhead is ever added, the expected value changes.
- `domfield ... --pod` is the same form E5-2 uses for `quota_us`. In the sorted readback JSON the first `"limit":` is
  the own domain's memory limit.
- The `cpu` profile is unchanged.
- L-2's comment now says r3, which matches the pinned digest.

### PORTREVISION: ocijail stays r31, CRI-O stays r71 (kubelet r40 and cri-tools r7 did not change in this round)

What I found:

- **The newest built packages are the round-0 ones.** The builder work directories are
  `/usr/obj/5BSD-e5-3-ocijail-r30` and `/usr/obj/5BSD-e5-3-crio-r70`, dated 2026-12-21. There are no `-r31`/`-r71`
  directories, and no other `/usr/obj` top-level name contains r31, r71, `_31` or `_71`.
- `/usr/obj/5BSD-e2e-wrk/packages` holds `ocijail-..._29/_30`, `cri-o-..._69/_70` and `kubelet-..._39`.
- The two package-set results in `/usr/obj/5BSD-e2e-wrk/inputs` name `_29/_69/_39` and `_30/_70/_39`. Neither names
  r31, r71 or r40.
- `/usr/obj/usr/src/repo` is the base-system repository and carries no ports packages.
- **Limit of the search:** a full-tree `find` for `ocijail-*_31.pkg`, `cri-o-*_71.pkg`, `kubelet-*_40.pkg` and
  `cri-tools-*_7.pkg` under `/usr/obj`, `/var/cache/pkg` and `/usr/ports/packages` found nothing in 300 s, but it hit
  its time limit. So that search is strong evidence, not proof.
- The round-1 commits themselves say "Code only: nothing compiled or run", and the KP1 status says package builds are
  still to come.

Judgement: **safe, on three conditions.** A PORTREVISION exists so that `pkg` and repositories can tell different
contents apart. If no r31 or r71 package was ever built, published, put in a package set or installed, no two
contents carry the same version, and reusing the number for unreleased content is normal practice. Other 5BSD records
also show that revisions are bumped once per release, not per commit.

1. **No r31, r71 (or r40, r7) package may be built until the E5-3 content is final.** That means this tip after the
   evidence check. Any build made before then, such as a trial build, must be thrown away, or the revision bumped
   before the next content change. The candidate records and package sets bind by archive SHA-256
   (`worker_image_provenance.py`, `crio_build_provenance`), so a stale same-version archive would be refused there.
   `pkg upgrade` on a worker would not refuse it: `pkg` compares versions only, so an installed early r31 would never
   be replaced by different r31 content.
2. **The CRI-O r71 candidate record must be made from the rebased kp7 tree.** Its builder hash comes from 8d8aaa7fbf5,
   and its `port_inputs` from this round-2 content.
3. **If a full `/usr/obj` package index (or a quiet-host full `find`) later shows any `_31` or `_71` archive dated
   2026-12-23 or later, bump both** (ocijail r32, CRI-O r72 with `RUN_DEPENDS` ocijail >= r32), and the driver's
   `combined` expectations with them.
