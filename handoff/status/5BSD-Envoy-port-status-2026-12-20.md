# Envoy, Envoy Gateway and Agent Router ports: status for handoff (2026-12-20)

## Current continuation status (2026-12-22)

Work is active again. The original handoff and chronological notes below are
historical; inspect live processes and logs before restarting anything.

### Current snapshot — checked 2026-12-22 08:16 UTC

The goal is **not complete**. Current guests are smoke evidence; independent
source review, final qualification, integration and publication remain pending.

| Component | Latest package / evidence | Remaining |
|---|---|---|
| Envoy1.40.2 | `8633f7e0f148edf157e1fbc40bb27267e177b791e0243353327778d2a18039c7`; basic proxy/drain/rc and SPIRE application smoke passes | Fresh build; SPIRE shutdown watchdog caveat; final review/evidence |
| Gateway1.10.1 | `9e836bd5b85b532c4766a94281459d0d5da3b84176db7a8b24509bd9ecb02158`; includes lifecycle, local-certgen and host SDS identity fixes; package/plist checks passed | Older-archive RLS r2 running; new host-SDS smoke r1 frozen, not launched; latest archive runtime qualification |
| Agent Router1.3.0 | `1b7da961b5bff22ffc923ff05d4342f2b0974d39e6ec115f9288a5fa55d06e44`; includes lifecycle, local-certgen and host SDS identity fixes; package/plist checks passed | Prior-archive r3 token startup failed; pre-SDS r4 running; corrected r5 frozen, not launched |
| Native RLS | `cd11f9c926a45869573e5aa1c8633382b6637c3af652cb4abdeacf0a8d61df2e`; package checks passed | Enabled Gateway and Agent token runtime |

| Job | Session | Observed state |
|---|---|---|
| Clean Envoy r2 | 33813 exit1 | OpenJDK JIT SIGILL during Bazel fetch; diagnostics exported; VM_NOT_CLEAN |
| Clean Envoy r3 | 1344 | Bazel repository mapping/fetch in progress; interpreted Java workaround |
| Gateway RLS r1 | 34203 exit1 | Listener wait expired; Redis connected; local certificate identity defect found afterward |
| Gateway RLS/certgen r2 | 60392 exit1 | VM_NOT_CLEAN; exported log confirms xDS SAN matcher failure against localhost |
| Gateway lifecycle smoke | 44870 exit0 | VM_CLEAN; six green checks and both expected-failure controls inspected; pre-review smoke only |
| Agent Router r3 | 10456 exit1 | Old archive; token startup deadline expired, VM_NOT_CLEAN; diagnostics preserved |
| Agent Router r4 | 87986 | Corrected archive; extra script running, application verdict pending |
| Basic Envoy metric smoke | 37044 exit0 | VM_CLEAN; exported proxy/drain/rc and metric evidence inspected |
| SPIRE event smoke r4 | 39081 | Frozen corrected inputs verified; preparing guest |
| Gateway event smoke r3 | 70494 | Frozen corrected inputs verified; preparing guest |
| Local-certgen rebuild | 50929 exit0 | Both earlier archives passed plist/metadata/dependency checks |
| Host SDS rebuild | 20873 exit0 | Both packages passed plist/metadata/dependency checks |
| Host SDS regression compile | 57129 exit0 | Four binaries compiled; no runtime verdict |
| Gateway host SDS smoke r1 | superseded, not launched | Offline-provider TLS secret fix also required |
| Agent Router r5 | superseded, not launched | Offline-provider TLS secret fix also required |


Latest source finding: local certificates name `localhost`, but host SDS still
required `envoy-gateway`. Both isolated sources and port patches now select
`localhost` in host mode while keeping the Kubernetes default. All four regression
binaries compiled (session 57129 exit0). Both package rebuilds passed (session20873 exit0); the Gateway and Agent
hashes above now include the SDS fix. The existing five guests retain their frozen inputs.

New source finding: offline-provider fake TLS secrets came from a different CA
than the host RLS credentials. Both port sources now load the installed TLS
files; all four regression binaries compiled (88154 exit0), package rebuild
96272 is running. Package hashes above predate this additional fix.

Next actions:
1. Observe the live jobs above without duplicates. Preserve frozen inputs.
2. Use the rebuilt RLS archive only in future inputs; the prior archive is
   preserved under `artifact-history/pre-rls-readiness-event`.
3. Future Agent inputs use Redis MONITOR accounting events and the patched RLS
   post-bind readiness log; these harness changes still require guest coverage.
4. Diagnose guest failures from exported logs. Complete token-limit,
   standalone Gateway RLS, clean-builder and SPIRE qualification.
5. Clear remaining checklist gaps, obtain independent source review and final
   evidence check, then audit every original requirement before publishing
   through isolated worktrees. Commit/merge/push remains outstanding.

Previous Gateway session 79089 ended 2 after its provider reported VM_CLEAN:
the outer shell saw an unterminated quote after its launcher was edited in
place during execution. The application, baseline, export and shutdown
checks passed. Future launches must use immutable launcher copies as well as
immutable EXTRA_SCRIPT copies. The old Agent launcher was also edited while
running; its terminal shell status may be affected, but its application
failure is independently visible in the guest serial log.

Old failed-run evidence remains under envoy-basic-direct-r1 and
envoy-gateway-direct-r1. Approximately 183.9 GiB was reclaimed from completed
guest boot images; logs/results are retained. The latest disk check reports 201 GiB available; other host work continues
using space. No additional images were removed this turn.

### Chronological continuation notes

December 22 continuation around 05:43 UTC: Agent native-r1 ended 1 /
VM_NOT_CLEAN. OpenAI/MCP/rc passed; token startup failed because its vendored
Gateway URL validator rejects numeric IP:port. Standalone Gateway 1.10.1
already contains the netip.ParseAddrPort check. Backported that check to
Agent, retaining invalid-port rejection and the same 127.0.0.1:6379 fixture.
Build session 95603 ended 0, check-plist/dependency checks passed; new SHA256
is in the snapshot. Previous artifact is under artifact-history/pre-agent-redis-ip.
Started full retry 18424 / agent-router-native-r2 after old provider terminated.

Clean-builder r1 failed during fetch: Bazel daemon startup did not complete
within the client's 120-second deadline, leaving Java PID5789. Guest results
were exported and filesystems synced but poweroff did not finish. Stopped
failed QEMU28956 explicitly, then confirmed session32455 exit1 and final
VM_NOT_CLEAN in clean-builder/run-r1.log. Preserved all evidence. Cause remains
undiagnosed; issue recorded at
/home/koryheard/5bsd-issues/2026-12-22-envoy-clean-builder-bazel-server-startup-timeout.md.
The maintained isolated Envoy port now uses --batch for fetch/build. The
fresh retry 33813 / envoy-clean-builder-r2 includes phase markers and JVM log
collection; no clean-build claim yet. This recipe change means the current
Envoy archive is still evidence from the previous invocation mode; reconcile
final artifact/provenance after the clean builder completes. No /usr/src
frontend/backend changes are needed for these ports-only changes.

December 22, continuation through 05:36 UTC: Agent native guest has passed
local OpenAI routing, MCP tool exposure/call, and packaged rc startup/routing/
shutdown as UID/GID415. This confirms the mmap correction gets past the old
initialization failure. Token-limit phase is now running; no token or full
provider pass yet. SPIRE r2 has reached boot image creation; clean builder
remains live. No active run was restarted.

Cleanup removed four completed snapshot boot images only: basic-uid414-r2,
gateway-loopback-r2, gateway-native-r1, spire-direct-r1. Verified QEMU absent,
no live QEMU image references, snapshot=on command, clean poweroff and exported
results for each. Reclaimed allocated size 16.19 GiB, logged in the existing
cleanup JSON/log and each run's BOOT_IMAGE_REMOVED.txt. Results, serial logs,
input images and all active run images remain intact.

December 22, continuation around 05:29 UTC: Gateway native session 81991
completed 0 / VM_CLEAN. Verified its copied archive SHA256 is
8bc90d488709fecbc28576c20297844b19b972bb5b50a9219866fe1263d43f25;
serial proves private local credentials, routing, live backend update without
controller/Envoy restart, rc stop and EXTRA_SCRIPT_STATUS=0. This does not
exercise enabling the new native RLS service in standalone Gateway.

SPIRE session 15094 completed 1 / VM_NOT_CLEAN after clean export/poweroff.
The failure is a test configuration error: TlsCertificateSdsApi requires node
id and cluster. Full exported envoy-server.log confirms the exact diagnostic.
Prepared tests/guest-envoy-spire-r2.sh with explicit server/client/rogue node
IDs and cluster, plus per-role in-guest --mode validate checks. The retry uses
a frozen launchers/envoy-spire-sds-r2.sh and an immutable EXTRA_SCRIPT copy.
Started session 54446 only after the old run was terminal. No package or TLS
validation weakening was needed. No base build frontend/backend change.

December 22, continuation after 05:22 UTC: all four handles reconfirmed live,
including a 50-second observation of each; no terminal result. SPIRE passed
the distinct-service-account check and is in its integration script. Clean
builder QEMU 28956 remains live and consuming CPU; its last serial line still
reports dependency installation. Do not restart it solely for silent output.

Future Agent mock/Redis/rc readiness now uses log events. http-mock emits
HTTP_MOCK_READY only after bind/listen; the previous fixture is preserved in
/usr/obj/5BSD-envoy-work/artifact-history/mock-before-readiness-event.
New mock SHA256: 267043835e2e48eac61c7cd7644cfdd243b524a4495baddf8174d07ac2b19a6c.
Event-helper SHA256: 70b518a2dcbdce649b155a7cd866c16ff010ab9bee5b3c5d6af008a043c16556.
Compiler and shell syntax checks passed; these versions have no guest evidence
yet. Active run inputs and package artifacts remain unchanged. No base build
frontend/backend update is required for the fixture/harness edits.

December 22 05:22 UTC: all four live handles reconfirmed. SPIRE baseline has
passed 128 BSDTime sessions; Gateway native guest is booting; Agent native
is preparing; clean-builder serial still ends after dependency installation.
Do not restart a live job on that basis alone.

Review preparation found account 415 still marked free and the Agent category
entry misplaced; corrected both without changing package account identity.
The required process/checklist files were read. Independent source review and
evidence review remain outstanding; current new-harness runs are smoke evidence,
not a READY verdict. Gaps are tracked in
/home/koryheard/5bsd-designs/reviews/envoy-ports-implementer-checklist.md.

Added a kqueue event wait helper (tests/guest-event-wait.c and compiled binary)
for future Agent log-readiness and process-exit waits. Compiler checks passed;
no runtime claim. Future OpenAI/MCP/token startup waits watch the emitted ready
message and producer exit; Agent/rc/Redis shutdown waits watch process exit.
Port readiness, Redis counters and older Envoy/SPIRE waits still need cleanup.
Active guest input copies were not edited. No build-bsd/backend change needed.

December 22 05:16 UTC: closed the original scope gap for Agent packaging:
added agent_router UID/GID415 (unused across base and relevant ports trees),
rc.d service, an unprivileged launcher, local-model sample configuration,
and a root:agent_router 0640 environment sample. The launcher refuses empty
or upstream-default seeds and reads the environment only after dropping
privileges. No host account/service was created or installed. No base build
frontend/backend change is required.

Native rebuild session 31484 completed 0. The first rc restage (44907) failed
because new SUB_FILES had not been generated; preserved the log and made the
resume path run apply-slist before restage. Retry 23560 completed 0, with
check-plist, exact dependencies and archive script/account/file metadata checks.
Final Agent checksum is in the snapshot. Pre-rc artifact is preserved under
artifact-history/pre-agent-rc. Guest session 32570 started agent-router-native-r1
from a frozen launcher and includes OpenAI/MCP, rc startup/routing/shutdown,
and real Redis-backed token checks. No runtime pass is claimed yet.

Old Agent session 78499 ended 1 / VM_NOT_CLEAN. Its application mmap panic
also matched the provider's generic fatal 'panic:' monitor and forced the
VM down; this output alone is not evidence of a kernel panic. Serial logs are
retained. The anonymous-mmap correction is included in the new package.

December 22 05:11 UTC: Native Gateway package completed, SHA256 and dependencies
are in the snapshot above. Started its fresh runtime guest (81991). Agent's
older loopback guest panicked during Sonic loader initialization: anonymous
mmap passed fd 0, rejected with EINVAL by sys/vm/vm_mmap.c (MAP_ANON requires
fd -1). Added a minimal vendor patch using ^uintptr(0); the current Agent
rebuild source confirms it applied. Runtime verification remains pending.

New tests/agent-token-limit.yaml and tests/agent-token-limit.sh are copied
into future Agent guest inputs. They use the real packaged RLS and Redis,
with the local OpenAI mock reporting 8 total tokens, a 15-token tenant budget,
Redis counters 8 then 16, subsequent HTTP 429, independent tenant budget,
HTTP 500 on Redis outage, and managed-child shutdown checks. This fixture
has passed shell syntax checks only; no token-limit pass is claimed yet.
Base build-bsd/backend changes remain unnecessary for these ports-only edits.

