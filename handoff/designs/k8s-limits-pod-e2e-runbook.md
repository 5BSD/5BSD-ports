# Limits-pod end-to-end runbook (design section 6.3)

Status: preparation only (2026-12-21). Nothing here has been run. The combined
driver is implemented, but prerequisites and the owner-controlled memory gate
are not yet qualified. Driver:
`/usr/obj/5BSD-e2e-wrk/run-limits-e2e.sh` (`dry-run`, `plan`, `prepare`, `run`,
`stage NAME`). Manifests it wrote: `/usr/obj/5BSD-e2e-wrk/manifests/*.yaml`.
Sources read: `kubernetes-e5-runtime-enforcement.md` (6.3, 7, 8),
`kubernetes-enforcement-plan-2026-12-05.md`, the Handoff (run 24-29, E-series
updates), ports `Tools/5bsd-cloud` (join-worker.py, run-worker.py,
run-linux-control-plane.py, build-worker.py), the E5-1/E5-2 branches, run 29
evidence under `/usr/obj/5BSD-k8sbase-evidence/run29/`.

What a successful run must prove: a pod with `limits.cpu: 500m` on the 5BSD worker is held to
about half a CPU by the kernel (E2 quota on the container's resource domain, set
by ocijail from CRI-O's CRI request), measured with two independent readings
(the domain's own `usage_ns`, and `kern.cp_time` of the whole worker), while an
unlimited neighbour keeps its CPU, and the same pod with enforcement switched off
is NOT throttled. It then covers the E5-2 pod-level quota and the E5-1 "declared
all" rule. It is not a Linux-equivalence claim: the contract is the E2 bound
`N*quota + B` (design 6.3 step 2).

CPU weight remains out of scope (`5bsd.io/cpu-weight=none`). The E5-3 candidate
adds runtime memory capability and OOM-reporting paths; the new memory pod and
node gate are implemented but have not run on a qualified worker. Until the
kernel, ports, E4a and scheduler prerequisites pass and the memory bit is
owner-enabled, this run cannot be called a combined resource qualification.
Static CPU manager, 100-cycle leak test,
crash/restart, and critest also remain outside this focused run.

## 1. Which parts are reused and which must be rebuilt

| Part | Reuse / rebuild | Notes |
| --- | --- | --- |
| Linux control plane (Ubuntu noble, kubeadm v1.36, run 24b disk, run 29 fixups, bounded-retry tooling) | **reuse** `/usr/obj/5BSD-k8sbase-run24b-cp` (disk, ssh key, known_hosts). Keep a copy of `guest.qcow2` first. | Fragile under host load (run 29: apiserver never held readyz at load 35-80). Start with `--cpus 4`, only on a quiet host. Delete stale `5bsd-worker1/2` node objects. The lab fixups (CP CNI, leader-election 60/40/5 s, apt masking) are already on that disk. |
| Join tooling | **reuse** `join-worker.py` (ports commit e362d3b7e62: bounded API retries, failed-stage report; contained in k8s/e5-0, e5-1 and e5-2) | One command, run 28/29 form (section 4). |
| Fixture registry + reverse tunnel | **reuse with one addition**: `run29/probe-registry*.py` + `hold.sh` | The catalog is hardcoded to three images (native-probe, native-agnhost, pause); a **native CPU burner image must be added** (missing, section 2 I01/I02). |
| pause image, native-probe | **reuse** digests `90ac5b27...`, `ea21dcf7...` (run 25-29) | pause pinned in crio.conf by `--pause-image` at image build. |
| 5BSD worker image | **rebuild.** Run 23/27/28/29 images carry the pre-E0b base (stage of run 14, HEAD bab40afe204), no rdom E1/E2/E2N, kubelet _36, cri-o _66, ocijail _26 with the E5 gates still closed. | A new image needs (a) a base package repository built from dev >= ee0b74adae1 and (b) the E5-2 package set. See 2. The image mechanics (marker, manifests dir, pause digest, no hairpinMode) are already fixed in ports. |
| Kernel | **rebuild** through the base repo (GENERIC, NODEBUG: timing; not GENERIC-TEST). | Needs `kern.rdom.features` = 9 or more (bit 0x1 CPU_BANDWIDTH, 0x8 CPU_NESTED). Do **not** graft a kernel onto the run 27 world: E0b changed kinfo_proc (1088 bytes) and added syscall 1040; only mixed *test* stages have exercised that combination. Fallback only with the coordinator's approval and a "mixed world" label in the result. |
| ocijail / CRI-O / kubelet | **rebuild** from ports k8s/e5-2 as packages: ocijail PORTREVISION 29, cri-o 69, kubelet 39 (worker-builders has 26 / 66 / 36). | CRI-O needs a new candidate record (the 55-tier record is for _66) and package database; kubelet's builder runs the cm-policy gates. ocijail must be built against the include root of the kernel's world (`build-ocijail-package.py --rdom-include-root`, default `/usr/obj/usr/src/amd64.amd64/tmp/usr/include`, header hash recorded). |
| CNI _73, conmon _16, cri-tools _6, kubeadm _11, kube-proxy _16, 12 cached dependency archives | **reuse** (run 22 selection) | Re-run `prepare-worker-package-set.py` so schema-2 result.json names the new three. |
| Guest launch | run-worker.py is fixed at 2 vCPU / 2 GiB. | Enough: 4 burner threads on 2 CPUs, neighbour 1 thread. Do not change run-worker.py for this run (a 4-vCPU worker would change the numbers in 5). |

Ports branches for the worker (all in `/usr/obj/5BSD-ports-e52`, which contains
k8s/e5-1 `cc7f1a14ecc` and k8s/e5-2 `293dca623fa` and the join tooling; the main
checkout `/usr/obj/5BSD-ports` stays on k8s/worker-builders, untouched):
E5-1 `cc7f1a14ecc` must be green first (crio, kubelet gates, ocijail guest suites,
mutation proofs; its lane is mid-gate), then k8s/e5-2 on top (it already merged
the E5-1 review-1 fixes, `293dca623fa`). Install **E5-2's** packages; E5-1's alone
cannot nest and gives the sandbox no quota.

## 2. Prerequisites and who delivers them (as `dry-run` reports them, 13 missing today)

| ID | Missing | Deliverer |
| --- | --- | --- |
| P07 | `E51_GREEN` marker: k8s/e5-1 gates green at a named commit | ports e5-1 lane (`/usr/obj/5BSD-e51-wrk`; run-8 guest suite was queued behind a failed ocijail build, `logs/chain-green.log` says "build failed") |
| P08 | `E52_GREEN` marker: k8s/e5-2 gates green | ports e5-2 lane (`/usr/obj/5BSD-e52-wrk`; guest run 7 is running now) |
| K02, K03 | Base package repository built from dev >= `ee0b74adae1` (`BASE_SOURCE_HEAD`, `system-packages-provenance.json`). Newest existing: 16.snap20261207112828 and the Bazel session's 16.0.qual.20261214, both before E1/E2/E2N. | base-build lane: `build-bsd packages --candidate-publication --incremental` from a worktree of dev (not `/usr/src`'s tree), GENERIC kernel, via the heavy-build queue, hours. `latest` must not advance (AGENTS.md); no installation. |
| W01, W02 x3 | Archives ocijail `_29`, cri-o `_69`, kubelet `_39` + schema-2 package-set `result.json` | ports e5-2 lane (build-{ocijail,crio,kubelet}-package.py; cri-o candidate record and db), then `prepare-worker-package-set.py` |
| W03-W05 | New worker image dir `/usr/obj/5BSD-e2e-wrk/worker` (guest.img, inputs.json, known_hosts, built-from.txt) | worker-image lane: `build-worker.py --local-workdisk` as run 23/27 (builder VM, no host root), hostname `5bsd-worker2`, IP 172.30.55.22, `--pause-image 127.0.0.1:5000/5bsd/pause@sha256:90ac5b27...` |
| I01, I02 | **Burner image** `5bsd/native-burner` and a registry catalog entry | new work (not owned by anyone): small static C program, `--threads N` pthread busy loops (and `--mode idle`), no shell, runs as non-root; built like `build-probe-images.py` (native, no Linux), digest into `BURNER_IMAGE`; copy of `probe-registry.py` with the new entry at `/usr/obj/5BSD-e2e-wrk/registry/`. The design's "native-resource-tools" (C, Go, Java variants) is the memory work; only the C burner is needed here. |

Present and checked: qemu, python3.12, fair-slot, 477 GiB free, ports tooling and
both branch tips, E2N in `/usr/src` (read-only `git cat-file`), run 24b control
plane files, worker ssh key, PF sample, `ocijail-mut`
(`/usr/obj/5BSD-e52-wrk/guest-extra-dir/ocijail-mut`, the OCIJAIL_TEST_SKIP_RDOM_POLICY
build), the five manifests. Open issues not listed as missing but to check in the
dry run's `INFO` lines: host load (>12 means a run would be load-limited and
not count), ports in use by other lanes.

