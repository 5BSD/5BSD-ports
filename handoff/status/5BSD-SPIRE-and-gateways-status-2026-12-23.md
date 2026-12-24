# SPIRE/SPIFFE and the Envoy gateway ports: status, 2026-12-23

Written 2026-12-23 from 18:00 UTC by the session that took these over
(owner, 2026-12-23: "We could also start subagents to continue SPIRE/SPIFFE,
which may be done, and the other three agent gateway ports"). Until today
they were handed to other models or sessions. Nothing below is merged to
5BSD-ports main unless stated, nothing is installed on the host, and nothing
was published.

## 0. Which ports

The records name them consistently (Envoy handoff 2026-12-22, owner direction
2026-12-20: "Alongside envoy proxy we need the envoy gateway and agent
router"):

| Port | Version | Branch, worktree | What it is |
|---|---|---|---|
| www/envoy | Envoy 1.40.2, Bazel 9 | `www/envoy-current`, /usr/obj/5BSD-ports-envoy | the proxy |
| net/envoy-gateway | Envoy Gateway 1.10.1 | `net/envoy-gateway`, /usr/obj/5BSD-ports-envoygw | control plane, standalone (file provider) mode |
| net/agent-router | Agent Router 1.3.0 (`aigw`, formerly Envoy AI Gateway) | same branch | AI/MCP gateway built on Envoy Gateway |
| net/envoy-ratelimit | ratelimit 1.4.1 (2026-11-21 pin) | same branch | support port: global rate limiting, run as a managed child by the two above |

So "the three gateway/agent ports" are Envoy, Envoy Gateway and Agent Router;
the rate-limit service is their support port. agentgateway (the Solo.io
project) is not in any record.

## 1. SPIRE/SPIFFE (security/spire)

### Done and verified
- **Level 1 parity port, on 5BSD-ports main** (pushed 2026-12-20):
  53c964413a9 (unix workload attestor at upstream-on-Linux parity:
  LOCAL_PEERCRED, kinfo_proc caller check, KERN_PROC_PATHNAME path, sha256,
  gopsutil Gids fix, HOST_PROC refused, tpm_devid left out) and 13fcbbe3c7e
  (hardening R1-R5: `spireagent` user, PROC_TRACE_CTL and no-new-privs from
  start, cores off, daemon(8) -R, ki_uniqueid/ki_execgen caller check,
  jailed_callers refuse/qualify, Workload API listener with limited rights and
  locked no-send/close-on-exec/close-on-fork).
- Guest evidence: SP-G2 32/32 VM_CLEAN (parity), SP-G4 51/51 VM_CLEAN
  (hardening; /usr/obj/5BSD-spire-parity-work/runs/SP-G4). F1 residual: connect
  then immediate exec won 0/20 tries; exec after accept refused 5/5.
- Envoy integration: two Envoys got SPIFFE SVIDs over SPIRE SDS, completed
  mTLS, rejected an unauthorized SPIFFE ID, followed a rotation
  (envoy-spire-events-r4, EXTRA_SCRIPT_STATUS=0; that run's shutdown is in
  the open watchdog issue, see 2.4).

### Gap found today
- The port was merged without a recorded independent code review (the
  2026-12-20 native-security review was a design review written before the
  hardening). Post-merge code review done today:
  `5bsd-designs/reviews/spire-port-review-1.md`, **READY**, no High or
  Medium; every traced path fails closed and pkg-message's security claims
  match the code. 13 Lows, mostly README claims (L1: SP-G2 had 27 PASS, 0
  FAIL, 4 NOTE, not "32 checks"; L2: a false sentence about Go and set-id
  environments; L3: protections and deployment patterns stated but never
  run; L4: the connect-to-accept window can be widened by queuing
  connections, so 0/20 is no bound).
- Follow-up written today: branch `security/spire-r1`, worktree
  /usr/obj/5BSD-ports-spire-r1, commit c2ef8f8992e on origin/main
  af3bf9827d3 (local, not pushed, not built): L1-L4, L6, L10-L13 in
  README.5BSD/pkg-message, L2/L5/L7 code comments, L7 refusal message, L8
  rc.d uid comparison, ONLY_FOR_ARCHS, PORTREVISION 2. Left for the slice:
  L9 (log the EINVAL limit skip) and the optional checks (cap_cloexec_get/
  cap_clofork_get on the accepted socket, a ktrace refusal in the guest
  script, the L5 text-vnode check).

### Left (slices)
| Slice | What | Base or port | Gate |
|---|---|---|---|
| SP-R1 | `security/spire-r1` c2ef8f8992e (written): add L9 and the two cheap checks, build the package, rerun SP-G4 (one guest, ~40 min), review of the diff, push | port | none; package build is light (Go) |
| SP-B1 | SwitchBoard skips and logs an invalid exec-only Apps entry instead of aborting the boot (issue 2026-12-20-switchboard-aborts-boot-on-invalid-exec-only-app-entry.md); pin with a malformed bundle | base, `fix/switchboard-skip-invalid-app` | after sb/fsb merges (it rewrites the same SwitchBoard files and 22 drafts overlap) |
| SP-SB1 | Port slice R-SB-1: register spire-server/agent as exec-only applications (SPIRE.cap), guest E2 | port | SP-B1 merged |
| SP-B4 | `LOCAL_PEERTOKEN`: connect-time audit token next to unp_peercred (slice SK3 of the parked design spire-workload-identity.md rev 1.1); then the port compares uniqueid/execgen against it, closing F1's connect-to-accept window | base + port | owner Q-S2 |
| SP-B2 | daemon(8) `--protect`: pdfork, CP_OP_PROTECT before exec, daemon as protector (issue 2026-12-20-rc-daemons-cannot-be-shielded-from-root-ptrace.md); design first | base | owner Q-S3; after kern/capprotect-cp1 (it changes CP_OP_PROTECT) |
| SP-TPM | tpm_devid node attestor | port + maybe base | owner Q-S4 (recommend defer) |
| SP-L2 | Level 2 identity (kernel-authenticated socket identity, spire-workload-identity.md) | base | parked by the owner; the uncommitted kernel drafts in /usr/obj/5BSD-spire-src* stay unused |

Also recorded and unowned: `2026-12-20-coredump-proctree-ufs-devfs-shutdown-lor.md`
(seen once in SP-G3; base, not SPIRE), `2026-12-20-go-getgroups-compat-syscall-79-enosys.md`
(Q-S5).

## 2. Envoy, Envoy Gateway, Agent Router, rate limit

### 2.1 Why the queues are DEAD
All of them are from the earlier sessions, not crashes of live work:
- 2026-12-21/22 runs (agent-router-*, envoy-guest, envoygw-guest,
  envoy-clean-builder r1-r3, envoy-gateway-events-r3, gateway-rls-*,
  envoygw-wait): started with the owner-authorized lock/slot bypasses, so their
  END lines were never written; each one's outcome is in its run directory and
  in the Envoy status/handoff documents (summarised in 2.3).
- envoy-r2-scratch, envoygw-r2-c1, envoygw-r2-c2: cancelled at 01:56 UTC
  today ("parked_owner_core_focus"); nothing had run (status.log CANCEL lines).
  Their QUEUED lines stay open on the board because a CANCEL is not an END.

### 2.2 State per port (at 2026-12-23 18:00)
- **www/envoy**: review 1 NOT READY (H1 code ran before checksum, H2 fetch not
  idempotent, H3 closure outside distinfo). Fix round 1 committed locally
  (dc59d3c1276..958c6ededab): post-fetch removed; 1093 Bazel dependency files
  in distinfo; file:// GOPROXY and DO_NOT_TRACK; offline `bazel fetch` passed
  twice; MAINTAINER kory@5bsd.org; rc check before start/restart; loopback
  sample. Not built from scratch yet: the from-scratch build was cancelled
  while queued.
  Code review 2 today (`envoy-ports-review-2-www-envoy.md`): **NOT READY**.
  H1, H2, M10, L1-L4, L6 fixed; H3 fixed in code but unproven; one new High:
  - N1: the lock, the closure and every r2 run used the host's
    bazel9-9.3.1 (installed 2026-11-01 from an older tree); this ports tree
    has devel/bazel9 9.3.3, which a clean builder would install. Fix: build
    bazel9 9.3.3 from the tree, rerun the offline fetch with it, set
    `>=9.3.3`; regenerate the lock if the fetch fails.
  - N2 (Medium): the planned host scratch build (NO_DEPENDS, host
    LOCALBASE, a locally built yq, network up) is a rehearsal only, not
    review 1's clean network-less build.
  - Lows L-a..L-g (README prebuilt list, USE_JAVA instead of a hard-coded
    openjdk21, `oneconfigtest` in pkg-message, regeneration trigger, the
    c-ares bump reason, configtest quoting, an optional substituted-file
    checksum demo).
- **net/envoy-ratelimit, net/envoy-gateway, net/agent-router**: three commits
  plus 00d079900e5 (fetch only the Go module, L5). Fix round 1 (M1-M7, L4,
  L7-L9, L11, L13) was written but left UNCOMMITTED and never compiled when
  it was parked (28 modified files, 39 new patch files). Today:
  - recon: a fresh `make patch` from the uncommitted port files reproduces the
    implementer's patched trees exactly, all three ports
    (`/usr/obj/5BSD-envoygw-work/r2/recon-1223/recon.log`);
  - the round's compile script had never run (a `src=... gw=$src` line that
    sh expands before assigning stopped it under `set -u`); fixed and
    compiled at 3 Go processes, nice 15: clean on the third attempt (1223c).
  Answers taken from review 1's recommendations, to be confirmed (owner
  Q-E1..Q-E3): loopback listeners in host mode, controller exits non-zero
  when the managed rate-limit child fails, MAINTAINER kory@5bsd.org.
  Today the round was compiled (third attempt clean, after fixing the
  script and a duplicated struct field in an agent-router test patch) and
  committed: a797e80b47f, faeb225cbe6, 9c7db583c0e. Code review 2 of the
  net/ ports (`envoy-ports-review-2-net-ports.md`): **CODE-READY** on one
  condition, N-M1 (agent-router: without --debug the managed rate-limit
  service's messages go to io.Discard, while the README said the cause was
  logged). Met by README text in a7a9161cc2c. Review 1's M1-M7 and the
  applicable Lows are fixed in code; the new tests compiled but never ran.
  Lows N-L2..N-L14 for a follow-up (README overclaims N-L2/L6/L7/L10,
  Setpgid for Ctrl-C N-L3, pass-through of BACKEND_TYPE/REDIS_TYPE/
  USE_PROMETHEUS N-L5, symlink-following re-mode N-L11, red-test gaps
  N-L12, optional func-e parent-death patch N-L14).

