# Fabric admission integration

Draft, 2026-12-22. Component implemented; not wired, reviewed or enabled.

`fabric_admission_bind` accepts parser-validated immutable configuration,
exact broker label and trusted launched-main/uniqueid/execgen/prison metadata.
Only an explicit agent, compute or hypervisor role is admitted. It returns
EACCES for absent proof or role and leaves output unchanged on failure. No
ambient/default/admin role bypass exists. Configuration disabled is refused.

`fabric_admission_check` compares the original request audit token against
the admitted uniqueid, execgen and prison, returning EPERM on absence or
mismatch. Imageid alone, UID, PID and a coalition label do not replace the
binding. The component owns no descriptor, starts no thread and changes no
ordinary service rights. Session role/identity is copied, not borrowed.

## Required integration

1. Integrate reviewed broker metadata/ABI changes and matching SDK.
2. The Fabric listener validates service_name against the listener before
   translating service_identity into fabric_launch_identity. The launched_main
   boolean comes only from SERVICE_IDENTITY_F_LAUNCH_MAIN, never payload data.
   A missing modern identity refuses Fabric admission; log EACCES.
3. Transfer immutable fabric_admission with the session to the shared worker
   over the trusted private handoff. Do not reconstruct it from later requests.
4. Before each dispatch or idempotency lookup, obtain the original message via
   fidl_bsd_request_native and channel_message_audit_token, then call the check.
   Missing token/mismatch refuses EPERM before any work is queued or replayed.
5. Call fabric_admission_authorize for the typed handler method; it combines
   original-token binding and the explicit role policy before any work. Preserve ordinary NetworkStack label grants as specified.
6. Wire six listeners, worker/keeper/journal lifecycle and recovery; remove the
   runtime gate only when the whole supported path and qualifications exist.

Two pure tests pass with constructed tokens and configuration. Full provider
links with libbsm and NOW/PIE, without RPATH. These tests do not prove broker
translation, real channel stamping, handoff, dispatcher coverage or role-method
mapping. Source-hashed details: openstack-fabric-admission-evidence-20261222.json.
Independent review, guest/red/control evidence and matching SDK remain pending.

## Method policy draft and client compatibility

The combined authorizer now checks identity first and refuses unknown methods.

| Methods | Roles |
|---|---|
| GetProtocolInfo | agent, compute, hypervisor |
| GetPort | agent, compute |
| EnsureNetwork, DeleteNetwork, BindPort, UpdatePortPolicy, UpdateRemoteGroup, UnbindPort, Snapshot, Watch | agent |
| PlugPort, UnplugPort | compute |
| OpenPortData | hypervisor |

GetProtocolInfo is a common handshake in networkcmp_fabric_client_open, not
an agent-only operation. GetPort is used by the existing Neutron agent in
process_port_ready and process_port_delete, in addition to compute. The design
lists it under compute but also specifies client recovery by Snapshot/GetPort.
The draft matrix makes these read needs explicit; review must confirm them.
No mutation privilege is broadened for the other roles.

All three pure admission cases and the provider link pass at this revision.
The provider tree still lacks channel_message_audit_token; the FSB followup
has it, as does its staged SDK. The final adapter must consume that reviewed
libchannel API, not reconstruct a token by PID or accept a cached/payload
identity. Current helpers remain unwired and Fabric remains disabled.
Evidence: openstack-fabric-method-policy-evidence-20261222.json.

## Request adapter and libchannel prerequisite integrated in draft tree

The provider tree now contains the exact four-file libchannel change from
FSB commit 990041ed221 (all four files byte-compared with the donor). It saves
the native chan_stamp.cs_token in the opaque message and exposes a read-only
accessor; legacy messages have no full token. This import is draft integration,
not an independent review or live-runtime approval.

