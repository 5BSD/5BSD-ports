# Envoy ports implementer checklist — 2026-12-22

Scope: www/envoy 1.40.2, net/envoy-gateway 1.10.1, net/agent-router
1.3.0 and its new net/envoy-ratelimit dependency. Work remains isolated.
This is a gap inventory, not a completed review or READY claim.

## Current gates (2026-12-22 08:16 UTC)

The sections below retain the chronological gap history. Current source adds
host SDS identity selection in both ports; all four regression binaries
compiled, and all six affected patches reconstruct their source exactly.
Both packages rebuilt successfully (session20873 exit0).
The next combined Gateway/SDS smoke has23 frozen files; Agent r5 has11. Neither has launched.

Basic metric smoke passed with full clean shutdown. The canonical readiness
fixtures now use events; the new cursor helper and SPIRE/Gateway fixtures are
in smoke runs. Token enforcement, enabled RLS runtime, clean Envoy build,
independent source review and the final evidence check remain incomplete.
No /usr/src/frontend/backend changes are required for these port/fixture edits.

## Historical checklist and continuation notes

## Process

- Builds/package checks: done for current artifacts; Envoy clean guest build pending.
- Independent source review: not done. Clear the outstanding checklist items
  before requesting review under process.md.
- Existing new-harness guests are smoke evidence. Final acceptance still needs
  independent code review and the evidence check required by process.md.
- Queue/lock exceptions: owner explicitly authorized shared build-lock and guest
  slot bypass. Guest launches still use qlib q_step and maintained provider gates.
- Two Agent restage attempts ran directly rather than through q_step; retain their
  session/log evidence and use q_step for further package operations.

## Waits and lifecycle

- Production RLS lifecycle uses mutex-protected ownership and process-exit channels.
  The waiter does not acquire the lifecycle mutex; stop waits for process exit.
- RLS shutdown grace now matches the pinned upstream RLS deployment policy (300s).
  Lifecycle ownership fix is rebuilding; focused tests and independent review remain.
- Partial: new tests/guest-event-wait.c uses EVFILT_VNODE/EVFILT_PROC with an
  overall deadline, producer-exit failure, and log replacement failure. It
  compiled with -Wall -Wextra -Werror; it has NOT run in a guest yet. Future
  Agent OpenAI/MCP/token-start readiness and process shutdown use it. Current
  active input copies remain on the older harness.
- Partial: mock, Redis and rc readiness now use explicit log events in future
  Agent inputs. The mock emits HTTP_MOCK_READY only after bind/listen succeeds.
- Open: RLS port readiness and Envoy/SPIRE harness waits
  still poll. Review test deadlines against documented sources.
  The no-polling checklist item is not yet complete.
- Concurrent controllers share upstream host-mode ports 18000 and related ports;
  the new RLS uses 18001 and 18080-18082. Document and review the single-controller
  host scope rather than claiming independent concurrent host instances.
- New launchers are frozen per run, as are input EXTRA_SCRIPT files. Editing an
  older live launcher caused a post-provider shell error; no longer do this.

## Correctness and security

- No /usr/src modifications, host installations, account creation, upgrades or reboots.
- New rc environment file is sourced only after daemon drops to agent_router.
- Account 415 unused in base and relevant ports trees; package script identity
  and root:agent_router 0640 sample permissions inspected in the archive.
- Native RLS listeners bind loopback; mTLS uses existing generated credentials
  and localhost identities. This is implementation inspection, not runtime proof.
- No cryptographic algorithms changed. No claim of verified boot or protection
  against compromised root is made by these ports.
- Open: review cleanup failure handling, concurrent lifecycle behavior and the
  complete cumulative vendor patches independently.

## Tests and evidence

- Envoy basic/drain/rc stop: full VM_CLEAN, current UID414 package.
- Gateway previous loopback package: full provider VM_CLEAN; outer launcher exit2
  is separately recorded. Current native-RLS package now passed VM_CLEAN for
  routing/live-update/rc/private-credential behavior. Enabling standalone Gateway
  RLS itself is not covered by that run.
- Agent previous package: mmap EINVAL at process initialization, recorded red
  evidence; new package fixes anonymous fd to -1; OpenAI/MCP and rc smoke checks now passed.
- Token test uses actual RLS and Redis, checks counters 8/16 rather than request
  count, tenant independence, rejection, outage failure and child shutdown.
  It has not passed yet. rc sample startup/routing/stop passed in the same
  ongoing smoke guest; final provider verdict remains pending.
- SPIRE SDS/mTLS/rotation and clean-builder proof remain pending.
- Kernel branch-vs-dev pairs: not applicable to ports-only changes. Do not label
  printf's separate provider check as application or token-limit coverage.
