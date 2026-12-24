# Review 1 of kubernetes-e5-runtime-enforcement.md (rev 1)

Reviewer: independent, read-only. Date 2026-12-13.
Scope: design `/home/koryheard/5bsd-designs/kubernetes-e5-runtime-enforcement.md` rev 1 against
the ports patch stacks (`/usr/obj/5BSD-ports`, branch k8s/worker-builders e362d3b7e62),
`dev:sys/sys/rdom.h`, `dev:sys/kern/kern_rdom.c`, `dev:sys/kern/kern_rdom_cpu.c`,
`dev:share/man/man4/rdom.4`, `dev:include/Makefile`, designs rdom-e2/e4, the CRI-O checkout
at `/usr/obj/5BSD-kubernetes-upstream/cri-o` (branch freebsd-wip-1.37.0, grafted; NOT a pinned
release tag), and upstream kubelet v1.36.1 / cri-tools v1.36.0 fetched from the web.
Not verified (no source or no time): kubelet fork edf7be819240 itself (only the port patches and
upstream v1.36.1 were read), conmon exit-file code beyond the port patches, cadvisor
memory.available, in-place-resize status decode in the fork, ocijail create/exec internals
beyond the `jail`, `resources`, `update` patches. Nothing was built or run.

Legend: H blocks implementation of the named slice; M must be fixed in the design before
that slice's review; L is polish.

## Verified as correct (so the owner need not re-check)

- ABI field usage: `RDOM_POLICY` CPU_BANDWIDTH `value`=quota ns, `value2`=period ns;
  clear is `value=RDOM_CPU_UNLIMITED` with `value2=0` (anything else EINVAL,
  `kern_rdom_cpu.c:rdom_cpu_set`); ranges 1 ms..1 s period, 1 ms..2^39 ns quota match the
  design. MEMORY needs `value2==0` (else EINVAL), `RDOM_MEM_UNLIMITED` clears. `RDOM_KNOB_MEMORY`
  is still EOPNOTSUPP on dev (`kern_rdom.c` `rdom_op_policy`).
- Unit conversion us -> ns is exact; the clamp is behaviour-preserving (549 s of quota per
  period is more than period*ncpus for any real machine, even at a 1 ms period). Kubelet's
  1000 us minimum equals `RDOM_CPU_QUOTA_MIN`.
- Key length 64 = `RDOM_KEY_MAX`; the kernel requires zero padding after `key_len`, which the
  design must remember in the helper (see L2).
- Jail binding rules (rdom.4, `rdom_prison_bind`): explicit bind only at creation (no process,
  no child), domain must be the parent jail's or below (EPERM), inheritance at creation; so
  "infra jail bound to pod domain, container jail child bound to a child domain" is legal.
- Upstream `calculateSandboxResources` is `PodLimits` (sum of limits that exist), so the pod
  aggregate finding of 3.3 is right. `ResourceConfigForPod` is declared-all
  (`cpuLimitsDeclared` in `patch-zzzzzzzzzz-cpu-parent:46-68`).
- Rollback claim (restoring the previous CPU pair never fails): re-applying a finite quota to a
  group that already has one takes the "change of an active quota" branch, clear always succeeds.
  Holds.
- Retire semantics, `ALIVE stays registered with no holders until retired` (rdom.4:166), so an
  orphan sweep is mandatory; the design has one.

## High

### H1. OOMKilled rule cannot be implemented as written, and misses most real workloads (3.5, 6.3 step 4, decision 10.4)

Evidence. CRI-O does not derive `OOMKilled` from exit status. It sets
`c.state.OOMKilled = true` only when the file `<bundlePath>/oom` exists, checked in
`internal/oci/runtime_oci.go:1262-1264` after the exit file is read; `server/container_status.go:121`
turns the flag into `Reason: OOMKilled`, and `nri-api.go:722` does the same. The kubelet takes
the reason and exit code from CRI; nothing else. (On Linux conmon writes `oom`.) The design
marks all of this "unverified" and proposes "CRI-O asks ocijail for the readback ... AND the
process terminated by SIGBUS".

Problems:
1. CRI-O cannot see "terminated by SIGBUS". conmon reports `128+WTERMSIG` for a signalled
   child and the exit code for a normal exit; an entrypoint shell that reports its child's
   SIGBUS exits 138 normally. Only the number 138 is observable. The rule must be written as
   exit code 138 (or the design must add a signal field to the exit file, which is a conmon
   patch it does not budget).
