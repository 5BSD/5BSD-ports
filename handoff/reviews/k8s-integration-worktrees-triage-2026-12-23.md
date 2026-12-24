# k8s-integration-r1/r2 ports worktrees: triage (2026-12-23, KP7)

Scope: the uncommitted content of `/usr/obj/5BSD-ports-k8s-integration-r1`
(detached 9d796068897, 48 status entries = 236 files, 2026-11-27) and
`/usr/obj/5BSD-ports-k8s-integration-r2` (branch 5bsd/kubernetes-integration
de93e71322f, 184 status entries = 211 files, 2026-11-30..12-04). Saved copies:
`/usr/obj/5BSD-drafts-backup-2026-12-23/ports-worktrees/`. Neither worktree
was changed, reset or deleted. Both heads are ancestors of ports origin/main.

Method: every dirty file was hashed and compared by content with the same
path on origin/main (af3bf9827d3) and k8s/e5-3-memory (6972d210b25), and with
every earlier version of that path in their history. Files with no match were
compared by line coverage against every file under Tools/5bsd-cloud, sysutils
and net/containernetworking-plugins (to find renamed patches), and modified
tracked files by applying their working diff to the e5 file (present /
applies cleanly = missing / conflict). Real missing work was then read.

Result: r1 has nothing missing. r2 has eight pieces of missing work that are
now committed on ports branch `k8s/kp7-fixes` (worktree
`/usr/obj/5BSD-ports-kp7`, base k8s/e5-3-memory, tip 60936be3d68), several
pieces deferred with a reason, and the rest is on main, superseded or
obsolete lab tooling.

Rebase note 2026-12-24: k8s/kp7-fixes was rebased onto k8s/e5-3-memory
4f008a4f113 (tip e5b52dd775b). Old -> new hashes: 8d8aaa7fbf5 -> 23a880cbc8a,
e332394af10 -> d48784fb527, f20eb4810bc -> a54367b6a28, 3b053e17b4b ->
8e7154111cd, ee61a1bcbb8 -> d3d62134a05, daa38ded3e1 -> c6910264628,
77a0a0c2d01 -> 157bc5f1e38, b1163138614 -> cdffd8ba1e3, 60936be3d68 ->
cf21066ad2e. Review 1 fixes: a2ed6e67e50 (M1), 396dc5b1dfd (M2),
e5b52dd775b (L2, partly).

## k8s/kp7-fixes commits from r2 (each message states its origin)

| Commit | Content | Checks run |
|---|---|---|
| e332394af10 | Native control-plane image/package builders (build-native-control-image.py, build-native-control-package.py, bootstrap-native-control-image.py, prepare-native-control-packages.py, native_control_install/package_set/plane_provenance.py, 7 tests). Completes run-native-control-image.py (677a3923fe3), which launched images nothing in the tree could build. Byte for byte except one test case that failed on a removed lab artifact now skips only for that cause. | 7 tests + launcher test pass (1 skip) |
| f20eb4810bc | README.cni-bridge-create-lock/-options/-portmap (notes for CNI patches already in the port), README.rctl-jail-spike racctd pcpu precision paragraph | docs |
| 3b053e17b4b | kubelet rotation evidence: exact node certificate subject match (substring match accepted worker-a-evil) | test PASS 7 (real openssl); red: new cases fail on old code |
| ee61a1bcbb8 | check-cri-sandbox-lab: --minimum-storage-reserve-bytes, payload-sized staging reserve, --ssh-key | test-cri-image-budget 12 checks, test-cri-suite-budget 10 checks PASS; both FAIL on the old runner |
| daa38ded3e1 | native lab: offline API certificate check, kubelet --node-ip, .2 reserved | both tests pass; FAIL on old code |
| 77a0a0c2d01 | CRI-O lab deployer: report digests validated and shell-quoted before the root guest script; ocijail runtime checks moved to ocijail_deploy_provenance.py | 3 tests pass; one existing fixture adapted ('fixture' -> real SHA256) |
| b1163138614 | build-native-control-plane.py: virtio-rng device and virtio_random_load | py_compile only |
| 60936be3d68 | README.udp-services: schema-2 worker package provenance gate note (dated sentence adapted) | docs |

Nothing here needs a package build. None was run in a guest.

## r1 (2026-11-27): nothing missing