fabric_admission_request calls fidl_bsd_request_native followed by
channel_message_audit_token on every request, fails EPERM on missing or
unreadable stamps, then invokes the combined sender/method check. It performs
no PID lookup and reads no payload identity. Four pure cases pass, including
mock boundary checks for a changed sender between calls. The new libchannel
and its maintained test program compile; no live channel case ran. Provider
links against the new libchannel with NOW/PIE and no RPATH. Generated-handler
wrappers, broker metadata translation, private handoff and worker lifecycle
are still pending. Earlier notes about the missing accessor describe the
pre-import state. Evidence: openstack-fabric-request-adapter-evidence-20261222.json.

## Guarded generated-handler binding implemented

fabric_dispatch_bind wraps all 13 generated Fabric callbacks and requires a
complete operation table. Each wrapper calls fabric_admission_request before
it delegates, including reads and negotiation. Denials use the method's errno
arm; GetProtocolInfo has no such arm and uses an error epitaph. Failed replies
close the connection. Immutable session admission and the operation table are
copied; the operation context remains borrowed.

Generated binding constructs request/event callbacks separately, so an
allocation failure could follow partial registration. The wrapper closes the
connection before freeing its context on binder failure. Caller still owns
connection destruction. After success, caller destroys the connection and
drains all delegated work before freeing the guard. No new thread, wait or
cancellation path is introduced. Bind is restricted to a fresh connection on
its dispatch thread.

Both typed mock tests pass and provider relinks. This is actual wrapper code
around the generated binder, tested with a mocked binder/authorizer/replies;
it is not a real transport run. Main startup has not yet instantiated it and
the 13 operation handlers are not supplied. Runtime gate remains closed.
Evidence: openstack-fabric-dispatch-evidence-20261222.json.

## Broker identity translation and coordinated SDK draft

fabric_admission_from_service now consumes service_identity directly. The
provider's own listener name must be Fabric, accepted service_name must match,
size must be the modern layout, flags must carry only launched-main proof,
imageid/process IDs must be nonzero and reserved bytes zero. It then binds the
exact configured label and role. Ordinary rights, including all/admin rights,
do not substitute for proof. Legacy metadata fails EACCES before extended
fields are read. Failures preserve the output admission state.

The provider tree now includes the isolated libservice identity/negotiation
changes and private helpers. Unrelated FSB supervision APIs were not imported.
Because the shared wire header grew, the older broker in this tree also gained
notification format negotiation; otherwise it would send enlarged notices to
legacy providers. This broker still produces NO launched-main proof. Full FSB
launch-token integration remains mandatory; this is not a replacement for it.

Five library identity cases, five Fabric admission cases and one broker format
case pass. libservice, SwitchBoard and BSDNetwork compile/link with explicit
new libraries. No live metadata propagation or guest proof was run. Main
startup has not yet called the adapter or dispatcher. Runtime stays disabled.
Evidence: openstack-fabric-broker-identity-evidence-20261222.json.

## Session lifecycle composition

fabric_session_create now composes broker admission, service_harden_fd,
explicit-limit FIDL connection creation and guarded dispatch binding. It
consumes its fd on every outcome and clears output on failure. After connection
creation the runtime owns the fd; cleanup destroys the connection. The session
copies admission and owns its guard, borrowing the operation context.

All lifecycle calls belong to the event-loop thread. Before submitting work,
the operation handler takes a hold and retains/copies its request and payload;
a failed submission releases that hold. Completion releases it only after
commit/unwind and the reply attempt. Disconnect closes transport, admits no
new holds and leaves queued work/holds intact. Destroy returns EBUSY while
holds remain; after draining, outside any callback, it destroys the connection
then guard. The worker's pending session table must count draining sessions
against its bounds; this table is not implemented yet.

Two tests with actual pipes and mocked transport/setup boundaries pass; provider
relinks with NOW/PIE. No real worker, descriptor handoff or mutation was run.
Startup and all operation handlers still require wiring, including actual
hold/release use. Runtime remains disabled. Evidence:
openstack-fabric-session-evidence-20261222.json.

## Common admission reservations — 2026-12-22