2. Most k8s workloads never die with 138 on a BUS_OOMERR. Go converts SIGBUS to a fatal runtime
   error (exit 2); the JVM handles SIGBUS and aborts (134, `hs_err`); Python dies with the
   signal (138); nginx-style C programs 138. With the "signal death only" rule, the majority
   of memory-limited pods will show `Error`, not `OOMKilled`, which is the one user-visible
   signal the kubelet gives for "your limit was hit". Test 4 only exercises the C hog.
3. `mem_failcnt` is incremented by "reservations this limit refused", i.e. at the refusing
   domain (rdom.h: `mem_failcnt; /* reservations this limit refused */`). A container whose
   charge is refused by its pod domain's limit (sibling filled it) has failcnt 0 in its own
   domain and reads as a plain failure. Read failcnt of the container and every ancestor up to
   the pod, or have the kernel say which domain refused.
4. "baseline at start of this run" is meaningless: a restart is a new container id and a new
   domain with failcnt 0 (3.1 says so itself). Drop the baseline logic.
5. The hook point is `UpdateContainerStatus` after the exit file (above); the design should
   say so and also drive `MetricContainersOOM*` (as upstream does), not invent a parallel flag.

Fix. Rewrite the rule: OOMKilled = container exited non-zero AND failcnt(container or any
ancestor to the pod) > 0 at exit. Document the false-positive class (a handled ENOSPC/ENOMEM
followed by an unrelated failure) and have the owner accept it (decision 10.4 restated), or
require a kernel-side per-domain "SIGBUS BUS_OOMERR delivered" counter from E4a (then
failcnt-for-SIGBUS is exact for the process kill case, still unobservable for Go's exit 2 but
the container exited non-zero, which suffices). Test 4 gains a Go and a Java hog; the "handled
SIGBUS exits 0 -> not OOMKilled" variant stays. Also correct the stated exit code: expect 138
for C/Python only. State where the flag is set (`runtime_oci.go` oom block) and that the
readback must happen after the exit file wait.

### H2. The shares answer (2.3, decision 10.1) is a silent accept with a log line; a rule-conformant design exists and was rejected on an unverified claim

Judgement. `freebsd_cpu_weight=ignore` accepts a knob the runtime does not enforce, writes the
neutral 2 into the spec, reports 2 back, and tells the user in a warning log, an annotation
and node labels. Every one of those channels is passive; the CRI call returns success for
`cpu_shares=1024`. That is the exact behaviour the owner's rule forbids ("unsupported knobs
must be rejected loudly, never silently accepted"), made reviewable by a config key. The
shipped worker config sets `ignore`, so the default deployment is accept-and-not-enforce.
It also feeds a second silent-accept: the status then says shares 2 for a pod whose spec
requests 100m (K9 decode), i.e. the API shows no request.

Better answer (owner carve-out not needed). CPU shares is a Linux *encoding of a request*, and
the encoding lives in the kubelet (`calculateFreeBSDResources`,
`patch-zzzzzzzzzz-cpu-parent:~380-421`; `MilliCPUToShares` always sends >= 2). Keep CRI-O and
ocijail strict (reject shares other than the neutral 2, loudly, for every direct CRI client).
Make the kubelet the only place that translates: it sends `cpu_shares=2` and keeps the request
as a scheduling/admission quantity only (it already admits against allocatable, section 5.3),
with the node labels and one kubelet event/log at pod admission per container with a request
("CPU request is admission-only on this node"). A user-visible rejection remains for anyone
who talks to the runtime and asks for weight. If the owner prefers a runtime policy, it must be
an explicit owner exception to the rule, named as such, not presented as consistent with it.

The design rejects this alternative with "breaks critest/CRI full suite", unverified. The
cri-tools v1.36.0 `pkg/validate/container.go` has no `CpuShares`, `CpuQuota` or
`MemoryLimitInBytes` anywhere and no `UpdateContainerResources` test; the claim is unproven
for the other files (`pod_linux`, `security_context_linux`, `runtime_manager`) and must be
checked by grep before it is used to overturn the rule.

