# SPIRE and distributed identity: 5BSD improvements

Working notes — 16 December 2026. This document records opportunities found
while porting SPIFFE SPIRE to 5BSD. Proposed changes are not claims of working
security features. The current SPIRE work uses upstream v1.15.4 and 5BSD
source revision 1dbf9f7c8aa8; the running host kernel is older than that source.

## Highest priority: trustworthy workload identity

SPIRE's workload API needs to know which process requested an identity. Its
upstream BSD socket code uses option 0x002 as a peer PID, but on 5BSD that is
the LOCAL_CREDS setting. The current port rejects these requests rather than
using the wrong value. The server and agent build, and the agent has completed
join-token node attestation, but workload identity issuance does not yet work.

Consider a kernel-authenticated Unix socket identity mechanism that binds a
connection to a 5BSD audit token and enforces the binding on both requests and
responses. The token can identify a process lifetime, exec generation, image,
jail, and credentials. A process descriptor and token checks can help detect
exit, PID reuse, or a different exec during attestation. A token supplied by a
client is not proof of its origin.

A socket can be inherited or passed. Preventing a different process from
writing is not enough: it must also be unable to read an SVID response that
contains a private key. Test fork, descriptor passing, exec, credential and
jail changes, shared sockets, process exit and PID reuse, partial and
asynchronous I/O, control messages, sendfile and errors under resource
pressure. Also specify what happens to operations already in flight when an
identity changes. A draft socket patch exists only as an isolated candidate;
it has had a syntax check, not a kernel build, security review or guest test.
It must not be installed as a security boundary.

## Build on existing 5BSD controls

* Channels attach kernel-generated sender and responsible-process audit tokens
  to messages. Explore them for a native identity broker and its control
  plane. Existing SPIFFE applications use a Unix stream Workload API; a
  channel-to-socket bridge must still protect both sides of the socket.
* Capsicum rights, CAP_XFER_NONE, and monotonic close-on-fork and close-on-exec
  locks can restrict descriptors supplied by a trusted manager. They cannot
  be assumed to protect a socket an untrusted client created or copied before
  restrictions were applied. Verify all descriptor aliases and transfer paths.
* Launch grants can pin executable images and constrain service launch. They
  are local authority to run images, not SPIFFE credentials. Assess whether
  SwitchBoard/Capsule can start an agent and broker with only their required
  authority, and test revocation and restart behavior.
* OpenEndpointSecurity could observe or authorize selected execution and file
  events for identity infrastructure. Define scope, deadlines, failure modes,
  event loss and recovery explicitly; do not treat monitoring alone as proof
  of a workload's socket identity. Review the recorded OES issues first.

## Protect cryptographic keys without overstating it

5BSD crypto descriptors support kernel-generated X25519 and Ed25519 keys,
rights attenuation, expiry and revocation. Explore a native signer that keeps
agent or server signing keys behind constrained descriptors. SPIRE 1.15.4's
key-manager interfaces in this checkout use EC P-256/P-384 or RSA, so the
current Ed25519 descriptor is not a drop-in match. Establish algorithm and
wire interoperability before adding a key-manager plugin or extending the
kernel.

The standard X.509 Workload API and Envoy SDS responses serialize the
workload private key for the client. A non-exportable workload key would need
a compatible new signing or broker interface and application integration;
it cannot be claimed merely because a crypto descriptor exists. Plan key
rotation, expiry, revocation, restart behavior, and any persistence separately.

## Workload selectors and distributed operation

Define stable, documented 5BSD selectors for verified credentials and jail
identity. Process lifetime IDs and per-exec image IDs are useful for freshness
checks but are not stable application names or executable content hashes.
For Kubernetes, independently verify the mapping from the authenticated
process or jail to the runtime's pod and service-account metadata. Test two
workloads with different identities, cross-jail denial, and stale or forged
metadata before claiming Kubernetes attestation.

Exercise agent bootstrap and re-attestation, certificate rotation, server or
agent restart, outages, clock skew, trust bundle changes, federation, and
revocation. Clearly distinguish local node trust, bundle signing, verified
boot, and any protection against a compromised root or kernel. State only the
checks actually demonstrated.