`session_budget.c` now supplies main's ordinary worker accounting: 4096 total, 64 per label, copied label and monotonic reservation IDs. Reserve precedes fork. Startup failure returns the reservation; observed process exit releases it. Unknown/duplicate releases cannot retire a newer reservation. Worker-watch kill/reap errors stop normal acceptance and retain the worker for shutdown.

Fabric/Stack handoff must reserve from this same main table, carry the reservation ID over the trusted control channel, and retain it until the worker reports a fully drained session. Disconnect alone is insufficient. Main must validate each close report against the current worker generation and outstanding handoffs; table IDs alone do not authenticate the sender. On worker death, release only its handoff records after death is observed. The table is not a replacement for that registry or wire protocol, which remain pending.

Three pure table cases pass; worker_test compiles; provider relinks. No real handoff/drain qualification claimed. Evidence: `openstack-session-budget-evidence-20261222.json`.

## Full FSB prerequisite imported — 2026-12-22

The earlier missing-launch-proof source gap is now closed: the provider tree contains the complete FSB prerequisite through 47ad6f51863 and current followup identity export, format compatibility and fixture invocation correction. All prerequisite files match the donor followup tree byte-for-byte. The launcher records the child token before opening its gate; the broker latches the post-exec identity and exports it from the original lookup message. No replacement identity heuristic was introduced. Ordinary unrestricted rights defaults remain unchanged.

Library, full SwitchBoard, BSDNetwork, nine broker test programs, service test programs and FSB guest helpers build. Twelve pure identity/format checks pass. Real launch/lookup/accept/request propagation, source review and matching-SDK guest qualification remain pending. Evidence: `openstack-fsb-integration-evidence-20261222.json`.

## Worker session records and drain reporting — 2026-12-22

`fabric_sessions.c` now owns bounded records of production `fabric_session` instances. Main's monotonically increasing reservation IDs are carried into adoption; failed adoption consumes an ID, so replay cannot silently make another session. The worker table has at most NETWORKCMP_MAX_WORKERS records, including disconnected and unreported drained entries. Main must still reserve the combined total/per-label budget first.

After transport/pool events, outside callbacks, `next_drained` destroys only errored sessions whose holds have drained. It retains the ID until `reported` follows a successful private-control notification send. A failed send retries the same pending ID. A busy disconnected session does not prevent other sessions from draining. Event identifiers must use reservation IDs, not borrowed session addresses. Main must validate reports against its handoff registry/current worker before releasing the reservation. This control protocol, worker bootstrap and actual operation submission remain pending.

Five pure session/table cases pass; provider build r21 passes. Evidence: `openstack-fabric-session-table-evidence-20261222.json`.

## Private control codec — 2026-12-22

`fabric_control.c` supplies native same-build handoff (800 bytes) and adoption/drain status (32 bytes) event messages. Main and worker must pin their peer from a trusted bootstrap process descriptor and assign a nonzero worker generation. Each receive compares the original kernel token's uniqueid/execgen/prison with that pin and the packet generation with the current worker, then validates shape and contents before taking any attached descriptor. A handoff preserves accepted identity fields and rights, canonicalizes string tails, and requests a single channel FD move with locked inheritance. Failure before successful send retains sender ownership; validation failure retains message ownership.

Required next wiring: main reserves and records the ID before send; worker adopts exactly once and sends ADOPTED after ownership is settled; main keeps successful reservations until DRAINED or observed worker death. Worker retains drained records until successful notification send. Protocol errors or a broken private channel must stop ordinary processing and trigger worker teardown/reconciliation; do not drop reservations based on an uncorrelated report. A queued successful send is not proof the peer processed it. Configure finite outgoing message/byte/FD bounds and drive flush readiness. The codec does not implement that registry/bootstrap/event loop.

Three pure mocked transport cases and provider build r22 pass. Real channel stamping/move/lock behavior remains guest qualification. Evidence: `openstack-fabric-control-evidence-20261222.json`.

## Main-side handoff registry — 2026-12-22