Other defects inside the current answer: (a) pod sandbox (`cpu_shares` from the sandbox
aggregate), NRI and the `unified cpu.weight` are three more entry points that each need the
same decision; (b) `freebsd_cpu_weight` default `reject` in code but `ignore` in the shipped
sample means the tested default and the shipped default differ; tests must run both; (c) K9
makes `cpu.request` vanish from `containerStatuses[].resources` for a 100m pod. In upstream
v1.36.1 `computePodResizeAction` compares *actuated* state (kubelet checkpoint) not runtime
shares, so I do not expect a resize loop, but the fork's `currentContainerResources` decode
(`patch-...-cpu-admission` hunk at `runtimeStatusResources.CpuShares > cm.MinShares`) feeds
`computePodActions`; G-K8 must be a pre-merge test, not a post-hoc watch.

Blocks E5-1 because K1 removal depends on it.

## Medium

### M1. E5-1 ships a silent drop of the sandbox CPU quota (C15, 1.2, 3.3, 8)

`freeBSDPodCPU` (`patch-zzzzzzzzzz-cpu-parent:482-520`) forces the pod CPU to the neutral
triple and "drops the requested pod quota". The kubelet sandbox aggregate
(`calculateSandboxResources`, sum of the limits that exist) is non-zero for every pod with a CPU
limit as soon as K1 is gone, so from E5-1 until E5-2 every limited pod's sandbox quota is
accepted and discarded. For the one-limited-one-unlimited case the drop is the correct outcome
(3.3), for the fully-limited case it is redundant, but it is an unannounced discard under the
same rule as H2. Fix: state it as an interim rule in E5-1 with an explicit CRI-O error for any
sandbox quota when the pod aggregate cannot be proven declared-all (kubelet annotation), or move
the kubelet aggregate change (3.3 item 2) into E5-1 so the sandbox never carries the sum. Also
`generateContainerResources` for init and ephemeral containers: `validateFreeBSDPodCPUIntent`
loops over `InitContainers` (patch :40-50); removal must cover them.

### M2. Audit gaps and inaccurate references (section 1)

- Missed gate: `patch-zzzzzzzzzzz-cpu-unknown` carries "cannot update pod overhead:
  acknowledged pod resources unavailable" / "cannot update pod resources: acknowledged pod
  overhead unavailable" (lines 148, 154) and `knownNilPodResource`; it is part of the
  pod-update path C16 changes.
- Missed: `patch-internal_lib_resource_spec_freebsd.go:isolateResourceUpdateSpec` copies spec
  resources; new fields (Cpu.Quota/Period pointers, Memory.Limit) must be copied or the guard
  isolation silently shares them.
- Missed: `patch-pkg_kubelet_eviction_eviction__manager.go` and
  `patch-zzzz...-freebsd-aggregate-headroom` (removes `AvailableBytes` from pod and container
  stats "until such a domain can be measured", test asserts it is nil). E5-3 makes a domain
  measurable; the headroom patch and its test are an E5-3 dependency and the eviction path the
  design discusses in 5.4. Also `patch-internal_config_cgmgr_cgmgr_freebsd.go` /
  `memory_racct_freebsd.go` (RACCT stats) are named only as "replaced".
- K1/K8 coupling: `validatePlatformPodResize` and `validatePlatformContainerResize` call
  `validateFreeBSDPodCPUIntent` first (patch lines 61-80), so removing K1 as one function
  re-opens the resize check as well. K1 must be split (container intent removed, overhead and
  resize kept) and the split pinned by a test.
- Reference accuracy: the design cites patch-file line numbers (e.g. K1 ":28" is `:26`; the
  patch lines are +1/-1 shifted relative to the source files). Say "patch line" and prefer
  function names; the sibling `patch-...cpu-parent` hunks move on every re-roll.
- C10's "quota 0 -> -1" is `patch-zzzzzzzzzzzzz-cri-zero-quota-unlimited` plus its test
  (`...-cri-zero-quota-test`), both in the test-flip list; neither is listed in section 1 Depends.
- "NRI CPU adjustments go through the same validator": the NRI path file
  (`patch-server_nri_adjustment_freebsd.go`) must be read for quota/period; only memory is quoted.

### M3. Rdom ownership, crash windows and the sweep (3.2, 3.4)