### 2.3 What earlier guest runs showed (development smoke, not qualification)
- Envoy basic proxy, graceful drain, rc stop, StatsD metric: passed
  (envoy-basic-metric-r1, VM_CLEAN), on an archive before the PGV fix.
- Envoy PGV validation pin and the four Gateway/Agent regression pairs
  (host SDS identity, offline-provider secrets; green on fix, red on revert):
  passed, envoy-regress-r3 VM_CLEAN (2026-12-22 21:12), on the reviewed-1
  packages (before fix round 1).
- Gateway routing and live route change without restart: passed on an old
  archive (envoy-gateway-native-r1); native RLS enabled never passed (r1/r2
  failed on the host SDS defect, since fixed).
- Agent Router OpenAI routing and MCP tool call: passed on an old archive
  (agent-router-native-r1). Token budgets: never passed (r1 Redis address
  validation, r2 timeout, r3 token start-up, r4 deadline on a pre-SDS-fix
  package).
- Clean builder in a guest: r1 Bazel server start-up timeout, r2 OpenJDK 21
  SIGILL under TCG, r3 BoringSSL fetch ContentLengthMismatch. A 16-vCPU TCG
  guest is also far too slow for a 12-hour build; see 3.1.

### 2.4 Open issues owned by this work
- `2026-12-22-envoy-spire-guest-cron-shutdown-watchdog.md`: rc.shutdown 90 s
  watchdog in three Envoy-work guests (stall point differs); review 1 wants a
  process-state capture at the watchdog (evidence item 5).
