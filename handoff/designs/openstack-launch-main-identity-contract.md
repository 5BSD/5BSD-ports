# Launch-main identity export

Implementation draft, 2026-12-22; openstack/fsb-test-followups on 47ad6f51863.
Not reviewed ready, merged, installed or enabled in Fabric.

## Implemented path

Observed naming lookups extract the original message's kernel audit token.
svc_launch_client_identity checks its imageid against the sender metadata,
extracts uniqueid/execgen/prison and reuses svc_launch_token_image. Only the
recorded launched process, image and prison earn the main flag. Other valid
senders retain their own identities without the flag. Unobserved lookup
wrappers cannot earn the flag. NEW_CLIENT carries the fields; libservice
validates the flag mask, paired process IDs, main-claim fields and reserved
bytes, then service_listener_accept exposes them. Rights remain unchanged.

The provider must compare every request's kernel token with accepted
uniqueid, execgen and prison. Imageid alone is insufficient: kern_audit_token.c
states it is shared with forks. fidl_bsd_request_native exposes the original
message for this check. Fabric admission and dispatch are still unimplemented.

## Negotiated ABI draft (2026-12-22 followup)

NEW_CLIENT and service_identity grow from 760 to 776 bytes. uniqueid and
execgen append at 760/768; prison uses padding at 428 and the public flag
uses padding at 425. NAME_RESULT_IDENTITY_V2 now negotiates extended notices
per endpoint at successful publication. Legacy registrations receive 760
bytes with flags/prison zero. Same-owner registration updates the negotiated
format. Ordinary grant rights remain unchanged.

New libservice requests the flag on successful activation; EINVAL triggers
one legacy retry only when the RPC callback validated a peer reply. Local,
transport and overridden wait errors leave that provenance false. Other errors
and activation failures do not retry. Real mixed-version activation ordering
and callback/transport integration still require review and guest coverage. The notification decoder copies
either supported length into a zeroed full local value before inspection;
legacy flags/prison must be zero. Accept permits 760 or 776 bytes, constructs
identity locally, and copies only the requested supported size. A legacy
result keeps its requested size and zeroes the old reserved bytes.

This is implemented compatibility code, not a qualified rollout. libservice
major remains 2. Providers requiring launched-main metadata must refuse it
when unavailable, including with older brokers. Fabric will still need the
per-request token match. No partial SDK deployment is justified by these
component builds.

## Evidence and outstanding checks

Six pure token cases and wire_layout pass. The new case uses constructed
tokens for main, child-like shared imageid, reexec, wrong prison, absent or
inconsistent stamp, no unit and pre-exec input. These are not actual process
or channel tests. Existing naming-policy tests stub this collaborator
(no full token); production predicate coverage is in unit_token_test.

Library archive/shared library, full SwitchBoard and affected naming-policy
tests compile against sF3W. Initial diagnostic builds failed on old host
headers, a direct object target missing program include flags, and a non-PIC
archive linked into PIE. The successful build uses staged headers, maintained
program targets and matching shared libservice; NOW/PIE retained.

Pending: real accept/session integration and old-broker
publication fallback; independent review; ABI rollout; real NEW_CLIENT/accept propagation;
default rights regressions; provider per-request checks; on-demand lookup;
FSB/libdir integration; guest/red/control runs; matching SDK/package closure.
Evidence: openstack-launch-main-identity-evidence-20261222.json.

Build-bsd impact checked: final publication requires maintained full-world,
SDK and ports rebuilds. No new build option, stage path, signing or publication
format. Existing targets install the changed header/library/broker/tests/manual;
no frontend/backend code change required. Diagnostic builds are not publication.

Compatibility followup: library/shared library, full SwitchBoard and three
naming-policy test programs build with staged headers. The new pure mocked
identity_notification_negotiation case passes: legacy/extended/legacy lengths,
unchanged ordinary rights, no full-token main claim. It does not exercise RPC,
real channel decoding, or accept copyout. First host smoke could not load the
new shared-library ABI (chan_listen); static retry needed libcapability added
to the diagnostic link override. Successful static smoke is recorded in
openstack-launch-main-identity-compat-evidence-20261222.json. No guest run.

## Format helper checks — 2026-12-22

Production event admission and accept copyout now call the private
identity_wire.h helpers. Pure smoke checks pass for both supported copy
sizes with canaries, all legacy reserved bytes, field mapping and unchanged
rights; invalid-size refusal without writes; legacy decode ending at a
PROT_NONE page; invalid-length refusal without input reads; malformed op,
flags, identity pairs, main image, generation, reserved bytes and strings.
Failed decoding leaves output unchanged. Four cases including wire_layout
passed after library, full SwitchBoard and test rebuilds. Evidence:
openstack-launch-main-identity-format-evidence-20261222.json.

These are helper checks, not live channel or accept-queue qualification.
No red/control run or independent review has happened for this followup.
The new private header must be included in the pending source review and
Bazel dependency closure; it is not a public installed header.

## Explicit rejection fallback — 2026-12-22

RPC waits now retain validated-peer-reply provenance, initialized false and
cleared when a local wait error overrides a callback result. Only successful
activation carrying the extension flag, followed by a validated EINVAL peer
reply, permits one legacy retry. The private name_result.h state transition
is used by production and a pure mocked test (11 scenarios): modern success,
legacy retry success, local EINVAL, broker EACCES, malformed reply EPROTO,
connection loss, timeout, repeated rejection, second-call connection loss,
activation failure, and negative activation-status normalization. All five
identity-format/negotiation cases pass; library and SwitchBoard rebuilt.
Evidence: openstack-launch-main-identity-fallback-evidence-20261222.json.
Source review packet: openstack-launch-main-identity-review-20261222.patch.
No live RPC callback or mixed-version broker was exercised by these mocks.