- The orphan sweep (3.4) and readback (4.3) are described as CRI-O actions, but 3.2 puts all
  rdom access in ocijail. CRI-O is Go and would need its own ioctls and PRIV_RDOM_CREATE/host
  presence. Specify `ocijail rdom sweep --keep <ids>` and `ocijail resources` as the only
  rdom clients; CRI-O passes the list of live sandbox ids. Say who runs it when CRI-O starts
  before conmon/ocijail are present.
- Crash window: ocijail dies after `RDOM_OPEN create` and before writing state (step 3 vs
  step 6). The domain has no jail, no member, no descriptor and no state file: only the sweep
  finds it. Write the intent record (key path) to the state file before RDOM_OPEN, then fill
  the id. The sweep rule "no sandbox in storage and no live member" must also say what happens
  to a *container* domain under a live pod (retire when ocijail has no state for it and
  `members==0 && prisons==0`, `rdom_state` provides both).
- A container's `RDOM_OPEN` of the pod key should be `expected_id` = the id of the infra
  jail's own binding; read `rdom_id` of the parent jail (`jail_get`, read-only parameter,
  rdom.4:293) and compare. Otherwise a recreated key (retire frees the name for creation) could be
  opened. Also `rdom_prison_bind` demands `rdom_below(rd, parent's domain)`, so this check is
  free: ocijail only gets EPERM if it picked the wrong domain, which is the failure to name.
- `RDOM_RETIRE` on delete: "retire is recursive": deleting the infra container retires every
  child domain while sibling jails may still be bound; bound jails are untouched, but
  `RDOM_OPEN` for a later `exec` readback by key fails ESTALE. Order stated (children first)
  is right; add a test that a late `ocijail resources` after retire returns the last persisted
  readback, not an error.
- ocijail is root on the host, so every domain is charged to root's real uid, shared with any
  other root process that makes domains. `kern.rdom.max_per_uid` default 1024
  (`kern_rdom.c:262`) covers kubelet's default 110 pods at ~1 + containers each; the case that
  exhausts it is retired-but-pinned domains (M5), not pod count. Decision 9 should be
  "measure after the 100-cycle test, then decide", not "raise to 4096". The "~340 pods"
  arithmetic in section 7 is unexplained ("2 domains plus 1 infra": the infra container shares
  the pod domain per 3.1).
- The error list of create is wrong: domain creation fails with ENOSPC (`kern.rdom.max`,
  depth) or EDQUOT (`max_per_uid`) (`rdom_op_open`), not "EAGAIN-like".

### M4. Errno table for CPU set and jail attach is incomplete (4.1, 4.2, 9.10)

`rdc_scan` returns EBUSY for a non-timeshare member thread at activation, but the attach path
(`rdom_cpu_member_ok_locked`) returns EPERM for a process with a non-timeshare thread entering
a limited chain, and the class gate refuses a later `rtprio(2)` change inside a limited
domain. Consequence: with a limit set at create (no members yet), `ocijail start` or
`ocijail exec` can fail with EPERM at jail attach (a process inheriting idprio/rtprio from
conmon or the CRI-O service class). The design says set-at-create "cannot fail" and treats
rtprio only as a pod that "fails to start with a clear error; not tested". Fix: list EPERM at
attach in 4.1, add a test for a conmon started under `idprio`, and make ocijail map it to a
message naming the class gate.

### M5. Domain lifetime vs shared tmpfs and init containers (3.5, 6.3 step 4)

E4 section 3.1: shared tmpfs/shm pages charge the *creator's* domain forever, and ownership
never moves. Memory-backed `emptyDir` is the normal way containers share data; an init
container that writes into it is the creator, then exits and its domain is retired at
delete while the charged pages remain. Consequences the design should state and test: the
init container's domain stays pinned until the pages free (leaked uid slot and key until the
pod deletes the volume), the pod aggregate carries the charge (good), but a sibling that
writes into a file created by another container is bounded by the creator's limit and its
failcnt is on the creator domain (see H1.3). Add a pod test (init writes, main reads/writes)
and require retire to tolerate a pinned domain without error (it does by rdom.4, but the 100-cycle
test must include this shape or `kern.rdom.count` will not return to baseline).

### M6. Static CPU manager (5.2, E5-4, decision 10.7) violates the owner's v1 scope and the no-silent-accept rule

