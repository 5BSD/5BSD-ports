# Envoy ports handoff — 2026-12-22

## Update 2026-12-23: fix round 1 (read this first)

- Code review 1 said NOT READY (`/home/koryheard/5bsd-designs/reviews/envoy-ports-review-1.md`). The fix round is under way. Nothing is merged, pushed, published or installed. The text below this section describes the state before the review.
- `www/envoy` (branch `www/envoy-current`, worktree `/usr/obj/5BSD-ports-envoy`): dc59d3c1276, 2d794af69c9, 2838222863f, a2ec69a3a90, 958c6ededab (tip) above the reviewed 5d2b1e164bf. All 1093 Bazel dependencies are distfiles with checksums, and the offline fetch passes. The from-scratch build of the committed port is queued (`envoy-r2-build`; logs in `/usr/obj/5BSD-envoy-work/r2/build-1`).
- Gateway, Agent Router and rate limit (branch `net/envoy-gateway`, worktree `/usr/obj/5BSD-ports-envoygw`): fixes in progress above 0c52a2ef390.
- Owner decision needed (review Q4): 40 dependencies are GitHub generated archives with no stable upstream file. They are listed in `www/envoy/README.5BSD`. Hosting them is your call; nothing was mirrored.
- Per-finding answers: the end of `/home/koryheard/5bsd-designs/reviews/envoy-ports-implementer-checklist.md`.
- Guest qualification (review section 7) has not started. It waits for the code re-check. Agent Router token budgets stay unqualified.

## Goal and current status

The goal remains to finish Envoy Proxy 1.40.2, Envoy Gateway 1.10.1, and Agent Router 1.3.0, verify the packages, complete guest qualification, and publish the final Desktop results.

**Status: in progress; no port is ready for final handoff yet.** The isolated builds and package metadata checks pass. Runtime work found two real Gateway host TLS integration defects; source fixes for both are in the latest Gateway and Agent packages, but these newest changes have only compile/package evidence so far. Independent source review and final evidence review are outstanding.

No commit, merge, push, host install, upgrade, or reboot has occurred. `/usr/src` and `build-bsd` remain untouched. The changes affect application ports and their guest fixtures, not system build inputs, staging, signing, or publication policy.

## Current package artifacts

| Package | SHA256 | Package checks |
|---|---|---|
| Envoy 1.40.2 | `8633f7e0f148edf157e1fbc40bb27267e177b791e0243353327778d2a18039c7` | Existing archive; clean builder has not reproduced it |
| Envoy Gateway 1.10.1 | `32438f8955b2759aa0e8d6d52cecc21bf85ff3ef18760ece2bf6d80426010a58` | Latest package/plist, identity, dependency checks passed |
| Agent Router 1.3.0 | `0aa16bb8c060493023ac619d0e717dae74a788e0156082599c92eb23bbb05d30` | Latest package/plist, identity, dependency checks passed |
| Envoy rate limit service 1.4.1.20261121 | `cd11f9c926a45869573e5aa1c8633382b6637c3af652cb4abdeacf0a8d61df2e` | Package/plist checks passed; runtime only in superseded inputs so far |

The latest Gateway and Agent packages include local certificate generation, host SDS identity selection, and host offline-provider TLS-secret reuse. Their dependencies resolve to Envoy 1.40.2 and the pinned rate-limit service. Older package copies are retained in `/usr/obj/5BSD-envoygw-work/artifact-history/` with hash records.

Package paths:

- `/usr/obj/5BSD-envoy-work/packages/All/envoy-1.40.2.pkg`
- `/usr/obj/5BSD-envoygw-work/packages/All/envoy-gateway-1.10.1.pkg`
- `/usr/obj/5BSD-envoygw-work/packages/All/agent-router-1.3.0.pkg`
- `/usr/obj/5BSD-envoygw-work/packages/All/envoy-ratelimit-1.4.1.20261121.pkg`

## Fixes and evidence

### Confirmed host SDS identity mismatch

Custom-provider certificates use DNS `localhost`; host SDS had continued to require `envoy-gateway`. Gateway smoke using the previous archive reached Envoy, then failed initialization with `CERTIFICATE_VERIFY_FAILED` and SAN matcher failure for a certificate containing `localhost`. This is a confirmed runtime defect in the old package, not an inference from a timeout.