`fabric_handoffs.c` now composes real broker-role admission, the common `network_session_budget` and private control send/decode APIs. Each worker incarnation has a copied peer pin and bounded records. Main reserves before send; success leaves a pending record and consumes the accepted endpoint, while failed send returns the reservation and leaves fd ownership with the caller. ADOPTED(0) makes it active; ADOPTED(error) may retire only a pending record; DRAINED may retire only an active record. Unknown, duplicate and out-of-order reports return protocol errors without freeing capacity.

Worker-exit cleanup is explicit and terminal. Its caller must observe actual process-descriptor exit, stop control dispatch and destroy the control channel (including any queued handoff endpoint copies), then call `fabric_handoffs_worker_exited` before accepting more work. The registry does not own or destroy that channel. Channel failure alone is not worker death. Exit retires only this registry's reservations, preserving ordinary workers and other worker incarnations.

Four pure cases cover send rollback, status order/correlation, per-worker exit isolation and combined ordinary/Fabric per-label/global limits. Provider r23 builds. Main callbacks/bootstrap remain unwired. Evidence: `openstack-fabric-handoffs-evidence-20261222.json`.

## Dedicated worker event loop — 2026-12-22

`fabric_worker.c` now composes the control codec, session table and bounded pool in a dedicated-child kqueue loop. Per-session operation contexts expose the session hold, pool, private control and caller-owned operation state. Control messages are authenticated before adoption. Adoption replies are retained until queued; client read watches start afterward. Disconnected sessions keep their work holds; pool completions run on the event-loop thread before sessions retire. Drain reports retain their records on backpressure. Writable watches are enabled only while output is queued; no polling timer. Unexpected control requests and fatal private/internal errors exit the worker for keeper/journal reconciliation.

The entry requires explicit limits, complete handlers and completion/readiness callbacks. It applies EXTERNAL|NOFORK|NOEXEC and capability mode before creating pool threads. Bootstrap must still establish the actual main pin, native bounded channel and retained network gate before any NOPRIVS ancestry. The spawner should use its at-fork cleanup plus protection without dropping the retained capprotect descriptor it must pass to future child workers; `service_worker_enter_capability_mode` drops that descriptor and is appropriate for the final worker, not the long-lived spawner. No listener belongs in either child. Recovery must be coordinated before public admission readiness.

Provider r26 builds; two existing dispatch tests pass after factoring complete-handler validation. The event loop itself has not run and has no runtime verdict. Required next work includes reactor failure/backpressure checks, spawner/bootstrap/main integration, real operation callbacks and guest qualification. Evidence: `openstack-fabric-worker-evidence-20261222.json`.

## Worker reactor helper smoke — 2026-12-22

Three pure cases now call production worker helpers directly: adoption/drain reply backpressure and client write-watch transitions; rejected/stale handoffs and terminal status failures; job-completion draining and callback error propagation. Collaborators and kevent registration are mocked; pipe FD ownership is real. The process entry and protection function are absent from the test executable, confirmed with nm. This improves component coverage but does not execute the blocking event loop, fork/bootstrap, native channels or concurrent jobs. Evidence: `openstack-fabric-worker-reactor-evidence-20261222.json`.

## Dedicated spawner and transfer contract — 2026-12-22

`fabric_spawner_run` is now compiled into the provider. It is intended as the pre-NOPRIVS child, applies EXTERNAL|NOEXEC and cap_enter while retaining the inherited protection handle for replacement forks. Its native private protocol permits one outstanding launch request and one queued 32-byte reply holding at most two descriptors. Original kernel tokens are compared with the bootstrap main/spawner pin. Worker generations increase strictly, including refused attempts. A launch reply carries no claimed worker identity: main reads the attached process descriptor to construct the worker pin.

