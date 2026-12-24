# 5BSD Kubernetes: status and remaining work (2026-12-23)

> Public copy (2026-12-24): a few kernel-defect details are omitted; the full
> file stays on the kernel machine's Desktop.

Owner, 2026-12-23: "Also finish the k8s port; maybe we can lump that in with
some other work we are doing." Until today the port was another session's
owner-held work (Claude and Codex lanes, handoff
`~/Desktop/5BSD-Kubernetes-Handoff.md`, last entry 2026-12-22). It is now this
session's. Nothing below is installed on the host. The only pushes are the ones
recorded on dev and on ports `origin/main`.

Sources: the handoff, the memory notes (k8s-working-goal,
k8s-enforcement-decisions, owner-decisions-2026-12-13,
separate-scheduler-keep-ule), designs `kubernetes-e5-runtime-enforcement.md`
(rev 5), `rdom-e4-memory-vm-integration.md`, `k8s-limits-pod-e2e-runbook.md`,
`sched-instance-scope.md`, `git` in /usr/src and /usr/obj/5BSD-ports (read
only), `/usr/obj/5BSD-e2e-wrk`, the completeness audit of 2026-12-23.

## 1. In one paragraph

A 5BSD worker joins a Linux (Ubuntu, kubeadm v1.36) control plane and runs pods
**without** CPU or memory limits. That includes ClusterIP Services, pod-to-Service
traffic and DNS (runs 25 to 29, 2026-12-08..11). Pods **with** limits are still
refused fail-closed. The kernel side of CPU limits is merged on dev: E0a/E0b
domains, E1 counter, E2 quota, E2N nested quota. The runtime side (E5-0..E5-2,
ocijail/CRI-O/kubelet) is reviewed and built as packages, on a local ports branch.
**No limits pod has run yet.** The first run was blocked on 2026-12-17 by host load
(the TCG control plane could not bootstrap). After that, Codex coupled the driver to
memory and scheduler gates (section 4, Q2). Memory: E4a-1a (fault-path charging,
`mem_oomerr`) is on dev. E4a-1b (tmpfs/shm owners) was uncommitted until today and
is now branch `kern/rdom-e4a-1b`, in code review. The runtime side of memory (E5-3)
is uncommitted in a ports worktree. The memory flip is owner-held.

## 2. What works (evidence)

| Claim | Evidence | Limits |
|---|---|---|
| Worker joins, node Ready, plane on (PID 1 capsule, isolation enforce=1) | run 24/25 (`/usr/obj/5BSD-k8sbase-evidence/run25/`), run 27/28 single-command join | worker was the pre-E0b base (bab40afe204), kubelet _36, cri-o _66, ocijail _26 |
| Pod without limits Running, logs, exec, delete leaves 0 jails/mounts | run 25, run 27, run 28 | BestEffort only |
| ClusterIP from worker and control plane, pod-to-Service, DNS (`kubernetes.default.svc`, own service, negative control) | run 29 (`.../run29/dns-result.log`, `clusterip.log`) | control plane restarts under host load; NodePort, UDP, NetworkPolicy, IPv6 not tested |
| Limits refused fail-closed (kubelet CPU, CRI-O memory) | run 25 | as designed until E5 |
| E5-0/E5-1/E5-2 unit, conformance and ocijail guest suites | `E51_GREEN`, `E52_GREEN` (2026-12-16) in `/usr/obj/5BSD-e2e-wrk/evidence/`; reviews `e5-0-e5-1-review-{1,2}.md`, `e5-2-review-1.md` | not on a real worker through kubelet |
| E4a-1b p23-p25 focused guest | `/usr/obj/5BSD-e4a-run-e4a1b-p23-r5` (Kyua 3/3) | provider `rc=2`, verdict not captured; older base; no WITNESS/full run |

## 3. Inventory

### 3.1 On dev (merged; dev = origin/dev = 0ad3df8af09)

rdom E0a (06976ff75d5, b97b8dfda95), E0b (6043e8aae3c), E1 (cc519b374b3), E2
(6f1cd87e62c), E2N (ee0b74adae1), E4-0 (7ac953abb1c), E4a-1a (f20cc248c86).
Also: PF `pf_find_state` fix (6d73a92e387), Linux getrlimit infinity (d407bdef973),
scheduler S0 r2 pins (f7a34cab6b6), and the base-build fixes (73f1645e2ac,
dbf366551f6, 5a7baf1c2e3). `RDOM_CAP_CPU_BANDWIDTH|CPU_NESTED` are advertised;
`RDOM_CAP_MEMORY` is not, and the memory knob answers EOPNOTSUPP.

### 3.2 Base (src) branches and worktrees not on dev