- Commit/merge/push: outstanding. Never mutate owner-modified main checkout.

## Text

- Current package docs explicitly distinguish pending runtime qualification.
- New RLS README still carries pre-build wording; reconcile final documentation
  only with observed results, then refresh affected package checksums.
- Root category/account ordering corrected; UID415's free marker removed.
- Final handoff, original requirement-by-requirement audit, and evidence check
  remain required before completion.

## Token-counter synchronization finding

Envoy 1.40.2 source/extensions/filters/http/ratelimit/ratelimit.cc:199-218
submits response-cost accounting from Filter::onDestroy and detaches the
client with a callback that survives stream destruction. HTTP response
completion is therefore not a counter-update barrier. Removing wait_tokens
without replacing its synchronization would introduce a race. Replace the
bounded counter polling with a Redis update event (e.g. monitored INCRBY for
the test tenant), then assert the stored 8/16 totals; keep the actual counter
assertions. This remains open, not an approved polling exception.

## 2026-12-22 token accounting event update

Future Agent inputs now subscribe to Redis MONITOR before each measured request,
wait for the tenant's INCRBY of 8, and read the actual stored counter once.
Fresh monitor logs prevent a previous request's command satisfying a later wait.
The unique-counter and exact 8/16 assertions remain; monitor shutdown is checked.
The final pinned RLS source archive confirms INCRBY; Redis 7.2.17 redis-cli.c
flushes each monitor reply. No host Redis server was started.

The helper adds POSIX regex matching alongside literal matching. Compilation
with -Wall -Wextra -Werror and shell syntax checks passed. Four local subprocess
checks passed: matching increment 8, rejecting increment 0 on producer exit,
MONITOR OK readiness, and unchanged literal matching. The first positive check
caught missing REG_NEWLINE; that was fixed before the successful rerun.
This is helper coverage, not guest token-limit proof. Active r2 inputs remain
frozen on their earlier harness. Test deadlines and remaining cleanup gaps still
need review. No base build frontend/backend changes are required for this
ports-only test harness edit; /usr/src remains untouched.

## 2026-12-22 RLS readiness follow-up

The pinned server logged Listening for gRPC before reuseport.Listen/net.Listen.
A port patch moves that existing log after a successful bind; no listener,
TLS or policy behavior changes. Future Agent harnesses wait on that log instead
of polling port 18081, with subsequent functional requests still mandatory.
The old dependency archive is preserved; rebuild session 13594 has compiled
both binaries and reached packaging, but its final verdict is pending.
README pre-build wording was corrected and documents the readiness log's scope.
Active guest inputs remain unchanged. These changes require later guest evidence.
Build frontend assessment: no base build inputs, staging or publication policy
changes; /usr/src and build-bsd need no changes for this ports dependency patch.

RLS rebuild 13594 completed exit 0 at 05:54 UTC: package, check-plist,
identity and empty dependency-list checks passed. New archive SHA256:
`cd11f9c926a45869573e5aa1c8633382b6637c3af652cb4abdeacf0a8d61df2e`.
This does not establish runtime readiness or token-limit qualification.

## 2026-12-22 token cleanup and SPIRE smoke progress

Future token tests accumulate and report monitor, gateway, Redis and mock
cleanup failures, attempt subsequent cleanup after an error, and complete
cleanup before emitting AGENT_ROUTER_GUEST_PASS. Removed unused wait_port
polling helper. Shell syntax passed. Three local checks with stubbed signals
and exit waits passed: success, gateway cleanup failure, signal failure; both
mock cleanup attempts occurred in each case. No host processes were signalled.
Other harness cleanup and lifecycle review gaps remain open. No base frontend
changes are needed for these guest-only harness changes.

SPIRE r2 serial.log now shows all four application assertions passing:
separate accounts, SDS mutual TLS, unauthorized SPIFFE identity rejection,
and changed SVID serial with continued mutual TLS. EXTRA_SCRIPT_STATUS=0.
Provider export/shutdown/final verdict is still pending; this is smoke evidence
before independent review, not final qualification.

SPIRE r2 final: session54446 exit0, VM_CLEAN, natural guest poweroff. The
rc.shutdown cron watchdog failure is independently recorded and not cleared
by that label; see 2026-12-22-envoy-spire-guest-cron-shutdown-watchdog.md.

Future Agent rc fixture now checks entropy-command exits and expected 32-byte
hex output before writing its environment; the write is checked too. No seeds
are logged. Shell syntax passes; active r2 inputs are unchanged and guest
coverage of the new guard remains pending. No base build frontend change.

## Standalone Gateway RLS fixture prepared