The spawner duplicates and hardens a private supervision descriptor before moving the worker process descriptor and its main control endpoint. The spawn primitive now uses XFER_ONCE for exported handles; its previous transfer-disabled hardening would prevent this path. The retained supervision duplicate is transfer-disabled. A new worker is refused EBUSY while the old one is alive. A nonblocking descriptor wait during START resolves the race with exit-event delivery; no timeout/poll loop is used. Post-fork setup errors and failed exit observation are terminal and retain handles for cleanup in the spawner. Main must treat spawner death as a unit failure.

Six spawner helper cases and four updated spawn parent-path cases pass. Provider r28 builds with NOW/PIE and no RPATH. The first spawner fixture run failed because sequential duplicate/close operations reused an FD number; fixed fixture r2 duplicates both before closing sources. Process entry/protection and actual IPC are not exercised. Maintained Makefiles, manual and test README updated; build frontend requires no new input or policy. Evidence: `openstack-fabric-spawner-evidence-20261222.json`.

Next integration: create and pin the spawner after provider authorization but before main NOPRIVS; immediately harden any locally retained bootstrap handles against transfer; construct explicitly bounded channels; track the spawner and worker process descriptors in main; wire worker readiness/recovery and complete operations before public admission. A successful launch does not establish readiness. Main does not yet invoke the spawner and the Fabric gate stays disabled. Guest proof must include real two-descriptor transfer, no inherited listeners, retained network/protection authority, no overlapping replacement workers, spawner death ending the unit, and recovery without losing kept ports.

## Main-side supervisor API — 2026-12-22

`fabric_supervisor_create` now composes pre-NOPRIVS spawner creation, trusted self/spawner pins, local bootstrap hardening, bounded native control, process/channel watches and the first asynchronous worker launch. The main event loop calls `fabric_supervisor_event` and `fabric_supervisor_sync` before waiting after application sends. Config, kqueue and the common ordinary/Fabric session budget are borrowed; the supervisor owns its children and channels. Callback code is immutable local bootstrap input, never supplied over IPC.

Each successful launch creates a worker handoff registry but keeps it inaccessible until recovery explicitly calls `fabric_supervisor_mark_ready` for that generation. Original worker tokens are checked before the application message callback, which must validate its full protocol/generation. A worker-channel failure disables its read/write watches and requests SIGKILL without blocking main. Only confirmed process-descriptor exit permits channel/queued-FD destruction, immediate release of that worker's reservations, the recovery coordinator's exit notification and a replacement request. Keeper objects are not owned or closed here. Spawner failure is fatal to the unit. Teardown may block, and retains the object/remaining handles on failure.

Two lifetime corrections accompany integration: private children no longer use PD_DAEMON, so dropping the last supervising file reference kills a live child; and launch decoding takes validated handles before querying child identity, retaining them when exit races audit_token_get. An early ESRCH now follows confirmed-exit replacement rather than losing the process handle. The last-close semantics were read in the kernel, not exercised on the host.

Seven supervisor cases, seven spawner cases and four spawn cases pass. Provider r29 builds with NOW/PIE and no RPATH. These are pure/mock component checks, not native process/channel/protection proof. Evidence: `openstack-fabric-supervisor-evidence-20261222.json`. Maintained source/test Makefiles and manual/README updated; no new build-bsd frontend or publication-policy requirements.

Main still does not invoke this API. Next wiring must supply actual worker operation/recovery state, extend worker-side control beyond session handoffs for keeper reconciliation, validate readiness messages, call mark_ready only after recovery and connect listener admission to the shared registry. A successful supervisor creation, launch response or mock test is not cloud readiness. Fabric remains disabled until this path and its guest qualification exist.

## Authenticated recovery readiness — 2026-12-22

This supersedes the direct supervisor mark_ready API above. The worker bootstrap callback now starts recovery; returning zero does not authorize session handoffs. It receives a borrowed worker handle, control channel and pool. After durable object/journal reconciliation and its Reconciled event commit, the coordinator calls `fabric_worker_recovered` with that nonzero watermark. The loop retains READY through backpressure, sends it once, and only then permits session handoffs. Original main identity is checked before an optional recovery/keeper event callback; that callback must validate its own full protocol/generation, leave ENOMSG messages untouched and defer owning closes to the pool.