- `2026-12-22-envoy-clean-builder-openjdk-sigill.md`,
  `-bazel-server-startup-timeout.md`: guest clean-builder infrastructure.
- Fixed in port sources, runtime proof pending: host SDS identity, offline
  provider secrets, certgen local hostnames, host RLS cancelled before proxy
  close.

## 3. Remaining work as slices

### 3.1 Envoy stack
| Slice | Content | Load | Gate |
|---|---|---|---|
| EV-R2 | www/envoy review 2: NOT READY (N1, N2; text Lows fixed). net/ ports review 2: CODE-READY (condition met in a7a9161cc2c) | none | - |
| EV-NL | net/ ports Lows N-L2..N-L13 (text and small code; recompile with r2/scripts/compile.sh) before or with EV-M9 | Go compile | - |
| EV-BZ | Build devel/bazel9 9.3.3 package from the tree (private WRKDIRPREFIX), run r2/offline-fetch.sh with the 9.3.3 binary from its stage (a copy of the script with a BAZEL variable; no root needed for this check); if it passes, `>=9.3.3` and README fix; if not, regenerate the lock patch and distfile list (a networked generator run) and fetch offline twice. Fold in L-a..L-f. Re-check by the reviewer (diff only) | heavy-build lock, Bazel bootstrap (about 1 h at -j16, estimate) | guest pairs over |
| EV-B1 | www/envoy from-scratch build of the re-checked commit, empty cache, `make fetch` twice + checksum, package hash, ELF/BoringSSL check (r2/scratch-build.sh + check-build.sh; `r2/build-1` is an empty leftover, remove it or pass a new name). For it to count as review 1 item 1 (N2) it needs a clean root with only this tree's packages and no network: a jail (root) whose root is a guest-stage world plus the declared dependencies (bazel9 9.3.3 and go-yq built from this tree, the other 5BSD-built packages exported from the host), vnet with only lo0. Prepared draft: `/usr/obj/5BSD-envoy-work/r2/root-offline-jail-build.sh` (vnet lo0 only, but path=/; to be extended to the clean root, owner Q-E5). The host build without the jail is a rehearsal only | heavy-build lock, all CPUs, about 12 h (coordinator's figure), 54 GB free (110 GB free at 18:45 after removing 16 superseded guest boot images, 70 GB) | EV-BZ re-checked; guest pairs over |
| EV-G1 | Gateway packages from the committed fix round: envoy-ratelimit, envoy-gateway, agent-router (Go, about 1 h) | heavy-build lock | EV-R2 |
| EV-M9 | Combine: merge www/envoy-current first, rebase net/envoy-gateway on it, UIDs/GIDs 414 then 415 in numeric order; rebuild the three Go packages from the combined tree (the Envoy package from EV-B1 stays valid if www/envoy does not change) | Go build | EV-B1 |
| EV-E | Evidence once (review 1 section 7; review 2's notes: run each red case alone, m3-grace with -test.timeout below 300 s, the certgen mode red under umask 022, cite a clean compile log): (2) ratelimit_lifecycle and certgen pairs green/red in a guest, both copies; (3) rc runtime for envoy, envoy_gateway, agent_router incl. full guest shutdown with the child running; (4) Gateway native RLS smoke through Redis incl. the child-start-failure exit; (5) watchdog capture; PGV pin on the scratch package; Agent Router token budgets (if Q-E4 says gate) | one guest slot, 3-5 runs of 40-60 min | EV-M9 |
| EV-C | Evidence check by the reviewer; merge to 5BSD-ports main from an isolated worktree (never the owner's /usr/obj/5BSD-ports checkout), push | none | EV-E |
| EV-F | Follow-ups: Agent Router token budgets if not a gate; RLS under load and Redis failure; IP_RECVDSTADDR test; two controllers per host (documented unsupported); remaining Lows | | |

### 3.2 SPIRE
SP-R1, SP-B1 then SP-SB1, SP-B4, SP-B2, SP-TPM, SP-L2, as in section 1.

## 4. Build schedule around the guest pairs

The host runs the p2 guest pairs until about 10:00 UTC 2026-12-24.

| When (UTC) | What | Resources |
|---|---|---|
| 23rd 18:00-24th 10:00 | Done: reviews (source only), Gateway compile at 3 procs/nice 15, commits, SPIRE follow-up text. net/ ports review 2 (CODE-READY), www/envoy text Lows, EV-BZ scripts written. Next, source only: EV-NL Lows | no guest, no heavy build |
| 24th ~10:00 | EV-BZ bazel9 9.3.3 build, then the offline fetch (minutes) | heavy-build lock (note: the coordinator's p4-build took the lock at 18:29 on the 23rd, expect 3 h; check the board) |
| 24th ~11:00 | EV-G1 Gateway packages and SP-R1 spire package (Go, about 1 h together) | heavy-build lock |
| 24th ~11:00 (one slot) | SP-R1 guest rerun of SP-G4 (~40 min); then the Gateway/Agent focused run on the EV-G1 packages with the reviewed-1 Envoy package (regression pairs, real-child lifecycle, modes, rc runtime) | one guest slot; a timeout under build load is rerun once at low load |
| 24th ~12:00 | EV-B1 Envoy from-scratch build, in a bhyve guest if VM_BACKEND=bhyve has landed (Q-E5), else in the owner-run jail, else as a rehearsal only | heavy-build lock, all CPUs, about 12 h |
| 25th ~00:00 | EV-M9 combine and Go package rebuild | heavy-build lock, about 1 h |
| 25th | EV-E evidence pass on final packages, then EV-C | one guest slot |

If the owner prefers the jail build (Q-E5), the owner starts EV-B1 from a
root shell at ~11:00 instead of the queue starting it.

## 5. What this session did on 2026-12-23

- Read the records, the run directories and the queue logs (2.1-2.3).
- Freed 70 GB: the guest boot images (guest.img) of 16 superseded Envoy-work
  runs; run directories, serial logs and results kept; one
  BOOT_IMAGE_REMOVED.txt per run and lines in each work area's REMOVED.txt.
  Kept the images of envoy-regress-r3 and envoy-spire-events-r4.
- www/envoy: independent code review 2 (NOT READY: N1, N2, Lows); text
  Lows L-a, L-c, L-d fixed in 50f7dbea6d2 (local). Prepared, not started:
  `/usr/obj/5BSD-envoy-work/r2/bz933-build.sh` (builds bazel9 9.3.3 from
  the branch tree, then `offline-fetch-bz.sh` with it; queue envoy-bz933).
- net/ ports: reconstruction check (exact), compile fixed and clean
  (1223c), four local commits (a797e80b47f, faeb225cbe6, 9c7db583c0e,
  a7a9161cc2c), checklist hand-back appended, code review 2 CODE-READY.
- SPIRE: independent post-merge code review (READY, 13 Lows) and the
  follow-up commit c2ef8f8992e on `security/spire-r1`.
- Prepared, not run: `/usr/obj/5BSD-envoy-work/r2/root-offline-jail-build.sh`.
- Nothing pushed, merged, published or installed; no guest run; no
  heavy build beyond the Go compile at 3 processes.

## 6. Owner questions, with recommendations

SPIRE:
- **Q-S1 (B1)** Fix SwitchBoard's abort on an invalid exec-only Apps entry?
  Recommended: yes, as a recorded boot-fatal defect, on
  `fix/switchboard-skip-invalid-app` right after sb/fsb merges, then the
  SPIRE exec-only registration slice.
- **Q-S2 (B4)** Implement `LOCAL_PEERTOKEN` alone (SK3 of the parked identity
  design)? Recommended: yes. It is small (one audit token per unpcb, filled at
  connect, a getsockopt), useful to every unix-socket server, and it closes
  the only window the port cannot close (F1). Write it fresh from the design,
  not from the old socket-binding drafts in /usr/obj/5BSD-spire-src*.
- **Q-S3 (B2)** daemon(8) `--protect`? Recommended: yes, design first, after
  kern/capprotect-cp1 merges (CP1 changes CP_OP_PROTECT); it gives every
  rc.d daemon root-proof ptrace/core protection.
- **Q-S4 (TPM)** Port SPIRE's tpm_devid node attestor? Recommended: defer.
  It needs go-tpm on FreeBSD and a TPM resource manager (upstream expects
  /dev/tpmrm0; 5BSD's tpm20 driver offers /dev/tpm0 only), and nothing asks
  for it today; join_token and x509pop node attestation work. Record it in
  the port README as unsupported (it is) and revisit with real hardware.
- **Q-S5 (Getgroups)** With COMPAT_FREEBSD14 "not now", patch Go's x/sys?
  Recommended: no ports-wide patch now. SPIRE does not call it (only a test
  did). Keep the issue open; fix per port if a port is found that calls
  `unix.Getgroups`, and check upstream x/sys for FreeBSD 15 numbers at the
  next Go update.

Envoy stack:
- **Q-E1..Q-E3** (review 1 Q1-Q3) MAINTAINER kory@5bsd.org; loopback for the
  host-mode xDS 18000, metrics 19001 and Wasm 18002 listeners; controller
  exits non-zero when the managed rate-limit child fails. The fix round
  already implements all three as review 1 recommended. Recommended: confirm.
- **Q-E4 (review 1 Q5)** Agent Router token budgets: merge gate or
  follow-up? Recommended: gate net/agent-router only (the original brief
  asks for a token rate limit test); www/envoy, net/envoy-ratelimit and
  net/envoy-gateway merge when their evidence passes.
- **Q-E8 (net/ review 2 Q1)** The managed rate-limit service's default stop
  grace equals rcshutdown_timeout (90 s), so a child that ignores SIGTERM
  is killed only when the rc.shutdown watchdog fires anyway. Keep it, or
  require an explicit grace when rate limiting is configured? Recommended:
  default to half of rcshutdown_timeout (45 s with the shipped defaults),
  still overridable and still capped by rcshutdown_timeout, so the kill
  comes before the watchdog with room for the services after it.
- **Q-E6 (review 2 N1)** Install bazel9 9.3.3 from the ports tree on the
  host (root; it replaces 9.3.1, which other sessions may build with)?
  Recommended: not for the check itself (the offline fetch can run the
  staged 9.3.3 binary); yes for the clean jail build, where it is installed
  into the jail's own root, not the host's.
- **Q-E7 (review 2 Q6)** Keep the prebuilt Go SDK from dl.google.com inside
  the Envoy build? Recommended: yes for this update (it is in distinfo;
  lang/go bootstraps the same way); revisit with rules_go's host SDK later.
- **Q4 (review 1 Q4)** Host the 40 GitHub-generated /archive/ dependency
  files? Recommended: not now. They are pinned by SHA-256 like every
  USE_GITHUB port, and copies are kept in
  /usr/obj/5BSD-envoy-work/r2/distfiles; if GitHub ever changes the bytes the
  checksum fails loudly and those copies become the hosted set. Revisit when
  5BSD has a distfile host (MASTER_SITE_BACKUP).
- **Q-E5** Where does the clean, network-less Envoy build (review 1 item 1,
  review 2 N2) run? Recommended, in order:
  1. a **bhyve guest** once vm-provider has VM_BACKEND=bhyve (owner's
     2026-12-23 "Let's do bhyve"; branch fix/vm-provider-bhyve; needs
     `pw groupmod vmm -m koryheard`): the existing offline clean builder
     (`/usr/obj/5BSD-envoy-work/clean-builder/run-offline.sh`, guest stage
     plus only the declared packages, no outbound route) at near-native
     speed. Its earlier failures (OpenJDK SIGILL, Bazel server start-up
     timeout) were under QEMU TCG and need a rerun to see whether they stay;
  2. otherwise a jail you start as root, with its own clean root and vnet
     lo0 only (draft, still path=/:
     `/usr/obj/5BSD-envoy-work/r2/root-offline-jail-build.sh`).
  The host build alone is a rehearsal (N2). Under QEMU TCG the guest build
  would take days.

## 7. Update 2026-12-23 22:20 to 2026-12-24 (backlog order)

Nothing pushed, merged or installed; no guest run.

- **EV-NL done (code).** net/ ports review-2 lows on `net/envoy-gateway`
  abcb1b4f1e1: N-L3 Setpgid, N-L4, N-L5 (backend, Redis type and Prometheus
  decided), N-L11 (no symlink re-mode), N-L12 (umask-independent mode test,
  M7 pin for the vendored runner, reds regenerated with m3-grace restoring
  300 s), N-L14 (func-e parent-death signal on FreeBSD), README N-L2/6/7/8/10.
  Compile 1223d: 38 test binaries, failures=0, not run. Open: N-L9 (Q-E8),
  an aigw exit-status test. Needs a diff re-check by the reviewer.
- **SP-R1 code done.** `security/spire-r1` c2ef8f8992e + 19b05e083c6: L9
  (sentinel error, Warn log), TestDescriptorStatesLocked (getters
  1032-1034), the guest script checks ktrace -p and procstat -k
  (guest/guest-spire.sh, backup .SP-G4). L5's text-vnode check is not
  possible for an unprivileged agent (needs p_candebug). Built and test
  binaries compiled with Go 1.26 (r1/compile.log, failures=0). Next: a
  package build and an SP-G5 guest run, then a diff review and push.
- **Bazel queue.** `envoy-bz933-wait2` (r2/bz933-after-pairs.sh) replaced
  `envoy-bz933-wait`: it waited for the p2 pairs and p4-stage (both
  done) and now waits for parity's queue (parity-wait) to end, then
  runs bz933-build.sh (bazel9 9.3.3 under the heavy-build lock, then the
  offline fetch with it). It proceeds if a producer is gone without its
  line.
- **Envoy clean build: not in bhyve for now.** Parity found every bhyve
  guest panics at boot (hwpmc,
  `2026-12-24-hwpmc-amd-perfmon-v2-gp-under-bhyve.md`). Q-E5's first choice
  waits for that fix; the remaining choice is the owner-run lo0-only jail
  with a clean root (draft script still path=/). The host build is a
  rehearsal only. The coordinator decides when the 12 h build starts.