Future inputs under /usr/obj/5BSD-envoygw-work/tests now include
 gateway-rate-limit-controller.yaml, gateway-rate-limit-resources.yaml and
 gateway-rate-limit-checklist.md. They derive from the release quickstart,
use loopback mock/Redis, global per-tenant request limiting and failClosed.
They are not schema-validated or run. The dedicated guest script and launcher,
readiness/cleanup implementation and reviewed evidence are still outstanding.
This is separate from required Agent token-cost assertions; it does not replace
them. No base frontend/backend changes are required for these test fixtures.

Standalone Gateway RLS assertions now implemented in tests/gateway-rate-limit-assertions.sh:
HTTP200 then429, separate tenant counters exactly1, Redis outage500, backend
marker exclusion on refusals. Request costs are synchronous, so counters are
read once; this is not a replacement for asynchronous Agent token accounting.
Shell syntax passed; not executed. Caller supplies deadline values and owns
startup/readiness/cleanup. Full launcher remains incomplete: Envoy's startup
log at listener_manager_impl.cc:1149 precedes worker listener activation, so
it is not sufficient as the request readiness gate. No base frontend changes.

## Agent r2 readiness timeout and deadline correction

Agent r2 reached application tests but failed OpenAI readiness at its fixed60s
wait; the log showed external processor readiness only. Full export pending.
Prior successful r1 openai-run.log records readiness after56.3s and mcp-run.log
after66.7s. The same marker's60s limit therefore excludes known successful
startup behavior. Do not classify r2 as a package regression without more logs.

Future Agent event waits (main, rc and token checks) now use guest_wait, which
computes remaining RUN_DEADLINE - PHASE_RESERVE - current time. vm-provider's
run_step explicitly exports both values (lines848ff); the reserve is measured
for diagnostic/export work. Process exit remains an immediate failure event.
All three shell syntax checks passed; runtime proof is pending. Active r2
inputs are frozen. No base provider/build frontend was modified.

Gateway RLS guest script and frozen-input launcher are implemented; syntax
checks passed. Smoke session34203 / gateway-rls-smoke-r1 is preparing with
120/60/30 explicit startup/request/exit budgets from the current run plan.
Those Gateway deadlines still need review; the new Agent deadline wrapper is
not in this frozen run. Envoy startup message is only progress, with direct
HTTP200+marker/counter assertions required afterward. A transient first-request
failure must be diagnosed, not waived. This is smoke evidence before review.

## Agent supervisor cleanup follow-up

Agent r2 records PHASE_STEP_LEFTOVER pid2488 comm=daemon after its readiness
failure. Future harness now records each daemon -P supervisor PID immediately,
signals that PID, waits for it and the account's child processes, and checks
pgrep error statuses. It no longer uses pkill by title to stop the controller.
Syntax passed; guest proof pending. Main failure trap still has older best-effort
rc/mock cleanup, so the entire cleanup checklist is not yet cleared.

Source also shows non-debug aigw discards embedded Gateway output (run.go:240ff).
The synthetic token fixture now sets AIGW_DEBUG=true so its RLS post-bind log
wait can observe the event. It uses guest-only fixture values. Syntax passed;
active r2 input unchanged. No base source/frontend changes were needed.

## Agent cleanup and shared budget completion in future harness

The early routing trap now checks controller, rc supervisor/children and mock
cleanup, attempts remaining cleanup after an error, and preserves failure status.
rc startup is tracked explicitly and normal rc stop also waits on its root daemon.
HTTP request inactivity limits now use the same provider deadline/reserve budget
as event waits; the provider still enforces the overall phase deadline.
Final process-absence checks distinguish pgrep no-match(status1) from errors.
All three Agent shell syntax checks passed; these changes are not guest-proven.
No sleep loops, wait_port, ignored ||true cleanup, or numeric event-wait limits
remain in the three current Agent test scripts. That source scan is not a full
independent correctness review or a claim that upstream runtime code never polls.
No base/frontend/backend changes are required. Agent r2 remains in report/export.

Future standalone Gateway RLS waits and requests now use the same provider
RUN_DEADLINE/PHASE_RESERVE budget as Agent; canonical launcher accepts RUN only.
Three shell syntax checks passed. Frozen gateway-rls-smoke-r1 remains on its
original explicit120/60/30 limits. No active inputs or base frontend changed.
Agent r2's last serial marker ROOT_DF_AFTER precedes the provider's test-knob
reads, which print only after completing the whole list; it is still live,
not a terminal export failure. Do not restart it on an observation timeout.

## RLS lifecycle ownership fix