READY is a 32-byte native control event, no descriptors, tied to the exact worker generation in both header generation and ID. Main's supervisor checks the original worker token and full READY envelope before transitioning BOOTSTRAP to READY. A repeated or stale READY is refused. The public main-side mark_ready function is removed; `fabric_supervisor_ready_watermark` and the handoff registry remain unavailable until the authenticated message. Other authenticated control families still require their own complete validation.

All 17 affected component cases pass (4 codec, 5 worker helpers, 8 supervisor), and provider r30 builds NOW/PIE without RPATH. No live process/channel/protection or durable recovery was exercised. Evidence: `openstack-fabric-readiness-evidence-20261222.json`. Existing maintained Makefile targets cover the changed files; manual/README updated, build-bsd frontend and publication policy unchanged.

Remaining: implement typed keeper transfer and slot enumeration/derivation, reconcile authoritative descriptor identity against intent/object records, commit recovered state/journal/events before invoking recovered, and wire main plus complete operations. The provider source currently has the older if_desc API and lacks vnet_desc.h; netstack kernel/API work is staged separately from current /usr/src. Integrate a pinned reviewed source/SDK set rather than adding a private declaration workaround. Main remains unwired and Fabric remains disabled.

## Netstack source integration and public syscall exports — 2026-12-22

Imported 84 pinned networking prerequisite files into /usr/obj/5BSD-openstack-fabric, with inputs and merge records preserved under /usr/obj/5BSD-openstack-work/integration/netstack-20261222-r1. Owner /usr/src remains unchanged; unrelated RCTL, jail-affinity, build and Bazel drafts were excluded. Existing PF capacity changes were preserved. This supersedes the earlier note that vnet_desc.h and current if_desc APIs are missing from the provider.

The first integrated libsys build exposed six missing public exports: vnet_create, vnet_open, ifnet_create_at, ifnet_open_at, ifnet_derive_at and ifnet_create_child. Added these to FBSD_1.9 in Symbol.sys.map. Converted 46 direct syscall invocations in the existing NS1 test to public APIs and added explicit jail/sys linkage. Integrated libsys r2, NS1 test build/link r1 and provider r31 completed rc0. ELF inspection confirms all six public exports and corresponding dynamic imports in NS1; provider has NOW/PIE and no RPATH. No tests were executed for this change.

Evidence: openstack-netstack-integration-evidence-20261222.json. Source review and matching world/kernel guest qualification remain pending; the diagnostic build uses staged dependencies and proves only build/link compatibility. Network gate, CP1 credential provenance, keeper recovery, actual operations and main wiring remain incomplete. Fabric stays disabled. Maintained build targets cover this import; no build-bsd frontend/publication policy change is needed.

## Network gate prerequisite — 2026-12-22

Implemented the approved section 7.4 gate in the isolated provider branch: SYS_GATE_NETWORK 0x2000, SYS_GATE_ALL 0x3ffb, manifest name network, and exactly the 13 listed networking privileges through existing sys_holds_gate. Existing firmware grant stays intact. No ambient network isolation hook was added; default rights behavior is unchanged. MAC/prison checks still precede the grant. Updated the System/Capsule manuals and existing capbundle capability fixture (exact complete mask 0x3ffb).

Parser object r2 builds with -Werror (r1 failed because command-line CFLAGS overrode maintained include paths; fixed command). Kernel object step OS-network-gate-kernel-object-r1 is queued behind the heavy-build lock in live queue PID 19168, waiter 19216, session 77816; do not restart based on waiting alone. Script/log: /tmp/OS-network-gate-build-r2.sh and .log. No runtime tests or guest proof yet. Evidence: openstack-network-gate-evidence-20261222.json.

Next: implement/compile guest authorization pins for this gate, inspect CP1 minter-credential provenance and authority inheritance, then keeper recovery and live provider integration. The gate alone does not complete NB1. Fabric remains disabled. Existing build-bsd/backend targets cover these inputs; no packaging/publication policy changes.