## 3. Pod manifests (generated by `run-limits-e2e.sh prepare`)

All in namespace `cloud-test`, `nodeSelector kubernetes.io/os: freebsd`, toleration
for `5bsd.io/os=freebsd:NoSchedule`, `restartPolicy: Never`. `$IMG` =
`127.0.0.1:5000/5bsd/native-burner@sha256:<digest>`; arguments are the burner's.

1. `limits-cpu` (E5-1; QoS Burstable, because Guaranteed needs a memory limit and
   memory limits stay refused): one container, `--threads 4`,
   `requests.cpu: 100m`, `limits.cpu: 500m`. Expected runtime request: quota
   50000 us / period 100000 us, shares neutral (kubelet K1 split).
2. `neighbour-unlimited`: one container `--threads 1`, no resources.
3. `requests-only`: `requests.cpu: 250m`, no limit, `--threads 1`.
4. `pod-level` (E5-2): `nodeSelector 5bsd.io/cpu-quota-nested: enforced`, pod
   `spec.resources.limits.cpu: "1"`, two containers `a` and `b`, `--threads 2`
   each, no container limits. **Needs the kubelet feature gate
   `PodLevelResources`** on the worker (a nested node refuses pod-level CPU with
   a message naming the gate if it is off; check `kubelet-config` first) and on the
   Linux apiserver (v1.36: verify, expected on by default). If the gate cannot be
   enabled, replace this pod by `two-ctr-declared-all` (both containers
   `limits.cpu: 400m`, so the sandbox carries the 800m aggregate), which tests the
   same nested domain through the declared-all rule (kubelet side already shown
   in E5-2 unit tests); report which was run.