Both port sources now select `localhost` for host SDS while retaining the Kubernetes `envoy-gateway` default. A regression test parses the actual SDS JSON and verifies its identity against a generated Custom-provider certificate. Four green/red Go test binaries compiled, and six affected port patches reconstruct the source exactly.

### Offline-provider TLS secrets used an unrelated CA

The offline controller seeded its fake Kubernetes client using newly generated in-memory TLS certificates. Host Envoy and the managed rate-limit service use certificates stored on disk, so Envoy could be configured with a client certificate from a different CA. Both port sources now load the offline TLS secrets from the matching private host credential directory. Missing files return an error; they do not trigger an implicit credential replacement. Non-host providers keep the upstream generation path.

Four more green/red regression binaries compiled. Tests construct the offline controller and compare its TLS secrets with the installed credential files; they also verify a missing credential fails. These tests have **not** yet run in a guest. Both latest packages were rebuilt and passed package/plist/metadata checks after this change.

### Other guest outcomes

- Envoy basic proxy, graceful drain, rc stop and StatsD metric smoke passed in a prior run (`envoy-basic-metric-r1`, provider exit 0 / VM_CLEAN). This predates the latest Gateway-only TLS changes.
- SPIRE SDS smoke passed: two Envoy instances completed mTLS, a separately attested unauthorized SPIFFE client was rejected, SVID rotation changed the serial, and mTLS remained healthy (`envoy-spire-events-r4`, extra script exit 0; kyua 1/1). It did not complete all provider shutdown evidence before the most recent inspection; inspect the run’s final provider record before citing VM_CLEAN.
- Gateway event smoke using the old archive failed initial managed-Envoy worker synchronization. Its serial records `ENVOY_GATEWAY_FAIL initial Gateway worker synchronization`, consistent with the host SDS mismatch; it did not qualify routing/live update on the latest package.
- Gateway RLS/certgen smoke using the earlier archive verified generated local certificate hostnames, then failed Envoy initialization. The exported log contains the explicit SDS SAN verification error. No enabled RLS request or token assertions passed.
- Agent Router r4 used a pre-SDS-fix package and reached its extra-script deadline (exit 124); it does not qualify the current package. The older r3 also failed before token requests. Do not claim token enforcement passed.
- Clean Envoy builder r3 installed declared dependencies and started the Bazel build with interpreted Java, but the build failed fetching BoringSSL: repeated ContentLengthMismatch errors (bytes received below the expected 74,608,108). This is a failed clean-build attempt, not a clean-build pass.

Run records and logs are under `/usr/obj/5BSD-envoy-work/runs/` and `/usr/obj/5BSD-envoygw-work/runs/`. The confirmed old Gateway SDS failure details and hashes are in `5bsd-designs/reviews/gateway-rls-certgen-smoke-r2-failure.json`.

## Regression and review state

- Host SDS tests compiled green/red for Gateway and Agent (queue session 57129, exit 0); not guest executed.
- Offline-provider secret tests compiled green/red for Gateway and Agent (queue session 88154, exit 0); not guest executed.
- Patch reconstruction for the first SDS fix passed 6/6 files. Regenerate that check after the offline-provider changes.
- Source snapshot pointer is `5bsd-designs/reviews/envoy-source-snapshot-current.json`; its recorded snapshot predates the offline-provider fix and latest package rebuild. Refresh it before independent review.
- Implementer checklist: `5bsd-designs/reviews/envoy-ports-implementer-checklist.md` (incomplete).
- Requirement/evidence audit: `5bsd-designs/reviews/envoy-ports-completion-audit.md` (incomplete).
- No independent source review or final evidence check has taken place.

## Next steps

1. Refresh the source snapshot, package hashes, and patch-reconstruction record for the offline-provider fix.
2. Prepare new immutable Gateway and Agent guest inputs from the latest packages; include both regression pairs. Run the focused tests in a disposable maintained-provider guest before the full application qualification.
3. Re-run Gateway standalone with native RLS enabled. Confirm Envoy xDS mTLS, actual rate-limit requests, Redis accounting, per-tenant limits, fail-closed behavior, and checked child cleanup.
4. Re-run Agent Router routing, MCP, rc service, and actual token-budget enforcement on the latest archive. Preserve Redis `INCRBY` accounting and 8/16 totals, tenant isolation, 429 response, and outage failure assertions.
5. Resolve clean-builder dependency fetch reliability and obtain a fresh-cache Envoy build proof. Recheck BoringSSL/private-library and FreeBSD executable identity on that artifact.
6. Clear the implementer checklist, obtain independent source review before final guest evidence, fix findings, then run final evidence and evidence review.
7. Complete isolated-checkout integration and the repository’s commit/merge/push process. Keep the owner’s `/usr/obj/5BSD-ports` checkout untouched. Update this handoff with final commit IDs, package checksums, qualification outcomes, and supported limitations.

