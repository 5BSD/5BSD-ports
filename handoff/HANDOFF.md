# Handoff to the ports machine (2026-12-24)

From 2026-12-24 a second machine owns the 5BSD ports work: **Kubernetes,
Envoy (with Envoy Gateway, Agent Router and the rate-limit service),
OpenStack and SPIRE**. The first machine (the "kernel machine") keeps the
kernel and Capslock work and the src integration batches (`int/<date>-pN`).

Both repositories, `github.com/5BSD/5BSD-ports` and `github.com/5BSD/5BSD`,
are **public**. This directory therefore leaves out descriptions of unfixed
security defects. The kernel machine keeps the full records and answers
questions through `REQUESTS.md`.

Files here:
- `HANDOFF.md` (this file), `REQUESTS.md` (kernel requests from the ports
  machine), `AGENTS-excerpt.md` (build location, ports and process rules).
- `status/`: the port status and handoff files from the kernel machine's
  Desktop. `5BSD-Kubernetes-status-2026-12-23.md` is the current Kubernetes
  record (a few kernel details omitted). The OpenStack status is an excerpt
  (its first 120 lines; the full 327 KB chronology stays on the kernel
  machine). The 1.7 MB `5BSD-Kubernetes-Handoff.md` (the older Claude/Codex
  lane log) is **not** copied: it is too large to vet for unfixed defects;
  ask for passages through REQUESTS.md.
- `designs/`, `reviews/`: the designs and reviews the ports cite, plus
  `process.md` and `implementer-checklist.md`.