December 22 05:05 UTC: basic Envoy retry passed the full provider (VM_CLEAN),
and session 15094 advanced to SPIRE preparation. Gateway loopback application
checks passed routing, live backend change without restart, and rc stop;
full provider verdict remains pending. Agent reached its application script;
clean builder is installing OpenJDK among its declared dependencies.

Native rate-limit integration: cumulative patches now prepared for both
Gateway and Agent's distinct vendored Gateway source (seven files each).
Agent adds --rate-limit-redis-url / AIGW_RATELIMIT_REDIS_URL, configuring
fail-closed global rate limiting with a 1s RPC timeout. The distinct QuotaPolicy
extension remains unchanged. Both ports declare envoy-ratelimit and its
absolute executable path; package dependency metadata is read from the
actual Envoy and rate-limit archives. Previous packages/logs are preserved
under /usr/obj/5BSD-envoygw-work/artifact-history/pre-native-ratelimit.
Rebuild session 36668 is active, Gateway first then Agent. Compilation and
runtime of these changes are NOT yet proven. Future guest wrappers copy and
install the new dependency; already-running immutable inputs are unchanged.
Redis package session 26692 ended 0. Token-limit guest harness still required.
No /usr/src build-bsd/backend changes are required for these ports-only edits.

December 22 04:54 UTC: basic retry completed all application checks,
including rc stop: ENVOY_GUEST_PASS and EXTRA_SCRIPT_STATUS=0. Await the full
provider verdict; the chain starts SPIRE only on provider success. The pinned
rate-limit server package finished successfully (session 1389 exit 0), with
check-plist, identity and empty runtime-dependency checks passing. SHA256:
85197ab7a9e9c20c31f03fcb5456611fb74c483c418867b5d6b5a86becb6546e
for packages/All/envoy-ratelimit-1.4.1.20261121.pkg. This is package evidence,
not service or token-limit evidence. Redis package session 26692 remains live.

December 22 04:53 UTC: basic retry reports ENVOY_PASS for corrected-account
installation, unprivileged rc startup, local proxying, and graceful drain.
The HTTP client correction is now exercised successfully; full provider
verdict and SPIRE remain pending. Clean-builder has verified its input
checksums and is installing its isolated dependency set.

To retain the original token-limit requirement, added dependency port
net/envoy-ratelimit in the isolated Go worktree. Version 1.4.1.20261121 pins
Gateway 1.10.1's exact server revision a7a61514108a0059b82df70d452f468195f39c54
(Go module v1.4.1-0.20261121160830-a7a61514108a, resolved in
ratelimit-native/server-pin.json). This differs from the older library
revision used in the feasibility build. Standard makesum completed exit 0
(session 71409); source/mod SHA256s are in the port's distinfo. The port
builds the server and upstream config checker, with no automatically started
service. Standard package/check-plist build is live in session 1389, log
ratelimit-package.log, wrapper build-ratelimit-package.sh. No pass yet.

Also preparing the existing databases/redis72 port for the real guest quota
backend (Redis 7.2.17_1, base TLS, no declared package runtime dependencies).
Build tools gmake 4.4.1 and pkgconf 3.0.9,1 are already installed. Session
26692 runs build-redis-package.sh with all 16 CPUs and NO_DEPENDS, package
and check-plist only; log redis72-package.log. No host package installation
or server execution is authorized or performed. Gateway and Agent Router's
current packages still lack the lifecycle/configuration integration and do
not depend on this new server yet. Keep their current runtime tests as
routing/MCP evidence only. These userland ports use the maintained ports
build targets and require no base build-bsd change.

December 22 04:49 UTC: native rate-limit feasibility build session 11272
finished exit 0. ratelimit-native/bin/envoy-ratelimit is ELF64 amd64 with
FreeBSD OSABI and /libexec/ld-elf.so.1; go-build-info.txt records GOOS=freebsd,
GOARCH=amd64, CGO_ENABLED=1, path github.com/envoyproxy/ratelimit/src/service_cmd.
Saved elf-header.txt, go-build-info.txt and binary.sha256. No execution,
installation, service test, package or token-limit pass is claimed. The
cached dependency version can compile natively; final version selection and
maintained integration are the next missing pieces, not an established
platform compiler blocker.

December 22 04:48 UTC: clean-builder guest passed BSDTime lifecycle checks
and entered its extra build script. Basic retry is progressing through its
200-session check. Native rate-limit feasibility build started under
5BSD-envoygw-work/ratelimit-native: extracted the cached Gateway module
v1.4.1-0.20260122083618-3fb702589d36, targeting ./src/service_cmd. The first
cache-only attempt (session 6254) ended 1 for missing module versions, not a
platform compiler error; preserved as build-offline.log. Session 11272 now
uses the two existing module caches plus https://proxy.golang.org, normal
sum.golang.org verification, -mod=readonly, staged Go 1.27, and all 16 CPUs.
Its GOPATH/GOCACHE/output are isolated under ratelimit-native. No executable
has been installed or run. This is feasibility evidence only: a maintained
port, service lifecycle, host service URL, Agent Router configuration and
real guest quota checks are still needed. Final server version compatibility
must be checked against Gateway's server image pin as well as its Go config
library dependency; do not claim the scratch build is a qualified package.
No base build frontend change is involved in this userspace scratch build.

December 22 04:37 UTC: basic retry QEMU 14007 is booting. Other guest
preparations remain live. Added deterministic OpenAI response usage to the
local mock: input=3, output=5, total=8. Compiled with -Wall -Wextra -Werror and
checked one loopback HTTP response with Python http.client/json; marker and
all usage fields matched (MOCK_USAGE_PASS). Test server terminated afterward.
Current guest inputs were copied before this change, so their fixture remains
unchanged. A later token-cost test must use the new fixture, e.g. verify that
a low token budget rejects requests before a request-count budget would.
This fixture check is not a token-limit qualification result. Source SHA256
b50e0f70f6bb511d83d13c73708677a29534ea0386c4e2a688a85669a4e0602e;
binary SHA256 35afdf015d9740781937d5982b6abe5d3213ab1a2c372c5717eed626954d7655.
No base build frontend change is involved.

Rate-limit integration investigation: Gateway already has host-aware xDS TLS
certificate loading in internal/globalratelimit/runner/runner.go, but still
needs a native service lifecycle in host/ratelimit_infra.go. Its xDS runner
selects a Kubernetes service URL via ratelimit.GetServiceURL; host mode needs
a local destination. Agent Router's embedded envoy-gateway-config.yaml does
not expose/enable the Redis-backed global rate-limit configuration. Gateway's
ratelimit Go dependency is present for configuration types, not a packaged
service executable. Completing the requirement needs those integrations plus
native service/Redis packages and a real token-cost guest check, while
preserving the existing TLS identity checks. No implementation or pass is
claimed for these missing pieces.

December 22 04:35 UTC: Go rebuild session 72487 finished exit 0,
GO_PACKAGES_DONE. Agent Router's fresh vendored source contains the 127.0.0.1
xDS fix; package/check-plist/identity/dependency checks passed. New SHA256:
79accbbfd9675e84a8d9a98f53518ba7b98b189266290f65bc942b662f04e784.
Started agent-router-loopback-r1, session 78499 / launcher 11861, using the
corrected archive and Envoy UID414. It exercises OpenAI and MCP, but still
exits incomplete for the unmet token-rate-limit requirement. Gateway guest
79089, basic/SPIRE chain 15094, and clean-builder 32455 remain live. Basic's
root.ufs creation is complete; no application verdict yet.

December 22 04:31 UTC: corrected Gateway package passed check-plist,
identity and exact Envoy dependency checks. New SHA256:
900b5cbee09175ceb5d3e0e7107737894bf39b491c006631a62c20c6e6830474.
Started guest-envoy-gateway.sh envoy-gateway-loopback-r2 with this archive and
Envoy UID414. This is a Gateway-only run, not an Agent Router chain. Agent
Router is now rebuilding in session 72487; wait for its new package checks
before launching that guest. No runtime pass yet. Envoy basic and clean build
remain active; the earlier failure diagnostics are preserved.

December 22 04:30 UTC: reclaimed another 8.81 GiB by removing only the
completed snapshot boot images of basic-direct-r1 and gateway-direct-r1.
Both QEMU PIDs are absent; both guests exported results and powered off.
Results disks, extracted diagnostics, package inputs, logs and command records
are retained, with BOOT_IMAGE_REMOVED.txt in each run. Cleanup manifest/log
updated. Current free space 237 GiB. Gateway's clean rebuild has applied the
loopback patch successfully and is compiling with GOMAXPROCS=16. Session
72487 remains active; no replacement package pass yet.

December 22 04:26 UTC: Gateway direct-r1 provider finished exit 1 /
VM_NOT_CLEAN, with clean QEMU poweroff and the printf case passing; the
application routing gate failed. Final exported messages match the preview
byte-for-byte. route-fetch.err is Connection refused. Original session 75226
is terminal, so Agent Router did not launch. Rebuild session 72487 / parent
47797 is active (fresh dependency fetch after clean). Once both new archives
pass package checks, run Gateway and Agent Router qualification with those
archives; no such retry is queued yet. Envoy basic retry session 15094 and
clean-builder session 32455 are still live, generating METALOGs.

December 22 04:25 UTC: Gateway wrote KYUA_RESULTS_DISK_WRITTEN and is
shutting down. Read its completed results disk's messages into
runs/envoy-gateway-direct-r1/gateway-messages-preview.txt (provider verdict
still pending). The concrete routing failure is xDS connecting to
0.0.0.0:18000: Network is unreachable. Gateway starts the packaged Envoy, but
Envoy stays PRE_INITIALIZING. Patched host/proxy_infra.go XdsServerHost to
127.0.0.1 in both Gateway and Agent Router's vendored Gateway. Updated both
READMEs. Preserved prior packages/checksums/logs under
5BSD-envoygw-work/artifact-history/pre-xds-loopback. Session 72487 now runs
package-ports.sh: clean extraction/patch/build/package/check-plist for both,
using the existing user-authorized build-lock bypass. Do not use the old
packages for the next guest. Gateway wrapper now verifies Envoy account
metadata and uses its immutable copied extra script. No base build-bsd change
is required for this standalone ports bootstrap destination fix.

December 22 04:22 UTC: source follow-up distinguishes two rate-limit paths.
Agent Router's examples/token_ratelimit/token_ratelimit.yaml uses a Gateway
BackendTrafficPolicy with response metadata token costs; that requires
Gateway's global rate-limit service and Redis. The hard-coded quota service
address in cmd/aigw/run.go belongs to the separate QuotaPolicy extension path;
changing that address alone would not implement the required token-cost test.
The host infrastructure rejection remains the concrete missing integration.
No unsupported token-limit result has been converted into a pass. Gateway
QEMU 57020 remains live after ROOT_DF_AFTER, before its after-suite knob
report/export; respect the provider deadline. Basic retry provider 98563 and
clean-builder launcher 99970 are live generating guest METALOGs, with active
child processes (not waiting on a guest slot or build lock).

December 22 04:18 UTC: dependency export session 57519 finished successfully
(pkg create exit 0). Started clean-builder/run.sh envoy-clean-builder-r1,
session 32455 / launcher PID 99970. All 57 archives passed complete tar reads,
identity-set and dependency-version checks. Immutable inputs and SHA256.inputs
are in clean-builder/input-envoy-clean-builder-r1; its 4 GiB source image is
created. The maintained provider is assembling the build guest (16 vCPU,
16 GiB RAM, 48 GiB root, outbound user networking, 24-hour deadline); no build
pass yet. Follow clean-builder/run-r1.log and runs/envoy-clean-builder-r1.
Gateway remains live finishing reports; basic repeat session 15094 remains
live preparing its guest. Do not duplicate any of these runs.

December 22 04:15 UTC: first basic provider finished with exit 1 / VM_NOT_CLEAN
(extra-script failure; its separate printf case passed, guest powered off).
Exported envoy/drain-response is zero bytes. Corrected the test HTTP client
from nc -N to nc -w 60: Content-Length already frames the request, and
Connection: close ends the response without an early TCP write shutdown.
This is a candidate harness fix, not yet a verified drain pass. Applied the
same correction to Agent Router's HTTP helper. Syntax checked each changed
script. Basic and Agent wrappers now gate on Envoy account metadata and use
their copied immutable extra script. Session 15094 (parent 98522, provider
98563) is running envoy-basic-uid414-r2, then envoy-spire-direct-r1 on success.
Gateway direct-r1 has failed first-backend routing after credential checks;
its provider is still exporting diagnostics. Its && chain will not launch
Agent Router on that failure. No final runtime qualification is claimed.

December 22 04:12 UTC: basic guest passed package installation, unprivileged
rc startup and local HTTP proxying, then failed the admin graceful-drain
HTTP-200 assertion. The provider is still producing reports; inspect the
exported drain-response before selecting a fix. The automatic basic repeat
(session 56603) was cancelled before launch (terminal 143), so no repeat is
queued. The original basic-to-SPIRE chain uses && and will not start SPIRE
if this provider fails. Gateway remains live and has passed its private
credential permissions check. Both current guests use the earlier Envoy
UID810 archive; repeat final installation with UID414. Dependency export is
live and has reached linux_base-rl9. Clean-builder prepare-input.py and run.sh
are now written and syntax checked, but neither has run; archive validation
and clean build remain outstanding. Approximately 159 GiB of finished guest
boot images were removed with results preserved; current free space 216 GiB.
These harness/ports changes require no base build-bsd frontend change.

