# Review 1: Kubernetes E5-3, memory limits in the runtime (ports branch k8s/e5-3-memory, e357683704e..6972d210b25)

Reviewer: independent, read-only. Scope: the five commits `6c84e7c40d9` (CRI-O r70), `de997ef6672` (ocijail r30),
`2a1db7cce9c` (native burner r3), `f316d73bb03` (worker package set), `6972d210b25` (worker image provenance) in
`/usr/obj/5BSD-ports-e5lab`, against design `kubernetes-e5-runtime-enforcement.md` (2, 3.3, 3.5, 4, 5.4, 6, 8, 10.4,
10.5) and the E4a kernel interface in `/usr/obj/5BSD-src-e4a1b` (`sys/sys/rdom.h`, `share/man/man4/rdom.4`).

What I did:

- Extracted the CRI-O distfile and the ocijail distfile (SHA-256 checked against `distinfo`) into my scratchpad.
- Applied every `files/patch-*` of both ports with `patch -E -p0 --forward`, in C-locale lexical order. All patches
  applied cleanly, with no rejects. I copied `files/rdom/*` into place as `post-patch` does.
- Read the patched sources.
- Ran `gofmt126 -l` on the E5-3 Go files.

Nothing was built, run, tested or modified. No guest was started. File:line references below point at the patched
trees, not at the patch files.

## Verdict: NOT READY

The gate for the missing kernel bit holds at both layers. On a kernel without `RDOM_CAP_MEMORY`:

- CRI-O refuses positive limits on container create and update, and on pod create and update.
- ocijail independently refuses on `create` and `update`, and in `create_domain`.

What fails is the slice's purpose once the bit is flipped:

- **The OOM rule never fires.** ocijail never reads `mem_oomerr`, so option A cannot report `OOMKilled` at all (H1).
- **A pod memory limit is accepted and dropped without a word** (H2).
- **An update rollback can report "resource policies restored"** while the raised memory limit is still in the kernel
  and the state file says otherwise (H3).

None of the three can be seen by the tests that exist. The guest case is `DEFERRED_GUEST_SETUP` until the bit flip, so
none of the memory behaviour has guest evidence.

## What is right

1. **Bit gating, both layers.**
   - CRI-O: `capsFromRDOMFeatures` needs `Enforces("memory.limit") && KernelHas(0x4)`, with a four-row matrix test.
     `validatePlatformResourceCreateWith`, `validatePlatformResourceUpdateWith` and
     `validatePlatformPodResourceInputsWith` reject `> 0 && !caps.MemoryLimit` and any negative value.
   - ocijail: `caps_for_features` sets `memory_limit` only from bit 0x4, and `features_for_kernel` lists `memory.limit`
     only then (tested).
   - ocijail create: the parser rejects `limit > 0` without the cap, and so does `create_domain`, with EOPNOTSUPP before
     any domain is made (tested: `w.dev.count()` unchanged).
   - ocijail update: the parser rejects any non-zero value without the cap.
   - Each of the four tests in `Test5BSDMemoryCreateGate`/`Test5BSDMemoryUpdateGate` and
     `test_memory_parser_is_feature_gated` fails on the pre-E5-3 code.
2. **ocijail create.**
   - Memory is applied after CPU and read back (`mem_limit != want` gives EIO). Any failure retires the new domain
     (tested with `memory_supported=false`).
   - `rdom=off` with a finite limit, a key longer than 64 bytes, `/dev/rdom` unavailable, and ESTALE on an old pod all
     fail closed for a finite limit (`create.cpp` 440-442, 584-600, 628).
3. **`update_memory`.**
   - It resolves 0 as "no change" and -1 as clear against the live value.
   - EBUSY gets three retries with no sleep (design 4.2), and the error message carries the live `mem_committed`
     (tested).
   - A readback mismatch restores the previous value.
   - The record is updated only on success.