| Item | State | Disposition |
|---|---|---|
| `kern/rdom-e4a-1b` 2b24afa7c7b, worktree `/usr/obj/5BSD-src-e4a1b` (NEW today) | E4a-1b (design C7) from the uncommitted `/usr/obj/5BSD-src-e4a` work, on dev, plus an rdom.4 update; code review 1 running | slice KB1 |
| `fix/vm-provider-knob-batch` (NEW today, one commit on dev) | the one-`sysctl -N` kernel-tier probe split out of the same uncommitted work | slice KB2 |
| `kern/rdom-e4a` 4e11fea8daa + worktree `/usr/obj/5BSD-src-e4a` (12 dirty files) | its commits are on dev as the e4a-split merge (same tree); the dirty files are now KB1/KB2 | keep until KB1 merges, then remove |
| `/usr/obj/5BSD-src-s0r2` (2 dirty test files) | S1-gate test repairs (`sched_expected_instance`, bounded lend wait) | slice KB5 |
| `fix/ufs-resume-k8s` (+22, Nov 23; `fix/k8s-bridge-local-output` is its prefix, +18) | none of its commits are on dev (`git cherry`). Contents: ffs deferred inode updates on vnode resume, rctl ancestor jail limits across credential rebuild, rctl fractional CPU, two kern_timeout softclock lock-order fixes, if_bridge local-output filter (feature), experimental ULE jail weights (dropped by owner 12-13), a libm prebuild order fix (fixed on dev differently) | slice KB4 (triage) |
| `/usr/obj/5BSD-k8s-ipc-domain-r1` (detached, 5 dirty files: SysV IPC domain prototype, 12-02) | prototype, never reviewed | Q8 |
| `test/k8s-base-integration`, `review/k8s-base-drafts-20261205` | superseded by the merges above | remove after the owner's OK (cited by the handoff) |
| worktrees `5BSD-src-e0b-b`, `-e1`, `-e2`, `-e2n`, `-e4`, `-e40`, `-e4a-base`, `-k8s-e2e-base`, `-k8s-e2e-base2`, `-k8s-e2e-tool`, `-s0` | clean, merged | removable; the k8s-e2e-base2 tree is cited by the 12-16 base provenance (keep it) |

Backup of every dirty k8s worktree (diffs, status, untracked tars, the e2e
driver): `/usr/obj/5BSD-k8s-drafts-backup-2026-12-23/`.

### 3.3 Ports (`/usr/obj/5BSD-ports`, PORTSDIR)

- The worker-builder and join tooling (k8s/worker-builders through e362d3b7e62:
  marker, manifests dir, `--pause-image`, no hairpinMode, PF phase in the join,
  `--cni-supernet`, `--loopback-registry`, `--cp-pod-route`, `--kube-proxy`,
  bounded API retries, `recover-runtime`) **is on `origin/main`**.
- **Local only** (not pushed): `k8s/e5-lab` = `k8s/e5-3-memory` e357683704e, 36
  commits over main. It holds E5-0..E5-2 (ocijail rdom client, CRI-O
  `requireRDOMRuntime`, kubelet shares translation, pod-level nested quota),
  sandbox-order fix, builder fixes and the CPU burner image.
- **Uncommitted**: 49 files in `/usr/obj/5BSD-ports-e5lab`. That is E5-3: CRI-O
  _70 memory create/update/stats/OOM rule, ocijail _30 memory parser/update and
  combined rollback, burner memory modes r3, deterministic package set, worker
  image provenance verifier. The 5 dirty files in `/usr/obj/5BSD-ports-e5int` are an
  older copy of the burner change (superseded by e5lab).
- Naming hazard: the shared checkout's branch `k8s/worker-builders` now carries
  20 OpenStack commits (another session committed there; also on
  `openstack/finish`). Do not merge `k8s/worker-builders` as "k8s".
- Packages built (in `/usr/obj/5BSD-e2e-wrk/packages`): CPU set ocijail _29,
  cri-o _69, kubelet _39 (package-set result `package-set-result.before-e53.json`);
  memory set ocijail _30, cri-o _70 (`package-set-result.json`, payload
  5690a6a0...). Five 5BSD-built ports are involved (ocijail, cri-o, kubelet,
  kube-proxy, cni); none may be replaced by FreeBSD packages.

### 3.4 Lab artifacts

- Base: candidate snapshot `16.snap20261216084634` (source 8c99bb349c7 =
  dev dbf366551f6 + production-world-keeps-bmake, contains E2N and E4a-1a,
  provenance present; `candidate-built` points at it). The newer published
  `16.snap20261223022128` (Intel image) has **no** `system-packages-provenance.json`,
  so the worker builder's receipt check cannot use it.
- Worker image: **deleted** in the 12-21 aged-artifact cleanup (only provenance
  files remain in `/usr/obj/5BSD-e2e-wrk/worker`); rebuild needed (W03).
- Control plane disk `/usr/obj/5BSD-e2e-wrk/cp/guest.qcow2` (bootstrap attempt 2
  failed at load 28-36; needs a quiet re-bootstrap).
- Driver `/usr/obj/5BSD-e2e-wrk/run-limits-e2e.sh` (not under version control).
  The last dry-run (12-22) had 4 missing gates: E53_GREEN, E4A_GREEN, S1_GREEN,
  W03.

### 3.5 Plan status (E0-E5, owner decisions of 12-05 and 12-13)

| Slice | State |
|---|---|
| E0a, E0b, E1, E2, E2N, E4-0, E4a-1a | merged |
| E3 (CPU weight) | dropped from the k8s path (owner 12-13); weights belong to the separate scheduler instance |
| E4a-1b (C7) | branch today, in review (KB1) |
| E4a flip (C8: advertise `RDOM_CAP_MEMORY`, production knob, perf record) | owner-held; design 9.2 also requires real arm64 hardware (Q1) |
| E4a-2 (swap present), E4a-3 (cross-owner collapse), E4b (vnode pages, reclaim; MADV_FREE) | later, not started |
| E5-0, E5-1, E5-2 | reviewed, packaged, local ports branch; not run on a worker |
| E5-3 (memory runtime, OOM option A on `mem_oomerr`) | uncommitted, host tests pass; needs KB1 + flip for guest evidence |
| E5-4 (static CPU manager) | deferred (owner) |
| E5-5 (worker config values, docs, mixed run, critest) | not started |
| Scheduler S0 | merged; S1 (ROLE as a ULE copy) not started; **not a k8s v1 gate** (Q2) |