## Qualification and integration

Implement and review the identity path, then run positive and adversarial
kernel tests in a disposable guest with the matching source and kernel. Run an
end-to-end test in which an authorized workload receives and rotates an SVID
and unauthorized workloads cannot receive or read it. Build and install the
package in a clean environment, document configuration and unsupported
features, and add the port to the maintained 5BSD ports README. Check the
normal build-bsd workflow whenever kernel, staging, validation or packaging
requirements change. Building or publishing packages does not authorize a
host upgrade or reboot.

Working materials: /home/koryheard/spire-5bsd-work/README.5BSD-port.md,
5bsd-port/identity-transport-design.md, and 5bsd-port/security-primitives.md
under that checkout. Update this note as findings are implemented or disproved.

### New review finding: one-shot descriptor transfers

Source review of the draft found that its sender identity check runs after
SCM_RIGHTS internalization. That internalization can consume a CAP_XFER_ONCE
right, so a denied send could use up the right without delivering the
descriptor. Move or redesign the authorization check with correct locking,
including concurrent connect/disconnect, and test that denial preserves the
one-shot state. A regression case has been added but has not run on a kernel
with the candidate option.

The candidate now performs an early bound-client check before internalizing
control messages. Its source passes a syntax check, and a separate control
confirmed ordinary CAP_XFER_ONCE behavior on the host. The candidate denial
case and concurrent reconnect races still need a matching-kernel guest test;
the one-shot issue is not yet verified fixed.

The socket draft now rechecks the client token after taking the receive lock
and after blocking waits, before examining queued data. It passes a syntax
check only; lock ordering and changes between the check and copying a response
still need review and tests on a matching-kernel guest.

Source review also found that a blocked thread can retain older credentials
than its process. The draft now checks the thread/process COW generation around
token snapshots and fails closed on mismatch. A change after the check remains
a race to resolve; the draft is still not a tested security boundary.

An experimental ports recipe now exists in the SPIRE work checkout under
5bsd-port/port/security/spire. It is marked broken until the workload identity
boundary is qualified. Its patches apply to the v1.15.4 source archive and a
manual native build of that archive produced both binaries; a clean ports
package and installation have not yet been validated.

The experimental ports recipe has since passed checksum, extraction,
vendoring, patch, build, staging, plist and stage QA checks in an isolated
work directory, using the existing module cache and bypassing dependency
installation. Both staged binaries report 1.15.4-dev-unk. This is not a clean
package-installation test and does not qualify workload identity; the recipe
remains marked broken and has not been published.

The same BROKEN recipe is now present as uncommitted work at
/usr/obj/5BSD-ports/security/spire, registered in the security category, and
the maintained ports README calls out the incomplete port. The normal ports
metadata resolves both binaries and the BROKEN reason. No package has been
installed or published; workload authentication remains unavailable.

The current SPIRE listener prototype requests the experimental socket-binding
option before publishing the Unix socket, and mocked tests confirm failure
leaves no socket pathname. The option assignment and kernel implementation
are still drafts, and identity lookup continues to fail closed. The earlier
successful server-agent bootstrap predates this listener change. A new run
with staged binaries observed node attestation succeed, then the agent exit
because the host lacks the draft socket option; the overall bootstrap test
failed. Workload clients have not yet received an SVID.

Source review found that audit_token_check and pdopentoken validate process
lifetime and exec identity, not current UID, GID, jail, or other credential
fields. A current token snapshot also cannot reveal an intervening credential
change and change-back. Identity selectors need a precise event-time/current
credential contract and a suitable atomic check or monotonic generation;
see the identity transport design in the SPIRE work checkout.

The draft bound-stream sender checked identity only once before a potentially
blocking send. It now sketches a recheck before each resumed buffer append,
including after a wait. The updated candidate passes a source syntax check,
but the authorization remains non-atomic and the new behavior has not run in
a kernel. A deterministic blocked-send/credential-change guest test and
locking review are required; see the transport design for details.

An initial blocked-send regression probe now observes the actual sender
thread asleep in the socket buffer wait before changing credentials and
resuming it. Its ordinary-socket control passes on the host; the candidate
case skips because the host lacks the option. The credential-change and
change-back cases still need a disposable guest and a matching candidate
kernel; neither has been run or established the security property.