Source review found parent runner cancellation bypassed the intended proxy-before-
RLS stop order. Both port patches now use manager-owned cancellation and reject
already-cancelled creation contexts. The mutex's reason/waiter relationship is
documented. See issue2026-12-22-envoy-host-rls-cancelled-before-proxy-close.md.
300s grace comes from pinned upstream RLS PodSpec policy in both source trees.
Build session37996 runs Gateway then Agent with package/plist/dependency checks.
Prior packages preserved; live guests frozen on the prior controller archives.
The preliminary06:22 source snapshot is superseded for these two patches/docs.
Focused lifecycle tests and forced-kill result handling still require attention.
No base build frontend/backend inputs, staging, signing or policy changed.

Prepared ratelimit_lifecycle_test.go patches for Gateway and Agent vendor host
packages: already-cancelled creation, Close ordering behind proxy exit, and
Delete joining child exit. Channels and testing.T.Deadline provide event waits;
no sleeps or new duration constants. gofmt completed. These are new port patches
only; currently compiling work sources were left unchanged. Compile/guest runs,
red controls and a direct parent-context cancellation pin remain outstanding.
Do not claim the current package rebuild includes executed lifecycle tests.
No base frontend/backend changes are required by these ports unit-test sources.

Added deterministic cancellation-wiring pin TestHostRateLimitDoesNotObserveRunnerDone.
A custom context records Done() access; an intentionally absent executable makes
Create exercise context wiring and fail before launching any process. Direct
WithCancel(parent) consults parent.Done; WithCancel(WithoutCancel(parent)) does
not. Dummy files satisfy only path existence; no TLS operation occurs. This is
a wiring regression pin, not a full live-process drain test. Close/Delete test
errors are now captured and checked. Compile-only session6219 builds Gateway
host tests; no host test execution. Red overlay/guest execution still pending.
Gateway lifecycle package passed check-plist/exact dependency checks; SHA256
46b0bdda6eb851d5786b08b7a799c328531b67c5848ae2e19e239b93f8b2dc5f.
Agent lifecycle rebuild remains in session37996. No base frontend changes.

2026-12-22 06:37 UTC: lifecycle package queue completed successfully. Agent SHA256 ac87dca46b010c33bd400468ac5c69c325322b7d679fa4e3befe3de1253b8426. Gateway lifecycle tests compiled successfully, no host execution. Red overlay compile session21567 started; source/overlay/green hashes retained in lifecycle-tests/compile-inputs.sha256. Checklist remains incomplete; forced-kill reporting and guest red/green evidence still outstanding. No build-bsd/backend changes required.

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

### 2026-12-22 07:18 UTC — basic metric smoke inputs frozen

Prepared guest-input/envoy-basic-metric-r1 and its separate launcher with six
hashed inputs, including current Envoy archive 8633f7e0. Launch checks every
input hash and the package account, uses qlib and the maintained provider, and
rejects abnormal shutdown/watchdog text. Shell syntax passed; not launched.
Evidence inventory: envoy-basic-metric-r1-inputs.json in this directory.

Sessions87986,60392,1344,10456 all confirmed live. Process inspection confirms
QEMU for corrected Agent, Gateway and clean builder; serial logs show boot or
provider baseline, not application verdicts. Do not restart these jobs.
No production source or base build frontend/backend changes this turn.

### 2026-12-22 07:22 UTC — SPIRE future fixture event waits

Removed readiness polling and fixed80second rotation sleep from SPIRE r3.
SPIRE startup waits for the post-bind Unix API log, then performs one health
check. Backend uses its post-listen marker; each Envoy role uses a separate
loopback StatsD receiver and workers_started gauge, then one functional fetch.
Rotation watches accepted SDS updates logged after secret callbacks complete,
reads /certs once per event, and retains changed-SVID-serial plus post-rotation
mTLS assertions. Bundle events or baseline races can leave the serial unchanged;
only a new accepted event permits another read. All waits share provider budget.

Extended future guest-event-wait with match-after byte cursors, complete-line
consumption, truncated-log rejection, and cursor output. Added guest-only smoke
checks for old-event exclusion, producer exit, invalid offsets, truncation, and
legacy literal behavior. Compilation with Wall/Wextra/Werror and shell syntax
passed. These new checks have NOT executed yet. Frozen active inputs and the
already prepared basic metric r1 retain their original helper binaries.
Hashes/source basis: envoy-spire-event-waits.json. Gateway live-update polling
still remains; checklist is not cleared. No production ports or base build
frontend/backend changes required.

Gateway RLS/certgen r2 serial now reports CERTGEN_LOCAL_REGRESSION_PASS,
AGENT_LIFECYCLE_PASS, and installed-package localhost certificate verification.
RLS requests and final export/shutdown verdict remain pending.

### 2026-12-22 07:25 UTC — SPIRE inputs frozen; Gateway event ordering review