| Group | Files | Decision |
|---|---|---|
| sysutils/cri-o, cri-tools, kube-proxy, kubeadm, kubelet, kubectl/files, conmon patch, ocijail patches (untracked) | 186 | Identical on origin/main |
| ocijail Bazel files deleted (MODULE.bazel.lock, patch-.bazelrc, patch-BUILD, ...) | 10 | Also absent on main (same deletion) |
| Older versions of files main later changed (net/containernetworking-plugins/Makefile, conmon/kubectl/ocijail Makefile/distinfo, 26 port files) | 30 | Superseded: each blob is an earlier version in main's history |
| cri-o patch-server_container_rss_freebsd(.go,_test), _security_freebsd(.go,_test), _nri-api, _resource_update_freebsd(.go,_test) | 7 | Superseded: older or interim versions. e5 has the SELinux refusal, the NRI resource validation, and replaces "refuse all memory/quota" with rdom enforcement (E5-1, E5-3) |
| sysutils/Makefile SUBDIR entries | 1 | On main (all k8s ports listed) |
| one untracked file identical on main, differing on e5 | 1 | On main |

## r2 (2026-11-30..12-04)

| Group | Files | Decision |
|---|---|---|
| CNI plugin patches (bridge race/lock/identity/options/l2-up/default-routes, hostlocal, portmap guards, jail single exec, epair/ipam preflight, mac readback, firewall/tuning fail-closed) | 39 | Identical on main; the CNI Makefile is an older version in main's history |
| conmon patch-zzzzz-passthrough-readers, kubelet mount-refs, ocijail user-null(-uid-range), five cri-o patches, files imported on 12-07 (build-conmon-package, conmon runtime helpers and tests, ocijail id-validation/user tests, prepare-worker-package-set, test-worker-package-set), crio_full_source_gate.py, test-crio-full-source-gate.py, ocijail-update-resources-test.cpp | 31 | Identical on main (61e24bcbc7d, bea71d72a31 and earlier) |
| build-kube-proxy-package.py; build-cni-package.py and build-ocijail-package.py | 3 | Change already on e5 (hunk present); the two builders are earlier versions of the files 61e24bcbc7d committed |
| cri-o sandbox-stop-lifecycle, stop-event-spoofed, stats-cache | 3 | Present under other names (`...-lifecycle`, `...-event`, `...-sandbox-cpu-cache`; full line coverage) |
| conmon patch-zzzz-pid-map, patch-zzz-sig-atomic-log | 2 | Superseded: e5 carries the same pid_t format fixes with %jd/intmax_t |
| Port Makefile PORTREVISION bumps (cri-o 52, conmon 14, kubelet 31, ocijail 15, CNI 45) | 5 | Superseded: main is at cri-o 69/70, conmon 17, kubelet 39, ocijail 29/30, CNI 74 |
| Native control-plane builders and tests | 14 | COMMITTED e332394af10 |
| native-worker-address, prepare-native-worker-bootstrap (+tests), build-native-control-plane | 5 | COMMITTED daa38ded3e1, b1163138614 |
| kubelet_client_rotation_evidence (+test) | 2 | COMMITTED 3b053e17b4b |
| check-cri-sandbox-lab, test-cri-image-budget, test-cri-suite-budget | 3 | COMMITTED ee61a1bcbb8 |
| deploy-crio-package-lab, ocijail_deploy_provenance (+test), test-crio-package-provenance | 4 | COMMITTED 77a0a0c2d01 |
| README.cni-*, README.rctl-jail-spike, README.udp-services | 5 | COMMITTED f20eb4810bc, 60936be3d68 |
| cri-o `...-cni-generation-fexec-disabled` (1.8k lines: descriptor-pinned CNI launcher, generation-intent restore, vendored ocicni changes) and the Makefile post-build/post-install for libexec/crio/cni-fexec | 2 | MISSING, DEFERRED: experimental, "disabled in all shipped configurations"; not in the k8s v1 plan; needs a design review, a CRI-O package build and a guest. Preserved in the backup diff/tar |
| cri-o `...-mount-source-propagation` + README.crio-mount-semantics | 2 | PARTLY ON MAIN: the non-private propagation refusal landed (`...-mount-propagation-guard`, 1335e13fe10). MISSING: refusal of missing or dangling host mount sources (CRI-O otherwise creates them). Deferred to the next CRI-O revision with a package build |
| cri-o `...-container-jail-metrics` (+test), `...-host-metrics`, `...-host-sampler` (+3 test patches), `...-freebsd-network-stop-retry` | 8 | MISSING, DEFERRED to one CRI-O revision with a build and guest: metrics read the container's own jail (relates to issue 2026-11-27-crio-recovered-jail-accounting-identity.md), one shared host-network netstat sampler instead of one subprocess per host-network sandbox under the stats lock, FreeBSD network stop not gated on a Linux netns file. They change CRI-O package inputs, so they cannot ride the pinned E5 package sets |
| run-worker.py snapshot mode, README.worker-snapshot-launch, test-worker-snapshot-mode, test-qemu-fdset-snapshot, test-worker-launch (rng) | 5 | MISSING, DEFERRED until after KP2: opt-in `--snapshot` launch bound to an export receipt, plus a virtio-rng device on every worker. run-worker.py is the launcher of the e2e driver; change it after the first limits run, not before |
| Linux control-plane hardening: linux_control_plane_pins.py, linux-control-plane-acquisition.json, -candidate-files.sha256, capture-linux-control-plane-host-key.py (+test), test-linux-control-plane-pins, edits to prepare-/run-linux-control-plane.py, linux-control-plane-bootstrap.sh, guest-linux-containerd-startup.sh, test-linux-guest-roles.py | 12 | PARTLY SUPERSEDED, rest DEFERRED: main's later lineage (a1b448783cb, a5481e62f55, a612b3178aa, 12-10/11) did --cpus, apt-daily masking, Linux CNI and recovery differently, and the hunks conflict. Not on main: pinned apt snapshot and Kubernetes binary hashes, host-key pinning through the serial console, seed-ISO binding, --memory-mib. They change the prepared fixture format the existing control-plane disk lacks, so they belong in a re-bootstrap follow-up, not before KP2 |
| Linux lab networking: guest-linux-lab-cni, guest-linux-worker-route, guest-align-podcidr, linux-pod-network-smoke, linux-service-network-smoke (+fixtures, real-etcd-inspect.json), test-route-netlink and their tests | 15 | SUPERSEDED by main's 12-10/11 lineage (Linux CNI in the bootstrap, persistent pod routes, join-worker --cp-pod-route, guest-align-matching-podcidr.py). Assessed by function, not line by line |
| connect-registry.py, README.registry-tunnel (+test) | 3 | SUPERSEDED by connect-matching-registry.py and join-worker --loopback-registry |
| README.native-phased-join | 1 | SUPERSEDED by native-pf-phases.py and the PF phase in join-worker |
| guest-stage-private-link.py, source-ip-evidence.py (+tests) | 4 | OBSOLETE lab one-offs of the deleted .56 native-lab guests; kept in the backup |
| qualify-kubectl-rev5/rev6.py, README.kubectl-rev5-qualification (+2 tests), qualify-kubectl-rev4.py PACKAGES-root fix | 5 | SUPERSEDED: sysutils/kubectl is PORTREVISION 8 on main; these qualify revisions 4-6 (see also worktree 5bsd/kubectl-portability-rev5). The rev4 fix (create PACKAGES before `make package`) is a real bug in a historical qualifier |
| storage-recovery-owned/ (19 files), check-storage-recovery.py disable, csi-cross-abi/ (11 files) | 31 | OBSOLETE: pinned to the deleted r16 worker, native control plane and r20 CSI artifacts. successors/storage-recovery-r3 is the maintained storage qualifier (its README keeps the original checker for provenance, so the r2 "disable" is not applied) |
| build-kubelet-package.py + test-kubelet-package.py (Linux-pod OS admission as a required Go gate) | 2 | MISSING, conflicts with the current builder; DEFERRED to the next kubelet build (changes the builder hash and needs a kubelet package run) |
| test-worker-boot-config.py | 1 | ORPHAN: expects worker_mtree.write_generated_file, which neither r2 nor main has. Not imported |
| README, README.cpu-manager-audit, README.native-tls-bootstrap, README.resource-updates, STATUS.kubernetes (+1661 lines of lab log) | 5 | SUPERSEDED narrative of interim 11-30..12-02 states (CPU limits refused, revision-22/23 candidates, worker r1 lab runs) that E5 replaced. The authoritative status is ~/Desktop/5BSD-Kubernetes-status-2026-12-23.md; the text stays in the backup diff |

## Needs a build or guest

- The deferred CRI-O items (cni-fexec, missing-source refusal, metrics/host
  sampler/network stop) need one CRI-O revision, a package build with a
  refreshed candidate record, and a guest.
- run-worker snapshot mode and the Linux control-plane hardening need the
  e2e lab (after KP2).
- The committed items are lab tooling and docs; their unit tests ran on the
  host. None is guest-proven.
