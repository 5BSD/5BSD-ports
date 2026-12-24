# Handoff to the ports machine (2026-12-24)

From 2026-12-24 a second machine owns the 5BSD ports work: **Kubernetes,
Envoy (with Envoy Gateway, Agent Router and the rate-limit service),
OpenStack and SPIRE**. The first machine (the "kernel machine") keeps the
kernel and Capslock work and the src integration batches (`int/<date>-pN`).

Everything named here is a branch on `github.com/5BSD/5BSD-ports` or
`github.com/5BSD/5BSD`. Both repositories are **public**: this directory leaves
out descriptions of unfixed security defects. The kernel machine keeps the
full records (`~/5bsd-issues`, full status files) and answers questions
through `REQUESTS.md`.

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

Paths like `/usr/obj/...`, `/home/koryheard/...` and `~/5bsd-designs/...` in
the copied documents are on the kernel machine.

## 1. Coordination rules

1. **The ports machine owns the ports branches** listed below. The kernel
   machine will not commit to them.
2. **Kernel changes stay with the kernel machine.** The rdom, rctl, netstack
   (NS0/NS1), CP1 and OpenStack fabric-provider branches on 5BSD/5BSD land on
   `dev` only through the kernel machine's integration batches. The ports
   machine requests kernel work by adding an entry to `REQUESTS.md` on this
   branch (`handoff/second-machine`) and never merges into src `dev` itself.