Prepared envoy-spire-events-r3 with eight hashed inputs, including the current
Envoy/SPIRE packages, metric receiver, updated event helper and cursor smoke.
Launcher checks the hashes and package account before makefs, uses maintained
provider/qlib, and rejects abnormal shutdown. Syntax passed; NOT launched.
Inventory: envoy-spire-events-r3-inputs.json.

Gateway readiness research: existing EnvoyProxy bootstrap Merge can supply
the StatsD sink without a production patch (host proxy_infra.go uses
BuildProxyArgs, common/proxy_args.go applies bootstrap overrides). A simple
accepted xDS log or EDS update_success metric is not a proven worker barrier:
cluster_manager_impl.cc posts updates to worker threads. server.cc merges
histograms on workers before flushing, but an update may arrive during an
in-flight merge and be included in the later counter snapshot. Therefore
do not replace live-update polling with a single accepted-update event.
The remaining Gateway fixture is unchanged until that ordering is handled.

Active sessions87986,60392,1344,10456 confirmed live; latest cleanbuilder
serial shows dependency installation, corrected Agent reached extra-script,
Gateway serial has certificate/lifecycle passes but no RLS request verdict.
No production or base frontend/backend changes required this turn.

### 2026-12-22 07:28 UTC — Gateway route fixture events and basic smoke launch

Future Gateway routing/live-update fixture no longer polls or sleeps. It uses
a test-only EnvoyProxy bootstrap Merge for the loopback StatsD sink; backend
readiness uses post-bind log events. Initial worker readiness and the backend
mutation use metric events. After a positive cluster update_success counter,
two subsequent workers_started gauges exclude the current flush and require
a later worker histogram-merge completion. Exact backend A/B responses and
unchanged controller/Envoy PIDs remain required, with one request per assertion.
Initialization metrics are drained before mutation. This closes the ordering
gap identified last turn at the fixture-design level; it is not runtime proof.

Syntax checks passed. Receiver/helper cleanup is checked; future launcher
includes both helpers and the cursor smoke. Hashes and source basis are in
envoy-gateway-event-waits.json. Dedicated source review and new-harness smoke
remain pending. No production port/base/frontend changes required.

Started frozen basic Envoy metric smoke session37044 using launcher
EW/launchers/envoy-basic-metric-r1.sh. Log EW/envoy-basic-metric-r1.log;
provider input/kernel checks passed and image preparation is underway.
Existing sessions87986,60392,1344,10456 remain live and unchanged.

### 2026-12-22 07:30 UTC — standalone RLS future readiness and cleanup

Future RLS fixture now uses the supported EnvoyProxy bootstrap merge to emit
worker-ready metrics, replacing its early initialization-progress log wait.
Added Redis/controller PID validation before signal/wait use and checked direct
mock/receiver wait statuses. Canonical future launcher includes the receiver.
Six-resource YAML and nested bootstrap parsed; observer reference and loopback
address checked. Shell syntax passed. Active RLS r2 launcher/inputs unchanged.
No runtime verdict for the changed fixture yet. Evidence hashes:
envoy-gateway-rls-readiness-events.json. No production/base frontend changes.

Latest active sessions87986,60392,1344,10456,37044 confirmed live. Cleanbuilder
has reached OpenJDK/Bazel/Linux dependency installation; Agent extra-script
phase has no application verdict yet. Disk currently197GiB available.
Completion audit rows refreshed to avoid stale r2 and pre-certgen claims.

### 2026-12-22 07:33 UTC — Gateway event smoke frozen and port diff check

Frozen nine inputs for envoy-gateway-events-r2, including current three
packages and updated route/helper fixtures. Launcher hash checks, account
verification and abnormal-shutdown rejection retained; syntax passed. Not
launched. Inventory: envoy-gateway-events-r2-inputs.json.

Both isolated worktrees passed git diff --check for tracked changes. New
untracked port directories are outside that command coverage; do not treat
this as a full source review. No commits or owner checkout changes.

Cleanbuilder r3 serial advanced through all dependency installation to
CLEAN_BUILDER_PHASE_EXTRACT_PORTS. The old RLS r1 missing-Service error was
traced to kubernetes/controller.go:548-554: the not-found error is logged and
processing continues; only transient errors return early. This source fact
does not establish the remaining RLS startup cause or a runtime pass.
No production/base frontend/backend changes required this turn.

### 2026-12-22 07:38 UTC — watched-log creation race fixed in future fixtures

Source inspection found that background shell redirections can execute after
the parent starts guest-event-wait, whose fopen fails immediately if the log
is absent. Future basic/Gateway/SPIRE/RLS/Agent fixtures now create watched
background logs before launching their helpers (11 launch sites, including
the three-role SPIRE receiver function). Foreground daemon invocations already
perform their shell redirection before returning. Shell syntax checks passed;
no runtime validation of the fix yet. Existing active inputs unchanged.

