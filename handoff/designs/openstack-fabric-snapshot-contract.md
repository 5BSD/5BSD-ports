# Fabric Snapshot pagination contract

2026-12-22; implementation detail of network-stacks-and-broker.md §7.5/NB1.

## Required result and transport constraint

Snapshot must enumerate every committed network and every known port,
including an agent binding expectation with no compute plug. GetPort only
queries a known UUID, so it cannot discover orphans after an agent restart.
A zero-cursor Watch establishes a baseline but supplies no state; using it
after unrelated GetPort calls can miss changes between those calls.

The transport's `CHAN_MAX_MSG` is 14,336 bytes (sys/sys/channel.h). The design's
default maximum is 256 networks and 1,024 ports. A single unbounded reply is
not viable. Use bounded pages of one immutable capture, not an independently
changing enumeration on every call. No configured objects may be truncated.

## Wire contract

`NetworkFabric.Snapshot(FabricSnapshotRequest)` returns FabricSnapshotReply.
Only the admitted agent role may call it; normal launch-main session and
per-message identity checks apply. A request never asserts a role.

- `(snapshot_id=0, offset=0)` captures committed metadata and the event
  high-water mark together, replacing that session's previous capture.
- A nonzero snapshot ID is valid only for that session's current capture.
  An unknown ID, including one from before reconnection, returns ESTALE.
  Start with ID zero again after reconnection. Zero ID with nonzero offset
  is EINVAL.
- Capture IDs are nonzero and not reused within a session. Overflow refuses
  a new capture; it never silently aliases an old one.
- Enumerate networks in UUID order followed by ports in UUID order. Offset
  is an index into that combined sequence. A page has at most 16 records in
  total; the schema independently bounds both vectors to 16.
- Every reply repeats the same ID, event high-water mark and total counts.
  The watermark is nonzero, including an empty fabric: the provider starts
  at sequence 1 and its first event uses 2. This reserves Watch cursor zero
  for baseline-only requests without losing changes after an empty capture.
  `next_offset = requested_offset + returned_record_count`; `done` means
  next_offset equals total_networks + total_ports. Non-final pages must
  advance. An empty capture returns an empty final page. Offset beyond the
  total is EINVAL. Repeating an offset returns identical metadata.
- The capture survives the final page for retries. Replacement or session
  close releases it. There is at most one capture per admitted session.
- Capture allocation is checked against configured network/port limits and
  integer overflow before allocation; allocation failure returns ENOMEM
  without replacing the previous capture. Existing session admission bounds
  also bound the number of retained captures. No caller-supplied count sizes
  an allocation.

The provider copies metadata and the event watermark at the same committed
state boundary. Kernel operations and serialization must not run under that
commit lock. In-progress operations are not reported as committed; their
later commits generate events after the captured watermark.

Network records include UUID, generation, segment, MTU, isolation and error.
Port records include UUID, network/instance UUID when present, three fencing
generations, state and error. EXPECTED means no compute plug exists. Policy
bodies are not exported: the agent still reconciles its authoritative desired
policy through the typed mutation methods. No descriptor is returned.

After validating and consuming every page, resume Watch at the capture's
high_watermark. If the event journal has already overrun it, Watch returns
ESTALE and the client starts a new Snapshot; never silently skip that gap.

## Qualification still required

Schema generation and encoded maximum-size inspection must demonstrate that
the bounded response fits the transport. Client validation must reject count,
cursor, ID and cross-page metadata inconsistencies without publishing partial
state. Test empty, multi-page, mixed network/port and expectation-only results;
exact page boundaries; duplicate-page retries; replacement/reconnect; resource
failure; concurrent commits and event-journal overrun. Live qualification must
use BSDNetwork and the admitted launched agent, not only a fake peer.

The schema and the C client are now in the working tree. The C API returns
only a fully validated capture, takes caller allocation limits, holds the
client mutex across all pages, and frees partial data on failure. BSDNetwork now has an internal immutable capture and paging utility, plus
request dispatch for start/replacement and retained-page reads. It is not wired
to a FIDL listener or the committed-state store. Authorization, the actual
state reader and live provider integration remain outstanding.
The Python client now copies the complete capture, and service recovery resumes
Watch from its watermark after Neutron resync. Captured network generations
seed deletion fences. The agent now resolves captured ports through a
host-specific Neutron RPC, restores inactive destinations as STANDBY, and
revokes only captured expectation generations on fresh absence. Live recovery
and production database concurrency qualification are still required. Client
compilation and guest fixture qualification are queued, not passed; the
larger qualification list above remains open. This is not evidence that the
live Fabric provider already works.


## Provider utility boundary

`usr.sbin/BSDNetwork/fabric_snapshot.{c,h}` owns retained metadata per session.
`fabric_snapshot_request` implements the start/read wire semantics after the
caller has admitted an agent and checked the request identity. It performs no
authorization itself. Session serialization must cover the call and reply
encoding because the returned page borrows capture storage. Continuations
never call the committed-state reader; bad zero-ID offsets and null output
arguments are rejected before any replacement. Capture failure leaves both
the retained capture and caller output untouched.

The pure metadata ATF cases include request replacement, continuation
without allocation, invalid start arguments and an old ID on a new empty
session. They do not prove admission, concurrent state capture, transport
encoding, event journal continuity or reconnect behavior through the service.
Native execution remains queued as of 2026-12-22 02:44 UTC.


`fabric_snapshot_wire.{c,h}` maps a validated page to the generated FIDL
Snapshot result and calls the generated synchronous reply function. It uses
fixed arrays for at most 16 combined records; borrowed capture strings remain
valid until encoding returns. Enum compatibility is checked at compile time.
A positive application errno uses the error arm, while local/send failures
return to the caller for terminal session handling. No listener invokes this
adapter yet. The reply-mapping case stubs the generated send boundary and
checks every field, empty vectors, page bounds and error propagation; it does
not encode/decode bytes or prove channel delivery. All six cases remain queued
for native execution as of 2026-12-22 02:48 UTC.
