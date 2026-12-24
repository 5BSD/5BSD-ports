# Review 2 of kubernetes-e5-runtime-enforcement.md (rev 2)

Reviewer: independent, read-only. Date 2026-12-13. Round 1 is `e5-design-review-1.md`.
Checked against: the CRI-O checkout `/usr/obj/5BSD-kubernetes-upstream/cri-o`
(`internal/oci/runtime_oci.go`, `server/container_status.go`), the patched cri-tools tree
`/usr/obj/5BSD-ports/sysutils/cri-tools/work/cri-tools-88d8ad9d.../pkg/validate`, the port
patches, `dev:kern_rdom*.c`, upstream kubelet v1.36.1 `kubelet_pods.go` (partial: the page was
cut at 100000 characters before the CPU-request branch) and `kuberuntime_manager.go`.
Still unverified by me: the kubelet fork itself, conmon, E2N/E4a as built.

## Round-1 findings: status

Resolved and verified:
- H2 (shares): the kubelet-translates design is sound and conforms to the rule (the runtime
  rejects every non-neutral shares value for every client; the request is a scheduling quantity,
  not a runtime knob). The critest claim is TRUE: a grep of all of `pkg/validate` for
  `CpuShares|CpuQuota|CpuPeriod|MemoryLimitInBytes|UpdateContainerResources|LinuxContainerResources|OomScoreAdj|CpusetCpus|HugepageLimits|Resources:`
  hits only `container_linux.go:317-318` (15 MiB limit plus the swap field). The file name
  carries the `_linux` constraint, so the native build does not compile it. Upstream
  `convertContainerStatusResources` starts "Status resources default to the allocated
  resources", and resize conditions come from the status manager, so a missing CPU request in
  the runtime status is not shown as missing in the API; this supports K9 and G-K8's expected
  outcome. The tail of that function was not read.
- M2, M4, M6, M7, M9, M10, L1-L8: addressed as claimed; the K1/K8 split, C11-C24 additions,
  errno table (attach EPERM vs activation EBUSY, matches `rdom_cpu_member_ok_locked` and
  `rdc_scan`), E5-4 deferral, field-wise update resolved inside ocijail, header already installed,
  lab-only reserve numbers are all consistent with the sources.
- M5 (pinned init-container domain) and M8 (conformance suite, mutation checks, Go/Java hogs):
  addressed; see N8 for the test-switch form.

Not really resolved: H1 (OOM) and M3 (sweep). New defects introduced by the rewrite follow.

## High

### N1. The OOM rule's failcnt half is not scoped in time, so it mislabels ordinary exits (3.5, 10.4)

The rule: exit non-zero AND `mem_failcnt > 0` on the container or any ancestor to the pod, "no
baseline". `mem_failcnt` is a monotonic counter, and the design itself says it counts refusals
by that domain's own limit (2.1). Consequences, all of which make the "accepted false-positive
class" far larger than the one section 3.5 describes:
1. The pod domain lives for the whole pod. After one refusal at the pod limit (a sibling, an
   init container, a past container incarnation) every later non-zero exit of every container
   in that pod, including each restart of an unrelated crash (exit 1, config error), is
   reported `OOMKilled`. The restart creates a fresh container domain, but the walk reads the
   pod domain whose count never resets.
2. Within one container: one handled `ENOSPC`/`ENOMEM` early in its life, and a later kubelet
   stop (SIGTERM timeout -> 137, or exit 143) is reported `OOMKilled`.
Rev 1's "baseline" was wrong only for the container domain (new domain, count 0); for the
ancestors a baseline is exactly what is needed.

Fix. Record the failcnt of every domain on the chain in the state file at `start` (or create)
and use the delta at exit; and skip the report when CRI-O initiated the stop (it knows: the
container has a stop in progress). Better, make `mem_oomerr` (BUS_OOMERR deliveries per
domain, same delta rule) a stated requirement of E5-3 on E4a, not "a request": the
owner decision 10.4 then chooses between "E5-3 waits for it" and "ships with the documented
class". Add tests: sibling refusal then unrelated exit 1 in the same pod; kubelet-stopped
container after a handled ENOSPC.

### N2. The `<bundle>/oom` hook is ordered wrong against CRI-O's code (3.4, 3.5)

3.5 says `ocijail delete` and `ocijail resources` write `<bundle>/oom`, and mechanism 2 reads
`rdom-final.json` that `delete` wrote. In `UpdateContainerStatus`
(`runtime_oci.go:1166-1264`) CRI-O calls `runtimeCmd("state", id)`; if stopped it waits for the
exit file, calls `state` again, reads the exit file, then does `os.Stat(<bundle>/oom)`.
`ocijail delete` runs only later from `DeleteContainer` (`runtime_oci.go:1111-1128`), and
`resources` is not called in this path. So at the moment the file is tested neither writer has
run, and `rdom-final.json` does not exist. The statement "readback happens after the exit-file
wait" is true only if something in that block triggers it.

Fix. Name the trigger: either `ocijail state` (already called twice in this block) performs the
final readback and writes `rdom-final.json` and `oom` when it first reports `stopped`
(idempotent), or a CRI-O patch in the block calls `ocijail resources` after the exit-file wait
and before the `oom` test. Also state that the non-zero-exit and the stop-initiated checks
(N1) sit in that same block, and cover the path where the first `state` fails
(`stateCmd` error branch returns early, never reaching the `oom` test: the exit-255 path), so
the design says what a vanished jail reports.