5. `two-ctr-mixed`: container `limited` (`--threads 2`, `limits.cpu: 300m`) and
   container `free` (`--threads 1`, no limit), no pod-level resources. Expected:
   pod domain unlimited (`quota_us -1`, the 3.3 audit rule), the sibling not
   throttled.

6. `limits-cpu-memory` (E5-3 combined resource pod): one container with equal
   CPU and memory requests/limits (`500m` CPU and `128Mi` memory, Guaranteed
   QoS), burner arguments
   `--threads 4 --memory-mib 256 --memory-kind anon --memory-delay-ms 15000`.
   The delayed memory phase gives the driver time to collect the baseline after
   kubelet reports Running. Require readback of
   `quota_us: 50000`, `period_us: 100000`, `memory.limit: 134217728`, and a
   nonzero committed-memory sample before exhaustion. The fixture must be
   bounded by the OCI limit; after the allocation fault, require the container
   termination reason to be `OOMKilled` and preserve the real exit status. The
   kernel-side `mem_oomerr` counter is the attribution evidence; a nonzero exit
   alone is insufficient. Record the domain's `mem_oomerr` before/after and
   require a positive delta for the faulting container's own domain. Keep this
   case separate from CPU rate measurement so OOM teardown cannot contaminate
   the CPU window.

Admission pod "requests.cpu 100m, limits.cpu 200m, limits.memory 64Mi" of 6.3 step
1 is **not** used: the memory half is E5-3's.

## 4. Procedure (the driver's stages; `plan` prints them with the exact commands)

0. `prepare`: write manifests (no cluster access). Fill in the burner digest.
1. **Quiet host.** `uptime` load <= 12, no other lane's build in the heavy-build
   queue, free slots (fair-slot: `NSLOTS=4` as in the k8s lane since 2026-12-08;
   the run needs the CP and the worker = 2 slots). The driver refuses above
   `HOST_LOAD_MAX`. A run at higher load is recorded as load-limited and does
   not count.
2. `cp`: archive the CP serial log; `run-linux-control-plane.py --work
   /usr/obj/5BSD-k8sbase-run24b-cp --ssh-port 25471 --worker-link-port 22464
   --cpus 4` under fair-slot. Wait for `/readyz` ok held 3 minutes (run 29
   lesson: a single ok means nothing; `[-]poststarthook/rbac/bootstrap-roles`
   may stay failed while kubectl works). If the API does not hold, stop: load-limited.
   Delete stale node objects `5bsd-worker1`, `5bsd-worker2`.