## Network gate guest pins compiled — 2026-12-22

Added tests/sys/mac_capability/network_gate_test.c with four cases: unclaimed, rights_and_revocation, privilege_scope, noprivs. These drop all root uid/gid identities and supplemental groups, enter capmode, and operate only on descriptor-owned network stacks/interfaces. The positive mint combinations collectively check all 13 granted privileges. The scope case pairs datagram success with raw-socket denial and denies unrelated interface rights. DRIVER is EINVAL because it is outside the API mask; this was corrected from an initial EPERM expectation by source inspection before any execution.

Maintained Makefile registers the program as exclusive with jail/sys linkage. Build/link r2 completed rc0; dynamic imports bind vnet_create, ifnet_create_at, ifnet_open_at and jail_socket at FBSD_1.9. No cases were run. Evidence: openstack-network-gate-tests-evidence-20261222.json. Actual interface operations, cross-image token authorization, worker inheritance, matching-world guest runs and red/control proof remain pending. Network gate kernel-object queue PID 19168 / waiter 19216 remains live waiting on heavy-build lock.

This test addition needs no build-bsd frontend or packaging policy change. Continue CP1 descriptor credential provenance and keeper recovery while qualification waits; Fabric remains disabled.

## Keeper recovery inventory — 2026-12-22

fabric_keeper_inspect reads already-admitted owner descriptors by slot and expected interface/VNET kind. It checks owning flags, valid identity fields and INFO rights; network stacks must be network-only and alive. It returns slot, rights, flags, index/generation or jail ID without name lookup, descriptor transfer, derivation or close. Slot plus held descriptor anchors identity; these kernel numeric observations are not globally unique persistent IDs. This helper is not validation/authentication of arbitrary incoming descriptors.

Provider r32 builds rc0 with NOW/PIE and no RPATH. Three pure mock cases pass: inventory, refusals, arguments. Initial fixture compilation failed Wshadow due to same-named globals; r2 corrects those names. No actual kernel descriptor operations or recovery protocol ran. Maintained Makefiles/manual/test README updated; no build-bsd frontend/publication change required. Evidence: openstack-keeper-inventory-evidence-20261222.json.

CP1 status correction: earlier summaries called the design approved, but its Q14 section still records the NOPRIVS exemption as a question. Automatic approval review rejected /tmp/OS-cp1-edit-r1.py before execution because it would change kernel credential propagation/NOPRIVS behavior without specific user approval. No CP1 edits were applied. An explicit approval question is pending; do not execute that proposal without approval. Continue unaffected keeper/worker integration.

## Typed keeper inventory and completed gate object build — 2026-12-22

Keeper acceptance now requires an object kind from the validating admission path and preserves it until slot retirement. fabric_keeper_inspect verifies the expected kind matches the stored kind. New fabric_keeper_inspect_next returns one inspected owner at a time in monotonically increasing slot order; recovery must serialize the whole enumeration with mutations. ENOENT means only table exhaustion; an existing slot whose object has disappeared or is dying reports ESTALE and leaves output/cursor unchanged. No owner is transferred or closed.

Seven affected checks pass: four table/pipe/mock cases and three pure metadata/IOCTL-mock cases. Provider r33 builds rc0 (NOW/PIE, no RPATH). Evidence: openstack-keeper-kinds-evidence-20261222.json. Actual descriptor admission, private inventory transport, derived operational-handle transfer and reconciliation remain unwired. Existing build-bsd/backend targets cover the change; no publication or staging policy changes.

The live network-gate queue completed: OS-network-gate-kernel-object-r1 rc0 at 07:57:30 UTC, -Werror. Updated openstack-network-gate-evidence-20261222.json with object/log hashes. This is a kernel-object check, not a matching kernel/world or guest verdict. The earlier snapshot queue also completed six pure tests in its shared /usr/src object tree; do not attribute that result to the current isolated provider revision. NS4/NS5 plane-on, tuntap follow-up and libdir guest queues remain live. CP1 approval remains pending; no credential-policy changes applied.