### 3.6 Open issues touching k8s (recorded, not fixed)

Kernel/base: `2026-11-22-rctl-parent-jail-rules-lost-on-attach.md` (a fix exists on
fix/ufs-resume-k8s); (one open kernel race, name omitted from this public copy);
`2026-11-26-jail-nthr-attach-draft-review.md`;
`2026-12-15-shutdown-devfs-tmpfs-lock-order-unmatched-e2n-stage.md`;
`2026-12-15-features1-stage-rdom-test-built-from-other-checkout.md`;
`2026-12-21-e4a-vnode-site-classification-open.md` and `-e4a-phys-shm-charge-lifetime.md`
(both addressed by KB1, close at merge); the n11_nested_stress baseline flake; V8d
unproven. Ports/runtime: `2026-11-26-kubernetes-ipv6-scoped-udp-nodeport.md`,
`-pf-dualstack-ipv6-uses-ipv4-node-address.md`, `-pid-limits-and-oci-resource-acceptance.md`,
`-dad-bridge-nd-exception-review.md`, `2026-11-27-crio-recovered-jail-accounting-identity.md`,
`2026-12-04-ocijail-rss-rule-name-reuse-race.md`,
`2026-12-16-crio-builder-file-scoped-steps-skip-silently-on-missing-anchor.md`,
`2026-12-16-build-bsd-nonblocking-build-lock-fails-instead-of-waiting.md`. The 12-16
"unexplained TestServer Ginkgo failures" note
(`evidence/server-test-failures-unexplained-20261216.txt`) is still unexplained.

## 4. Remaining work as slices

"p4" = `int/2026-12-23-p4` (not built yet at 18:00 UTC); "p5" = its successor.
Base slices ride the integration builds. Ports slices need no base build, only
guests.

| Id | Slice | Kind | Build | Joins | Blocked by |
|---|---|---|---|---|---|
| **KB1** | `kern/rdom-e4a-1b`: tmpfs, POSIX/memfd, SysV owners; SHM_LARGEPAGE charge; site table; p23-p25; rdom.4 | kernel feature, behind the EOPNOTSUPP knob | kernel + tests | **p4 if review 1 is READY before p4 builds, else p5** (merges cleanly with p4: `git merge-tree` 0 conflicts) | review 1 (running) |
| **KB2** | `fix/vm-provider-knob-batch` | harness | none | p4/p5 | review (same reviewer) |
| KB3 | E4a flip (C8): `RDOM_CAP_MEMORY`, production setter, manuals, cost record | kernel, owner-held | kernel | p5 or later | KB1 merged; Q1 (arm64); quiet-host cost numbers (descriptor-perf Q2 window) |
| KB4 | `fix/ufs-resume-k8s` triage, done by source reading on 12-23:<br>- the ffs fix is already on dev as 4d1c4406f3e (old hash f9b1a994d6e): drop;<br>- the libm prebuild fix is on dev: drop;<br>- jail weights and the two kern_timeout softclock lock-order changes go with the dropped ULE jail-weights work: drop unless a reversal reproduces on dev;<br>- **keep:** `fix/rctl-ancestor-limits` (40f56746bc5, issue `2026-11-22-rctl-parent-jail-rules-lost-on-attach.md`) and `fix/rctl-fractional-cpu` (1cff562d523). kern_rctl.c is unchanged on dev since their base. Cherry-pick, add red pins, review. k8s v1 does not use RCTL; these are base defects;<br>- bridge filter: Q7 | kernel fixes | kernel + tests | p5 | review |
| KB5 | `test/sched-s0-r3`: the two s0r2 test repairs | tests only | tests | p5 | review |
| KB6 | `test/rdom-followups`: E0b variants X11/X12/X8/X16, X17 audit pin, X2 set-id; c13 oracle on rusage; n11 flake pairing; E4-0/E2N lows | tests only | tests | p5 | review |
| **KP1** | Commit E5-3 (49 files in `5BSD-ports-e5lab`) in reviewable commits on `k8s/e5-3-memory`; code review | ports | none for review | (ports) | none |
| **KP2** | **CPU-only limits pod** (E5-0..E5-2): a `cpu` profile in the driver that drops the E53/E4A/S1 gates and uses the _29/_69/_39 set; rebuild the worker on the 12-16 base; quiet re-bootstrap of the control plane; run; evidence review | lab | worker image (builder guest, no compile) | none | host quiet (after the pair runs, ~10:00 UTC 12-24; two guests at load <= 12); Q2 |
| KP3 | Put the e2e driver, manifests and runbook helpers under version control (ports `Tools/5bsd-cloud/e2e/`), so review and evidence cite a commit | ports tooling | none | (ports) | none |
| KP4 | Merge the k8s line to ports main from a clean worktree (`k8s/e5-lab` + KP1 + KP3), re-run the package-set check; push on the owner's word | ports | none | (ports) | KP2 passes; Q4 |
| KP5 | Combined CPU+memory pod and `E53_GREEN` (memory-capable guest: OOM rule, rollback, CRI stats) | lab | worker on a base that has KB1 + KB3 | after p4/p5 merge: **use that merge's base/publication build as the worker base** (no separate k8s base build) | KB1, KB3, KP1 |
| KP6 | E5-5: worker config values after G-EV, docs, mixed-worker run, critest native and Linux | ports + lab | none | | KP5 |
| KP7 | Triage the older ports issues in 3.6 (IPv6 NodePort, dual-stack PF, CRI-O recovered-jail accounting, ocijail RSS rule race, cri-o builder anchor skip) into fix-or-close | ports | none | | none |