3. `worker`: `run-worker.py --work .../worker --ssh-port 22264
   --control-plane-link-port 22464`. Then **`swapoff -a`** on the worker (memory
   enforcement counts RSS; the E4 design needs no swap device, and kubelet's
   `failSwapOn` otherwise refuses to start). The driver records `swapinfo` and
   fails the gate if any device is active. (If the image mounts swap from fstab,
   that fstab entry is an image defect to fix at the image builder, not by hand.)
4. `registry`: `hold.sh` (fixture registry, reverse tunnel to guest
   `127.0.0.1:5000`), serving pause, native-probe and `native-burner`.
5. `join`: the one command (run 28/29 form):
   `join-worker.py --control-plane <cp> --worker <worker> --worker-key <key>
   --work <E>/join --control-plane-port 25471 --worker-port 22264 --api-endpoint
   172.30.55.1:6443 --node-ip 172.30.55.22 --node-name 5bsd-worker2 --pf-sample
   run24-cni-gen/pf.conf --worker-hostname 5bsd-worker2 --cni-supernet
   10.244.0.0/16 --loopback-registry --cp-pod-route --kube-proxy
   --kube-proxy-sha256 <observed>`. Must print `JOIN_AND_KUBELET_START_PASS`;
   otherwise `result.json` names the failed stage (bounded API retries 4 x 20 s).
   Node `Ready`, CP -> pod IP and ClusterIP as in run 29 `clusterip.log` (optional
   re-check; not part of this proof).
6. `gate` (node-side, before any pod; each is a verdict line):
   - `sysctl kern.rdom.features` has bits `0x1` and `0x8` (value >= 9);
   - `ocijail features` lists `cpu.quota` and `cpu.nested`; `ocijail rdom check`
     ok=1 and its `kernel_features` equals the sysctl (the boot check of design 7);
   - `/usr/local/libexec/5bsd/kubelet-rdom-labels --pod-quota` prints `1`;
   - the kubelet process environment shows **`KUBELET_FREEBSD_POD_CPU_QUOTA=1`**
     (set by kubelet.in only through that check; never set by hand);
   - `kubectl get node 5bsd-worker2 --show-labels` shows
     **`5bsd.io/cpu-quota-nested=enforced`**, `5bsd.io/cpu-quota=enforced`,
     `5bsd.io/cpu-weight=none`;
   - swap off.
   - For the combined memory case, also require kernel feature bit `0x4`,
     `ocijail features` containing `memory.limit`, `ocijail rdom check` showing
     that bit and control, and
     `5bsd.io/memory-limit=enforced-swap-backed` on the node. Fail closed if
     any check is absent. The memory case is only eligible after the E4a guest
     proof of `mem_oomerr` and the owner-controlled runtime enablement.
   If a label or the gate is missing the pods below must NOT be attempted: the
   run is a gate failure, not a throttling failure.
7. `pods` (each measurement window `WINDOW=60` s after 10 s of settle; instruments
   at 8):
   a. idle baseline `kern.cp_time` for 30 s.
   b. `limits-cpu` alone: Running; readback; measure.
   c. add `neighbour-unlimited`; measure again (limited pod must stay capped,
      neighbour must keep its CPU).
   d. delete neighbour; `requests-only`: Running, event, no throttle.
   e. `pod-level`: pod domain quota and rate.
   f. `two-ctr-mixed`: pod domain unlimited, free sibling unthrottled.
   g. `limits-cpu-memory`: verify both resource readbacks, observe allocation
      failure, and match the kernel OOM counter delta to Kubernetes
      `OOMKilled` status.
8. `mutation` (the negative control, section 6): swap the worker's
   `/usr/local/bin/ocijail` for `ocijail-mut`, re-run `limits-cpu` alone, restore.
9. `cleanup`: delete pods; `kern.rdom.count` back to baseline (+1 for the runtime
   root domain `5bsd-cri`, kept by design), no jails left (`jls`).

## 5. Instruments and expected readings

The worker has no metrics-server, so "kubectl top" is replaced by two direct
readings of the same window, both taken on the worker:

- **Worker busy CPUs** from `kern.cp_time` (user+nice+sys+intr over all ticks,
  times `hw.ncpu`), independent of rdom: the method of the E5-1/E5-2 guest suites.
  An idle node reads about the baseline (a); a throttled burner shows as idle CPUs.