December 22 04:07 UTC: Envoy basic guest reached EXTRA_SCRIPT_BEGIN after
BSDTIME_LIFECYCLE_PASS; Gateway is still in the session checks. No package
verdict yet. Dependency export session 57519 has reached openjdk21.
Prepared clean-builder/guest-build-envoy.sh and qemu-fetch-network.py; shell
and Python syntax checks passed, neither has run. The guest script checks its
disposable-guest identity, moves the provider's /usr/local aside, uses a new
package DB, installs dependency archives, enables Linux helper support only in
the guest, and builds with fresh homes/output roots and normal dependency
checks. It restores the provider prefix at exit and saves package/ELF/account
evidence. The QEMU wrapper uses the provider's supported QEMU override to
replace its disconnected backend with outbound user networking for fetches
(no inbound forwarding). Remaining preparation: verify dependency export,
generate install-order.txt and SHA256.inputs, assemble the input image and
host launcher. Do not call this clean-builder qualification complete.

December 22 04:03 UTC: corrected Envoy package passed check-plist, identity,
ELF/runtime-dependency and UID/GID-414 script checks. Session 31182 ended 0.
New archive SHA256:
`8633f7e0f148edf157e1fbc40bb27267e177b791e0243353327778d2a18039c7`.
The compiled executable is byte-identical to the prior package (recorded in
envoy-account-change-binary.txt); installation with the new account still
needs a guest pass. Session 56603 (shell 95275, pwait 95276) waits on the live
Envoy/SPIRE chain parent 36216, then runs `envoy-basic-uid414-r2`. This avoids
another simultaneous VM. Do not launch a duplicate. Current direct guests
and dependency-export session 57519 remain live; no package-runtime verdict.

December 22 04:01 UTC: found an account allocation collision across isolated
trees: Envoy and SPIRE agent both used UID/GID 810. Changed Envoy's UIDs/GIDs
entries to 414, unused across main, Envoy, Gateway and SPIRE ports trees and
base account tables. Gateway's 805 is distinct. SPIRE's existing 810 is kept.
Session 31182 is restaging/repackaging Envoy without recompiling. The previous
archive and verification log are preserved under artifact-history/envoy-uid810
(outside packages/, so guest input searches cannot pick it up). The final
archive checksum must be refreshed after this succeeds. Added package-script
account verification and guest checks for expected/distinct service accounts.
The clean-builder overlay now includes UIDs and GIDs as well as the port.
The current two guests contain the older Envoy archive: their results remain
useful but do not qualify installation of the corrected account allocation.
The following SPIRE/Agent runs will copy the corrected package; SPIRE also
checks its account metadata before boot. Repeat basic installation with the
corrected archive. No base build/frontend changes are required.

December 22 03:56 UTC: preparing clean-builder inputs in
`/usr/obj/5BSD-envoy-work/clean-builder`. The existing staged go-yq build was
packaged from the isolated checkout; package/check-plist passed (log
go-yq-package.log). ports-base.tar is a git archive of the recorded HEAD;
envoy-port-overlay.tar contains only the current recipe/docs/patches, no work
directory. Refresh that overlay if the port changes before qualification.
Session 57519 (Python parent 90652, pkg children 90653/90654) is exporting the
55 installed dependency packages listed in host-dependency-order.txt; it is
live, not yet verified complete. No packages were installed on the host.
The separate pkg-2.8.4 export completed (session 75050, export-pkg.log);
pkg and go-yq archive identities were checked. The overlay was also checked
to exclude build outputs. The clean-builder guest is NOT launched. Still
needed: check all dependency export results, prepare isolated guest install/build harness
and inputs, and provide fetch connectivity (the current vm-provider NIC is
intentionally unconnected). Do not reuse Bazel output roots as clean-build
evidence. No system build/frontend change is involved in these input archives.
Envoy runtime guest has passed PLANEON_GATE_PASS and is running the harness
control checks; Gateway has completed baseline collection. Both remain live.

December 22 03:51 UTC: owner requested more disk cleanup during guest runs.
Removed 44 completed snapshot-mode guest boot images (158.86 GiB allocated):
four SPIRE parity disks and 40 older top-level /usr/obj guest disks. Checked
dead QEMU PIDs, no active process reference, snapshot mode, and retained
extracted results; the 40 older runs also have completion/shutdown markers.
Sources, packages, guest results, serial logs, manifests and active disks are
preserved. Each run has BOOT_IMAGE_REMOVED.txt. Inventory:
`/home/koryheard/ports-space-cleanup-2026-12-22-guest-disks.json`; append-only
record: `/home/koryheard/ports-space-cleanup-2026-12-21.log`.
Free space rose from about 40 GiB to 203 GiB (concurrent activity also affects
the total). Active QEMU PIDs 57020 and 57047 and sessions 75226 and 28751
remain live. Both guests completed baseline collection; no package verdict.
No port, base build frontend, or backend implementation changed in cleanup.

December 22 03:46 UTC: direct guest runs are live (QEMU PIDs 57047 Envoy,
57020 Gateway; sessions 28751 and 75226). Envoy reached
`KYUA_PLANEON_START` and baseline collection; Gateway completed /etc/rc.
Neither has produced a package-runtime verdict. Both serial logs contain
an early vtnet watchdog timeout; they subsequently continued startup.
Free space is about 39 GiB. No restart or gate relaxation was performed.
Reconfirmed the standalone token-limit gap in upstream host/ratelimit_infra.go
and aigw/run.go; the original qualification requirement remains open.

December 22 03:31 UTC: owner explicitly authorized bypassing the guest queue
despite host load. Cancelled only our two waiting fair-slot processes; old
sessions 68681 and 12128 ended rc=130 before guest execution. The four local
guest wrappers now use q_step, retaining provider, timeouts, and verdict gates;
shared scheduler and base build-bsd are unchanged. Fresh direct runs:
session 28751 (`envoy-basic-direct-r1`, then `envoy-spire-direct-r1`) and
session 75226 (`envoy-gateway-direct-r1`, then `agent-router-direct-r1`).
Old input images are retained. No guest verdict yet.

December 22 03:06 UTC: all THREE package artifacts now pass their current
package checks. Agent Router check-plist and identity/dependency verification
passed (`agent-router-package.log`), identity
`agent-router|net/agent-router|1.3.0`, dependency `envoy|www/envoy|1.40.2`.
SHA256: `5cb05f14b6b4974bd0093e24b66aea3bdb15d1a1a06e991c6aed56356fb4ce45`.
Gateway standalone guest input is created; PID 83023/session 12128 is queued
for a guest slot and then runs Agent Router qualification. Envoy basic guest
PID 96933/session 68681 is also queued, then runs SPIRE qualification. No guest
pass yet; clean-builder qualification and token-rate-limit scope remain open.

Gateway package verification now PASSED (`gateway-package.log`): check-plist
has no issues, identity is `envoy-gateway|net/envoy-gateway|1.10.1`, and the
archive declares exactly `envoy|www/envoy|1.40.2` as its package dependency.
SHA256: `a929632fcbb4853bc34fc5bce4b68f494704bc89bf311dcf885f1fec565d864e`.
Session 12128 has advanced to compiling Agent Router. Envoy's basic guest
remains queued (PID 96933); no guest qualification pass yet.

Gateway continuation: both Go commands compiled, but pkg creation failed on
the UIDs-declared `/var/db/envoy-gateway` home missing from STAGEDIR. The port's
post-install now creates that directory. Failure saved as
`gateway-package-missing-home.log`. The package helper accepts explicit
`PORT_PACKAGE_RESUME=yes` to restage/package/check-plist without cleaning built
commands. Retry session 12128 packages Gateway, then builds Agent Router and
runs their guests. Previous session 17862 is terminal. Envoy guest session
68681 is still queued. No base build-bsd changes are required by this port-only
staging correction.

Latest milestone, December 22 02:55 UTC: Envoy package verification PASSED
(`repackage.log`, exact `PACKAGE_METADATA_OK envoy|www/envoy|1.40.2`).
check-plist reports no issues; staged ELF is amd64, FreeBSD OSABI, type DYN;
dynamic dependencies contain no shared libssl/libcrypto and package runtime
dependencies contain no Linux compatibility package. Package SHA256:
`783aa0383ef72cb63881865f89e18a8bae33db224ea3c1d2564e2f2d67f6ae18`.
Basic guest input image was created and guest PID 96933 is queued on guest
slots (producer session 68681 continues to SPIRE qualification afterward).
The marker waiter exited rc=143 at marker delivery; no Go build had started.
Go package/guest sequence was then started directly as session 17862, using
the verified Envoy artifact. No guest pass or clean-builder qualification yet.

Continuation after owner instruction to bypass the heavy-build lock: the old
lock waiter and its producer/consumer are terminal. Local repackage and Go
package harnesses now use q_step; shared queue helpers and guest slots are
unchanged. Verification exposed a harness ordering defect: `repackage` after
`restage` deleted the staged plist additions for rc.d and PORTDOCS. The harness
now uses `apply-slist restage package check-plist`; restage already clears the
package cookie. Failure evidence: `repackage-plist-failure.log`. Retry producer
PID 90721/session 68681 is running, consumer session 66402 attached. No verified
package marker or guest pass yet. No base build-bsd change is required for this
local port harness correction.

Latest update, December 22 02:41 UTC: the PIC rebuild compiled and linked
successfully. Queue status records `envoy-package-resume END rc=0` at 02:39:09;
`/usr/obj/5BSD-envoy-work/packages/All/envoy-1.40.2.pkg` exists (about 16 MiB).
This clears the build-ID and non-PIC link failures. Artifact verification and
guest qualification are NOT complete. Producer PID 39296/session 4238 remains
alive, with repackage/verification PID 40471 queued on the shared heavy-build
lock behind the active g0ev kernel build. Consumer PID 39611 remains alive,
waiting for the exact verified-package marker before starting the Go ports.
Do not restart these jobs or treat the archive's existence as qualification.

Latest update, December 22 01:16 UTC: the revision fix passed the build-ID
step. Linking then rejected non-PIC archive relocations in Envoy's PIE link
(`package-pic-failure.log`). Both Bazel fetch/build invocations now use
`--force_pic`; package verification additionally requires ELF type DYN.
Retry PID 39296 (session 4238, build PID 39390) is running. A fresh consumer
waiter is attached to PID 39296; producer 37981 and waiter 38510 are terminal.
PIC compilation/linking is pending and may rebuild many cached objects.
Live compiler inspection confirmed `-fPIC` with `.pic.o` output in the current
retry (MCP session codec); the flag is taking effect. No link verdict yet.
The verification shell passed syntax checking; no base frontend change is
needed for these isolated port build flags and artifact checks.

Latest update, December 22 01:15 UTC: compilation completed, but final linking
failed because `SOURCE_VERSION` contained `v1.40.2`, which is not a hexadecimal
ELF build ID. The port now writes the release archive's pax-comment Git revision,
`b2d89e0ae53916f28770771fbdd49c5c99c5c5a2`; the existing source was synchronized.
The failure is preserved in `package-build-id-failure.log`. Retry PID 37981
(session 53361) is queued, preserving compiled objects. A fresh consumer waiter
is attached to PID 37981; producer 27628 and waiter 27770 are terminal.
Linking, packaging and guest qualification remain pending. This port-local
revision correction does not change the base `build-bsd` workflow.

Latest update, December 22 00:36 UTC: MessagePack lock regeneration completed
successfully (PID 27391). The new MODULE and nested patch match the freshly
patched source, and its regenerated lock was copied into the existing build
source. Retry PID 27628 (session 33363, build PID 27634) has started with the
cached objects preserved. A new consumer waiter is attached to PID 27628.
The MessagePack fix passed its formerly failing compile: Fluentd's
`source/extensions/access_loggers/fluentd/_objs/config/config.o` was produced
at 00:55 UTC on December 22. The complete Envoy build remains in progress;
this is not package or runtime qualification.
The FreeBSD socket-address fix has now compiled: the current build produced
`source/common/network/_objs/address_lib/address_impl.o` at 00:40:01 UTC.
This is compilation evidence only; network guest qualification is pending.

- Goal: finish Envoy 1.40.2, Envoy Gateway 1.10.1 and Agent Router 1.3.0 in
  their isolated worktrees, verify packages, and complete guest qualification.
- Envoy's latest `resume-package-envoy.sh` run (queue PID 54626;
  `/usr/obj/5BSD-envoy-work/package.log`). The latest retry reuses successful
  objects and has passed the LuaJIT, Datadog and protobuf-validator failures.
  stopped on December 22 in Fluentd/MessagePack with an out-of-scope
  Protobuf `bswap_64` macro. No final package or guest success exists.
  This retry acquired the heavy-build lock at 00:30:12 UTC on December 22
  (build PID 24005), used 16 jobs, and exited with failure at 00:35:34.
  `package-msgpack-failure.log` preserves the failure. The tracked patch
  `patch-zmsgpack-freebsd` selects native `bswap64` on FreeBSD. Module lock
  regeneration is queued as PID 27391 (session 24441), with output in
  `lock-update-msgpack.log`. After it succeeds, synchronize the new MODULE,
  nested patch and regenerated lock into the existing extracted source, then
  resume compilation without cleaning. This changes no base build workflow.