How it lumps with the other work:
- KB1/KB2 (and later KB4-KB6) are ordinary members of the integration branches.
  They are disjoint from the p2-p4 subjects except `vm-provider.sh` (KB2; merges
  cleanly).
- The worker image's base should be the base built for the publication world
  after the Capslock line merges (owner plan in AGENTS.md). If KB1 is in it, KP5
  needs no k8s-only base build.
- KP2 needs none of this. It can run on the existing 12-16 base as soon as the host
  is quiet.

## 5. Owner questions (recommendation first)

1. **arm64 gate for the memory flip.** Design 9.2 blocks the flip without real
   arm64 hardware (Dekker M7-M9, V9). Recommend: flip on amd64 only, and have
   arm64 keep `RDOM_CAP_MEMORY` unadvertised until hardware tests run. Otherwise
   name the arm64 machine and when it is available.
2. **Run the CPU-only limits pod first, decoupled from memory and S1.** Codex's
   12-21 driver requires `E53_GREEN`, `E4A_GREEN` and `S1_GREEN` before any pod.
   S1 is not part of k8s v1 (owner 12-13: quota + memory only; weights go to the
   separate scheduler). Recommend: KP2 now with a CPU profile; the S1 gate is
   removed from the k8s driver.
3. **Worker base.** Recommend: KP2 on the existing 16.snap20261216084634 candidate.
   KP5 on the base built after p4/p5 merges (lumped with the publication world), not
   a separate k8s build.
4. **Ports push.** Recommend: merge and push the k8s line to ports main after KP2
   passes and KP1/KP3 are reviewed. Local only until then.
5. Still open from the old lane (unchanged recommendations in the handoff): accept
   the 12 cached dependency archives in the worker package set; cri-o _69/_70 do not
   carry the r53 stats/metrics work (recommend: record as a known gap, port later);
   cleanup of superseded images in `/usr/obj/5BSD-kubernetes-upstream` (about 35 GB,
   cited runs; recommend delete images, keep logs and manifests).
6. PodLevelResources on the lab kubelet for the pod-level test (runbook Q2).
   Recommend: enable it on the lab kubelet only, recorded as a lab setting.
7. The if_bridge local-output filter on `fix/ufs-resume-k8s`: keep (as its own
   reviewed feature branch) or drop? Recommend: drop unless a k8s path needs it.
   No current one is known; the PF path carries pod traffic.
8. The SysV IPC domain prototype (`5BSD-k8s-ipc-domain-r1`). Recommend: park it.
   Jails' `sysvipc=new` already gives pods a private SysV namespace. Delete after
   the backup.

## 6. Done today (2026-12-23)

- Saved every dirty k8s worktree to `/usr/obj/5BSD-k8s-drafts-backup-2026-12-23/`
  (e4a, e5lab, e5int, s0r2, ipc-domain; diffs, status, untracked tars, driver).
  Nothing was discarded.
- KB1: `kern/rdom-e4a-1b` 2b24afa7c7b on dev. The saved E4a-1b diff applied cleanly
  to dev. Added rdom.4 text (owners, ENOSPC/ENOMEM, "not charged" list, .Dd).
  `vmsites.sh check` passes, `git diff --check` is clean, mandoc shows no new
  warnings. **Not compiled at this base** (no heavy builds before ~10:00 UTC 12-24;
  Codex compiled the same code for GENERIC-TEST on the old base).
- KB2: `fix/vm-provider-knob-batch` (one commit on dev): `sh -n` passes and the
  harness test `vm-provider-test-kernel-proof.sh` passes on the host.
- Independent code review 1 of KB1+KB2 started:
  `~/5bsd-designs/reviews/rdom-e4a-1b-review-1.md`.
- KP1: committed the 49 E5-3 files on `k8s/e5-3-memory` in
  `/usr/obj/5BSD-ports-e5lab`, content unchanged: 6c84e7c40d9 cri-o _70,
  de997ef6672 ocijail _30, 2a1db7cce9c burner r3, f316d73bb03 package-set
  determinism, 6972d210b25 worker provenance verifier. `k8s/e5-lab` stays at
  e357683704e (CPU line). Independent code review 1 started:
  `~/5bsd-designs/reviews/e5-3-review-1.md`.