- **Domain readback** through the runtime, per container and per pod:
  `ocijail --root <crio's ocijail root> resources <container-id>` and
  `ocijail ... resources --pod <sandbox-id>`: JSON
  `cpu:{quota_us, period_us, usage_ns, nr_periods, nr_throttled, throttled_ns,
  clamped}` plus `cpu.chain` and `cpu.effective` (which level binds). The ids come
  from `crictl pods` / `crictl ps` (endpoint `unix:///var/run/crio/crio.sock`,
  unverified: the driver prints what it found). **Unverified:** the ocijail root
  directory CRI-O passes (`OCIJAIL_ROOT` is detected from the running process, or
  set it); confirm at the dry run of a booted worker.
- `usage_ns` is charged only while a quota group is on the domain, so an unlimited
  container reads 0 there; that is why the second reading exists.

Expected readings on the 2-vCPU worker (QUOTA_MILLI 500, `N*quota + B` band):

| Check | Reading | Pass |
| --- | --- | --- |
| B readback | container `quota_us` 50000, `period_us` 100000 | equal |
| C throttled rate (limits-cpu alone) | domain rate (delta `usage_ns` / s) | 0.35 to 0.65 CPU |
| C worker busy | `kern.cp_time` busy CPUs | <= 0.5 + 0.15 + idle baseline |
| D `nr_throttled` | after the window | > 0 (and `throttled_ns` > 0) |
| E with neighbour | limited rate still <= 0.65; neighbour = busy - limited - idle | neighbour >= 0.9 CPU (its solo rate is 1 thread = 1.0) |
| F requests-only | Running; event `CPURequestAdmissionOnly` ("CPU requests are used for scheduling and admission only on this node; there is no CPU weight"), once | present; no quota in readback |
| H pod-level | pod domain `quota_us` 100000; pod domain rate | 0.8 to 1.15; `cpu.effective` names the pod |
| I mixed | pod domain `quota_us` -1; busy | >= 1.2 (free sibling not throttled) |

Why the neighbour has one thread: with the burner capped at 0.5 CPU a one-thread
neighbour gets about 1.0 CPU on 2 CPUs (the design's "keeps >= 90%" is then
checkable), whereas without the cap the 4-thread burner squeezes it to roughly
0.4 CPU. An N-thread neighbour that saturates the machine could never meet 90%
of its solo rate next to any burner, so that would be a test defect.

Not claimed: kubelet's own `kubectl top`/cAdvisor numbers (the cadvisor path is
not a FreeBSD accounting source here), latency, many-CPU behaviour, hot-path cost.

## 6. Mutation / negative control

A pass proves nothing unless the same pod fails the same check with enforcement
off. The control uses the **same worker, same pod, same kernel**:

- `ocijail-mut` is the e5-2 ocijail built with `OCIJAIL_TEST_SKIP_RDOM_POLICY`
  (compile-time only): it keeps every validation and the readback, and skips the
  kernel policy call, so the quota is accepted but never applied. It already
  exists (`/usr/obj/5BSD-e52-wrk/guest-extra-dir/ocijail-mut`; record its sha256
  and the e5-2 commit it was built from in the evidence).
- Procedure: copy it to the worker, replace `/usr/local/bin/ocijail`, create
  `limits-cpu` again, measure alone (same 60 s), then restore the shipped binary
  and check its sha256 equals the one measured before. (CRI-O's probe is cached at
  start; the mutation does not change the advertised features, which is what makes
  it a clean control.)
- Expected under the mutation: worker busy >= 0.8 x `hw.ncpu` (the 4 burner
  threads take both CPUs), `nr_throttled` 0, domain `usage_ns` rate 0. If the pod
  is throttled anyway, the first run's pass is void (something else throttles).

Second control, free in the same run: the unlimited neighbour and `requests-only`
pods are not throttled while the limited pod is (negative control by pod, not by
build).

Why not a kernel switch: there is no production sysctl that disables rdom CPU
enforcement (`kern.rdom` has only max, max_per_uid, max_per_prison, count,
features); the test-kernel `debug.rdom.cpu_mutate` exists only on GENERIC-TEST,
whose timing differs and is not the worker kernel.

## 7. Pass / fail criteria

PASS means every verdict line is PASS and the final line reads
`LIMITS_E2E_VERDICT=PASS`:

- gate: kernel bits 9, runtime check ok, `--pod-quota` 1, env gate 1,
  `5bsd.io/cpu-quota-nested=enforced`, swap off;
- A the limited pod is admitted and Running (it was refused fail-closed until E5-1);
- B, C, D: readback, rate in band, `nr_throttled` > 0;
- E: capped with a neighbour, neighbour >= 0.9 CPU;
- F, H, I as in the table;
- M: under `ocijail-mut` the same pod is NOT throttled and the shipped binary is
  restored;