Another draft gap is a credential change and change-back entirely between
socket syscalls: a thread can refresh its COW generation and recover the same
token, so the candidate has no record that the change happened. An initial
credential-cycle test covers both writes and queued response reads; the
ordinary-socket/no-change control passed, while the root-only cycle and the
candidate kernel remain untested. The source indicates that the candidate
would fail the proposed permanent-invalidation contract. The newer draft
records the process COW generation at connection and compares it during I/O;
this should catch the simple cycle, but has not run in a kernel. The counter
wraps, changes for resource limits, and does not make the check atomic, so it
is not a production solution.

SPIRE's existing Unix attestor also queries supplementary groups and optional
binary paths and hashes by PID. These are not all contained in the audit
token, and process lifetime checks alone do not make the PID lookup an atomic
snapshot. The 5BSD port needs a trusted reference/snapshot design for each
enabled selector and must fail closed for unsupported attestors and options.

A private disposable SPIRE fixture has now exercised registration and an
X.509 Workload API fetch across server and agent on the host. It substituted a
deliberately fake caller identity and an ordinary Unix listener, so this is
application-wiring evidence only, not workload authentication or a qualified
5BSD port. The fake binaries were removed and are not in the ports recipe.

A preliminary agent watcher now accepts only a token marked as supplied by the
kernel transport, opens a process descriptor using PD_DAEMON and PD_CLOEXEC,
and checks lifetime and exec identity. Injected unit tests exercise watcher
cleanup and stale tokens. A separate host control verifies that a pdopenpid
watcher opened with those flags does not kill its child on close. The actual
peer-token loader still fails closed: token provenance, PID extraction,
credential freshness, selectors, and pdopentoken guest behavior are not yet
qualified and the watcher must not enable workload issuance.

The draft bound-stream transport now rejects user-supplied ancillary messages
from either endpoint before its normal rights internalization. A guest probe
checks that rejected one-shot descriptors stay transferable and no message
bytes arrive. The source compiles, but the probe skipped on this host; races
with connection changes remain unresolved. This does not prevent passing the
bound socket itself over a different socket, nor does it cover kernel-generated
metadata, so it is not yet a qualified descriptor-transfer guarantee.

A separate, unshipped peer-token loader prototype now uses public libbsm
accessors and validates the socket response size and identity fields. Injected
unit cases pass, and a host control confirms an unavailable option fails with
cleared output. It has not read a real token: the draft option number is not
assigned in /usr/src, and a successful numeric getsockopt alone would not prove
the required transport contract. The agent's production lookup remains
fail-closed until the ABI and security boundary are qualified.

A disposable guest diagnostic used the experimental socket binding kernel
built from an isolated checkout at 1dbf9f7c8aa. The kernel built successfully
and passed the guest runner's host-side mandatory-option and test-option
checks. Image setup took most of the 30-minute deadline under heavy host load;
the guest began booting but timed out before kernel identity verification or
any SPIRE probe. The run is inconclusive (VM_NOT_CLEAN). The copied guest
userland and tests came from multiple builds, explicitly declared for this
diagnostic. A longer run, matching clean stage, and security review are still
required. No host kernel was installed.

A longer mixed-stage guest run booted and verified the candidate kernel's hash
and version. Its blocked-send cases passed with unchanged credentials, a
credential change, and a change-back; its credential-cycle cases passed for
no change, a change-back, and the draft's conservative resource-limit
invalidation. The process-descriptor close control passed. The socket smoke
probe failed because that binary had been compiled without the matching
CAP_XFER_ONCE syscall headers, so it did not complete the descriptor tests.
The existing audit-token suite reported 14 passes and one deferred second-boot
case; the overall runner reported VM_NOT_CLEAN. The negative and positive
cases are diagnostic evidence, not proof of atomic authorization or release
readiness. A repeat with probes rebuilt against the candidate headers and
staged sysroot, plus a real-token-to-pdopentoken probe, is underway.