- KP3 + KP2 (driver): new ports branch `k8s/limits-e2e` (worktree
  `/usr/obj/5BSD-ports-k8se2e`, on k8s/e5-3-memory).
  - 49973da276f imports the driver unchanged, so reviews and evidence can cite a
    commit.
  - 856fde8ced8 adds `PROFILE=cpu`: bits 0x1|0x8, the _29/_69/_39 set and an E5-2
    mutation binary; no memory gate or pod; no E53/E4A marker. `PROFILE=combined`
    stays the default and keeps every earlier check. The S1 marker is removed from
    both profiles (Q2).
  - Host dry-run (read only): cpu profile **2 missing**: W03 (worker image) and I03
    (`ocijail-mut-e5-2`, a small ocijail build with
    `OCIJAIL_TEST_CXXFLAGS=-DOCIJAIL_TEST_SKIP_RDOM_POLICY`, which the _29 tree
    supports). Combined: 3 missing (P09, K04, W03).
  - Needs a code review before evidence (not started; give it to the E5-3 reviewer).
  - Use this copy, not `/usr/obj/5BSD-e2e-wrk/run-limits-e2e.sh`, from now on.

## 7. Next steps, in order (from ~10:00 UTC 2026-12-24, when the host is quiet)

1. Read reviews KB1/KB2 and E5-3; fix High/Medium findings. Send the driver
   commits (856fde8ced8) for review.
2. If KB1 is READY before p4 builds, the coordinator stacks KB1 and KB2 on p4.
   Otherwise they go on p5. Evidence there: rdom_mem_vm_test and the rdom suites on
   GENERIC-TEST (WITNESS) and GENERIC-NODEBUG; dev's kernel is the red for p23-p25;
   the design 9.2 WITNESS cases for tmpfs create, shm_open, memfd, shmget and jail
   removal.
3. KP2 as one qlib queue (`Q_NAME=k8s-cpu-e2e`). Steps:
   - `q_build` the E5-2 mutation binary;
   - `q_guest` the worker image builder (run 27 route, 12-16 base, package set
     `package-set-result.before-e53.json`; launcher `/usr/obj/5BSD-e2e-wrk/worker-build/launch.sh`, log of
     the last good build `/usr/obj/5BSD-e2e-wrk/evidence/worker-attempt4/`);
   - wait for three 5-minute load samples <= 12;
   - `PROFILE=cpu sh run-limits-e2e.sh run`.
   The driver itself starts the CP and worker through fair-slot. It is not yet a
   qlib queue: wrap it, or adopt its pid on the board (`adopt.sh`).
4. Evidence check of KP2 by the reviewer; then Q4 (ports merge and push).

## 8. Review results received 2026-12-23 ~18:40 UTC

`~/5bsd-designs/reviews/rdom-e4a-1b-review-1.md` (source only):
- **KB1 `kern/rdom-e4a-1b`: NOT READY** (2 H, 3 M, 8 L). It can't join p4; aim for
  p5 after a fix round.
  - **H1:** a sendfile(2) path at the domain memory limit (details omitted from this public copy;
    see `rdom-e4a-1b-review-1.md` on the kernel machine). Fixed in the fix round below.
  - **H2:** truncating a tmpfs/shm object whose partial page is swapped out panics an
    INVARIANTS kernel (`vm_page_grab_zero_partial` passes 0 to the valve). Fix: pass
    `VM_ALLOC_RDOM_FORCE` explicitly (the swap interlock means no limit exists while
    a page is swapped), reclassify row 47 as "loops", and drop its whitelist entry.
  - **M1:** the `vm_imgact_hold_page` row is wrong for tmpfs binaries.
  - **M2:** most of the design's C7 test list is missing (X-sendfile, X-exec, V6,
    `OWNER_FROM_TOUCHER` twin, largepage refusal and undo, shm outliving close or
    unlink, named shm_open, umtx shm).
  - **M3:** p25 maps ENOMEM (the refusal errno) to a plain skip. Use a DEFERRED token
    and tell the two cases apart.
  - Lows L1-L8 are in the review.
  - Checked correct: PROC_LOCK pin and lock order, largepage charge/undo paths,
    destructor locking, relaxed KASSERTs, conservation; p23-p25 would fail on dev.
- **KB2 `fix/vm-provider-knob-batch`: READY WITH CONDITIONS.** Condition: batch the
  two remaining per-knob `sysctl -n` loops (vm-provider.sh:948, :1372) or reword the
  "152 processes" claim.
- **KP1 E5-3 (`k8s/e5-3-memory` 6c84e7c40d9..6972d210b25): NOT READY**
  (`~/5bsd-designs/reviews/e5-3-review-1.md`; the patches were applied to the
  distfiles in a scratchpad and read; only `gofmt -l` was run). With the memory bit
  absent, both layers correctly refuse memory limits, and the new gate tests are
  red-able. Findings:
  - **H1:** ocijail never reads `mem_oomerr` (`read_path_chain`,
    `rdom_runtime.cpp:375`), so `OOMKilled` can never be reported. It fails closed,
    but option A does not work; the tests set the counter by hand.
  - **H2:** with the memory bit, a pod-level memory limit is accepted and dropped
    (`sandbox_cpu_freebsd.go:77-85`): the pod domain stays unlimited. The pod update
    path refuses any positive pod memory instead.
  - **H3:** ocijail update overwrites a failed memory restore with the CPU restore's
    success (`update.cpp:91-98`), so it persists and reports "restored" while the
    raised limit stays in the kernel.
  - **M1:** pod stats (eviction source) still report RSS and overwrite the
    committed-byte stats.
  - **M2:** `OCIJAIL_TEST_SKIP_RDOM_MEMORY_POLICY` is not in the builder's
    forbidden-in-shipped scan.
  - **M3:** the provenance verifier can pass a stale image (a sidecar hash nothing
    writes; `--resume-root` writes inputs.json before makefs).
  - **M4:** the slice is incomplete against design section 8: kubelet
    K10/K12/C25, the FreeBSD critest OOM sibling, removal of the RCTL `rss.max` path,
    and the C14 minimum.
  - Lows L1-L9: README claim, gofmt on 4 files, patch fix-ups, tests in no target,
    ResourceStatus readback on CPU-only kernels reporting -1, guessed 15 s burner
    delay, package-set repeat test timing.
  - **Consequence:** the honest claim for E5-3 today is "fail-closed when the bit is
    absent". The CPU-only run (KP2) does not use E5-3. Note the KP2 driver branch
    `k8s/limits-e2e` sits on top of these commits; for the CPU run the tooling it uses
    (worker provenance verifier) carries M3, so fix M3 before relying on W03.