- Z: pods gone, `kern.rdom.count` at baseline (+ runtime root), no jails.

FAIL or VOID:
- any verdict FAIL is a FAIL; the evidence names which reading;
- the host load exceeded `HOST_LOAD_MAX` during a window, the control plane lost
  its API, or a lane's build ran concurrently: **load-limited, does not count**
  (not a fail, not a pass; rerun);
- the mutation control does not change the outcome: the run proves nothing;
- partial results are reported per verdict line, never as a summary
  "works". Report only the checks performed; no claim about verified boot,
  bundle signing, memory enforcement, CPU weight or Linux equivalence.

## 8. What blocks the first real run

The current driver has a combined CPU+memory pod and fail-closed checks for the
E5-3, E4a and S1 evidence. It is not runnable yet. The latest `dry-run` found
stale E5-2 package inputs (_29/_69 and old worker provenance), no E5-3 archives
or E5-3 mutation binary, no E5-3/E4a/S1 qualification markers, only 38 GiB free
under `/usr/obj`, and host load 31 (the run limit is 12). The burner r3 image and
matching registry catalog are present. The worker and base repository must be
rebuilt after the E4a-qualified source and E5-3 packages are ready; the Linux
control plane is at `/usr/obj/5BSD-e2e-wrk/cp`.

Open questions for the owner/coordinator:
1. Who requests the base build from dev now (it can start before E5 is green; it
   does not depend on it).
2. PodLevelResources: accept enabling the gate on the lab kubelet for test 4,
   or use the declared-all two-container pod instead.
3. Run on the lab Linux control plane of run 24b/29 (reuse, quiet host) or a
   fresh one (a day to rebuild; no benefit unless that disk is damaged).

## 9. Driver notes

`dry-run` is read-only (ps, sockstat, df, ls, `git merge-base`/`cat-file` against
`/usr/src` without touching its tree or index). `run` refuses unless `dry-run`
reports 0 missing, host load is under the limit and the evidence dir is new; it
starts guests only through `fair-slot.sh`; it never kills processes (the lab VMs
are left running for inspection and stopped by the person who runs it). Evidence
goes to `/usr/obj/5BSD-k8sbase-evidence/e2e-<UTC stamp>/` (`verdicts.txt`,
`readings.txt`, `gate.txt`, per-pod resource readbacks, `progress.log`).
The driver defaults to the r3 burner digest and E5-3 ports candidate. Before a
counted run, the qualification lanes must write `E51_GREEN`, `E52_GREEN`,
`E53_GREEN`, `E4A_GREEN` and `S1_GREEN` receipts with exact tested commits and
evidence. The candidate package set must contain ocijail _31, CRI-O _71 and
kubelet _40 for PROFILE=combined (_29/_69/_39 for PROFILE=cpu), and the worker
provenance must bind that package-set digest (image-receipt.json, since E5-3
review 1 M3). `E53_GREEN` may be written only after the OOM negatives have
guest evidence too (E5-3 review 2 L-3): no OOMKilled after a kubelet stop of a
container that handled ENOSPC, after exit 0, or for a status read after a CRI-O
restart between the stop and the read (design 6.3 step 4 (c), (d)), besides
the positive OOM and rollback cases. The
driver does not flip `RDOM_CAP_MEMORY`; the owner-controlled kernel gate must
already be enabled after E4a proof for the node-side checks to pass.

## 10. 2026-12-21 combined-driver status

`run-limits-e2e.sh` now writes `limits-cpu-memory.yaml`: one Guaranteed container
with 500m CPU and 128Mi memory requests/limits, running the 256 MiB anonymous
burner after a 15 second readiness delay. The gate requires CPU bandwidth, nested CPU and memory kernel bits,
runtime controls, the kubelet memory label, and swap off. The case records memory
limit/commitment, container termination reason, and the own-domain `mem_oomerr`
delta. Before the burner touches memory, it also captures container-scoped
`crictl stats -o json` and requires both `usageBytes` and `workingSetBytes` to
match ocijail's committed-byte readback for that container ID. The raw CRI
response and stderr are retained in the evidence directory. `sh -n`, active manifest generation and the driver's read-only `dry-run`
have been checked. The latest dry-run reports nine missing prerequisites,
including stale package and worker provenance, missing E5-3/E4a/S1 receipts,
and missing E5-3 packages and mutation binary. It observed 38 GiB free space
against the 60 GiB gate and load 29 against the 12 limit. No guest was started.
This driver change does not prove enforcement or OOM reporting.