## Medium

### N3. E5-1 depends on E2N without needing it (3.3, 6.4, 8, 10.3)

3.3 makes E5-1's kubelet send a zero sandbox quota when redundant and rejects otherwise, and
CRI-O rejects a non-zero sandbox quota without `RDOM_CAP_CPU_NESTED`. Under that rule E5-1
never applies a pod quota, so it needs no nesting. Section 8 and decision 10.3 nevertheless
make E5-1's guest gate wait for E2N (in review), and 6.4 says the same. The sandbox rule and
the dependency table contradict each other and the dependency delays the first deliverable for
nothing. Fix: E5-1 needs dev E2 only; E2N gates E5-2. If an E2N dependency is real (container
under pod domain depth, E2N nest checks at claim), say which call fails on dev and show it.

### N4. Sandbox aggregate rule is under-specified, and memory has the same defect (3.3, E5-3)

- "Redundant: every container limited" is stated for CPU only; the mixed pod (one limited, one
  not, no pod resources) is neither "redundant" nor listed as rejected; the correct answer (zero
  sandbox quota, as Linux's declared-all) should be written down explicitly, with the pod test.
- Pod MEMORY: C16/C17 and the existing `freeBSDPodCPU` sum overhead memory into the pod
  limit. After E5-3 a mixed pod's CRI sandbox memory is the sum of the limits that exist, so a
  pod domain limited to it would throttle the unlimited sibling, the same defect 3.3 fixes for
  CPU. The rule must be stated for memory too (declared-all, zero otherwise), with its own K and
  C rows and a test.

### N5. The sweep races a create in progress (3.2, 3.4)

The pod rule retires "a pod domain with no sandbox in the keep list and members == 0 &&
prisons == 0". During `RunPodSandbox` the pod domain exists from `RDOM_OPEN` until the jail is
created (mounts, devfs and so on come first) with zero members and zero prisons. The keep
list is built by CRI-O; the design does not say a sandbox under creation is in it, and the
periodic GC invocation (3.2) can run at any time. The container rule is protected by the
intent record ("no state file for it"), the pod rule is not. Fix: the pod rule must also
consult the infra container's state file/intent record (same lock as `create`), or require a
minimum domain age, and add a test that runs the sweep between `RDOM_OPEN` and jail create
(fault point in the test build). Also say what `ocijail state`/`delete` do with an intent-phase
state that has no `jid` yet (CRI-O calls them on a failed create).

### N6. build-bsd image check has no method (7, 10.10)

"The image build verifies `kern.rdom.features` has the bits the shipped ocijail advertises."
A build cannot read a sysctl of a kernel it did not boot. State how: a boot-time check in the
worker bootstrap (a runtime check, already described for labels), a check of the built kernel
(symbol or feature string in the kernel object), or a guest boot in the image gate. AGENTS.md
requires plans and results to report only the checks performed; the E5-0 `bsd_build_test` case
must name which one it is.

### N7. G-K8 is Burstable-only (2.3 item 6, 6.1)

Item 6 drives `computePodActions` for a Burstable pod. The kubelet now sends 2 for all three
classes, but the decode (K9) and the status default were inspected only for the case with a
CPU request. Run G-K8 for BestEffort, Burstable (request only; request+limit) and Guaranteed
(request==limit), plus a pod with init containers, and assert (a) no resize action, (b) status
`resources.requests.cpu` equals the spec (the upstream default to allocated; the part of
`convertContainerStatusResources` after the CPU limit branch was not read by me), (c) the
actuated-state checkpoint stores what the kubelet sent, not the shares echoed back.
The Event: `applyPlatformSpecificContainerConfig` runs on every create including restarts;
say how it is deduplicated (once per pod UID) so it does not become a stream.

## Low

- N8. The mutation check uses "an env switch in the test build of ocijail" to skip the policy
  call. A runtime environment switch that disables enforcement is a security-relevant knob; make
  it a compile-time test define only (never in the shipped build) and add a static check that
  the shipped binary lacks it.
- N9. 3.4 sweep: "a domain pinned by shared pages with no members is retired (its key frees)
  and its pages keep it alive". Because the key frees, a later create of the same key could
  race an old pinned identity; ids are never reused so correctness holds, but state which
  count (`kern.rdom.count`) the 100-cycle test asserts so a pinned domain is not counted as a
  leak and a real leak is not hidden by it.
- N10. Section 4.3 `failcnt_chain` and N1: if deltas are adopted, the JSON needs the baseline
  too.
- N11. Decision 10.4 asks the owner to "accept the false positives"; after N1 the class is
  wider than the text describes. The owner-facing wording must be rewritten with the examples
  of N1 before it is a decision.
- N12. 2.3 item 3(b): node labels are static kubelet arguments and persist if CRI-O or ocijail
  is later downgraded. State that bootstrap re-evaluates on every kubelet start and that a runtime
  downgrade is outside the check.
- N13. Section 11 index is accurate but index entries cite C-numbers renumbered in rev 2
  (C16-C24); cross-check once after fixes.

## Owner decisions after rewrite

1 (kubelet translates): agree. 2: agree. 3: agree, with the E5-1 dependency corrected (N3).
4: not yet decidable (N1, N2). 5: agree. 6: agree. 7: agree. 8, 9 (measure first): agree.
10: agree once N6 gives the method. 11, 12: agree.

VERDICT: NOT READY