- After compilation, the runner invokes `repackage-envoy.sh` to restage,
  repackage, check the plist and package identity, then starts the basic and
  SPIRE guest wrappers. Read `repackage.log` if that phase fails.
- Gateway's plist/dependency fixes are prepared. Its package retry and Agent
  Router's package build await the matching Envoy artifact. Use
  `/usr/obj/5BSD-envoygw-work/package-ports.sh`, then their guest wrappers.
  The Go package runner now requires `check-plist` after packaging and saves
  each artifact's checksum as `<port>-package.sha256` in the work directory.
  Shell syntax passed; these artifact checks have not run yet.
  Event waiter PID 55470 exited after producer PID 54626 failed. Attach a new
  waiter to the next live producer after confirming repackage.log is empty;
  it requires the exact PACKAGE_METADATA_OK identity before packaging.
- Remaining qualification: Envoy rc/proxy/drain; SPIRE SDS mTLS, identity
  rejection and rotation; Gateway standalone routing and live route changes;
  Agent Router model routing, MCP and token rate limiting.
- Token rate limiting is an explicit unresolved requirement. Upstream's
  Gateway host infrastructure rejects rate-limit-service creation. An owner
  question is pending on expanding support versus documenting it unsupported;
  no scope reduction has been accepted. The Agent Router harness reports
  incomplete qualification until this is resolved.
- The pinned cargo-bazel helper uses Linuxulator. The recipe now declares its
  Linux userspace and fetch tools, and explicitly supports amd64 builds only.
  Qualification in a clean environment remains pending; no Linux runtime
  dependency is declared for the native Envoy package.
- Disk cleanup reclaimed about 67 GiB while preserving sources, packages and
  exported results. The inventory finished with one inaccessible hardware
  staging directory; raw data is `/home/koryheard/ports-space-obj-2026-12-22.tsv`.
  It measured about 1.70 TiB under /usr/obj across concurrent builds/cleanup;
  free space checked on December 22 is 76 GiB. Cleanup records are in
  `/home/koryheard/ports-space-cleanup-2026-12-21.log`.

No host package installation, commit, push, upgrade or reboot has been done.

Source review on December 22 confirmed Agent Router 1.3.0 writes its
standalone filter bundle to `extproc-config-bundle/parts/000` with mode 0600
and creates the containing directories with mode 0700 (`cmd/aigw/run.go`,
`internal/filterapi/config_bundle.go`). The guest harness's path and file-mode
expectations match that implementation; runtime qualification remains pending.
This documentation/source review does not change system build inputs or the
`build-bsd` frontend/backend workflow.

## Original handoff