## Build and host constraints

Builds and package archives stay under `/usr/obj`. The owner-authorized build-lock and guest-queue bypasses were used for this work; maintained-provider gates remain enabled. Use `qlib.sh` for further queued steps. Do not install packages on the host or upgrade/reboot it. The ports make no claim about verified boot or protection from compromised root.

## Takeover session, 2026-12-22 from 17:00 UTC (in progress)

A new session took over the plan above (steps 1, 2 and the checklist; the
final application qualification and the clean-builder proof wait for the
owner's go after independent review). Queues are used (no bypasses).

- Commits (local only, not pushed):
  - `/usr/obj/5BSD-ports-envoy` www/envoy-current: 5d2b1e164bf
    "www/envoy: update to 1.40.2, built with Bazel 9".
  - `/usr/obj/5BSD-ports-envoygw` net/envoy-gateway: 56ba30955de
    net/envoy-ratelimit, a0d9043986b net/envoy-gateway, 0c52a2ef390
    net/agent-router. Both branches still sit on 53c964413a9; the UIDs/GIDs
    lines 414 (envoy) and 415 (agent_router) are adjacent and will conflict
    textually when the branches are combined.
- Patch reconstruction refreshed (queue envoy-recon-20261222): a fresh
  `make patch` of envoy-ratelimit, envoy-gateway and agent-router into
  `/usr/obj/5BSD-envoygw-work/recon-20261222/wrk` reproduces all 38 patch
  targets byte for byte and the whole WRKSRC trees (excluding .orig) are
  identical to the trees the current packages were built from
  (`recon-20261222/results.txt`).
- Finding while reconstructing the Envoy patches: three patches inherited
  from the 1.26 port apply only with fuzz, and one of them,
  `patch-source_common_protobuf_utility.h`, wrapped the per-message PGV check
  in `MessageUtil::validate` in `#if notyet`. Envoy 1.40.2 calls that path for
  the bootstrap (server.cc:406) and typed filter configs, so the previous
  archive (8633f7e0...) accepted configurations upstream rejects. Bazel builds
  the PGV validators, so the patch is obsolete: removed, Envoy rebuilt
  incrementally (queue envoy-pgv-rebuild); the previous archive is kept in
  `/usr/obj/5BSD-envoy-work/artifact-history/pre-pgv-validation/`. The other
  fuzzed patches (in_pktinfo -> in_addr, LEGACY_REGISTER_FACTORY) are still
  needed or harmless; see the review handback.
- The Envoy archive 8633f7e0... was built from the 01:16 Makefile, before
  the `--batch` edit at 05:40; the rebuild above is the first archive from the
  current Makefile.
- Regression pairs recompiled from the reconstructed tree into
  `/usr/obj/5BSD-envoygw-work/regress-20261222/` (queue
  envoy-regress-compile-20261222); guest run `envoy-regress-r1` (launch.sh)
  adds a package-install smoke and an Envoy PGV validation pin.
- Clean-builder fetch reliability (infrastructure, not run): proposed
  split into a host empty-cache fetch (`clean-builder/fetch-fresh.sh`) and an
  offline guest build without outbound network (`run-offline.sh`,
  `prepare-input-offline.py`, `guest-build-envoy-offline.sh`).
- 18:18 UTC: Envoy rebuilt without the PGV-disabling patch (queue
  envoy-pgv-rebuild, rc=0; 2559 s incremental Bazel build). New archive
  `/usr/obj/5BSD-envoy-work/packages/All/envoy-1.40.2.pkg`
  sha256 6c10d25835891162029e1e5f140389e1533903051c3d82b20b5a0510de9f4c44
  (account 414, FreeBSD ELF, no shared OpenSSL, plist clean). Previous
  archive 8633f7e0... kept under artifact-history/pre-pgv-validation.
  Envoy reconstruction pass 2 (`recon-20261222/results2.txt`): all 14 port
  patches apply to a fresh extract (two need fuzz:
  io_socket_handle_impl.h and original_dst/config.cc), every patched file is
  identical to the WRKSRC that built the new archive, and utility.h is
  upstream's.
- The first regression compile queue starved on the lock (eight separate
  q_build acquisitions); stopped (FAIL logged) and rerun as one q_build
  (envoy-regress-compile-2).
- Regression binaries (queue envoy-regress-compile-2, rc=0, 18:47):
  `/usr/obj/5BSD-envoygw-work/regress-20261222/SHA256.binaries`.
- Guest envoy-regress-r1 (q_guest, 18:48-19:27, rc=1, VM_NOT_CLEAN because
  the extra script exited 1): Gateway host-SDS pair green and red on revert;
  Gateway offline-secret 5BSD tests passed green; the run then stopped at
  upstream `TestNewOfflineGatewayAPIController/..._custom_resource_creation_success`:
  `open testdata/custom-resource.yaml: no such file or directory`. Root
  cause: harness defect, the test binary was run outside its package
  directory without its testdata. Fixed in the harness (package-directory
  copy with testdata, tests run from it); rerun as envoy-regress-r2.
- Guest envoy-regress-r2 (19:2x-20:11, rc=1): all four regression pairs
  passed in the guest: Gateway and Agent host-SDS green and red on revert,
  Gateway and Agent offline-secrets green and red on revert (Gateway also ran
  upstream TestCreateSdsConfig, TestNewOfflineGatewayAPIController*,
  TestOfflineControllerSeedsSecrets green). The four latest packages
  installed together and report 1.40.2 / 1.10.1 / v1.3.0. The run then failed
  at the new PGV pin's first step: Envoy parsed `envoy.yaml.sample` as JSON
  (Envoy selects the parser by file extension). Harness defect; the pin now
  validates a `.yaml` copy. Separately the guest's rc.shutdown hit the 90 s
  watchdog after "Writing early boot entropy file" (the launcher fails the
  run on that line); same undiagnosed guest-stage shutdown class as
  `/home/koryheard/5bsd-issues/2026-12-22-envoy-spire-guest-cron-shutdown-watchdog.md`
  (there at cron). The installed rc scripts (envoy, envoy_gateway,
  agent_router; not enabled) stop early in the reverse rcorder, before
  random. Not root-caused.
- Guest envoy-regress-r3 (q_guest, 20:14-21:12, rc=0, VM_CLEAN,
  EXTRA_SCRIPT_STATUS=0, no shutdown watchdog this time): all four regression
  pairs green on the fix and red on the revert (Gateway and Agent host-SDS;
  Gateway and Agent offline-provider secrets); the four packages installed
  together (1.40.2 / 1.10.1 / v1.3.0); the PGV pin passed (rebuilt Envoy
  rejects `bad-stat-prefix.yaml` and `bad-port.yaml` with "Proto constraint
  validation failed"; the archived pre-fix package accepts both). Run dir
  `/usr/obj/5BSD-envoygw-work/runs/envoy-regress-r3`; frozen input hashes
  `/usr/obj/5BSD-envoygw-work/regress-20261222/input-envoy-regress-r3.sha256`.
  Development smoke only, not qualification.
- Source snapshot refreshed:
  `/home/koryheard/5bsd-designs/reviews/envoy-source-snapshot-20261222T211453Z`
  (manifest sha256 b0e545477f7c6e655bae02a5fc5716f2dd379cd7d58d495a5ee04c3e8e95e7a6,
  104 files: format-patch of both branches, harness and clean-builder
  scripts, reconstruction results, r1-r3 evidence, package hashes). The
  pointer `envoy-source-snapshot-current.json` names it.
- Implementer checklist hand-back appended to
  `5bsd-designs/reviews/envoy-ports-implementer-checklist.md`
  ("Takeover hand-back for independent code review").
- STATE AT 21:20 UTC: stopped for independent code review. NOT run, waiting
  for the review verdict: Gateway native-RLS qualification, Agent Router
  token budgets, the clean-builder fresh-cache proof (offline split prepared
  under `/usr/obj/5BSD-envoy-work/clean-builder/`: fetch-fresh.sh,
  guest-build-envoy-offline.sh, prepare-input-offline.py, run-offline.sh).
  Nothing pushed or published. Nothing deleted.