4. **Option A logic in `memory_evidence`** (`rdom_runtime.cpp` 417-432).
   - It reads only the container's own domain.
   - An absent counter means no evidence.
   - The baseline of a fresh own domain is 0, which is right per start, because a kubelet restart makes a new container
     and so a new domain.
5. **CRI-O OOM guard** (`internal/oci/oom_platform_freebsd.go`, `runtime_oci.go:1305`). It is fail-closed:
   - It needs the `oom` marker, a non-nil non-zero exit, no in-memory stop, and an `rdom-final.json` with
     `memory_evidence: true` and `stop_requested` literally `null`.
   - A missing or malformed file means no OOM.
   - A persisted stop survives a CRI-O restart.
   - The table covers zero exit, an in-progress stop, a persisted stop, no evidence, a missing key and malformed JSON.
   - `Stopping()` takes only the leaf `stopLock`, so taking it under `opLock` is safe.
6. **Stats helper.**
   - Working set and usage are `mem_committed`.
   - `AvailableBytes = limit - committed`, saturating at 0, and only for a finite limit.
   - The helper keeps `RssBytes`.
   - Both helper tests fail without the helper.
7. **Persistence** (`resource_config_freebsd.go`). The field-wise JSON update generalises cleanly to `memory.limit`,
   unknown fields are kept, and the write is atomic with a directory fsync. `TestPersistOCIResourceConfigFields` fails on
   the old code.
8. **Makefile targets.** All 11 names in `do-test-resource-memory` exist in the patched tree.
9. **Burner memory modes.**
   - Bounds: `--memory-mib` 1..512 and `--memory-delay-ms` 0..60000.
   - Invalid combinations exit 2 (every combination is tested).
   - Allocation comes after the ready line and after the delay.
   - The tmpfs file is unlinked after `mmap`, and on every error path after `mkstemp`.
   - The delay loop restarts `nanosleep` on EINTR and stops on SIGTERM.
   - Every page is touched once.
10. **Package-set payload.** `mtime=0` on top of sorted names and the fixed owner gives byte-identical tars, and the new
    repeat case compares the bytes and the digest.
11. **Swap.** The kernel enforces the owner's swap-off rule. `rdom.4` lines 529-537: the first limit of a domain is
    EBUSY while swap is configured, and `swapon` is EBUSY while any limit exists. So "memory requires swap off" holds
    whatever the runtime does (but see L6 for the message).

## High

### H1. Option A never produces evidence: `mem_oomerr` is not read anywhere in ocijail

`rdom_client.h:64-88`:

- `domain_info` has no `mem_oomerr` (or `mem_oomerr_foreign`), and `to_info` does not copy it.
- `chain_entry::oomerr` (`rdom_runtime.h:103`, "null until it exists") is never assigned: `read_path_chain`
  (`rdom_runtime.cpp:375-377`) fills only `ce.info`.

So `memory_evidence(..., oom_rule::oomerr)` (`rdom_runtime.cpp:424`) is always false. `finalize_first_stop` writes
`memory_evidence: false` and never creates `<bundle>/oom`. CRI-O's guard therefore never sets `OOMKilled` on a memory
kernel. The commit message's "the OOM rule of design option A" is not true of the code.

This is fail-closed (no false OOM), but the slice's reporting goal (design 3.5, 10.4 A, section 8 E5-3 row) is not met.

- **The tests cannot see it.** `tests/rdom-runtime.cpp:266-268` still pins `oomerr` as null (an E5-0 pin that E5-3
  should have flipped). The option-A cases at 326-336 set `chain[0].oomerr` by hand.
- **The CRI-O test** reads a synthetic `rdom-final.json`.

**Fix:**

1. Add `mem_oomerr` and `mem_oomerr_foreign` to `domain_info`/`to_info`.
2. Set `ce.oomerr` in `read_path_chain` for the container's own entry.
3. Decide with the E4a owner whether option A counts `mem_oomerr + mem_oomerr_foreign`. `rdom.4` lines 431-436 do not
   say whether foreign refusals are also in `mem_oomerr`; a container process faulting on a sibling-owned shared object
   at the pod limit must count.