The copied documents name many older branches (k8s/e5-lab, www/envoy-current,
review/*, wip/* ...). Those names exist only locally on the kernel machine;
on GitHub their commits are reachable from the five line branches or from the
archive tag below. Paths like `/usr/obj/...` and `/home/koryheard/...` are on
the kernel machine.

## 0. What is on GitHub

### 5BSD/5BSD-ports: one branch per port line

| Branch | Tip | Made from |
|---|---|---|
| `k8s/main` | 230308f1cfa | merge of `k8s/limits-e2e` 2976c1cd0c4 and `k8s/kp7-fixes` e5b52dd775b (both on `k8s/e5-3-memory` 4f008a4f113, which contains `k8s/e5-lab` and every earlier E5 slice). The 20 OpenStack commits of `k8s/worker-builders` are **not** here; they are in `openstack/main`. |
| `envoy/main` | 451e3bb7af1 | `www/envoy-current` 50f7dbea6d2 plus the two net/envoy-ratelimit commits cherry-picked from the gateway line (56ba30955de "new port", a797e80b47f "log listeners after binding"; each message names its original) |
| `gateway/main` | abcb1b4f1e1 | `net/envoy-gateway` as is: net/envoy-gateway, net/agent-router, and the original net/envoy-ratelimit commits |
| `openstack/main` | 373c1b95ffa | **head is uncommitted state:** this tip is the 2026-12-24 capture of the uncommitted files in the OpenStack worktree (the networking-5bsd ML2 driver/agent and its tests, 36 files, unreviewed) on top of `openstack/finish` 82a3e9430cf (69 reviewed-path commits, which contain `k8s/worker-builders`) |
| `spire/main` | 19b05e083c6 | `security/spire-r1`; `security/spire-parity` (13fcbbe3c7e) is already in it and in ports main |
| `handoff/second-machine` | (this commit) | this directory, on origin/main af3bf9827d3 |

The other ports branches were checked: the 5bsd/* branches (podman-5.8.8,
qemu-ocijail, otel-uid, fuse-client-fixes, i915-shmem-ownership,
kubectl-portability-rev5, kubernetes-integration, glib-python-split,
openbsd-pf-consumers) and fix/kube-proxy-pf-missing-anchor are already
ancestors of ports main, so there was nothing to fold and no `ports/misc`
branch is needed.

**Tag `archive/portswork-2026-12-24`** (annotated) points at a commit whose
tree is origin/main's and whose 51 parents are every remaining tip, so all of
it stays reachable from one ref:
- 29 `review/*` branches from the old per-review clones (CNI, CSI, CRI-O and
  ocijail reviews, Nov to Dec 5; two share one tip);
- 22 `wip/*-2026-12-24` captures of uncommitted state (unreviewed): the e5int
  and k8s-integration-r1/r2 worktrees (triaged; the missing r2 work is
  committed on the k8s line) and 19 old CNI/CRI-O composite clones;
- `backup/k8s-e5-2-before-core-rewrite`.
The tag message lists each with its tip, and also every branch that needed no
parent because origin/main or a line already contains it (clone/*, work/*,
integration/*, sync/freebsd-ports-2026-11, the old k8s slice branches, ...).

### 5BSD/5BSD: one kernel snapshot to build against

**Branch `ports-kernel/2026-12-24`** b608baf1a75: int/2026-12-24-p5
56e0a7bcc0d (p4 plus the next batch; contains NS0/NS1 with pins, the
linux-eth-unr fix, rdom E0a-E4a-split, the getrlimit k8s fix) with these
merged in order:
1. `fix/vm-provider-knob-batch` 47ac70b0d5b (KB2)
2. `fix/rctl-fractional-cpu` d02b4ae5359 (contains `fix/rctl-ancestor-limits`; KB4)
3. `test/sched-s0-r3` 7c4ddefc0ed (KB5)
4. `kern/rdom-e4a-1b` 07a0b1ba0a6 (KB1)
5. `test/rdom-followups` 115a67be5c3 (KB6). Conflict in
   sys/conf/test-options (the RDOM_FAULT_INJECTION sysctl list): resolved as
   the union of both lists.
6. `fix/ns1-11-raw-socket-pin` b8de8dbe134 (with the p4 NS pin fixes)
7. `kern/capprotect-cp1` f9a92705ebd. Conflicts: UPDATING (both 20261224
   entries kept), lib/libsys/ifnet.2 (`.Dd December 24, 2026`),
   tests/sys/net/ifdesc/Makefile (both the rtsold and the CP1 test kept).
8. `openstack/fabric-provider` 90639ab3d1a (committed part only).

**Not compiled or run** at this tip; p5 itself had a compile build. Build it
before relying on it, and report a break through REQUESTS.md.

**This machine still owns those kernel branches** and lands them on `dev`
through its integration batches. `ports-kernel/2026-12-24` is a snapshot to
build and test the ports against, **not a merge target**: never merge it into
dev or base work on it. Ask for a newer snapshot in REQUESTS.md.

**Tag `archive/ports-kernel-2026-12-24`** (annotated, commit tree = origin/dev's)
keeps the rest reachable: the reds (`red/rdom-e4a-1b-h1`, `-h2`,
`red/rctl-fractional-cpu`, `red/netstack-ns1`, `red/ns1-close-keeps-stack`,
`red/ns1-no-ancestry`, `red/ns1-sysctl-global`, `red/capprotect-cp1`),
`kern/rdom-e4a` (superseded by the e4a-split merge), `fix/ufs-resume-k8s` and
`fix/k8s-bridge-local-output` (triaged in KB4), `openstack/fsb-test-followups`
(superseded by sb/fsb on dev), the uncommitted fabric-provider worktree state
(`wip/5BSD-openstack-fabric-2026-12-24`, unreviewed), and two unreviewed k8s
ifclaim kernel commits from a clone (735f25e3dde, fc2979bdd58).

## 1. Coordination rules

1. **The ports machine owns the five line branches** above and any branches
   it makes from them. The kernel machine will not commit to them.
2. **Kernel changes stay with the kernel machine** (rdom, rctl, netstack, CP1,
   fabric provider, SPIRE base slices). The ports machine asks for kernel work
   by adding an entry to `REQUESTS.md` on `handoff/second-machine` and never
   merges into src `dev` itself.
3. **Ports `main`** moves only by a reviewed merge (code review, then guest
   evidence, then an evidence check), from an isolated worktree, never from a
   shared checkout. No force-push, no history rewrite.
4. **Process** (`process.md`, `implementer-checklist.md`): code review before
   guest evidence; evidence once on reviewed code; red runs for each new pin;
   branch-vs-control pairs; the reviewer's evidence check. A timeout under
   build-level host load is rerun once alone at low load before it counts.
5. Tests only in guests, never on a host. Never install packages, upgrade or
   reboot without the owner. No `git stash`. Commit trailer
   `Co-Authored-By: Claude <noreply@anthropic.com>` only.
6. Never replace a 5BSD-built port with a FreeBSD package (ocijail, cri-o,
   kubelet, kube-proxy, cni plugins, OpenBSD PF CNI, podman, openjdk21,
   bazel9).

## 2. Owner answers of 2026-12-24

The owner answered "Yes to all" to the one-pass question list of 2026-12-23:
every recommendation is decided. The ones for these ports:

Kubernetes:
1. Memory flip: amd64 only; arm64 keeps `RDOM_CAP_MEMORY` unadvertised until
   arm64 hardware runs the tests.
2. Run the CPU-only limits pod first (KP2); the S1 gate is removed from the
   k8s driver.
3. Worker bases: KP2 on the 12-16 candidate `16.snap20261216084634`; KP5 on
   the publication world built after the p4/p5 integration merges (no
   separate k8s base build).
4. Merge and push the k8s ports line to ports main after KP2 passes and KP1/KP3
   are reviewed.
5. Accept the 12 cached dependency archives in the worker package set;
   record the cri-o r53 stats/metrics gap as known; delete superseded images,
   keep logs and manifests.
6. PodLevelResources enabled on the lab kubelet only, recorded as a lab
   setting.
7. Drop the if_bridge local-output filter (fix/ufs-resume-k8s).
8. Park the SysV IPC domain prototype, delete after its backup.
9. `sendfile(2)` at a refused page (rdom E4a-1b): **ENOSPC**
   (`SENDFILE_NOPAGE_ERROR` in kern_sendfile.c; kernel machine).

SPIRE:
- Q-S1: yes, fix SwitchBoard's abort on an invalid exec-only Apps entry, right
  after sb/fsb (now merged to dev), then the SPIRE exec-only registration
  slice. Base half: kernel machine.
- Q-S2: yes, `LOCAL_PEERTOKEN` alone, written fresh from the design. Kernel
  machine.
- Q-S3: yes, daemon(8) `--protect`, design first, after CP1. Kernel machine.
- Q-S4: defer the TPM attestor; say "unsupported" in README.
- Q-S5: no ports-wide Go x/sys Getgroups patch; fix per port.

Envoy stack:
- Q-E1..Q-E3: confirmed as implemented (MAINTAINER kory@5bsd.org; loopback
  host-mode listeners; the controller exits non-zero when the managed
  rate-limit child fails).
- Q-E4: Agent Router token budgets gate net/agent-router only.
- Q-E6: bazel 9.3.3 only inside the jail (clean) build, not on the host.
- Q-E7: keep the prebuilt Go SDK for now.
- Q4: do not host the 40 GitHub archive files now.
- Q-E8 (rate-limit stop grace) was not in the owner list; the recommendation
  in the SPIRE/gateways status (half of rcshutdown_timeout) stands as the
  default proposal.
- The Envoy 12 h clean build **waits for bhyve**. On AMD Zen 4+ hosts every
  bhyve guest panics at boot in the guest's hwpmc until the stages carry
  `fix/hwpmc-amd-v2-bhyve` (src, kernel machine; reviewed READY). On an
  Intel host bhyve guests are fine.

OpenStack:
- Remove the old OpenStack drafts from the kernel machine's /usr/src after the
  NS0/NS1 and fabric merges (kernel machine).
- py-networkx optional dependencies stay off for Glance.

Other decisions that bind these ports: Q-E5 resolved as "bhyve"; installer
media unsigned; FreeBSD upstream sync and the security-advisory picks are held
by the owner.

## 3. Kubernetes (`k8s/main`)

Record: `status/5BSD-Kubernetes-status-2026-12-23.md` (sections 4, 9, 10);
design `designs/kubernetes-e5-runtime-enforcement.md`, plan
`designs/kubernetes-enforcement-plan-2026-12-05.md`, runbook
`designs/k8s-limits-pod-e2e-runbook.md`.

Works: a 5BSD worker joins a kubeadm v1.36 Linux control plane and runs pods
without limits, incl. ClusterIP Services, pod-to-Service and DNS. No pod with
limits has run yet.

`k8s/main` holds: E5-0..E5-2 CPU line (reviewed, packaged as ocijail _29,
cri-o _69, kubelet _39); E5-3 memory runtime (ocijail r31, CRI-O r71,
kubelet r40, cri-tools r7, worker tools; READY at code review re-check); the
e2e driver with `PROFILE=cpu` and `combined` (READY); KP7 issue triage and the
missing k8s-integration-r2 work (READY, host tests 20/20). The merge of the
driver and KP7 halves was clean but has had no review or run as a merge.

Kernel side, in `ports-kernel/2026-12-24`: KB1 `kern/rdom-e4a-1b`
(CODE-READY), KB2 knob batch (READY), KB4 rctl picks (READY), KB5/KB6 tests
(need re-check). They land on dev in p5 or later.

Next, in order:
1. KP2, the CPU-only limits pod (status §10.2-10.3): the builder base image
   `worker-root-builder-r2` is rebuilt and boot-checked on the kernel machine;
   steps 2-7 remain (regenerate builder/ports tars from the driver tree,
   move the old worker dir aside, build the worker image in a guest, build
   `ocijail-mut-e5-2`, dry-run must show 0 missing, re-bootstrap the control
   plane on a quiet host, `PROFILE=cpu sh run-limits-e2e.sh run`, evidence
   check). The lab artifacts (control-plane disk, package sets, worker stage)
   are on the kernel machine under `/usr/obj/5BSD-e2e-wrk`: rebuild them on the
   ports machine or ask for a copy in REQUESTS.md.
2. KP4: merge `k8s/main` to ports main from a clean worktree after KP2
   passes; rerun the package-set check; push (owner answer 4).
3. KP5: combined CPU+memory pod once KB1 and the memory flip (KB3, kernel,
   amd64 only) are on the publication base.
4. KP6: E5-5 worker config, docs, mixed-worker run, critest.
- PORTREVISION: no bump until content is final (ocijail r31, CRI-O r71,
  kubelet r40, cri-tools r7; no archives of those revisions exist).

## 4. Envoy (`envoy/main`) and the gateways (`gateway/main`)

Records: `status/5BSD-SPIRE-and-gateways-status-2026-12-23.md` §2-4 and §7,
`status/5BSD-Envoy-ports-handoff-2026-12-22.md`,
`status/5BSD-Envoy-port-status-2026-12-20.md`; reviews
`reviews/envoy-ports-review-1.md`, `-review-2-www-envoy.md`,
`-review-2-net-ports.md`, checklist and completion audit.

- `envoy/main`: www/envoy 1.40.2 (Bazel 9), review 2 NOT READY on N1 (lock and
  closure made with host bazel9 9.3.1; the tree has 9.3.3) and N2 (a host
  build is a rehearsal only); plus net/envoy-ratelimit 1.4.1 (two commits
  cherry-picked from the gateway line).
- `gateway/main`: net/envoy-gateway 1.10.1 and net/agent-router 1.3.0 (and the
  original ratelimit commits). CODE-READY at review 2; review-2 lows done
  (EV-NL), needs a diff re-check.
- Combining them (EV-M9) conflicts textually in UIDs and GIDs (envoy 414,
  agent_router 415) and in net/Makefile (the ratelimit SUBDIR line now on
  both sides); the ratelimit files themselves merge cleanly (identical).

Next (slices EV-* in the gateways status §3.1):
1. EV-BZ: build devel/bazel9 9.3.3 from the tree, rerun the offline fetch with
   it; if it passes set `>=9.3.3`, else regenerate the lock and distfiles.
   Reviewer re-checks the diff.
2. EV-G1: Gateway/Agent/ratelimit packages from the committed fix round.
3. EV-B1: Envoy from-scratch build, empty cache, no network, clean root with
   only this tree's packages, in a **bhyve guest** (Intel host, or AMD once
   the stages carry fix/hwpmc-amd-v2-bhyve). About 12 h at all CPUs.
4. EV-M9: combine `envoy/main` and `gateway/main` (conflicts above), rebuild
   the Go packages.
5. EV-E evidence once (ratelimit lifecycle and certgen pairs green/red, rc
   runtime incl. shutdown with the child running, Gateway RLS through Redis,
   watchdog capture, PGV pin, Agent Router token budgets as its gate), then
   EV-C evidence check and merge to ports main.

## 5. OpenStack (`openstack/main`)

Records: `status/5BSD-OpenStack-port-status-2026-12-20-excerpt.md`,
`designs/openstack-port-handoff-2026-12-22.md`, design
`designs/network-stacks-and-broker.md` rev 1.3a (READY), fabric contracts in
`designs/openstack-fabric-*.md`.

`openstack/main`: Keystone, Placement, Glance, neutron-server (API only) and
the Nova control plane qualified in guests; libvirt 12.9.0 with bhyve;
nova-compute partial (TCG cannot load vmm.ko). **The tip commit is the
captured uncommitted networking-5bsd ML2 driver/agent work** (unreviewed,
not built as a package); review it or split it before building on it. The
branch is based on an older ports main and needs a rebase onto current main
before a merge.

Kernel/base side (kernel machine; in `ports-kernel/2026-12-24` where
committed): NS0/NS1 and pins, the eth-unr fix, CP1, the
`openstack/fabric-provider` BSDNetwork broker (its large uncommitted part is
only in the src archive tag). The broker/VIF base slices (NS2..NS6, NB0-NB2,
SB1, BV1) stay on the kernel machine.

Next on the ports side: OS1-OS3 (ML2 mechanism driver and agent, `bsd_tap` VIF
type and os-vif plugin, Nova wait on Neutron's plug event, libvirt handing the
tap descriptor to bhyve), config drive v1, the rebase. VM boot and live
migration need physical VT-x/AMD-V hosts (owner Q11): QEMU TCG cannot run
bhyve. No root process except libvirtd (C2).

## 6. SPIRE (`spire/main`)

Records: `status/5BSD-SPIRE-and-gateways-status-2026-12-23.md` §1, §3.2,
§6-7; reviews `reviews/spire-port-review-1.md` (READY, 13 lows),
`reviews/spire-port-native-security-review.md`.

Ports main already has security/spire level 1 (upstream-on-Linux parity plus
hardening R1-R5; guest SP-G4 51/51 VM_CLEAN). `spire/main` adds the review-1
lows (README, L9 logging, locked-state checks; compiled). Next: package
build, SP-G5 guest run, diff review, merge. Then SP-SB1 (register
spire-server/agent as exec-only applications) after the base fix SP-B1
(kernel machine, Q-S1); SP-B4 `LOCAL_PEERTOKEN` (kernel machine, Q-S2), then
the port compares uniqueid/execgen against it; SP-B2 daemon `--protect` after
CP1 (kernel machine, Q-S3). TPM attestor deferred (Q-S4).

## 7. Build and test procedure

- Ports tree: clone `5BSD/5BSD-ports`, work in per-branch worktrees, and point
  builds at it with `PORTSDIR=<checkout>` (the kernel machine uses
  `/usr/obj/5BSD-ports`). Keep build output, WRKDIRPREFIX and packages under
  `/usr/obj`, never under a home directory.
- Package builds: the earlier sessions built with host `make package` using a
  private `WRKDIRPREFIX` (no poudriere on the kernel machine; poudriere is fine
  if set up, with the same 5BSD-built dependencies). Heavy builds (Envoy,
  bazel9, worker images) run one at a time under a host-wide build lock; use
  all CPUs.
- Kernel and world for guests: build `ports-kernel/2026-12-24` from 5BSD/5BSD
  (GENERIC and GENERIC-TEST, -Werror), or use a publication requested from the
  kernel machine.
- Guest runs use the `vm-provider.sh` harness (src
  `tools/build/fuchsia/vm-provider.sh`), plane on (the real host
  configuration), QEMU by default, `VM_BACKEND=bhyve` once the stage kernel has
  the hwpmc fix (or on Intel).
- Evidence names a commit: reviews and runs cite the branch tip they used.
- Report only the checks actually run; package signing is not verified boot
  and not protection against a compromised root.

## 8. What the kernel machine still does for these ports

- Lands KB1/KB2/KB4-KB6, NS0/NS1, CP1, the fabric provider and the SPIRE base
  slices through its integration batches, and reports the dev merge hashes in
  `REQUESTS.md` under each request; publishes newer `ports-kernel/*`
  snapshots on request.
- Builds the publication worlds the worker images use (owner answer 3).
- Answers record questions (issue files, the full status chronologies).