## Private recovery inventory transport — 2026-12-22

fabric_inventory implements native NEXT/ITEM events: 24-byte request, 64-byte response, no FDs. It reuses original-token authentication and checks family/version/operation, exact length, generation and echoed cursor. Successful records must name a strictly later slot and valid owner metadata; error records contain no object data. Main's answer helper composes typed keeper enumeration without transfer/close. Send failure leaves cursor/pending state to the caller; the coordinator must enforce BOOTSTRAP, a single outstanding request and serialized keeper mutations.

Four pure codec cases pass (roundtrip, envelope, item_validation, answer_retry). Provider r34 exposed a missing direct stdbool include masked by the fixture; fixed and r35 builds rc0 with NOW/PIE, no RPATH. Evidence: openstack-inventory-protocol-evidence-20261222.json. Authentication extraction, live channels and real owners were not exercised by these tests. Maintained Makefiles/manual/README updated; build-bsd frontend and packaging/publication policy unchanged.

Next: wire a bounded inventory scan state machine to main/worker recovery callbacks, then operational-handle transfer and reconciliation with durable state. No recovery commit or READY is produced by the codec. Fabric remains disabled. CP1 still awaits the pending approval; none of its source changes have been applied.

## Worker inventory scan / NS4-NS5 plane-on result — 2026-12-22

Added a fixed-capacity inventory scan with one request outstanding, cursor retention through backpressure, explicit EOF before record exposure, and terminal failure on overflow, replay/early response or unhealthy inventory. Worker options now has an optional progress callback invoked before readiness/status and wait; backpressure is retryable only if queued control output supplies a writable event. Neither scan completion nor bootstrap return calls recovered. Four pure scan and six mocked reactor cases pass. Provider r37 builds rc0 (NOW/PIE, no RPATH). Evidence: openstack-inventory-scan-evidence-20261222.json. Live coordinator wiring, operational handle transfer and durable reconciliation remain incomplete. No build-bsd/frontend publication changes required.

The existing NS4/NS5 plane-on guest completed 29/29, zero skipped/broken/failed, VM_CLEAN, queue rc0 at 08:11:11 UTC. Its staged /usr/src source is distinct from the current isolated provider; no current-provider or CP1 runtime claim. Evidence: openstack-netstack-plane-on-evidence-20261222.json.

Tuntap continuation PID47637 exited rc141 while cleaning up q_wait_line, before any stage/guest began. qlib's unguarded wait on its SIGPIPE-terminated tail runs under the caller's set -e. Recorded, shared qlib left unchanged. Verified successful original build and terminal prior continuation, absence of stage and stage/guest queue records; /tmp/OS-tuntap-module-resume-r3.sh resumes only staging/guest steps (session41959). It does not rebuild the kernel. Its kernel/module/test objects retain 03:08-03:14 timestamps. Check its live process before resuming anything again.

## Main inventory responder — 2026-12-22

The responder retains one inspected record/status through send backpressure, enforces exact cursor sequencing and refuses duplicate/pipelined requests. Completion means EOF was accepted by the channel, not worker receipt or durable recovery. The optional supervisor progress callback runs only with a worker in BOOTSTRAP/READY and retries EAGAIN/ENOBUFS only when queued output supplies a writable event.

Four responder and nine supervisor component cases passed. Provider build r38 completed rc0; ELF has NOW/PIE and no RPATH/RUNPATH. These are mocked component and diagnostic mixed-SDK build checks, not live kernel/channel qualification. Evidence: openstack-inventory-server-evidence-20261222.json. Main/worker coordinator wiring, operational handle transfer and durable reconciliation remain pending; Fabric remains disabled. CP1 is unapplied awaiting approval.

Maintained provider/test Makefiles cover the new source. Manual and test README updated. No build-bsd frontend/backend, staging, signing or publication policy changes are required for this component. Independent review and guest/red/control evidence remain pending.