Owner constraint: v1 enforcement is quota + memory only. Nothing in the kernel enforces
cpuset exclusivity: ocijail applies `cpuset_setaffinity(CPU_LEVEL_WHICH, CPU_WHICH_JAIL)`
(`patch-ocijail_update.cpp:48`) to the container jail and nothing keeps any other jail or host
process off those CPUs; the design concedes this in prose ("host daemons are not confined")
but still enables `cpuManagerPolicy: static` and states "exclusive". Per-pod: the exclusive
container gets quota -1 (kubelet `DisableCPUQuotaWithExclusiveCPUs`) but the declared-all pod
domain keeps its quota (5.1 says "pod domain = sum"), so under E2N a Guaranteed pod is
throttled at the pod level; neither the table nor the test says so. Reserved CPUs: the kubelet
excludes them from the *shared pool it writes into other containers' cpusets*, so the
guarantee only holds for pods that pass through the kubelet and only after the reconcile loop
ran, not at create. Fix: defer E5-4 (decision 10.7: NO), or keep K4/K5 rejected and ship the
placement as an explicit, loudly named node feature with a label
`5bsd.io/cpu-exclusivity=placement-only` and a kubelet startup warning; do not claim
"exclusive". If shipped, add a test that a second jail pinned by hand to the exclusive CPUs is
*not* prevented (so the limitation is a tested fact), and that pod-level quota with exclusive
containers behaves as stated.

### M7. Update procedure: resolved target and readback race (4.2)

CRI-O computes the "resolved target" from the last readback, then ocijail applies it. Between
the two a root process (the design admits one can) may have changed the domain, or CRI-O may
have restarted with an empty guard. Resolve "no change"/"period alone"/"quota alone" inside
ocijail under its state lock from the live `RDOM_INFO`, and let CRI-O send only the request
fields (the OCI update is already field-wise). That removes the stale-readback class and keeps
rollback and compare in one component. Separately: the retry of EBUSY memory lowering "up to 3"
is a bounded poll; the E1 text says EBUSY may be spurious. Acceptable, but say it is three
immediate retries with no sleep, and that persistent EBUSY surfaces `mem_committed` in the
message.

### M8. Test plan strength (6)

- The unit layer uses a fake ioctl backend. Nothing proves the fake matches the kernel (errno
  order, EBUSY vs EPERM at M4, clear forgets the period, key padding). Add one conformance suite
  that runs the identical helper call sequences against `/dev/rdom` in a GENERIC-TEST guest and
  against the fake, diffing results.
- "Red-first" is satisfied for gate flips (the Guard tests assert rejection) but E5-0
  explicitly adds no behaviour, so its tests are green-first; say so. For E5-1 the kernel
  behaviour tests (quota actually throttles) can only fail in a guest; list which are
  mutation-checked (a test that passes with the limit not applied: run it with ocijail set to skip
  the policy call and require failure).
- Step 4's assertion `mem_committed <= 64Mi` is exact only to page granularity and
  `floor(limit/PAGE_SIZE)`; the Go/Java cases (H1) and a pod with a memory-backed emptyDir (M5)
  are missing. Step 5 "pod domain must be unlimited" needs the readback of the *pod* domain, which
  needs `ocijail resources` to accept a pod key.
- critest is Linux-cgroup-read heavy in places; the "maintained list" filter needs an owner
  rule that entries are dated and reviewed, else it becomes a deletion mechanism.
- CRI-O in this checkout is `freebsd-wip-1.37.0` while the port pins 66 (r53 question open):
  results on one are not evidence for the other. Resolve decision 11 before the first guest run.

### M9. Eviction and memory.available (5.3, 5.4)

Unverified in the design, still unverified here. Two points can be settled from the port: the
aggregate-headroom patch removes `AvailableBytes` for pods and containers, so the kubelet today
has no limit-relative headroom to evict on (M2); and without a per-domain reclaim and file-cache
charge a pod at its limit gets SIGBUS, not eviction, as the design says. What is missing is
that a *limited* pod hitting its limit repeatedly will CrashLoopBackOff (as Linux) but with
`memory.available` unchanged, so node-pressure eviction never helps; say so in the docs. The
25%/1 GiB `systemReserved` is a guess and must not appear in the shipped worker config before
G-EV is measured (put it in the lab config only).

### M10. Packaging, header, build-bsd (7, decision 10.10)