Next for KB1: one fix round with a GENERIC-TEST compile under `q_build` once the
host is quiet. H1's errno is to be settled from design section 5 (a refused page in
a failable kernel path), not guessed.

## 9. Backlog round, 2026-12-23 late (coordinator order)

- **KB4 done (code):** `fix/rctl-ancestor-limits` 8231e113287 and, stacked on it,
  `fix/rctl-fractional-cpu` 3507e2cdb36. Both are cherry-picks with `-x` onto
  int/2026-12-23-p4 e67537d389b, in worktree `/usr/obj/5BSD-src-rctl`.
  - Bazel hunks dropped (recorded in the issue).
  - Reds: the p4 kernel for the first; `red/rctl-fractional-cpu` 398a7832117
    (worktree `/usr/obj/5BSD-src-rctl-red`) for the second.
  - The test passes `cc -fsyntax-only`. Not compiled or run.
  - **Merge note:** the owner's /usr/src drafts already hold the first commit's
    kernel hunks identically, plus an older test.
  - Needs code review.
- **KB5 done (code):** `test/sched-s0-r3` a43985f216c (two commits on p4, worktree
  `/usr/obj/5BSD-src-s0r3`), the saved s0r2 repairs.
  - The lend case's new 60 s bound is derived, not measured; the commit asks review
    to judge it.
  - Needs code review.
- KB1 (E4a-1b fix round), KP1 (E5-3 fix round), KB6 (`test/rdom-followups`) and
  KP7 (issue triage plus the old k8s-integration-r1/r2 worktrees) are being worked
  by separate agents. Results follow in this section.

- **KB1 fix round done (code only; nothing compiled or run):**
  `kern/rdom-e4a-1b` **29ac16544b0**, rebased onto p4 e67537d389b.
  - H1: the sendfile limit path. `vm_page_grab_pages` stops at a refused page, and
    sendfile returns ENOSPC after the prefix (one related upstream detail omitted from this public copy).
    The errno is owner question "Kubernetes 9" (recommendation ENOSPC); switching
    is one define.
  - H2: the truncate panic. `vm_page_grab_zero_partial` charges by force, with a
    KASSERT on swap.
  - M1 and M3 fixed. M2: tests p25b, p25c/rp25c, p26-p30, and UMTX in p24. All
    lows fixed except L8, which is recorded in design §13f.
  - Reds: `red/rdom-e4a-1b-h1` 0c85334d19f, `red/rdom-e4a-1b-h2` 15e079d2320, and the
    dev kernel for p23-p29.
  - Bazel gap: `2026-12-24-bazel-rdom-e4a-1b-test-targets.md`.
  - Needs code review 2, then p5 evidence. That evidence must include a dev pair on
    sendfile, tmpfs and posixshm.

- **KP7 done (code and text):** ports branch `k8s/kp7-fixes` **60936be3d68**
  (9 commits on k8s/e5-3-memory 6972d210b25, worktree `/usr/obj/5BSD-ports-kp7`).
  - Issue verdicts are written into each issue file:
    - fixed: pf dual-stack (on main); the pid-limits fail-closed refusal; the cri-o
      builder anchor (8d8aaa7fbf5); anonymous ZFS in the mount inventory; CSI
      unpublish (on main);
    - closed: the RCTL integration (superseded by rdom/KB4); the CPU CRI test drift
      (obsolete);
    - kept open with a plan: scoped IPv6 NodePort (owner choice A/B), DAD bridge
      (deferred), CRI-O recovered-jail CPU stats, the ocijail RSS race (retire the
      RSS path after E5-3), anon tmpfs/nullfs mounts in the inventory.
  - Old worktrees: r1 has nothing missing. The missing r2 work is committed on kp7:
    native control-plane image builders, an exact certificate-subject match, CRI lab
    reserve and key, offline API cert check, digest quoting in the CRI-O deployer,
    VirtIO entropy. The CRI-O metrics and fexec launcher, run-worker.py snapshot
    mode (after KP2), Linux control-plane hardening and the kubelet OS-admission gate
    are deferred to builds. Table:
    `~/5bsd-designs/reviews/k8s-integration-worktrees-triage-2026-12-23.md`.
  - The next CRI-O build needs a refreshed candidate record (the builder's hash
    changed).
  - Needs code review.