4. Flip the E5-0 pin to `oomerr == state.mem_oomerr`.
5. Add a fake-backed `finalize_first_stop` test that bumps the fake's counter and expects the `oom` marker. Without the
   fix, that test is red.
6. Add the counter to the fake/kernel conformance rows.

### H2. A pod memory limit is accepted at `RunPodSandbox` and never applied (silent drop)

The chain:

- `podSandboxCPU` → `freeBSDPodCPUWith` (`server/sandbox_cpu_freebsd.go:26-74`) composes `MemoryLimitInBytes` (limit
  plus overhead), and with `caps.MemoryLimit` it no longer rejects it.
- `applyFreeBSDPodCPU` (77-85) then calls `applyPlatformResourceLimits`. Until E5-3 that function refused a positive
  limit. It now only deletes the RSS annotation (`server/container_rss_freebsd.go:11-21`).
- `applyFreeBSDPodCPU` then sets shares, quota and period only. Nothing sets `linux.resources.memory.limit` on the infra
  spec, so ocijail creates the pod domain unlimited.

On a kernel and runtime with the memory bit, a direct CRI client, or a kubelet that sends the declared-all memory
aggregate (design 3.3, K12), therefore gets a pod with no memory limit and a successful `RunPodSandbox`.

This is exactly the "no path silently drops a limit" rule. The new composition test ("memory overhead aggregation",
`memoryCap: true`, expects 110) pins the composed value and never checks the generator. `TestFreeBSDPodCPUGenerator`
uses a zero memory.

The update side is inconsistent too:

- `validatePlatformPodResourceUpdate` accepts pod memory with the cap.
- The transaction then refuses any pod update whose composed memory is positive ("pod hard memory limits are
  unsupported on FreeBSD", `server/sandbox_resource_update_freebsd.go:83`), including CPU-only resizes.
- The legacy RSS-annotation comparison below that line is now unreachable for any positive value.

**Fix:** choose one of:

- (a) Keep pod memory rejected in E5-3. Refuse `MemoryLimitInBytes > 0` in `freeBSDPodCPUWith`/`applyFreeBSDPodCPU`
  whatever the caps, with a test on `applyFreeBSDPodCPU` that expects the error.
- (b) Apply it: `g.SetLinuxResourcesMemoryLimit(cpu.MemoryLimitInBytes)` in `applyFreeBSDPodCPU` when positive, a
  generator test asserting `Linux.Resources.Memory.Limit`, the pod-update path converted the same way (drop the RSS
  comparison), and the guest case for the pod domain limit (limits-pod step 4).

Whichever you choose, add a `TestFreeBSDPodCPUGenerator` row with memory that fails on today's code.

### H3. ocijail update placement rollback discards the memory restore result

`ocijail/update.cpp:91-103` (from `patch-zzz…-e5-3-memory-update`):

```
int rollback = 0;
if (memory_snapshot.valid)
    rollback = rdom::restore_memory(...);
if (cpu_snapshot.valid)
    rollback = rdom::restore_cpu(...);     // overwrites a failed memory restore
if (rollback == 0) state.save();
```

The sequence that goes wrong:

1. An update raises memory, for example 128 MiB to 256 MiB, together with CPU.
2. The cpuset placement fails.
3. The container now uses more than 128 MiB, so restoring 128 MiB is EBUSY. `restore_memory` has no retry, unlike the
   three in `update_memory`.
4. The CPU restore succeeds, so `rollback` is 0.
5. The state file is saved from `record_before` (`restore_cpu` assigns it), which says 128 MiB, while the kernel
   enforces 256 MiB.
6. The error says "(resource policies restored)", and the memory error text in `undo` is dropped or overwritten.

The commit message ("persists policy state only when both restores succeed") describes the intended code, not this
code.

Related: on the earlier failure path (`update.cpp:74-82`) the state is saved whenever `cpu_snapshot.valid`, also when
`restore_cpu` failed. That at least keeps the record matching the kernel, but it does not match the stated rule either.

**Fix:**

- Keep two results (`mem_rb`, `cpu_rb`) and append both messages.
- Save only if both are 0. Otherwise re-read the chain and save what the kernel holds, or leave the state untouched,
  and report both states (design 4.4).
- Give `restore_memory` the same three immediate EBUSY retries.
- Pull the placement rollback into a helper in `rdom_apply.cpp` and add fake-backed unit cases:
  - memory restore EBUSY with CPU ok, which must fail with both messages and leave the state saying 256 MiB or unsaved;
  - CPU restore fail with memory ok.
- The guest case `M2_PLACEMENT_FAILURE_RESTORES_CPU_AND_MEMORY` cannot catch this, because its memory restore always
  succeeds.

## Medium

### M1. Pod (sandbox) stats still report RSS and overwrite the committed-byte container stats

The committed-byte working set is applied only in `updateContainerStats` (`internal/lib/statsserver/stats_server_freebsd.go:131-135`).

`updateSandbox` (60-80) builds the container stats for `ListPodSandboxStats` (the kubelet summary/eviction source) with
`containerCRIStats` only. That is RSS-based with no `AvailableBytes`, and it stores the result in `ss.ctrStats[c.ID()]`,
replacing what `updateContainerStats` computed. The two CRI stats paths therefore disagree, and eviction (design 5.4)
sees RSS.

A readback failure falls back silently to RSS at Debug level (line 132). The helper tests cannot see either problem,
because they test only the pure helper.

**Fix:**

- Apply `RDOMMemoryStatus`/`criMemoryUsageWithRDOM` in `updateSandbox` too, through one shared function.
- Log a readback failure at Warn, and do not mix the RSS and committed semantics in one series without a marker.
- Add a test over `updateSandbox` with a fake runtime.
- Pod-level working set and `AvailableBytes` from the pod domain (K10) belong with H2's decision.

### M2. The new test define `OCIJAIL_TEST_SKIP_RDOM_MEMORY_POLICY` is not in the shipped-binary scan, and no mutation test uses it

`rdom_apply.cpp` `apply_memory` adds the define. `build-ocijail-package.py:75-77` `FORBIDDEN_IN_SHIPPED` lists
`OCIJAIL_TEST_SKIP_RDOM_POLICY` but not this string. Design 6 (review N8, review 4 L5) requires every test-build define
to be scanned.

No Makefile variable, builder option or guest script builds or runs the define, so no memory enforcement test is
mutation-checked.

**Fix:**

- Add the string to `FORBIDDEN_IN_SHIPPED`, with a scan test.
- Either use the existing `OCIJAIL_TEST_SKIP_RDOM_POLICY` for both knobs, or wire the new define into the MUT build of
  the guest suite, so that the memory cases are required to fail on that binary once the bit exists.

### M3. `worker_image_provenance.py` can accept a stale or tampered image

1. **The image is bound only to `guest.img.host-sha256`, a sidecar nothing in-tree writes.** It is written only in
   `test-worker-image-provenance.py:87`. Whoever can replace `guest.img` can regenerate the sidecar.
2. **`inputs.json` carries no image digest.** The verifier never compares the image contents with the recorded `files`
   digests.
3. **`build-worker.py --resume-root` writes `inputs.json` (line 223) before `makefs`/`mkimg` (224-225).** A failed
   rebuild therefore leaves the old `guest.img` and the old sidecar under a new `inputs.json` that matches the current
   package set, and the verifier passes it.
4. **The staged kernel digest is only regex-checked** (`worker_image_provenance.py:91-93`). It is not compared with the
   staged kernel, nor with a kernel whose `kern.rdom.features` has the bits the run claims, which matters for E5-3.
5. **The sidecar parse (`rsplit('=')`) accepts any file name.**

**Fix:**

- Have `build-worker.py` write an image receipt atomically after `mkimg`: `{inputs_sha256, image_sha256, kernel_sha256}`.
- Make it remove `guest.img` and the receipt before it rewrites `inputs.json` on resume.
- Verify the receipt against `sha256(inputs.json)`, `sha256(guest.img)` and the staged kernel file.
- Check the sidecar's file name.
- Add the resumed-failed-build case and the regenerated-sidecar case to the test.

### M4. The slice is incomplete against design section 8, and the RCTL path is still live

The E5-3 row also requires the following, and none of it is in these commits:

- the kubelet K10 (headroom), K12 and C25 (pod memory aggregate) changes (the kubelet port is untouched);
- the FreeBSD critest OOM sibling spec;
- the removal of the RCTL path (O4, C20, C24, plus its static invariant).

The RCTL path is not just leftover text: `ocijail/resource.h` `rss_limit`/`rss_rule` still turns
`io.5bsd.resources.rss.max` into an RCTL `memoryuse` rule at create (`create.cpp:444-445, 661, 726, 762`),
`features.cpp:75` still advertises it, and CRI-O still has `requireRSSRuntime` and the pod-update RSS comparison. CRI-O
strips the annotation from containers it creates, but a direct OCI client gets a second, signal-based memory limit next
to the rdom one.

C14 (`containerMinMemory`) is not enforced either: `cgmgr_unsupported.go` `VerifyMemoryIsEnough` returns nil, and the new
`TestFreeBSDResourceSpecPreservesHardMemoryForCapabilityPreflight` passes a 4096-byte limit.

**Fix:** either do these items in E5-3, or state in the design's slice table and the commit messages which ones move to
a named follow-up. Remove the RCTL path, or refuse the annotation in ocijail, with the static invariant test. Add a
FreeBSD minimum-memory check with its test.

## Low

### L1. README.ocijail-rdom-client lines 52-56 are stale

"`current_caps()` does not advertise memory yet" is false of the code: `caps_for_features` sets `memory_limit` whenever
the kernel has 0x4, and `features_for_kernel` lists `memory.limit`. It is true only of today's kernels.

"Memory limits stay rejected in the production runtime until the E5-3 create, update, readback and OOM-reporting paths
are integrated" is also out of date: create, update and readback are integrated.

**Fix:** say that memory is enforced exactly when the kernel advertises `RDOM_CAP_MEMORY` (owner-held), and that OOM
reporting waits on H1. Also add `memory_request` to the file list.

### L2. The comment in `rdom_apply.h:134-136` is false

It says `update_memory` "receives only positive limits", but it receives and handles -1 (clear) and 0.

### L3. Go formatting and patch layering

- **Unformatted files.** `gofmt -l` lists `internal/oci/oom_platform_freebsd.go`, `oom_platform_freebsd_test.go`,
  `internal/oci/rdom_caps_freebsd_test.go` and `internal/factory/container/resource_spec_freebsd_test.go`.
  `rdom_caps_freebsd_test.go` is in the `do-vet-e51` gofmt list, so E5-3 makes that check report.
  `server/resource_memory_gating_freebsd_test.go` lacks a final newline.
- **`patch-~~~~~~~~~~~~e5-3-gofmt` and `patch-zzz…-e5-3-resource-persist-fix` are fix-ups of patches this same commit
  edits.** Applied alone, `patch-zzzzzzzzzz-cpu-parent` produces a declared-and-unused `update`, which does not compile.
  The sort order is correct ('-' < 'z', '~' last), and every patch applied cleanly.
- **`patch-~~~~~~~~rdom-e5-3-runtime-oom` is a zero-context hunk** (`@@ -1305,1 +1305,1 @@`).

**Fix:** fold the fix-ups and the gofmt changes into the patches that create the files. Give the OOM hunk three lines of
context. Extend the gofmt check to the E5-3 files.

### L4. Test strength

- **Two tests are in no target.** `TestFreeBSDResourceSpecPreservesHardMemoryForCapabilityPreflight` (factory) and the
  renamed `Test5BSDMemoryResourcesPreserveStandardOCIAndClearLegacyRSS` (server) are not run by any `do-test*` target.
- **`TestPersistOCIResourceConfigLeavesAbsentFieldsAlone` asserts only "valid JSON and changed".** It should assert that
  quota, period and `memory.limit` are unchanged and shares is 2.
- **The OOM table lacks the "no `rdom-final.json`" row**, and nothing tests that the guard is wired into
  `UpdateContainerStatus`.

### L5. OOM design points not implemented (both are fail-closed)

- The `oom` file is not removed when the guard rejects it (design 3.5, "removed so a later status read cannot resurrect
  it").
- The early-return branch (first `state` fails) does not consult an existing `rdom-final.json`.

**Fix:** implement both, or note the departure in the design.

### L6. Misleading EBUSY messages for swap

With swap configured, the first limit is EBUSY.

- On update from unlimited to finite, `update_memory` reports "below or races committed usage N".
- On create, it gives a generic "setting the memory limit".

**Fix:** read `kern.rdom.nlimited`/`vm.nswapdev` on EBUSY and say "swap is configured; memory limits need swap off", as
`rdom.4` suggests.

### L7. ResourceStatus details (`internal/oci/resource_status_freebsd.go`)

- **Unlimited memory is reported as `MemoryLimitInBytes = -1`.** CRI uses 0 for unset; map -1 to 0, with a test.
- **The new readback block runs on CPU-only kernels too.** It is gated on `CPUQuota || MemoryLimit`, so E5-3 changes
  today's E5-1/E5-2 behaviour: every `ContainerStatus` spawns `ocijail resources`, and a failure fails the status.
- **`readRDOMResources` ignores `runtime_root`.** It runs `ocijail resources <id>` without `--root`
  (`resource_rdom_readback_freebsd.go:44`), unlike `SweepRDOM`. It works only while `runtime_root` is the default
  `/var/run/ocijail`; pass the handler's root.

### L8. Burner and README.native-burner

- **The 15 s `--memory-delay-ms` used by the E5-3 pod is a guessed wall-clock bound.** The owner's rule is event-driven
  waits; a start handshake (for example, waiting for a file the driver creates after it records its baselines) would
  replace it.
- **The README says "the r1 image remains available for runs pinned to it"**, but `probe-registry.py` now serves only r3
  under the same name.
- **The default `--memory-dir` is `/dev/shm`**, which is not a FreeBSD path.

### L9. Package-set determinism and provenance verifier details

- **The repeat test is red-able only when the two assemblies fall in different seconds.** The files are written with
  `copyfile`, so without the fix the same-second case passes too. Member modes still come from the file system.
- **`worker_image_provenance.py` hard-codes `_30/_70/_39`.** Every revision bump has to edit it; take the expected
  revisions from the package-set selection.

### L10. Fake device memory semantics

The fake's memory EBUSY compares `mem_committed` only, while the kernel compares `committed + reserved`. The fake/kernel
conformance suite has no memory-knob rows (they can only run after the bit flip). Add them now as a deferred list, so
the flip has a ready check.

## Conditions to reach READY

1. H1:
   - ocijail reads `mem_oomerr` (decide on `_foreign`).
   - The E5-0 null pin is flipped.
   - A fake-backed finalize test proves the marker.
2. H2: pod memory is rejected or applied end to end, with a generator test that fails today.
3. H3: independent restore results, save only on full restore, EBUSY retries on restore, and unit cases for both
   partial failures.
4. M1-M3 are fixed. M4 is either done or recorded as named follow-ups in the design and the commit messages.
5. L1-L3 are corrected (they are text, formatting and patch hygiene).
6. Guest evidence on an E4a stage kernel with the memory bit, before any merge that claims enforcement:
   - create, update, rollback;
   - OOM reported with the real exit code, and not reported after a kubelet stop, after exit 0, or after a CRI-O
     restart;
   - stats.

   Until the owner flips the bit, the honest claim for this branch is "fail-closed when the bit is absent".