The repeat mixed-stage diagnostic completed with VM_CLEAN and verified the
booted candidate kernel. All nine SPIRE probe invocations passed: ordinary
owner traffic and inherited/transferred socket denial with the one-shot
ancillary checks, three blocked-send cases, three credential-cycle cases,
the non-owning process-descriptor control, and the real peer-token to
`pdopentoken` lifetime test. The separately selected existing
`audit_token_test:pdopentoken_basic` case passed. The source and staged
userland still came from different builds; this is limited diagnostic evidence.
The candidate's credential/commit and connection races, generation wrap,
selector snapshot problem, and false invalidation on resource-limit changes
remain unresolved. The working SPIRE agent still fails closed; no
certificate was issued using this candidate transport.

The guest-only integration fixture subsequently issued X.509 SVIDs through
SPIRE's server and agent using actual tokens from the experimental socket
transport. A follow-up registered separate root and UID 65534 workloads;
each client received its own SVID without the other identity. Both mixed-stage
runs verified the booted kernel and reported VM_CLEAN. These used unqualified
experimental binaries, a dummy CA, and PID-based selectors. They demonstrate
integration, not production-safe authentication; the real port remains
fail-closed and the recipe remains BROKEN. Logs are under
`/usr/obj/5BSD-spire-svid-guest1` and `...-guest2`.

A separate r2 draft experiments with a credential-specific epoch so completed
resource-limit changes need not invalidate a connection. It retains a COW
freshness check after review identified stale thread credentials. It is being
built only in an isolated `/usr/obj` worktree; it still needs memory-ordering,
lock-order, wrap, selector, and data-commit race review and is not installed.

The r2 credential-epoch draft built and passed its mixed-stage guest probes,
including keeping a bound connection usable after a completed resource-limit
change while still rejecting the tested credential changes. The runner
verified the booted kernel and reported VM_CLEAN. This remains experimental:
concurrent COW changes may still cause denial, and security, ordering, ABI and
selector reviews remain open. Logs: `/usr/obj/5BSD-spire-r2-guest1`.

## 2026-12-20: parity port

The owner chose upstream parity ("Just do level 1 parity"). That is the
unix workload attestor at the security level of upstream SPIRE on Linux, with
no kernel change. The kernel-candidate and token-watcher drafts above are not
used.

- **Port.** Branch `security/spire-parity` of 5BSD-ports, worktree
  `/usr/obj/5BSD-ports-spire`, not pushed. security/spire builds SPIRE 1.15.4
  and is no longer BROKEN.
- **Peer identity.** Upstream's BSD peer code read sockopt 0x002 as
  LOCAL_PEERPID, but on FreeBSD 0x002 is LOCAL_CREDS. The port reads
  `LOCAL_PEERCRED` instead: the `struct xucred` recorded at connect time
  (cr_uid, at most 16 cr_groups with the effective GID first, cr_pid).
- **Caller check.** The peer tracker keeps upstream's kqueue NOTE_EXIT and
  adds a Linux-style check at IsAlive. The process start time comes from
  kinfo_proc, and the effective UID and group list must equal the xucred.
- **Attestor.** It reads uid, gid and groups through sysctl kern.proc, and
  the path through KERN_PROC_PATHNAME. sha256 is computed over the file at
  that path.
- **gopsutil bug.** On FreeBSD, gopsutil's `Gids()` returned the group count
  as the effective GID. The vendored copy is patched.
- **Refused options.** `HOST_PROC` is refused at configure time; tpm_devid is
  not built.
- **Packaging.** rc.d scripts, config samples and a pkg-message that states
  the limits: the PID race as on Linux, the 16-group limit, inherited or
  passed sockets, and jailed callers matched by uid alone.
- **Guest test.** Run SP-G2 (`/usr/obj/5BSD-spire-parity-work/runs/SP-G2`,
  VM_CLEAN) passed 32/32:
  - unit tests;
  - install, and start and stop from rc.d;
  - join-token node attestation;
  - X.509 and JWT SVIDs for the registered uid, and rotation with a 60 s
    TTL;
  - other uids and root refused;
  - path and sha256 entries match only the right binary.
- **Details.** `security/spire/README.5BSD` in the port.