Prepared corrected unlaunched candidates envoy-spire-events-r4 and
envoy-gateway-events-r3. They supersede unlaunched spire-events-r3 and
gateway-events-r2; use the new launchers. Prior candidates preserved. Immutable
package/helper inputs share hard links; changed fixture scripts have separate
inodes. Inventories named after the new runs in this review directory.
No production/base frontend/backend change required.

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

### 2026-12-22 07:55 UTC — Agent mock/health collision confirmed

Old-archive Agent r3 hit event wait deadline and began printing token-run
diagnostics. They confirm MCP mock8081 occupied Gateway file-provider health
port8081. Future mock/readiness/config URL moved to8082; shell syntax passed.
Active r3/r4 inputs unchanged. This does not establish the token-timeout cause;
no localhost certificate failure appeared in the inspected excerpt. Issue:
2026-12-22-agent-guest-mcp-mock-collides-with-gateway-health.md. The07:42 source
snapshot predates this single harness edit; package sources unchanged.
No base frontend/backend change required. Basic metric smoke still exporting.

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

## Host SDS identity correction — 2026-12-22 08:09 UTC

Both Gateway and Agent vendored host SDS now select localhost to match Custom-provider certificates. Kubernetes keeps envoy-gateway. Added actual-SDS-to-certificate and Kubernetes compatibility pins; green/red compile queue 57129 is active. No guest evidence claimed yet; current packages predate the fix. No new waits or cleanup paths. /usr/src and build-bsd integration are not affected by this application-only identity selection. Review remains pending.

SDS compile queue 57129 completed exit0 (Gateway/Agent, green/red). Archived previous packages under artifact-history/pre-host-sds-identity, with hashes checked. Rebuild queue 87599 exited143 in q_wait_line helper cleanup before any build; recorded in 2026-12-22-qlib-wait-line-errexit-cleanup.md. Success-event already present; unique rebuild queue r2/session20873 started. Guest smoke scripts prepared and shell syntax checked, not launched yet.

## Takeover hand-back for independent code review — 2026-12-22 21:20 UTC

State: implementer hand-back. Not reviewed, not qualified. Final application
qualification (Gateway native RLS, Agent token budgets, clean-builder
fresh-cache proof) deliberately NOT run; it waits for the review verdict.

Commits (local, not pushed; base 53c964413a91):
- /usr/obj/5BSD-ports-envoy, www/envoy-current:
  5d2b1e164bfdef368f273042e9458a234433d78f www/envoy 1.40.2 (Bazel 9).
- /usr/obj/5BSD-ports-envoygw, net/envoy-gateway:
  56ba30955de3affc86575f3491e7e53be4a3fbab net/envoy-ratelimit,
  a0d9043986b8f26304f0881dec791be90bc67ef5 net/envoy-gateway,
  0c52a2ef39009a55d9e10d90039ff4bfcbf0185e net/agent-router.
Snapshot: /home/koryheard/5bsd-designs/reviews/envoy-source-snapshot-20261222T211453Z
(manifest sha256 b0e545477f7c6e655bae02a5fc5716f2dd379cd7d58d495a5ee04c3e8e95e7a6,
104 files; pointer envoy-source-snapshot-current.json).

### Waits and time
- No polling, sleep loops or guessed timeouts in the port patches, rc
  scripts or the regression harness: done. The managed RLS child is joined
  through a `done` channel; stop is SIGTERM, then exec's WaitDelay.
- Queue scripts use qlib.sh (q_begin/q_step/q_build/q_guest/q_wait_line): done.
  No `pwait` on an argument.
- Magic constants: PARTLY. `rateLimitShutdownGrace` 300 s is named and cites
  the Kubernetes RLS PodSpec grace. Open for the reviewer: the Agent's
  rate-limit `Timeout` is a literal "1s" (patch-cmd_aigw_run.go), and the
  managed RLS loopback ports 18080-18082 and xDS 18001 are fixed literals
  (documented in README.5BSD, not configurable).
- Atomics/locks: `rateLimitMu` guards `rateLimitProcess` in host/infra.go
  (one lock, stated in the patch); no lock order (single lock): done.

### Correctness traps
- Path-based operations: n/a for kernel identity rules. The offline loader
  reads ca.crt/tls.crt/tls.key by path under the provider's CertDir
  (0700 dir, 0600 files written by patch-internal_utils_file_file.go).