3. **Ports `main`** is moved only by a reviewed merge (code review, then guest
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

## 3. Kubernetes

Record: `status/5BSD-Kubernetes-status-2026-12-23.md` (sections 4, 9, 10);
design `designs/kubernetes-e5-runtime-enforcement.md`, plan
`designs/kubernetes-enforcement-plan-2026-12-05.md`, runbook
`designs/k8s-limits-pod-e2e-runbook.md`.

Works: a 5BSD worker joins a kubeadm v1.36 Linux control plane and runs pods
without limits, incl. ClusterIP Services, pod-to-Service and DNS. No pod with
limits has run yet.

Ports branches (tips 2026-12-24):

| Branch | Tip | State |
|---|---|---|
| `k8s/e5-lab` | e357683704e | E5-0..E5-2 CPU line (36 commits over main), reviewed, packaged (ocijail _29, cri-o _69, kubelet _39) |
| `k8s/e5-3-memory` | 4f008a4f113 | E5-3 memory runtime (ocijail r31, CRI-O r71, kubelet r40, cri-tools r7, worker tools); READY at code review re-check |
| `k8s/limits-e2e` | 2976c1cd0c4 | the e2e driver under version control, `PROFILE=cpu` and `combined`; READY |
| `k8s/kp7-fixes` | e5b52dd775b | KP7 issue triage + missing r2 work (control-plane image builders etc.), rebased on E5-3; READY, host tests 20/20 |
| `k8s/e5-0`, `k8s/e5-1`, `k8s/e5-2`, `k8s/e5-2-sandbox-order`, `k8s/e5-integration`, `k8s/burner`, `k8s/burner-e5int`, `k8s/e2e-builder-fixes` | see `git branch -v` | slice branches folded into e5-lab |
| `k8s/worker-builders` | dd7fb08aaf3 | **naming hazard**: also carries 20 OpenStack commits; the k8s builder part is on main. Do not merge it as "k8s" |
| `wip/5BSD-ports-e5int-2026-12-24` | 3f17e307e77 | uncommitted burner change (superseded by e5lab) |
| `wip/5BSD-ports-k8s-integration-r1-2026-12-24`, `wip/5BSD-ports-k8s-integration-r2-2026-12-24` | see record | uncommitted state of the old integration worktrees (triaged in `reviews/k8s-integration-worktrees-triage-2026-12-23.md`; missing r2 work is on kp7) |
| `review/*`, `clone/k8s-*`, `work/*`, `5bsd/kubernetes-integration`, `5bsd/kubectl-portability-rev5`, `integration/runtime-pid-boundaries`, `fix/kube-proxy-pf-missing-anchor` | | older lanes (Nov-Dec 5), kept for history; most content is on main or e5-lab |
| `wip/k8s-*-2026-12-24` | | uncommitted state of the old per-review clones under the kernel machine's home (CNI/CRI-O composites); history only |

Kernel branches it depends on (5BSD/5BSD, owned by the kernel machine):

| Branch | Tip | State |
|---|---|---|
| `kern/rdom-e4a-1b` (KB1) | 07a0b1ba0a6 | E4a-1b tmpfs/shm/SysV memory owners; CODE-READY; reds `red/rdom-e4a-1b-h1` 0c85334d19f, `-h2` 15e079d2320; goes into p5 |
| `fix/vm-provider-knob-batch` (KB2) | 47ac70b0d5b | harness; READY |
| `fix/rctl-ancestor-limits`, `fix/rctl-fractional-cpu` (KB4) | e255278363e, d02b4ae5359 | READY; red `red/rctl-fractional-cpu` 75621b457b3 |
| `test/sched-s0-r3` (KB5), `test/rdom-followups` (KB6) | 7c4ddefc0ed, 115a67be5c3 | need re-check |
| `kern/rdom-e0a` .. `kern/rdom-e4a-split` | | merged earlier slices, for reference |
| `fix/ufs-resume-k8s`, `fix/k8s-bridge-local-output` | 8782975c827, 1e206f444b5 | old; triaged in KB4 (bridge filter dropped, owner 7) |

Next, in order:
1. KP2, the CPU-only limits pod (status §10.2-10.3): the builder base image
   `worker-root-builder-r2` is rebuilt and boot-checked on the kernel machine;
   steps 2-7 remain (regenerate builder/ports tars from `k8s/limits-e2e`,
   move the old worker dir aside, build the worker image in a guest, build
   `ocijail-mut-e5-2`, dry-run must show 0 missing, re-bootstrap the control
   plane on a quiet host, `PROFILE=cpu sh run-limits-e2e.sh run`, evidence
   check). The lab artifacts (control-plane disk, package sets, worker stage)
   are on the kernel machine under `/usr/obj/5BSD-e2e-wrk`: either rebuild
   them on the ports machine or ask for a copy in REQUESTS.md.
2. KP4: merge the k8s line (e5-lab + E5-3 + limits-e2e + kp7) to ports main
   from a clean worktree after KP2 passes; rerun the package-set check; push
   (owner answer 4).
3. KP5: combined CPU+memory pod once KB1 and the memory flip (KB3, kernel,
   amd64 only) are on the publication base.
4. KP6: E5-5 worker config, docs, mixed-worker run, critest.
- PORTREVISION: no bump until content is final (ocijail r31, CRI-O r71,
  kubelet r40, cri-tools r7; no archives of those revisions exist).

## 4. Envoy, Envoy Gateway, Agent Router, rate limit

Records: `status/5BSD-SPIRE-and-gateways-status-2026-12-23.md` §2-4 and §7,
`status/5BSD-Envoy-ports-handoff-2026-12-22.md`,
`status/5BSD-Envoy-port-status-2026-12-20.md`; reviews
`reviews/envoy-ports-review-1.md`, `-review-2-www-envoy.md`,
`-review-2-net-ports.md`, checklist and completion audit.

| Branch | Tip | State |
|---|---|---|
| `www/envoy-current` | 50f7dbea6d2 | www/envoy 1.40.2 (Bazel 9); review 2 NOT READY on N1 (lock and closure made with host bazel9 9.3.1; tree has 9.3.3) and N2 (host build is a rehearsal only) |
| `net/envoy-gateway` | abcb1b4f1e1 | net/envoy-ratelimit 1.4.1, net/envoy-gateway 1.10.1, net/agent-router 1.3.0; CODE-READY at review 2, review-2 lows done (EV-NL), needs a diff re-check |

Next (slices EV-* in the gateways status §3.1):
1. EV-BZ: build devel/bazel9 9.3.3 from the tree, rerun the offline fetch with
   it; if it passes set `>=9.3.3`, else regenerate the lock and distfiles.
   Reviewer re-checks the diff.
2. EV-G1: Gateway/Agent/ratelimit packages from the committed fix round.
3. EV-B1: Envoy from-scratch build, empty cache, no network, clean root
   with only this tree's packages: in a **bhyve guest** (Intel host, or AMD
   once the stages carry fix/hwpmc-amd-v2-bhyve). About 12 h at all CPUs.
4. EV-M9: merge `www/envoy-current` first, rebase `net/envoy-gateway` on it
   (UIDs/GIDs 414 then 415 conflict textually), rebuild the Go packages.
5. EV-E evidence once (ratelimit lifecycle and certgen pairs green/red, rc
   runtime incl. shutdown with the child running, Gateway RLS through Redis,
   watchdog capture, PGV pin, Agent Router token budgets as its gate), then
   EV-C evidence check and merge to ports main.

## 5. OpenStack