Stopped by the owner at 18:09 on 2026-12-20 ("stop the envoy stuff, I'll have
another agent work on them"). Nothing from this work is committed, merged or
pushed. The 5BSD core work (FSB, ID3, pf, confine CF2b) and the other ports
(SPIRE hardening, OpenStack) continue separately and are not part of this
handoff.

## Owner direction

- 2026-12-20: "I want it [Envoy] as a main port now." Envoy is not part of
  SPIRE; SPIRE serves Envoy certificates over SDS, so they are used together.
- 2026-12-20: "We have a more modern Bazel 9 right. We may need to isolate it."
  Use 5BSD's devel/bazel9 and keep the build isolated from the host.
- 2026-12-20: "Alongside envoy proxy we need the envoy gateway and agent router."
- Ports go to 5BSD-ports main (github.com:5BSD/5BSD-ports) once a guest test
  passes. Never touch the main checkout /usr/obj/5BSD-ports: it is on the
  k8s/worker-builders branch and holds the owner's uncommitted ESP-IDF work.
  Work only in worktrees.
- Process rules are in /home/koryheard/AGENTS.md (tests only in QEMU guests
  through /usr/obj/5BSD-queue/qlib.sh q_guest; heavy builds through q_build and
  the host build lock; commit trailer exactly
  `Co-Authored-By: Claude <noreply@anthropic.com>`; no /usr/src changes for
  ports work; record base needs as issues in /home/koryheard/5bsd-issues).

## Starting point

- 5BSD-ports main: 53c964413a9 (includes security/spire at upstream parity).
- The existing www/envoy is FreeBSD's 1.26.1 (2023), BROKEN for every SSL option
  the port offers ("requires BoringSSL"), built with a custom gmake build, not
  Bazel.
- Bazel ports in 5BSD-ports main: devel/bazel, bazel5, bazel7, bazel8, bazel9
  (bazel9 is the 5BSD-built one; check 5BSD-ports before FreeBSD packages).
- Go: lang/go127 at 1.27.5 in origin/main (no version conflict found for the
  gateway projects).

## 1. Envoy proxy (www/envoy, current release)

| Item | State |
|---|---|
| Worktree | /usr/obj/5BSD-ports-envoy, branch `www/envoy-current` from origin/main, **no commits yet** |
| Work area | /usr/obj/5BSD-envoy-work (3.4 GB): `distfiles/`, `logs/`, `packages/`, `wrk/`, `scratch/`, `REMOVED.txt` |
| Release chosen | Envoy **1.40.2** (source `scratch/envoy-1.40.2.tar.gz`, unpacked at `scratch/src/envoy-1.40.2`) |
| Bazel | Moved from bazel8 to **devel/bazel9**: upstream commit 4f5e668 lets 1.40.2 build with Bazel 9. The bazel8 route was withdrawn before it ran (logged in REMOVED.txt). Diff for the bump: `scratch/bazel9-bump.diff` (`.bazelversion` 8.8.1 → 9.3.1, `MODULE.bazel.lock`, a `.bazelrc` line adding `--features=system_include_paths --host_features=system_include_paths`); `scratch/bump-MODULE.bazel`, `scratch/main-MODULE.bazel` |
| Isolation | Dedicated output root and caches under `scratch/dev/` (`root/`, `repocache/`, `home/`, `dev.bazelrc`, `bz.sh`, `locked-build.sh`), separate repository cache `scratch/repocache9`, Bazel 9 root `scratch/bz9root`; nothing in the host's ~/.cache/bazel |
| Patches drafted | `scratch/pt/`: `rules_python-freebsd-host-interpreter.patch`; a/b trees for `luajit`, `rp` (rules_python), `rules_buf`, `toolchains_llvm`; helper `scratch/mkpatch.sh` |
| TLS library | Not finally recorded. The brief recommended Envoy's default, **bundled BoringSSL** built inside the Bazel build (statically linked, private to the binary), unless the envoyproxy/envoy-openssl "bssl-compat" layer is mature for 1.40; base OpenSSL 3 cannot be used directly because Envoy uses BoringSSL-only APIs |
| Last build attempt | `scratch/dev/a2.log`: analysis of `//source/exe:envoy-static` failed: `rules_java+//toolchains` could not resolve a toolchain for `@@rules_java+//toolchains:remotejdk_25`. Next step: make rules_java use the local JDK (`--default_system_javabase=/usr/local/openjdk21` is already passed; register a local java toolchain / set `--java_runtime_version=local_jdk` and the tool equivalents, or patch rules_java's remotejdk selection for FreeBSD) |
| Queue state | Queue `envoy` (q_build step `envoy-dev-b1`) stopped by the coordinator at 18:09; its lockf waiter and the Bazel server (pid 95800) were killed. Board shows FAIL `stopped_by_owner...` |
| Not done | Port Makefile, distfile/repository-cache vendoring for an offline ports build, FreeBSD patches beyond the toolchain ones (event loop/kqueue, socket options, hot restart), rc.d script, `envoy` user (allocate a free id in UIDs/GIDs as security/spire did for 809), pkg-message, README.5BSD, package build, guest test, merge and push |

### Planned guest test (from the brief)

- Envoy starts from rc.d and proxies HTTP to a backend.
- SPIRE integration: the SPIRE agent serves SDS to two Envoys; they establish
  mTLS with SPIFFE IDs; an unauthorized SPIFFE ID is rejected; SVID rotation is
  picked up through SDS. (security/spire is in ports main; its guest harness is
  in /usr/obj/5BSD-spire-parity-work/guest.)
- Hot restart / graceful drain works or is documented as unsupported.
- One guest at a time through q_guest. Package staging into guests: see the
  OpenStack pattern in /usr/obj/5BSD-openstack-work and
  /usr/obj/5BSD-ports-openstack/openstack/tests.

## 2. Envoy Gateway and Agent Router

| Item | State |
|---|---|
| Worktree | /usr/obj/5BSD-ports-envoygw, branch `net/envoy-gateway` from origin/main, **no commits yet** |
| Work area | /usr/obj/5BSD-envoygw-work (132 MB): `src/`, `REMOVED.txt` |
| Envoy Gateway | Source **gateway 1.10.1** (`src/gateway-1.10.1.tar.gz`, unpacked at `src/gw/gateway-1.10.1`). Go control plane for the Kubernetes Gateway API; **standalone mode** (no Kubernetes, file-based resources) is documented upstream (https://gateway.envoyproxy.io/docs/tasks/operations/standalone-deployment-mode/), marked experimental as of v1.6: recheck for 1.10 |
| Agent Router | Source **agent-router 1.3.0** (`src/agent-router-1.3.0.tar.gz`, unpacked at `src/ar/agent-router-1.3.0`). Formerly **Envoy AI Gateway** (envoyproxy/ai-gateway, aigateway.envoyproxy.io), renamed September 2026 and joining the Agentic AI Foundation (https://aaif.io/blog/agent-router-joins-aaif). Built on Envoy Gateway: model routing, token rate limits, MCP gateway (MCPRoute; hostname routing since v1.1). Whether its standalone/local mode (e.g. the `aigw` CLI) covers MCP is not yet checked |
| Done so far | Sources fetched; Go toolchain checked (go127 1.27.5, no conflict); the agent was reading how security/spire vendors Go modules |
| Not done | Ports (Go module vendoring like security/spire), rc.d for standalone mode, dedicated users, sample configs, pkg-message/README.5BSD with honest limits, FreeBSD patches (Envoy child process management, paths, signals), packages, guest tests, merge and push |
| Dependency | Guest tests need the Envoy package; match the Envoy version each release requires and report conflicts |

### Planned guest test (from the brief)

- Envoy Gateway in standalone mode programs a local Envoy from file resources
  (Gateway + HTTPRoute to a backend); traffic flows; a route change applies
  without restart.
- Agent Router routes an OpenAI-style request to a local mock model backend (no
  external network), applies a token rate limit, and routes an MCP request to a
  local mock MCP server if its standalone mode supports MCP.
- Optional: mTLS to the backend with SPIRE-issued certificates.
- If Agent Router has a hard Kubernetes dependency with no standalone path,
  report it with evidence instead of shipping it as working.

## Housekeeping for the next agent

- Status board: `sh /usr/obj/5BSD-queue/q-status.sh` (log
  /usr/obj/5BSD-queue/status.log). On 2026-12-20 the resumed Envoy compile
  (`envoy-bazel9-analysis2`) and Go makesum job (`envoygw-gateway-makesum`)
  are queued behind other builds. Their wrapper processes are alive; inspect
  the status board before starting duplicate work.
- Disk: about 110 GB free at handoff; no heavy build below 40 GB free.
- The two worktrees and both work areas are kept as they are. Remove them only
  with a REMOVED.txt line per removal.
- Related: the SPIRE native-security review
  (/home/koryheard/5bsd-designs/reviews/spire-port-native-security-review.md)
  and the networking book (Desktop/5BSD-Network-Stack-Book.html) describe the
  5BSD mechanisms an Envoy deployment can use (pf divert-to for transparent
  proxying, Boundary rights, capprotect).

## Continuation (2026-12-20)

The owner resumed this work after completing the SPIRE port. Work remains in
the isolated worktrees; nothing has been committed or pushed.

- `www/envoy` has two new Bazel patches in its branch worktree. They point the
  Envoy and Envoy API Java toolchains at the local JDK runtime instead of
  `remotejdk_25`. Both patches apply cleanly to the 1.40.2 source archive.
- `net/envoy-gateway` and `net/agent-router` now have initial Go port recipes,
  descriptions, 5BSD notes, and category/README registration in the gateway
  worktree. Both require `www/envoy` >= 1.40.2.
- Both standalone launchers are patched to point func-e at the packaged Envoy
  binary, avoiding an implicit Envoy download on startup. Agent Router's
  explicit `aigw download-envoy` helper remains upstream behavior.
- The first Envoy compile (`envoy-bazel9-analysis2`) failed during C++ compile;
  the FreeBSD `mmsghdr`/`MSG_WAITFORONE` conflict is now patched. The port's
  fetch/patch validation (`envoy-port-patch1`) is queued through
  `/usr/obj/5BSD-queue/qlib.sh`.
- Port staging/package validation and guest qualification are still pending.
  No tests have been run, and no package has been installed, committed or
  pushed.
- `www/envoy` now has an initial 1.40.2 Bazel 9 recipe, bundled BoringSSL,
  a FreeBSD-only toolchain/source patch, locked repository prefetch, package
  sample config, `envoy` account, and rc.d service. The package recipe and
  runtime behavior remain to be qualified.
- On 2026-12-21, the first Envoy 1.40.2 Bazel build reached C++ compilation
  (over 11,500 actions) and failed because upstream's fallback `mmsghdr` and
  `MSG_WAITFORONE` definitions conflict with FreeBSD's native definitions.
  The combined Bazel 9/FreeBSD patch now applies to a fresh archive together
  with the remaining FreeBSD patches. A port `patch`-phase check is queued.
- The first Go makesum attempt built/staged Go 1.27 but then tried to install it
  as root and failed. A retry now points the ports framework at that staged Go
  executable and sets `NO_DEPENDS`; the Gateway checksum generation completed,
  and Agent Router checksum generation is queued.
- As of 2026-12-21 00:51 UTC, `/usr/obj` has about 74 GB free. The shared build
  queue is busy; no port package has been staged or guest-qualified yet.
- The Envoy port now also provides an unprivileged `envoy` account, rc.d
  service, sample static listener/backend config, and package message. UID/GID
  810 was free and reserved in its worktree.
- Envoy Gateway now has an rc.d service and `envoy_gateway` account (UID/GID
  805, free in its worktree); it runs both the controller and managed Envoy
  process unprivileged. Its package message creates local certs under that
  account. Standalone service behavior still needs guest qualification.
- Source review of Agent Router `cmd/aigw/run.go` shows its extension server
  uses `envoy-ai-gateway-ratelimit.envoy-gateway-system`. The standalone port
  documentation now says token quotas via that Kubernetes-oriented service
  are not qualified or claimed. MCP and local model routing remain in scope
  for guest qualification.
- `make check-sanity` passed for all three port recipes on 2026-12-21. The
  port framework's actual Envoy fetch/patch check is queued in `BATCH=yes`
  mode; the first attempt failed before patching because it tried to create
  `/var/db/ports/www_envoy` without root.

## Progress after handoff (2026-12-21 01:18 UTC)

- Verified the source archive SHA256 values against each port's distinfo and
  copied the Envoy, Envoy Gateway, and Agent Router archives into their
  isolated distfile caches. Seeded the Envoy port cache with the 886 MB Bazel 9
  repository cache from the earlier 1.40.2 build, so the fetch step can reuse
  the verified dependency set.
- `envoy-port-patch1` failed before patching when the framework tried to create
  its root-owned OPTIONS database. A `BATCH=yes` retry and Agent Router module
  checksum generation remain queued on the shared build lock.
- Envoy, Gateway, and Agent Router package build scripts are queued behind
  those port checks. The Envoy build has its own WRKDIR, DISTDIR, package
  output, and log under `/usr/obj/5BSD-envoy-work`; the Go ports share their
  isolated Gateway/Agent Router work area and staged Go 1.27 compiler.
- No package build or guest qualification has completed yet. No commits,
  pushes, installs, upgrades, or reboots have been made. `/usr/obj` had 65 GB
  free when these jobs were queued.

- At 01:18 UTC the Envoy fetch/patch retry and package attempt both stopped
  before compilation because `--repository_cache` was positioned as a Bazel
  startup option. The Makefile now places it after the `fetch`/`build` command;
  `www/envoy` sanity passes and the corrected fetch/patch and package steps
  have been requeued. Gateway and Agent Router sanity checks pass as well.
- Agent Router's Go module checksums were generated successfully at
  01:18 UTC. The Envoy and Gateway/Agent Router package jobs remain queued
  behind active system builds; no package or guest test has completed.
- Added a guest-only local HTTP/OpenAI/MCP mock backend under
  `/usr/obj/5BSD-envoy-work/tests/`. It passes a strict C syntax check and
  builds as a 5BSD/amd64 executable for use in the Envoy, Gateway, and Agent
  Router guest checks; it has not been run in a guest yet.

- At 01:40 UTC Envoy's fetch reached Bazel module resolution but `--lockfile_mode=error`
  rejected a missing checksum for the `c-ares/1.34.6.bcr.3` registry metadata.
  A queued `bazel mod deps --lockfile_mode=update` step will generate the lock
  entry; the port build will keep error mode enabled.
- Gateway packaging reached source preparation and stopped because the ports
  framework's `BINARY_ALIAS` could not find `go127` on PATH. A local `go127` /
  `gofmt127` alias directory now points at the staged Go 1.27 compiler, and the
  Gateway/Agent Router package job is queued for retry without host installation.
- Prepared syntax-checked guest harnesses for Envoy rc/proxy/drain behavior,
  Gateway standalone file-provider routing and route reload, and Agent Router
  local OpenAI/MCP routing. The local mock backend has not been run in a guest;
  package builds and guest qualification are still pending.
- At 01:48 UTC the staged Go aliases resolve and report `go1.27.5 freebsd/amd64`;
  the Gateway retry is still waiting on the shared build lock. Agent Router's
  5BSD README now records that upstream documents `aigw run` for Linux/macOS,
  pending the planned runtime guest qualification.
- At 01:50 UTC the Agent Router README and package message were tightened to
  state the upstream Linux/macOS runtime scope and that token quotas require
  separately deployed Redis and a dedicated rate-limit service. Agent Router
  `check-sanity` passes after those metadata changes.

## Progress after 2026-12-21 01:50 UTC

- Removed two unreferenced, old build logs from `/tmp` to recover about 800 MiB;
  preserved build caches, VM images, and source artifacts. `/usr/obj` had about
  48 GB free after S7 cleanup; at 08:53 UTC it has about 38.9 GiB, below the
  40 GiB heavy-build floor while the active S7 build consumes space. Queued
  port build runners are waiting at or before their space checks.
- The Envoy port's staged `go-yq` tool is available at
  `/usr/obj/5BSD-envoy-work/toolbin/yq`. Its Bazel lock update is queued through
  `q_build`; the runner rechecks disk space when it acquires the shared lock.
- A Gateway plist staging issue was fixed by moving its owner-qualified
  `/var/db/envoy-gateway` directory entry into `pkg-plist`. All three port
  `check-sanity` targets pass, and current worktree diffs pass `git diff --check`.
- The shared build lock is currently held by the S7 source build
  (`s7-tree-scripts`); the build log is actively compiling. Envoy's lock update
  and the Gateway/Agent Router package builds remain queued. Package output
  directories are still empty.
- Queue-aware follow-ups are waiting for successful package completion before
  starting QEMU guest tests. Envoy will run its local proxy/drain test followed
  by the SPIRE SDS/mTLS test. The SPIRE test now selects the verified
  `packages/b4/All/spire-1.15.4_1.pkg`, avoiding older cached package builds.
  Gateway and Agent Router guest tests are also queued to run after both Go
  packages succeed. The guest harnesses pass `sh -n`; no runtime qualification
  has completed.
- No package was installed on the host; nothing was committed, pushed, upgraded,
  or rebooted.
- At 09:02 UTC, `s7-tree-scripts` was still compiling LLVM and the port package
  queues remained waiting. `/usr/obj` had 39.0 GiB free, below the 40 GiB floor;
  no port package had been produced.

- At 09:17 UTC, the shared `s7-tree-scripts` build is still live and its log
  continues advancing. `/usr/obj` has 38.4 GiB free, below the 40 GiB heavy-build
  floor. The Envoy Bazel lock update and Gateway/Agent Router package runners
  remain alive in the queue; package outputs are still pending. The three port
  `check-sanity` checks, both worktree `git diff --check` checks, and guest
  harness shell syntax checks passed at 09:12 UTC. No further large disposable
  files were identified; the Bazel archive and repository caches are needed by
  the pending Envoy build. No package has been guest-qualified or installed;
  nothing has been committed, pushed, upgraded, or rebooted.
- At 09:19 UTC, reviewed the guest fixtures against the handoff scenarios:
  Gateway's quickstart transformation changes only the standalone Backend
  endpoint to loopback mock ports, and the shared mock implements OpenAI
  chat-completion plus MCP initialize/list/call responses. The harnesses also
  check Gateway and Agent Router local process/config behavior. This is a
  source-level coverage review, not runtime qualification. The S7 build remains
  active; `/usr/obj` has 38.4 GiB free, so port package runners remain queued.
- At 09:21 UTC, the S7 compile is still active in LLVM's StaticAnalyzer source
  files (log updates continuously). `/usr/obj` has 38.4 GiB free. Both package
  workflows are still alive in the shared queue and both package output
  directories remain empty; the 40 GiB preflight has not been met.
- At 09:24 UTC, checked for the 211 MiB Bazel 9 archive in the standard ports
  and Envoy work-area distfile caches; no duplicate was present, so it was
  preserved. The S7 compile remains live with an advancing log. `/usr/obj` has
  38.3 GiB free, still below both port runners' 40 GiB preflight.
- At 09:25 UTC, evaluated the three port recipes' current package metadata:
  `envoy-1.40.2`, `envoy-gateway-1.10.1`, and `agent-router-1.3.0`; both Go
  ports declare `envoy>=1.40.2`. The S7 build is still active and `/usr/obj`
  remains below the 40 GiB package preflight, so no package build has started.
- At 09:25 UTC, both build-space preflights returned `BUILD_SPACE_WAIT` with
  39.96 million KiB available versus 41.94 million required. S7 remains active,
  compiling LLVM DebugInfo/Breakpoint objects; the free-space gap has widened.
  Port package steps remain queued.
- At 15:35 UTC, S7 finished successfully and released `/usr/obj/5BSD-heavy-build.lock`.
  The newly freed space brought `/usr/obj` to about 82 GiB available, above the
  40 GiB build preflight. Envoy's earlier lock refresh had failed because the
  embedded `rules-rust-freebsd-host.patch` was truncated by an incorrect outer
  hunk count; the hunk count was corrected and the source got as far as Bazel
  module resolution.
- The retry of Envoy's module-lock refresh now fails during module extension
  evaluation: `rules_rust` has no `cargo-bazel` generator for
  `x86_64-unknown-freebsd`, and the `aspect_rules_js` npm extension cannot
  resolve `yq_freebsd_amd64`. The latter appears to need the FreeBSD yq repo
  imported from the Bazel module extension, in addition to host yq support.
  No updated lockfile patch was produced.
- Gateway 1.10.1 compiled and staged both binaries, but package creation failed
  in `pkg-static`: it warned that the declared Envoy dependency was not
  registered, then reported `pkg_checksum_hash_blake2_file(read failed): Is a
  directory` and a jemalloc rtree assertion (`Abort trap`). No package was
  produced. Agent Router packaging did not start because the shared script
  stops after Gateway fails.
- Available space remains above the preflight. There are still no port packages
  and no guest runtime results. Nothing was installed on the host, committed,
  pushed, upgraded, or rebooted. Current worktrees remain isolated under
  `/usr/obj/5BSD-ports-envoy` and `/usr/obj/5BSD-ports-envoygw`.

- At 23:05 UTC, resumed the port work. Corrected the embedded Libevent FreeBSD
  config patch and verified that its inner unified diff applies to the cached
  Libevent 2.1.12 source. The first full port patch check hit a stale extraction
  containing already-applied patches; the queued package script performs a
  clean before rebuilding. Envoy packaging is queued but waiting at its 40 GiB
  free-space preflight: current availability is about 36.5 GiB while an
  unrelated OpenStack build is active. The queue has not acquired the heavy
  build lock.
- Diagnosed Gateway's `pkg-static` crash: `PLIST_FILES` split `@dir` and its
  path into separate plist lines, so the directory was treated as a file to
  checksum. Quoted its `@sample` and `@dir` plist directives as single entries.
  Port `check-sanity` passes for Envoy, Gateway, and Agent Router. Gateway and
  Agent Router still require a registered Envoy package during packaging so
  their dependency manifests can be verified; no packages or guest results
  have been produced yet.
- At 23:08 UTC, a fresh archive validation found and fixed the remaining outer
  hunk issue: the Libevent embedded patch file now lands in Envoy's extracted
  source. The complete Envoy source patch series applies to a fresh v1.40.2
  archive, and the nested Libevent patch dry-runs against the cached dependency.
  The Gateway plist fix was also confirmed through generated plist output:
  both `@sample` and `@dir` now each appear on one line. Available `/usr/obj`
  space fell further during the unrelated OpenStack build (latest queue
  preflight: 29.4 GiB), so Envoy remains at its preflight wait without holding
  the build lock.
- Dependency packaging correction: Gateway and Agent Router do not need Envoy
  registered on the host. The local `package-ports.sh` runner now requires the
  built `packages/All/envoy-1.40.2.pkg` and supplies `ACTUAL-PACKAGE-DEPENDS`
  through `envoy-package-dependency.sh`, using `pkg query -F` on that artifact.
  It checks the input package name/origin/version and checks each resulting
  Go package's identity and Envoy dependency after creation. No host package
  database is modified. Shell syntax and make-variable selection were checked;
  end-to-end package metadata verification awaits the actual Envoy artifact.
  These are local port-runner changes; the maintained base/hardware build-bsd
  workflow and /usr/src inputs are unaffected.
- The live Envoy queue (PID 730) is still waiting for the 40 GiB disk floor.
  A current reading is 32,722,044 KiB (31.2 GiB), about 8.8 GiB short. Earlier
  notes used decimal GB/GiB inconsistently; the scripts compare KiB directly.
- Disk cleanup on Dec 21: removed nine completed Dec 16 SPIRE guest boot disks
  after checking shutdown events and exported results; retained results.img,
  exported results, logs and inputs. Each run has REMOVED.txt. Also removed
  only the build/ output of the completed Dec 15 ARM compiler port under
  /tmp/5bsd-pico-arm-clean-build, preserving its package/source/stage/metadata.
  Cleanup inventory: /home/koryheard/ports-space-cleanup-2026-12-21.log.
  Free space rose from about 30 GiB to 75 GiB, releasing Envoy's preflight.
- Corrected all four guest launchers' EXTRA_SCRIPT paths to the actual guest
  test scripts (they previously selected the host runner), added queue lifecycle
  logging, and added the missing Gateway package presence check. The basic
  Envoy test now supplies drain timing through supported CLI flags instead of
  nonexistent bootstrap YAML fields. Shell syntax checks passed; guest tests
  have not run.
- The resumed Envoy build passed the earlier Libevent failure, then stopped
  compiling LuaJIT src/lj_prng.c: FreeBSD's ssp/unistd.h reports a static
  getentropy declaration following LuaJIT's non-static declaration. See
  package.log lines around 693. Next: inspect the LuaJIT FreeBSD declarations.
- LuaJIT correction: the nested FreeBSD patch now uses <unistd.h>'s getentropy
  declaration and a direct call on FreeBSD, instead of redeclaring it weak.
  The system entropy function, /dev/urandom fallback and fortify flags are
  preserved. Both source hunks passed patch dry-run; the complete outer source
  patch applied during a successful queued Bazel module lockfile regeneration.
  Restarted the queued clean/package runner with about 75 GiB free. Previous
  compiler failure preserved in package-luajit-failure.log. This port-local
  declaration change does not require build-bsd or maintained backend changes.
- The first retry failed during clean: Bazel CEL grammar tree-artifact
  directories were owner-read-only (0555). Added a port pre-clean hook restoring
  owner write access on WRKDIR directories, so ordinary unprivileged clean
  works. No symlink traversal is enabled. Preserved the failure log as
  package-clean-permissions-failure.log and restarted through q_build.
- Bazel's native patch reader required a diff file boundary before the added
  LuaJIT src/lj_prng.c hunks. Added that boundary and regenerated the module
  lock patch again. The clean retry now passes fetch with --lockfile_mode=error
  and reports all requested external dependencies fetched successfully.
- Additional disk cleanup: removed only guest.img from five completed passing
  runs: 5BSD-vnet-lifetime-vm-20261217-r2, 5BSD-network-bridge-nat-vm-20261217-r1,
  5BSD-vnet-foreign-vm-20261217-r1, 5BSD-shm-clofork-candidate-run, and
  5BSD-network-trace-vm-20261217-r1. Verified exported Kyua status/results,
  guest shutdown and no live QEMU using those paths. Retained all logs and
  result disks, and left the failed shm-clofork baseline image intact.
  About 22 GiB additional reclaimed (about 67 GiB total); latest free space
  about 90 GiB after concurrent build activity. Inventory and REMOVED.txt
  records updated.
- Envoy's next compile reached about 3,100 actions and stopped on dd-trace-cpp:
  its default Bazel platform selects absent platform_util_unknown.cpp. Added
  patch-datadog-freebsd selecting the Unix backend with FreeBSD sysctl/getprogname
  process metadata and uname host identity. Native memfd sealing is retained;
  Linux-only cgroup IDs are unavailable on FreeBSD. Nested patch dry-run passes;
  compilation remains pending. Preserved package-datadog-failure.log. No base
  build-bsd/backend changes are needed for this port dependency correction.
- Queued Datadog module lock regeneration completed successfully at 23:30 UTC;
  restarted clean/package through the shared build queue. Free space ~90 GiB.
  The full /usr/obj inventory is still running (du PID 95150, output
  /tmp/ports-space-obj.txt); its partial figures include /usr/obj/usr ~384 GiB,
  cf2b-vm ~42 GiB, pfrule-vm ~25 GiB, cf2a-vm ~22 GiB and fsb-vm ~21 GiB.
  Figures were collected across cleanup/build activity and are not a single
  filesystem snapshot. No final package or guest success is claimed yet.
- Qualification gate correction: the Agent Router guest script previously
  printed AGENT_ROUTER_GUEST_PASS despite explicitly not exercising required
  token rate limiting. It now reports routing/MCP success separately, then
  QUALIFICATION_INCOMPLETE and exits nonzero while that requirement remains.
  Shell syntax checked. The original rate-limit requirement is still open;
  documented standalone limitations do not constitute complete qualification.
  This is a local guest harness change, with no base frontend/backend impact.
- Live retry check: package runner PID 22240 remains active and the build
  reached over 3,400/13,367 actions without a new error, past the previous
  missing Datadog input. All-package success and guest qualification remain
  pending. Disk inventory PID 95150 is still active; no duplicate scan started.
- Confirmed the upstream standalone rate-limit gap directly in Gateway 1.10.1:
  internal/infrastructure/host/ratelimit_infra.go:16 returns an explicit
  unsupported error from CreateOrUpdateRateLimitInfra. Agent Router run.go:183
  also hard-codes the Kubernetes rate-limit address. Asked the owner whether
  to expand scope to implementing/packaging standalone rate-limit support or
  accept explicitly unsupported token rate limiting. Pending that decision,
  keep the original qualification requirement open and continue other work.
- Confirmed current build artifacts libluajit.a, lj_prng.o and Datadog
  platform_util_unix.o exist: both recent source fixes compile successfully.
- Found and quoted Envoy's PLIST_FILES @sample entry (same word-splitting
  issue corrected earlier in Gateway). The active make began before this edit,
  so regenerate stage/package metadata after compilation, before accepting the
  package. This packaging-only correction requires no base frontend changes.
- Prepared repackage-envoy.sh (syntax checked) to run restage, repackage and
  check-plist under q_build after a completed Envoy build. It checks the build
  cookie, corrected @sample entry, package identity and emits the artifact hash.
  Not run yet; current compilation continues.
- Build portability remains open: the pinned cargo-bazel generator currently
  uses Linuxulator without an explicit port build dependency. Neither cargo
  nor rustc is on the host PATH. The root Rust crate index is referenced by
  dynamic_modules/builtin_extensions and dynamic_modules/sdk/rust; do not
  silently drop functionality to bypass that dependency. Resolve or explicitly
  declare the helper requirement before declaring the port complete.
- Envoy reached ~5,930 actions then failed in protoc-gen-validate's IP validator:
  missing sockaddr_in/sockaddr_in6 and AF_INET/AF_INET6 declarations. Added a
  module patch including sys/types.h, sys/socket.h and netinet/in.h in its
  non-Windows branch. Queued module lock regeneration passed. Applied the same
  new port patch to the existing source and compared its MODULE.bazel and
  nested patch byte-for-byte with the freshly patched lock-update tree, then
  copied the regenerated lock. Resumed make package through q_build without
  deleting successful objects. Previous error saved in package-pgv-failure.log.
  resume-package-envoy.sh refreshes/checks packaging before launching guests;
  syntax checked. These dependency/local-runner changes need no base frontend
  changes. No package or guest success yet.
- Disk inventory now also identifies 5BSD-kubernetes-upstream ~185 GiB and
  active 5BSD-openstack-work ~111 GiB. Full scan still running; no deletion
  performed in those directories.
- Resumed build has passed the protoc-gen-validate failure and reached over
  6,400/13,367 actions with no new error. Existing outputs were reused; runtime
  and package acceptance remain pending. Current free space about 87 GiB.
- Declared Envoy's helper requirements explicitly: FETCH_DEPENDS now includes
  Bazel 9, go-yq, Python and linux_base-rl9's Linux loader; BUILD_DEPENDS retains
  the same tools. This fixes the previous undeclared post-fetch tool usage.
  ONLY_FOR_ARCHS=amd64 records the pinned generator's actual architecture.
  ELF inspection of the helper found libc, libgcc_s, librt, libpthread, libdl
  and the loader, with GLIBC symbol versions through 2.16; linux_base-rl9
  includes those libraries. Make-variable checks show the intended dependencies
  and an empty RUN_DEPENDS. No dependencies were installed or modules loaded.
  README documents host Linux execution support and the unqualified clean
  environment. No build-bsd/backend changes apply to this userland port recipe.
- Corrected the go-yq dependency check to a package-version dependency:
  textproc/go-yq installs bin/yq, not an executable named go-yq. The default
  BAZEL_YQ_BIN already selects bin/yq. This fixes dependency detection in a
  normal ports build; the active runner continues using its staged yq binary.
- Corrected SPIRE guest certificate evidence: Envoy's /certs handler emits
  ca_cert before cert_chain, so taking the first serial could compare the CA
  instead of the rotating SVID. The harness now selects the cert_chain serial
  associated with the exact server SPIFFE URI. Rogue-client certificate checks
  likewise require its own SVID URI. Shell syntax passed; runtime remains
  pending. This local qualification change needs no base frontend updates.

- The next build failed in signal_thread.cc because toPlatformTid had no
  FreeBSD implementation. Added a port patch using thr_kill with the kernel
  thread ID returned by pthread_getthreadid_np for signalThread and SIGABRT
  termination. Nonpositive/broadcast IDs and out-of-range values are refused.
  It never interprets a FreeBSD TID as a process ID. Preserved the failure in
  package-thread-signal-failure.log; applied the tracked source patch and
  resumed through q_build (PID 48614). Runtime behavior remains unqualified.
  No base source/frontend changes were required.
- Prior Go waiter exited with its failed producer as designed. A new waiter
  (PID 48787) tracks producer 48614 and the still-empty repackage.log.
- Extended the queued repackage acceptance step to record the staged Envoy
  ELF header and dynamic section, require native FreeBSD ABI, reject shared
  libssl/libcrypto in this bundled-BoringSSL build, and record package runtime
  dependencies while rejecting Linux compatibility runtime dependencies.
  Syntax checked; execution awaits the binary. These are local port acceptance
  checks, not a claim of verified boot or compromised-root protection, and
  require no maintained base build frontend changes.
- 2026-12-22: Applied every current Envoy port patch to a fresh release archive
  successfully (FRESH_PATCH_SET_OK). Compared MODULE.bazel, MODULE.bazel.lock,
  signal_thread.cc and the nested protoc-gen-validate patch against the live
  build source; all matched byte-for-byte. Removed the temporary validation
  extraction. Live build and dependent waiter remain active with no new error.
- Fixed Envoy and Gateway rc.d option/user handling: rc.subr consumes the
  service's _user and _flags variables itself, but these launchers wrap the
  application in daemon(8). They now save application options and the run-as
  account, then unset the rc.subr variables so the supervisor stays root and
  only the child changes UID. Envoy's supervisor pid directory is root-owned;
  Gateway's supervisor pid file is now /var/run/envoy_gateway.pid, outside its
  service-owned runtime socket directory. Syntax checked; guest startup/stop
  and unprivileged-child assertions remain required. Added apply-slist before
  restage in repackage-envoy.sh so the new rc template is regenerated despite
  the cached configure cookie. No base frontend/backend changes apply.

- Hot restart compilation next failed on Linux-only sys/prctl.h. The original
  accepted qualification permits graceful drain with hot restart documented as
  unsupported. Both fetch/build commands now use upstream's documented
  --define=hot_restart=disabled; README states it is disabled at build time.
  Saved package-hot-restart-failure.log and resumed through q_build (PID 54011).
  Graceful-drain runtime qualification remains required. Prior waiter exited;
  new waiter PID 54199 uses wait-for-envoy-and-package.sh (syntax checked).
- /usr/obj inventory finished (exit 1 for an inaccessible root-owned hardware
  staging directory). Approximate measured total: 1.70 TiB. Largest parents:
  usr 384 GiB, 5BSD-kubernetes-upstream 185 GiB, 5BSD-openstack-work 111 GiB,
  cf2b-vm 42 GiB, s7-vm 32 GiB. Recorded raw TSV and ranked values in the home
  cleanup log. Measurements span concurrent writes and deletions.
- README now also records the already-present disabled WebAssembly engine
  setting. No new feature was disabled by this documentation change. Build
  remains active and has passed 10,000 actions in the current retry.
- The FreeBSD signal_thread.cc patch now has a compiled signal_thread.o in the
  current Bazel output. Full build is still active, over 10,400 actions in the
  current retry, with no new error. This confirms compilation only, not a
  runtime watchdog-signal test.

- 2026-12-22: build failed in address_impl.cc because Linux positional
  sockaddr_in initialization shifts fields on FreeBSD (which adds sin_len).
  Added a FreeBSD branch that zeroes the structure and assigns length, family,
  network-order port and IPv4 address explicitly. Patch applies to both the
  live tree and the fresh lock-update tree (dry-run). Preserved the error in
  package-sockaddr-failure.log. Resumed runner PID 54626 is waiting behind an
  unrelated kernel build on the shared heavy-build lock; new Go waiter PID
  55470 tracks it. No base frontend/backend change is required for this port
  source fix. Compilation and guest qualification of it remain pending.

### 2026-12-22 — token-counter harness follow-up

Replaced future Agent token-counter polling with a Redis MONITOR INCRBY event,
followed by the same exact stored-counter checks (8/16). The helper compiles
with warnings as errors; shell syntax and four local helper checks pass.
An initial newline-anchor failure was fixed and rechecked. This has not yet
run in a guest and does not qualify token limiting. Existing r2 guest inputs
remain frozen. Agent retry, SPIRE retry, and clean-builder retry sessions were
all confirmed live; no new final verdict. Goal remains active.

### 2026-12-22 — SPIRE application success and cleanup follow-up

SPIRE retry r2 passed mutual TLS via SDS, unauthorized identity rejection,
and SVID rotation with continued traffic; EXTRA_SCRIPT_STATUS=0. Final provider
verdict remains pending. Future Agent token-test cleanup now fails qualification
on cleanup errors and runs before the final success marker. Syntax and three
local stubbed cleanup checks passed; active guest inputs are unchanged.

### 2026-12-22 — completion audit and SPIRE shutdown failure

Requirement/evidence matrix: /home/koryheard/5bsd-designs/reviews/envoy-ports-completion-audit.md.
It preserves original build, service, routing, token/MCP, SPIRE and publication
requirements. Gateway 1.10 standalone docs still explicitly mark it experimental.

SPIRE r2 exported results after all application passes, then cron shutdown
exceeded the 90-second rc.shutdown watchdog. The VM synced buffers but QEMU
remains live. This is not clean-shutdown evidence. Recorded separately in
/home/koryheard/5bsd-issues/2026-12-22-envoy-spire-guest-cron-shutdown-watchdog.md.
Do not discard this failure if the provider later emits VM_CLEAN.

### 2026-12-22 — SPIRE final provider result

Session54446 completed exit0 with qemu_exit=0, forced=0, guest_poweroff=1 and
VM_CLEAN. Exported SPIRE results confirm all four application passes. The
provider does not match the observed rc.shutdown watchdog failure, so preserve
that issue rather than treating its label as unqualified shutdown evidence.

Future Agent rc harness now checks openssl seed-generation status, exact hex
length and environment-write status; printf previously hid command failure.
Shell syntax passed; no new runtime claim, active inputs unchanged. No base
build frontend/backend change is needed for this guest-fixture edit.

### 2026-12-22 — standalone Gateway RLS fixture

Prepared controller/resource YAML and exact runtime checklist in
/usr/obj/5BSD-envoygw-work/tests/gateway-rate-limit-* for the previously
uncovered standalone Gateway RLS path. Not schema-validated or run yet; guest
script/launcher still needed. Agent token-cost qualification remains separate.
Both active guests progressed past baseline diagnostic dumps; no application
verdict for Agent r2 or clean-build result yet.

Gateway RLS follow-up: implemented reusable request/counter/outage assertions
in tests/gateway-rate-limit-assertions.sh; syntax passed, runtime not run.
Dedicated startup/readiness/cleanup launcher remains to finish. Clean-builder
r2 passed baseline and entered EXTRA_SCRIPT; Agent r2 remains in baseline.

### 2026-12-22 — Agent startup deadline correction

Agent r2 failed the OpenAI60s readiness event before token tests. Prior r1
successful readiness times were56.3s (OpenAI) and66.7s (MCP), proving that the
fixed60s wait is insufficient for observed successful startup. Future Agent
waits now use the provider's RUN_DEADLINE minus measured PHASE_RESERVE rather
than per-step guessed durations. Producer exit still fails immediately. Syntax
checks passed; wait for r2 terminal/export before launching its successor.

Standalone Gateway RLS smoke started as session34203, run gateway-rls-smoke-r1,
using frozen launcher/input and current RLS package. Its first run is smoke
coverage only; independent source and final evidence reviews remain required.

Agent r2 cleanup also reported leftover daemon pid2488. Future harness records,
signals and waits for exact supervisors plus child processes. Token fixture
now enables AIGW_DEBUG so embedded RLS readiness output is not discarded.
Syntax checks passed. r2 is still finishing; no duplicate Agent retry started.

### 2026-12-22 — preliminary source snapshot

Prepared /home/koryheard/5bsd-designs/reviews/envoy-source-snapshot-20261222T062251Z
with84 source/harness files, SHA256 manifest, tracked diffs and both base commit
IDs. This is preparation only, not independent review or READY. Later source
changes require a new snapshot. The untracked net/envoy-gateway/pkg-static.core
(Dec21 pkg create crash) was preserved without reading its contents in private
/usr/obj/5BSD-envoygw-work/artifact-history/pkg-create-core-20261221, with origin
metadata. It is excluded from source publication and the review snapshot.

At06:23 UTC Agent r2 wrote its results disk and entered shutdown. No terminal
verdict or replacement Agent launch yet. Clean-builder continues dependency
installation; Gateway RLS smoke remains active.

### 2026-12-22 — Agent r2 terminal and r3 launched

r2 session18424 ended1 / VM_NOT_CLEAN, qemu_exit=0 forced=0 guest_poweroff=1.
Exported openai-run.log contains only external-processor readiness; the run
provides no additional cause for missing overall readiness. The prior successful
66.7s MCP startup proves the old60s limit inadequate, but does not by itself
establish the cause of every slow startup. Daemon pid2488 was left for the
provider reaper. vtnet0 also logged a queue0 watchdog during boot; not diagnosed.

Only after r2 ended, started frozen launcher agent-router-native-r3.sh as
session10456. Inputs include the current RLS readiness package, event-based
Redis accounting, provider-budget waits/requests, explicit supervisor and checked
cleanup, and token-only diagnostic output. Launcher rejects abnormal rc.shutdown
even if the provider labels it clean. This remains smoke qualification before
independent source/evidence review. No base source/frontend changes.

### 2026-12-22 — managed RLS lifecycle correction

Found in source: runner context cancellation could terminate RLS before the host
manager finished stopping Envoy. Both isolated controller patches now let the
manager own RLS cancellation explicitly. Shutdown grace matches upstream RLS's
300s deployment policy instead of an unexplained10s. Source issue recorded as
2026-12-22-envoy-host-rls-cancelled-before-proxy-close.md; no runtime proof yet.

Build session37996 rebuilds Gateway then Agent, preserving previous archives in
artifact-history/pre-rls-lifecycle-owner. Active Agent r3/Gateway smoke remain on
old frozen controller packages and cannot validate this change. Independent
review and focused lifecycle tests remain required;06:22 snapshot is superseded
for these patch/doc changes. No /usr/src or base frontend changes.

### 2026-12-22 06:37 UTC — lifecycle build results

Both package rebuilds completed (session37996 exit0), including plist and exact dependency checks. Gateway focused lifecycle test compilation completed (session6219 exit0); tests have not executed. Red control compilation session21567 changes only the runner-context cancellation expression through a Go overlay. Input source, test, overlay, and green binary hashes are recorded in `/usr/obj/5BSD-envoygw-work/lifecycle-tests/compile-inputs.sha256`.

Guest sessions10456,34203,33813 were polled and confirmed live. Agent r3 is still booting; Gateway RLS is in baseline processing; clean builder last reported ports extraction. Active controller guests use older archives and cannot qualify the new lifecycle packages. No base build frontend/backend changes are required.

### 2026-12-22 06:39 UTC — checked RLS shutdown results

Gateway and Agent vendor sources now retain the child Wait result until the
completion channel closes. stopRateLimit joins the child, clears ownership,
and returns failed shutdown results through Close/Delete. Expected cancelled
or SIGTERM completion remains normal; forced SIGKILL and other failures remain
errors. Both maintained source patches were regenerated. Added test cases for
Close/Delete error propagation and wait-error classification in both ports.
Compile-only session72255 builds gateway-host-result.test; no host test execution.

The published-in-work-area archives 46b0bdda (Gateway) and ac87dca4 (Agent)
PRE-DATE this error-reporting follow-up and must be rebuilt before final
qualification. Earlier green/red lifecycle binaries also predate it; retain
those hashes as historical evidence, not final evidence. The red overlay must
be regenerated against final source before compiling final controls. Source
review and guest evidence remain incomplete. No /usr/src or build-bsd/backend
changes are required by these ports-only lifecycle changes.

### 2026-12-22 06:41 UTC — rebuild and lifecycle smoke

Shutdown-result package rebuild session50138 is active; Gateway reached
packaging. Previous archives retained under artifact-history/pre-rls-stop-result.
Candidate1 cancellation and swallowed-error controls compiled successfully
(session99669 exit0). Their source/overlay hashes are in
/usr/obj/5BSD-envoygw-work/lifecycle-tests/final-candidate-1/source.sha256.
New-test smoke session44870 uses guest run rls-lifecycle-smoke-candidate1;
its green binary includes the shutdown-result tests. No host tests executed.
This is smoke evidence only, before independent source review.

Agent r3 passed its OpenAI local-backend assertion; remaining assertions are
pending. Gateway RLS r1 reported GATEWAY_RLS_FAIL RLS listener event,
EXTRA_SCRIPT_STATUS=1, elapsed168s. Provider cleanup/reporting still active;
inspect exported controller logs before assigning a cause or retrying.
The failed run uses the prior controller package and fixed readiness budget.
No /usr/src build frontend/backend changes required.

### 2026-12-22 06:44 UTC — latest verification progress

Gateway shutdown-result rebuild passed check-plist and exact metadata/dependency
checks. Archive SHA256 e5a59e11523deb504c681e505df32ed9791c1bb249a6ebac751dcc375fbcf8d5.
Agent package queue50138 remains active in packaging. Agent vendor lifecycle
compile-only session9306 is active against the actual ai-gateway@v1.3.0 module;
this complements Gateway tests rather than assuming the two vendor trees match.

Agent r3 serial now records both OpenAI routing and MCP tool-call passes.
Token-limit and rc assertions remain pending. Gateway RLS r1 serial explicitly
says event wait deadline expired before the listener-event failure. This proves
the wait expired, not why the service was late or absent. Export is pending.

Checklist source inspection confirms old Envoy/basic/Gateway/SPIRE smoke harnesses
still contain sleep/poll waits and unchecked cleanup. In the Envoy1.40.2 source,
listener_manager_impl.cc stopListeners logs 'begin stop listener' BEFORE worker
stop callbacks close sockets. That log cannot be used as proof of completed
drain. Its 'all dependencies initialized. starting workers' event also precedes
completed worker initialization. Future replacements must preserve those limits
rather than substitute a premature marker. No new base/frontend changes.

### 2026-12-22 06:49 UTC — local certificate identity defect

Shutdown-result package rebuild session50138 exited0. Gateway e5a59e11 and
Agent a4fb38ed archives passed file-list and metadata/dependency checks.
Agent vendor lifecycle test compilation9306 also exited0. Agent r3 now has
OpenAI, MCP and rc UID415/stop passes; token test remains pending.

Gateway RLS r1 completed failed (session34203 exit1) with results exported and
natural poweroff. RLS connected to Redis but never emitted its gRPC listener
event. Source inspection found certgen --local generating Kubernetes names
before selecting the output directory, incompatible with the native RLS
localhost verification. Fix prepared in both port trees, issue:
/home/koryheard/5bsd-issues/2026-12-22-envoy-certgen-local-kubernetes-hostnames.md.
The runtime failure attribution needs the corrected guest run. Also logged:
missing Kubernetes envoy-ratelimit Service, not yet separately diagnosed.

The latest archives PRE-DATE the certgen fix. certgen compile session2975 is
active; the newly added test needs its expected cert path corrected to include
Paths.CertDir's certs component after that compile finishes (do not mutate the
active compile input). Recompile before any guest execution. Existing lifecycle
smoke44870 and Agent/cleanbuilder guests remain active. No base/frontend change.

Certgen compile2975 completed. Corrected the test path to root/certs/component/tls.crt in both patches afterward. Obsolete binaries archived under certgen-tests/pre-path-correction; corrected compile session71216 is active. No guest execution of obsolete binaries.

### 2026-12-22 06:51 UTC — certificate regression inputs ready

Corrected certgen green/red compilation71216 exited0. Test binaries use the
proper Paths.CertDir output (configHome/certs/component). Source/control hashes:
/usr/obj/5BSD-envoygw-work/certgen-tests/inputs.sha256. No host test execution.
Package rebuild50929 is active with the local-identity fix; old archives saved
under artifact-history/pre-local-certgen. Gateway currently packaging.

Prepared future launcher launchers/gateway-rls-certgen-smoke-r2.sh. It runs the
certificate regression (green must pass; original-source control must fail on
localhost identity), Agent vendor lifecycle tests, then actual Gateway RLS
runtime. Updated runtime harness checks generated installed-package certificates
using openssl verify -CAfile ... -verify_hostname localhost before starting the
controller. R2 is NOT started; launch only once the corrected Gateway package
passes metadata checks. It also uses provider-budget event waits already in the
canonical harness. Active guest inputs unchanged.

Clean Envoy r2 advanced from ports extraction to batch Bazel dependency fetch.
Agent r3 still has OpenAI/MCP/rc passes only; token coverage pending. Lifecycle
smoke44870 remains live. No /usr/src build frontend/backend changes required.

### 2026-12-22 06:53 UTC — corrected Gateway smoke launched; clean builder failed

Gateway local-certgen package passed plist and exact dependency checks:
315cc53ee9654ebc5dc56c9bbb283f610f73bb110bb30c7df93e60e6b4bc39b0.
Started frozen gateway-rls-certgen-smoke-r2, session60392, with the prepared
certificate green/red controls, Agent vendor lifecycle checks, and runtime
assertions. Agent local-certgen package queue50929 remains in packaging.

Clean-builder r2 reached Bazel --batch fetch but OpenJDK21 crashed SIGILL in
JIT-compiled code; make exited134. Provider33813 remains live while exporting
and shutting down; serial now reports KYUA_RESULTS_DISK_WRITTEN/KYUA_VM_DONE.
Issue: /home/koryheard/5bsd-issues/2026-12-22-envoy-clean-builder-openjdk-sigill.md.
Read exported hs_err diagnostics before deciding next build attempt. No pass
or underlying-cause claim. Future canonical clean-builder helper now checks
the log-forwarder kill/wait result (expected SIGTERM status143); active frozen
input untouched. Syntax check passed, new cleanup behavior not guest-tested.

Lifecycle smoke44870 is progressing through provider baseline tests. Agent r3
still records only OpenAI/MCP/rc passes; token stage has no pass. No base source
or build-bsd/backend changes required.

2026-12-22 06:55 UTC: package queue50929 completed; Agent SHA256 b2f5d76de80402085044f0d0cc608c7f2122233b02414a40fa045590ebd0f6b6. Cleanbuilder33813 ended failed with JVM diagnostics preserved; r3 session1344 now preparing with documented -Xint build-tool workaround. No port recipe/base frontend changes for this workaround. Current guest evidence still incomplete.

### 2026-12-22 06:57 UTC — basic Envoy cleanup tightened

Updated future EW/tests/guest-envoy.sh cleanup: keep root daemon PID, stop via rc,
wait for supervisor and dedicated-account Envoy child exits with guest-event-wait,
check leftover detection errors, terminate/reap the mock backend, and fail the
final marker if cleanup fails. EXIT status has a separate variable so nested
cleanup cannot overwrite it. EW/guest-envoy.sh now includes the existing event
helper in input checksums. Shell syntax checks passed. No runtime evidence yet;
prior frozen guest inputs unchanged. Readiness polling and drain sleep remain
explicit checklist gaps; completion must not be claimed for this partial fix.

Source inspection: listener socket closure has no completion log in the current
Envoy source; begin-stop is before asynchronous worker completion. Worker-start
callback completes after the common startup log. Neither early log is suitable
as a completed-state event. Do not relabel them as readiness/drain completion.

Jobs1344,60392,44870,10456 polled live. Lifecycle guest progressed to128 BSDTime
sessions after a slow interval; this is provider baseline progress, not lifecycle
suite evidence. No base/frontend/backend changes required by these harness edits.

### 2026-12-22 07:00 UTC — Gateway fixture cleanup and port collision

Future EW/tests/guest-envoy-gateway.sh now checks rc stop, root supervisor exit,
dedicated service-account child exit/absence, and both mock backend kill/wait
results. Its launcher copies the existing event helper; input hashes include it.
Both basic Envoy and Gateway fixtures now reject missing/multiple process matches
instead of using head -1. Syntax checks passed; these changes await guest runs.

Found a separate fixture collision: Gateway internal/provider/file/file.go:239
binds its health server on :8081, while the old live-update test used8081 for
backend B. The future fixture uses8082 for that mock and its route update.
This prevents the test itself from occupying Gateway's health endpoint. Prior
route passes do not establish health-probe startup. Active frozen guests unchanged.
Readiness polling/drain timing and SPIRE cleanup remain checklist gaps. No base
build frontend/backend changes required by these test-harness changes.

Jobs1344,60392,44870,10456 confirmed live. Lifecycle provider baseline last
reported128 sessions; no lifecycle test verdict yet.

### 2026-12-22 07:02 UTC — separate SPIRE r3 cleanup fixture

Prepared EW/tests/guest-envoy-spire-r3.sh from the successful application r2
fixture. It tracks root daemon supervisors for the three Envoy identities,
checks exact supervisor/role-account child exit, checks SPIRE rc supervisor and
service-account child exits, and terminates/reaps the mock. Cleanup is installed
before starting SPIRE and completes before ENVOY_SPIRE_GUEST_PASS. Failures are
preserved; broad pkill and ignored cleanup results are removed. Negative identity
assertion now sends one provider-budget-bounded request and checks the explicit
SAN-rejection counter instead of retrying the forbidden request for20seconds.

Future EW/guest-envoy-spire.sh selects r3 and copies the event helper. Its
EXTRA_SCRIPT now points to the frozen input copy, not a mutable source path.
Shell syntax passed. No new SPIRE guest launched; readiness polling and sleep80
rotation observation remain open checklist items. Historical r2 unchanged.

Lifecycle44870 finished provider baseline and entered extra-script regression
checks. Other jobs1344,60392,10456 remain live. No base frontend/backend changes.

### 2026-12-22 07:05 UTC — Agent r4 inputs and patch reconstruction

Agent r4 inputs frozen successfully (prepare session20732 exit0), latest package
b2f5d76d plus current full OpenAI/MCP/rc/token fixtures. Input manifest:
GW/guest-input/agent-router-native-r4.sha256. Prepared launcher
GW/launchers/launch-agent-router-r4.sh verifies the frozen manifest before image
creation. R4 is NOT launched; existing r3 remains active on its old archive.

Reconstructed all29 maintained Gateway/Agent source patches in temporary trees
and compared results byte-for-byte with current work sources:29matches,0mismatches.
28 use preserved original work files (or empty files for new tests); the numeric
Redis vendor patch uses the original cached Gateway1.10.0 module zip named by
Agent's go.mod. Agent's top-level GitHub archive does not contain that vendor
file. Report: /home/koryheard/5bsd-designs/reviews/envoy-port-patch-reconstruction-20261222.json.
This checks patch/work-source agreement; it does not replace a full clean build
or independent source review. No host application tests executed.

Lifecycle guest source harness passed all six green checks before reporting
RLS_LIFECYCLE_CONTROL_PASS cancel expected failure. Shutdown-result control and
exported-log inspection remain pending; provider still live. Other jobs remain
live. No base build frontend/backend changes required.

### 2026-12-22 07:06 UTC — lifecycle smoke assertions passed

rls-lifecycle-smoke-candidate1 serial now records both expected-red controls
(cancel and stop-result), RLS_LIFECYCLE_GREEN_PASS, and EXTRA_SCRIPT_STATUS=0
(elapsed270s). This establishes the harness assertions passed in the guest.
Provider44870 remains live doing report/export/shutdown; inspect the exported
individual logs and final provider outcome before assigning a complete verdict.
This is pre-review smoke evidence, not READY.

Disk inspection shows225378028KiB available on /usr/obj. No completed images
were removed: mdconfig -lv requires access to /dev/mdctl, and this environment
has neither sudo nor doas. mount -p has no visible md mounts, but does not prove
there are no attached memory disks. Optional image cleanup is deferred pending
an authoritative attachment check (root-shell command: mdconfig -lv). Existing
capacity permits current work; this is not a goal blocker.

Other active jobs remain1344,60392,10456. No base/frontend/backend change.

### 2026-12-22 07:08 UTC — lifecycle smoke complete; corrected Agent r4 launched

Session44870 exited0, providerVM_CLEAN, natural poweroff. Exported logs inspected:
all six Gateway host lifecycle tests pass; cancellation control fails exactly
on observed runner cancellation; shutdown-result control fails both Close/Delete
on lost error. No shutdown-watchdog or phase-leftover marker was found in this
run's serial. Evidence hashes: /home/koryheard/5bsd-designs/reviews/envoy-lifecycle-smoke-candidate1-evidence.json.
This remains pre-review smoke evidence, not final independent qualification.

Started frozen Agent Router r4 session87986 using corrected packageb2f5d76d,
after lifecycle guest completion. Its input checksum comparison runs before
image creation. This is a distinct source/artifact qualification; older r3 is
left running for diagnostic export and is not restarted or overwritten.
Other active jobs: cleanbuilder1344, Gateway60392, old Agent10456.
No base build frontend/backend changes required.

### 2026-12-22 07:09 UTC — refreshed source snapshot

Prepared /home/koryheard/5bsd-designs/reviews/envoy-source-snapshot-20261222T070943Z with108 hashed files: current port sources, harness sources, tracked diffs/base commits, latest artifact hashes, patch reconstruction report, and lifecycle smoke evidence. This supersedes the earlier06:22 snapshot for source review preparation. It is not an independent review or READY decision; the README lists remaining qualification and wait/cleanup gaps. No generated private credentials or crash cores included.

Jobs87986,60392,1344,10456 polled live. Clean-builder r3 is in makefs root-image creation; Agent r4 input image completed. Preserve these running inputs. No production/base frontend changes this turn.

### 2026-12-22 07:13 UTC — basic Envoy waits now use lifecycle metric events

Added loopback UDP StatsD receiver, tests/statsd-receiver.c. kqueue watches the
socket and the Envoy supervisor's exit; an early producer exit ends the receiver
and therefore the event helper's wait. Receiver compiled with Wall/Wextra/Werror;
no host runtime test executed. Future basic fixture adds the standard StatsD sink
with prefixenvoy_smoke, leaves the production stats-flush cadence unchanged,
waits for workers_started=1 before one admin/proxy request, and listener_stopped
before one post-drain rejection assertion. The configured one-second graceful
drain remains the behavior under test. All HTTP waits use provider remaining
budget. Removed readiness polling and sleep2 from this fixture.

Source basis: listener_manager_impl.cc sets workers_started only after all
worker initialization callbacks. Its stop callback increments listener_stopped
and closes sockets in the same main-dispatcher callback; server.cc flushes the
stats sink from the main dispatcher after histogram-merge completion. The sink's
UDP output is observed as an event, not queried repeatedly. A dropped UDP metric
can cause a bounded test failure, never a pass; inspect receiver output on failure.
No production Envoy/Bazel patch changed. Basic metric fixture still needs new-test
smoke and independent review; don't mark its checklist item fully verified yet.
Hashes: /home/koryheard/5bsd-designs/reviews/envoy-basic-metric-waits.json.
The07:09 snapshot predates these harness-only edits; port-source hashes unchanged.
No /usr/src or build-bsd/backend changes required.

### 2026-12-22 07:22 UTC — future SPIRE fixture updated

SPIRE r3 now uses startup/worker/SDS acceptance events instead of polling or
a fixed rotation sleep. Helper compiled and scripts syntax checked; new guest
smoke and source review still required. Current live inputs unchanged. Gateway
r2 has certificate regression, Agent lifecycle, and installed localhost-cert
passes in serial; full RLS runtime and provider verdict are still pending.

### 2026-12-22 07:49 UTC — refreshed source review packet

Prepared and verified /home/koryheard/5bsd-designs/reviews/envoy-source-snapshot-20261222T074203Z with117 hashed source/metadata files. Port files selected by git ls-files with standard ignores; generated work directories excluded. Current canonical harnesses and clean-builder helpers included. Four package hashes match the recorded current artifacts. This supersedes the07:09 source packet for review preparation, not the frozen inputs of active runs. Not independently reviewed or READY. The initial broad-copy attempt was stopped and its incomplete directory removed; only the corrected packet remains.

### 2026-12-22 07:51 UTC — basic Envoy metric smoke application pass

Session37044 envoy-basic-metric-r1 serial reports package/unprivileged rc/proxy
PASS, graceful-drain PASS, rc-stop PASS, ENVOY_GUEST_PASS and
EXTRA_SCRIPT_STATUS=0 (25seconds). This exercises worker-start and
listener-stop StatsD events plus checked cleanup. Provider baseline/report/
export/shutdown is still running; inspect final verdict and exported metrics
before a complete-run claim. This frozen input predates parent-created log
files; it does not prove that later fixture change. Other four jobs live.

### 2026-12-22 07:57 UTC — old Agent r3 terminated

Session10456 exit1, VM_NOT_CLEAN, PHASE_STEP_EXPIRED extra after4533seconds.
Provider saved phase-expiry results; exported token log inspected. It confirms
health-port8081 collision and Redis startup, but contains neither the Agent
HTTP-ready marker nor RLS gRPC listener marker. No explicit certificate failure
is logged; root cause remains unproven. This archive predates the local-certgen
fix and cannot qualify the current package. Failure hashes/report:
agent-router-native-r3-failure.json in the review directory. Corrected r4 stays
running. Basic Envoy application and baseline pass; shutdown/export verdict pending.

### 2026-12-22 07:58 UTC — basic metric smoke complete

Session37044 exit0, VM_CLEAN, natural poweroff without shutdown-watchdog or
abnormal rc.shutdown marker. Exported logs inspected: worker-start gauge1,
listener-stopped counter1, post-drain Connection refused, rc stop and empty
leftover list. Receiver stderr empty. Evidence hashes:
envoy-basic-metric-r1-evidence.json. Pre-review smoke only; input predates
parent-created log guards. Started prepared SPIRE event smoke session39081
after old Agent termination; Gateway event smoke also launched after basic
completion. Existing corrected Agent/RLS and cleanbuilder inputs unchanged.