- **KB6 done (code only; nothing compiled or run):** `test/rdom-followups`
  **79fef036360** (10 commits on p4, worktree `/usr/obj/5BSD-src-rdomfu`).
  - The n11/c11 flake was a test defect: orphaned grandchildren were reaped on a
    guessed bound. Fixed with PROC_REAP; issue
    `2026-12-24-rdom-cpu-c11-n11-stress-orphan-reap-bound.md`.
  - Also: the c13 rusage oracle; c2 strength; E4-0 F2/F3 (red r9b); X2 set-id,
    script and fexecve; X8 leak twins (5 exits); X11 cases plus red twin (correction
    for the design: the red breaks deepen-only, it is not a leak); X12 red twin
    (needs a DEBUG_MEMGUARD stage); X16 state proof plus hang twin (run alone); X6
    twin; X17 libbsm record pin plus twin.
  - Test-kernel-only mutation switch `debug.rdom.member_mutate` and driver ops 18/19,
    added to the ledger. **Kernel-side edits not syntax-checked.**
  - Left: c17 early-wake paths, the X8 goto and dq-gauge variants, and E2 M3 (kernel).
  - Bazel gap: `2026-12-24-bazel-rdom-followups-test-flags.md`.
  - Design text owed: rdom-e0b-membership.md X11 and X12 notes.
  - Needs code review.

- **KP1 E5-3 fix round done (code only):**
  - Branch tips:
    - `k8s/e5-3-memory` **ad9bae8824b**, with ocijail r31, CRI-O r71, kubelet r40,
      cri-tools r7 and worker tools;
    - `k8s/limits-e2e` **a7d2fbb354e**, rebased onto it. PROFILE=combined wants
      _31/_71/_40; cpu keeps _29/_69/_39. W03 now passes `--require-revision`.
  - H1 fixed: ocijail reads own `mem_oomerr` plus `mem_oomerr_foreign`.
  - H2 fixed: the pod memory limit goes on the pod domain via the infra spec.
  - H3 fixed: independent rollback with retries.
  - M1 fixed: one stats path, no RSS fallback. It also found that the status and
    stats readbacks never ran, because `runtimePath` was empty.
  - M2 and M3 fixed: build-worker.py writes `image-receipt.json` and the verifier
    checks it. As a result, the old lab image fails W03 until it is rebuilt.
  - M4 mostly done: RCTL path removed, kubelet K10/K12, cri-tools OOM sibling.
  - Left, recorded in design §16.2: C13 NRI memory, re-pinning the cri-tools
    builder to r7, burner r4 handshake.
  - `k8s/kp7-fixes` sits on the old E5-3 tip 6972d210b25 and must be rebased onto
    ad9bae8824b before review/merge.
  - Needs code review 2, package builds, and then guests.

## 10. Review fixes, 2026-12-24 (tips after the second review round; code only, nothing compiled or run)

| Item | Branch | Tip | Review state |
|---|---|---|---|
| KB1 | kern/rdom-e4a-1b | 07a0b1ba0a6 | CODE-READY plus lows; reds h1 0c85334d19f, h2 15e079d2320 |
| KB4 | fix/rctl-ancestor-limits | e255278363e | READY plus L1/L3/L5 |
| KB4 | fix/rctl-fractional-cpu | d02b4ae5359 | READY; red/rctl-fractional-cpu 75621b457b3 |
| KB5 | test/sched-s0-r3 | 7c4ddefc0ed | M1 fixed, L1-L3; needs re-check |
| KB6 | test/rdom-followups | 115a67be5c3 | M1 fixed, L4/L5/L8; L7 run notes; needs re-check |
| KP1 | k8s/e5-3-memory | 4f008a4f113 | M-A, M-B fixed; needs re-check |
| KP1 driver | k8s/limits-e2e | 2976c1cd0c4 | L-1, L-2 fixed |
| KP7 | k8s/kp7-fixes | e5b52dd775b | conditions met: paths, rebase, L5 verdict, host tests pass |
| KB2 | knob-batch | (other agent) | READY |

- CRI-O r71 candidate record (source only):
  `/usr/obj/5BSD-e2e-wrk/build/kp7-crio71-record/crio-r71-candidate.json`,
  sha256 083761ec0195edd85a760e507cdcec06e028c40e394e9dbf79aca875e4f9db8b. Any
  later change to sysutils/cri-o or its helpers invalidates it.
- No r31/r71 package exists, so no PORTREVISION bump.

### 10.1 Ports re-checks passed (2026-12-24)

- E5-3 4f008a4f113, the driver 2976c1cd0c4 and kp7 e5b52dd775b are READY at code
  review (re-check sections of `e5-3-review-2.md` and `kp7-fixes-review-1.md`).
- **kp7 host tests rerun on e5b52dd775b: 20/20 exit 0.** Full output in
  `/usr/obj/5BSD-e2e-wrk/build/kp7-hosttests-e5b52dd775b/` (one log per test,
  `summary.txt`, `README` with the arguments; critest taken from the package set's
  cri-tools _6). One skip: test_native_control_package_set's real-receipt case.
  `old-isolated/` keeps my first attempt; its failures were invocation errors, not
  test results.
- PORTREVISION conditions:
  - no r31/r71/r40/r7 build before the content is final;
  - the CRI-O r71 candidate record was made from the rebased kp7 builder
    (e5b52dd775b): sha256 083761ec...;
  - archive index, 2026-12-24: no ocijail _31, CRI-O _71, kubelet _40 or cri-tools
    _7 archive dated 2026-12-23 or later. Searched /usr/obj to depth 7, then
    `/usr/obj/5BSD-e2e-wrk`, `/usr/obj/5BSD-ports*` and `/var/cache/pkg` at full
    depth (builder work dirs nest about 12 levels). So **no bump**: ocijail stays
    r31, CRI-O r71, kubelet r40, cri-tools r7. Not searched: other agents' /tmp
    build dirs.