- Undo/cleanup results checked: done for the RLS child (Wait errors kept,
  WaitDelay's forced kill reported; pinned by ratelimit_lifecycle_test).
- Use after ownership transfer: n/a.
- Concurrent instances: NOT DONE by design; fixed loopback ports mean two
  Gateway instances with managed RLS on one host collide. Reviewer item.
- Copyout under locks, errno order: n/a (no kernel change).

### Tests
- Pins red without the fix and green at the tip: done in a guest
  (envoy-regress-r3, VM_CLEAN, EXTRA_SCRIPT_STATUS=0):
  - host SDS identity, Gateway and Agent: green; red with red/infra-red.go
    (sha256 6ff16ff4..., overlay) fails TestHostSdsCertificateIdentity.
  - offline-provider TLS secrets, Gateway and Agent: green; red with
    red/controller_offline-red.go (bc6a3914..., upstream's file) fails
    TestHostOfflineSecretsUseInstalledCredentials.
  - Envoy PGV validation: the rebuilt package rejects bad-stat-prefix.yaml
    and bad-port.yaml with "Proto constraint validation failed"; the archived
    pre-fix package (8633f7e0...) accepts both.
  Binary hashes: regress-20261222/SHA256.binaries; frozen input hashes:
  regress-20261222/input-envoy-regress-r3.sha256.
  Cannot be red here: ratelimit_lifecycle_test and certgen_local_host_test
  were not paired in a guest in this session (compiled by the port's
  do-test target only in earlier sessions; not re-run by me).
- One-line failure reasons: n/a (Go tests, not ATF).
- Processes found by pid: done in the patches (the child is held by handle).
- Branch-vs-dev pair: n/a (new ports; no base suite touched).
- Bazel needs: n/a for base. The Envoy port's own Bazel build is in the port.

### Text
- Comments/READMEs say what the code does: done, with one flagged
  statement for the reviewer: net/envoy-gateway/README.5BSD line 12 says the
  rc service "is not guest-qualified yet" (true today).
- `.Dd`/design rev: n/a.
- Commits each build: the three Gateway-branch commits are ordered
  ratelimit, gateway, agent; each adds one port plus its UID/GID and
  net/Makefile lines. Only the tips were built as packages. Trailer is
  only Co-Authored-By.
- /usr/src untouched; /usr/obj/5BSD-ports untouched: done.

### Guest runs
- Results read from serial.log and exported files: done (r1, r2, r3).
  r1 failed (harness: testdata path), r2 failed (harness: Envoy parses by
  file extension; plus the rc.shutdown watchdog), r3 passed. Both failures
  are recorded in the Desktop handoff; the shutdown watchdog is recorded,
  not root-caused, in
  /home/koryheard/5bsd-issues/2026-12-22-envoy-spire-guest-cron-shutdown-watchdog.md.
- Wrapper exit status: launch.sh fails the run on EXTRA_SCRIPT_STATUS != 0,
  on a missing ENVOY_REGRESS_ALL_PASS, and on a shutdown watchdog line.
- Dev side of a pair / one checkout: n/a (no base tests; the stage is the
  OpenStack session's guest-stage, hash recorded per run).

### Found and fixed in this session
- The inherited patch-source_common_protobuf_utility.h compiled out
  `MessageUtil::validate` PGV checks (`#if notyet`). Removed; Envoy rebuilt
  (queue envoy-pgv-rebuild rc=0); pinned by the PGV guest step above.

### Still unqualified
Gateway native-RLS runtime; Agent Router token budgets; clean-builder
fresh-cache proof (the offline split under clean-builder/ is prepared, not
run); BoringSSL/ELF identity on a clean-built artifact; rc service runtime
for envoy_gateway and agent_router; independent review; combining the two
branches (UIDs/GIDs lines 414/415 are adjacent and conflict textually).

## Fix round 1 (after envoy-ports-review-1.md), started 2026-12-22

Work directory: /usr/obj/5BSD-envoy-work/r2 (EW/r2). No guest ran in this
round; section 7 waits for the re-check verdict.

### www/envoy, per finding

Commits on `www/envoy-current` above the reviewed 5d2b1e164bf:
dc59d3c1276 (rc check, loopback sample), 2d794af69c9 (patch cleanup),
2838222863f (closure in distinfo, offline build), a2ec69a3a90 (README), 958c6ededab (the restart check, on top).

- H1 (agreed, fixed): `post-fetch` is gone. The first code that touches a
  dependency is `files/bazel-seed.sh` in `post-extract`, after `checksum`.
  A wrong or missing distinfo entry stops the fetch: r2/logs/port-fetch-1.log
  FETCH1_RC=1 (old distinfo refused).
- H2 (agreed, fixed): fetch twice, rc 0 both times: port-fetch-2.log (from an
  empty DISTDIR), port-fetch-3.log; checksum rc 0 both times.
- H3 (agreed, worse than stated): 1093 dependency files are distfiles with
  size and SHA-256. The review named Bazel's downloader only. Two repository
  rules use the network outside it: gazelle's fetch_repo (`go mod download`,
  18 files) and aspect_tools_telemetry (one curl POST). So
  `--repository_disable_download` alone never made the round-1 build
  offline. Now GOPROXY names a file:// proxy seeded from distfiles and
  DO_NOT_TRACK=1 is set. Offline `bazel fetch` of the target passes twice:
  offline-fetch-1.log, offline-fetch-2.log (OFFLINE_FETCH_RC=0; 1356
  packages, 47280 targets). Limit: on the host nothing in the kernel blocks
  the network; the proxies are dead and the downloader is off. The guest
  build without a network interface is section 7 (1).
- Dependencies without a stable upstream URL: 40 GitHub generated
  `/archive/` files (README.5BSD "Dependency closure"; sizes in
  r2/gen/out/urls.tsv, class `generated`). They are pinned by SHA-256, as a
  USE_GITHUB tarball is, but GitHub does not promise stable bytes. No other
  file was found that Bazel produces rather than downloads.
- cargo-bazel (review text refined): the Linux binary with hash
  352c66d5... is also inside the rules_rust 0.74.0 release archive, which is a
  checksummed distfile. The port no longer downloads or needs it. The
  execute log of the offline fetch has 21 events: java -XshowSettings and 20
  gazelle/Go events (r2/logs/offtest1-audit).
- The Go SDK (dl.google.com, 70293305 bytes, in distinfo) is a prebuilt
  FreeBSD toolchain that the build executes.
- M8 (agreed, fixed): the module table, its origin (upstream main at
  4f5e668583b) and the reason are in README.5BSD. Correction to round 1's own
  text: that commit is the Bazel 9.3.1 bump and does not itself change
  MODULE.bazel. The c-ares change is the port's own and its reason was not
  recorded. Fixed python3.12 path replaced with PYTHON_CMD.
- Patches (agreed, fixed): port-extract-patch-2.log, rc 0, no fuzz, offset or
  reject.
- M9: see the combined tree below. M10: MAINTAINER kory@5bsd.org.
- L1: five no-op patches deleted, two regenerated. L2: said in 2d794af69c9.
  L3: sample binds loopback; the check uses a name Envoy parses as YAML.
  L4: envoy.in validates before start and restart (not yet run in a guest).
  L6: FETCH_DEPENDS removed. L11: see the Gateway branch.

Known and not changed: DEVELOPER builds print "please use USE_GITHUB" for
the 40 archive URLs; the ports fetch does not verify TLS peers, so integrity
rests on distinfo (framework default); the libevent function macros were
checked by reading and by the build, not by a probe of each one.

Disclosure: the generator run that produced the lock and list had no
DO_NOT_TRACK and sent one telemetry POST to telemetry2.aspect.build
(architecture, Bazel version, dependency names, OS, hashed repository id;
user, org and shell were null). The round-1 networked fetches did the same.

### net/ ports, fix round 1 (committed 2026-12-23 by the takeover session)

The round was written by the previous session and parked at 01:56 UTC
uncommitted and uncompiled. Taken over 2026-12-23 18:00 UTC:

- Commits on `net/envoy-gateway` above 00d079900e5: a797e80b47f
  (envoy-ratelimit), faeb225cbe6 (envoy-gateway, top README), 9c7db583c0e
  (agent-router). Per-finding answers are in the commit messages.
- Reconstruction: a fresh `make patch` of the three ports from the port
  files reproduces the patched trees byte for byte
  (/usr/obj/5BSD-envoygw-work/r2/recon-1223/recon.log, RECON_SAME x3).
- Compile (build, vet, green and red test binaries, nothing run):
  compile-1223 stopped at once (compile.sh had `src=... gw=$src` on one line,
  which sh expands before assigning; the round's c1/c2 never ran); 1223b
  failed vet on a duplicated `adminAddress` field and assert pair in
  agent-router's run_test.go patch (fixed in the tree and the patch
  regenerated); 1223c COMPILE_DONE failures=0, 37 test binaries,
  r2/SHA256.binaries.
- Not done: M9 (combine after www/envoy), package builds, any guest run.
- Checklist: no polling or guessed timeouts added (the stop grace comes
  from rcshutdown_timeout; the 1s aigw timeout is now a documented flag);
  red overlays exist for M1 (exit, runner, aigw), M2, M3 (pdeath, grace),
  M4; no red for M5/M7 (listener addresses; covered by config tests only);
  text: READMEs updated in the same commits; trailer per AGENTS.md.