Records: `status/5BSD-OpenStack-port-status-2026-12-20-excerpt.md`,
`designs/openstack-port-handoff-2026-12-22.md`, design
`designs/network-stacks-and-broker.md` rev 1.3a (READY), fabric contracts in
`designs/openstack-fabric-*.md`.

Ports:

| Branch | Tip | State |
|---|---|---|
| `openstack/finish` | 82a3e9430cf | 69 commits over the old main: Keystone, Placement, Glance, neutron-server (API only), Nova control plane qualified in guests; libvirt 12.9.0 with bhyve; nova-compute partial (TCG cannot load vmm.ko) |
| `wip/5BSD-ports-openstack-2026-12-24` | see record | uncommitted networking-5bsd ML2 driver/agent and tests from the worktree |
| `k8s/worker-builders` | dd7fb08aaf3 | also holds 20 OpenStack commits (also on openstack/finish) |

Kernel/base branches (5BSD/5BSD, kernel machine): `test/netstack-ns0`
5266e55d2f0, `fix/linux-eth-unr-vnet-order` d0cfe2dfd7c, `kern/netstack-ns1`
3676d995d8c with pins `test/netstack-ns1-pins` 74978bc5497 and
`fix/ns1-11-raw-socket-pin` b8de8dbe134, reds `red/netstack-ns1` be6bb1a27ac,
`red/ns1-*`; all CODE-READY and inside int/2026-12-23-p4 (evidence running).
`kern/capprotect-cp1` f9a92705ebd (red `red/capprotect-cp1` bd3e7f5ff9d) READY
for the next batch. `openstack/fabric-provider` 90639ab3d1a is the isolated
BSDNetwork broker provider (much uncommitted work, saved locally on the kernel
machine; the broker is base code and stays there). `openstack/fsb-test-followups`
47ad6f51863.

Next: the broker/VIF path is base work (kernel machine, NS2..NS6, NB0-NB2,
SB1, BV1); the ports side is OS1-OS3 (ML2 mechanism driver and agent,
`bsd_tap` VIF type and os-vif plugin, Nova wait on Neutron's plug event,
libvirt handing the tap descriptor to bhyve), config drive v1, and the
rebase of `openstack/finish` onto current main. VM boot and live migration
need physical VT-x/AMD-V hosts (owner Q11): QEMU TCG cannot run bhyve.
No root process except libvirtd (C2).

## 6. SPIRE

Records: `status/5BSD-SPIRE-and-gateways-status-2026-12-23.md` §1, §3.2,
§6-7; reviews `reviews/spire-port-review-1.md` (READY, 13 lows),
`reviews/spire-port-native-security-review.md`.

| Branch | Tip | State |
|---|---|---|
| main | (13fcbbe3c7e and 53c964413a9 on main) | security/spire level 1 (upstream-on-Linux parity plus hardening R1-R5), guest SP-G4 51/51 VM_CLEAN |
| `security/spire-r1` | 19b05e083c6 | review-1 lows (README, L9 logging, locked-state checks); compiled; next: package build, SP-G5 guest run, diff review, merge |
| `security/spire-parity` | 13fcbbe3c7e | = main's port commit; history |

Next: SP-R1 (above). Then SP-SB1 (register spire-server/agent as exec-only
applications) after the base fix SP-B1 (kernel machine, Q-S1); SP-B4
`LOCAL_PEERTOKEN` (kernel machine, Q-S2) then the port compares
uniqueid/execgen against it; SP-B2 daemon `--protect` after CP1 (kernel
machine, Q-S3). TPM attestor deferred (Q-S4).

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
- Base for guests: a 5BSD publication from `/usr/obj/usr/src/repo` (or a copy
  requested from the kernel machine). Guest runs use the kernel machine's
  `vm-provider.sh` harness (src `tools/build/fuchsia/vm-provider.sh`), plane on
  (`capability_plane` enabled, the real host configuration), QEMU by default,
  `VM_BACKEND=bhyve` once the stage kernel has the hwpmc fix (or on Intel).
- Evidence names a commit: reviews and runs cite the branch tip they used.
- Report only the checks actually run; package signing is not verified boot
  and not protection against a compromised root.

## 8. What the kernel machine still does for these ports

- Lands KB1/KB2/KB4-KB6, NS0/NS1, CP1, fabric provider and the SPIRE base
  slices through its integration batches, and reports the dev merge hashes in
  `REQUESTS.md` under each request.
- Builds the publication worlds the worker images use (owner answer 3).
- Answers record questions (issue files, the full status chronologies).