### 10.2 KP2 (CPU-limits pod): worker image rebuild plan

Scheduled by the coordinator after the p2 merge and a free build slot. Nothing is
started.

Inputs:
- base: the 12-16 candidate `16.snap20261216084634` (source 8c99bb349c7, has E2N
  and E4a-1a, provenance present), with `--base-repository-link candidate-built`.
  `latest-built` now points at the provenance-less 12-23 snapshot, which the worker
  receipt check cannot use. Worker stage
  `/usr/obj/usr/src/build-runs/20261216T063140Z-36375/package-stage/worker`
  (present).
- packages: the CPU set (ocijail _29, CRI-O _69, kubelet _39 + 17 others),
  `/usr/obj/5BSD-e2e-wrk/build/package-set-prepare/` (= `inputs/package-set-result.before-e53.json`).
- tooling: `k8s/limits-e2e` 2976c1cd0c4. Its build-worker.py writes
  `image-receipt.json`, which the new W03 requires. The old 12-17 image and inputs
  cannot pass W03.

**Blocker found 2026-12-24:** the builder VM's base image
`/usr/obj/5BSD-kubernetes-upstream/worker-root-builder-r1/image/guest-nozfs.img`
was deleted by the 12-21 aged-artifact cleanup (row 9 of
`evidence/cleanup-20261221-aged-artifacts.md`). The launcher pins its sha256
04a62d20.... The root tree `image/root-nozfs` (4.2 GB) and `ownership.mtree` are
kept, but the 12-01 stage that `prepare.py` needs is gone.

Steps:
1. Rebuild the builder image as `worker-root-builder-r2` (new dir, no overwrite)
   from `root-nozfs` with makefs/mkimg, as prepare.py lines 62-63 did. First check
   that the mtree covers root-nozfs. If not, write a nozfs mtree from the r1 serial
   and prepare logs, or rebuild the builder root from the 12-16 worker stage with
   prepare.py pointed at it (a small script change, to be reviewed). File assembly
   only, no compile; about 15 min of guest time to verify that it boots and serves
   9P. Record the new sha256 and update the launcher's pin and path.
2. Regenerate `worker-input/{builder,ports}.tar` from `/usr/obj/5BSD-ports-k8se2e`
   at 2976c1cd0c4 (worker-builder-transfer.py, as in launch.sh); keep stage.tar
   (pinned cf2db416...).
3. Move `/usr/obj/5BSD-e2e-wrk/worker` (provenance files only) aside to
   `worker.12-17`. The builder refuses an existing output.
4. Queue the build as one qlib queue, `Q_NAME=k8s-cpu-e2e`: `q_guest` worker-build
   (launch.sh, about 1-3 h, one slot). Then the E5-2 mutation binary
   `ocijail-mut-e5-2` under `q_build` (ocijail _29 with
   `OCIJAIL_TEST_CXXFLAGS=-DOCIJAIL_TEST_SKIP_RDOM_POLICY`, minutes).
5. Read-only gate: `PROFILE=cpu sh run-limits-e2e.sh dry-run` from the k8se2e tree
   must show 0 missing (W03 passes with the receipt; I03 present).
6. Control plane: re-bootstrap `/usr/obj/5BSD-e2e-wrk/cp` at 2 vCPU on a quiet host
   (three 5-minute load samples <= 12), then 4 vCPU.
7. Run: `PROFILE=cpu sh run-limits-e2e.sh run` (two guests through fair-slot;
   evidence under `/usr/obj/5BSD-k8sbase-evidence/e2e-<UTC>/`), then the
   independent evidence check.

### 10.3 KP2 step 1 done (2026-12-24)

- The builder base image was rebuilt as
  `/usr/obj/5BSD-kubernetes-upstream/worker-root-builder-r2/image/guest-nozfs.img`:
  8590030848 bytes, sha256 `d0afaa46d037be6cd3dedee98f03f9744a536302a826627064528f7298e2d39b`.
  - Source: r1's kept `root-nozfs` (r1 root plus `zfs_enable="NO"`). r1's
    `ownership.mtree` matches it entry for entry (65346; only `\040` escapes differ).
  - Built with makefs/mkimg at nice 20, as prepare.py did. No heavy-build lock.
- Boot check passed: qlib queue `k8s-builder-r2`, step `builder-r2-boot`, fair-slot,
  END rc=0. ssh works with the existing keys, the p9fs mount of /usr/obj works, and
  the tools are present. Root is 97% full, as in r1; the build uses the work disk.
  Details in the r2 README and `boot-check/checks.txt`.
- Launcher updated: `/usr/obj/5BSD-e2e-wrk/worker-build/launch.sh` and `vm.sh` now
  name the r2 image and hash; old copies are `*.r1`. **Do not delete
  worker-root-builder-r2** (README says so).
- Steps 2-7 wait for the p2 merge and a slot. Note: launch.sh and vm.sh still take
  TOOLS and stage-transfer from `/usr/obj/5BSD-ports-e5lab`. Step 2 must regenerate
  builder.tar and ports.tar from the k8se2e tree (2976c1cd0c4) and update
  `INPUTS_PIN` in vm.sh accordingly.