`sys/rdom.h` IS installed by the world: `include/Makefile` `copies:` runs
`${INSTALL} ... $i/*.h` for every directory in `LDIRS` (which contains `sys`), the same route as
`sys/rctl.h` and `sys/jail.h`. No world change is needed; `/usr/include/sys/rdom.h` is absent
on this host only because dev is not installed. Decision 10.10 ("install sys/rdom.h in the
world", "unverified") is moot; what is real is that the ocijail *build* must use headers matching
the kernel it will run on, so the port builder needs the staged-world include root and a
provenance hash (as kube-proxy's `--pf-include-root`), and `kern.rdom.features` is the runtime
check. Update 7 and 10.10 accordingly. Also: the `rdom.h` comment block still says "Version 1
enforces nothing ... RDOM_CAP_* stays 0", stale since E2; harmless for E5 but a header consumer
reads it.

build-bsd rule: the design defers the decision. Adding a required-kernel-feature check for the
worker image is a build-input/validation change under AGENTS.md; decide it in E5-0, not "at the
E5-1 commit", and keep the bundle-signing/verified-boot wording untouched as stated.

## Low

- L1. 2.2 `cpu.shares` rows and the 5.1 QoS table: "BestEffort ... shares 2" is accurate; add the
  Burstable shares value (kubelet sends 102 for 100m) as a row so the neutralisation is visible.
- L2. Helper must zero-pad `key` beyond `key_len` and zero all `reserved` fields
  (`rdom_op_open`, `rdom_op_policy` both check) and set `version=RDOM_VERSION`, `size=sizeof`;
  list in E5-0 tests.
- L3. Clamp warning: also record the clamp in the container annotation and ContainerStatus, or
  readback differs from the request without explanation (the design says readback is exact
  compare; the clamp breaks that rule for that field). Equivalent in effect, so clamp is the
  right answer (decision 10.6 agreed), but readback must say "clamped".
- L4. 3.4 "the pod domain's usage includes both while the old still has pages (it is stopped, so
  none)": a stopped container with a charged tmpfs file (M5) disproves "none".
- L5. 2.2 `memory.limit` "Above RDOM_MEM_MAX impossible (int64)": CRI is int64; a limit above
  2^63-1 is impossible but any value near it is passed to the kernel; clamp or reject values
  above a sane physmem multiple loudly (a 2^62 limit reads as unlimited and is accepted).
- L6. Section 9 item 4 (`process.oomScoreAdj`): CRI-O sets `PodInfraOOMAdj`; ocijail ignoring it
  is a silent accept of an OCI field. Verify and reject or document.
- L7. 6.3 evidence IDs (pids, ports) in a design doc go stale; cite the handoff section.
- L8. Size estimates (9): the totals are plausible for the happy path but omit the sweep, the
  `cpu-unknown`/NRI paths, rewriting the 63-case ocijail test, the conformance suite (M8),
  the headroom patch (M2) and conmon touch if the signal is needed (H1). I would carry +30% on
  ocijail and CRI-O and treat guest verification, not code, as the schedule driver, as the
  design already says. Ordering of slices is otherwise sound; E5-0 can start once the header
  include root (M10) is solved.

## Owner decisions in section 10: assessment

1. CPU shares: NOT as recommended. Prefer kubelet-side translation, runtime stays strict (H2).
2. Who owns rdom: ocijail, yes, with sweep and readback also in ocijail (M3).
3. Pod-level limit mirror declared-all: yes; but E5-1 interim needs an explicit rule (M1).
4. OOM reporting: NOT as recommended; rule and exit code claims are wrong for most runtimes (H1).
5. Per-slice gate removal: yes, with the kubelet caveat that the kubelet cannot see runtime
   feature bits; the rejection happens at CRI-O CreateContainer (loud, retry loop). Add a node
   readiness/label check so a worker with a kernel missing the bit does not advertise
   quota-capable.
6. Clamp: yes, with readback saying so (L3).
7. Static CPU manager: NO for v1 (M6).
8. Node allocatable none, reserve sizing, swap off: yes, but the reserve numbers stay lab-only (M9).
9. max_per_uid 4096: measure first (M3).
10. build-bsd/header: premise wrong, header already installed; do the feature check (M10).
11. CRI-O revision: yes, resolve first; the checkout here is a 1.37 wip, not r66 (M8).
12. Kubelet patches on the port: yes.

VERDICT: NOT READY
