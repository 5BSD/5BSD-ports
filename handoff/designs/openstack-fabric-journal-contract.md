# Fabric journal retention and recovery contract

Draft implementation contract, 2026-12-22. Not a live protocol or reviewed-ready
implementation. The configured default below is implemented; the journal and
remaining decisions are not. Parent: network-stacks-and-broker.md 7.6/7.9, M6.

## Bounds and identity

`journal_per_client` defaults to the resolved `max_ports`; an explicit positive
uint32 overrides it, independently of configuration key order. This supplies a
record count, not a byte budget or proof that the requested allocation fits.
Startup must also bound aggregate clients, canonical request bytes, semantic
answer bytes and pending-operation storage before opening listeners.

Journal key remains `(role label, stamped client uniqueid, request_id)`.
Session admission and every request separately enforce the launched-main flag
and uniqueid/execgen binding. A reconnect does not create a new journal. A new
process uniqueid does. Python module allocation now spans its client instances;
other callers must likewise coordinate IDs for that process identity.

## Proposed bounded scalar-answer retention

Each admitted client instance has a persistent retired-ID floor (initially 0)
and at most W records, W = journal_per_client. Each record distinguishes
INFLIGHT from COMPLETE and stores the operation identity and canonical semantic
request. It does not compare transport transaction IDs, padding or fd numbers.

1. ID 0 is invalid. ID at/below the retired floor returns ESTALE without
   executing the operation. The floor survives worker restarts.
2. Existing ID with different operation/arguments returns EINVAL without a
   mutation. Existing COMPLETE replays the semantic answer. Existing INFLIGHT
   joins the original operation subject to bounded waiter capacity; it never
   starts another copy. Disconnect removes only that waiter.
3. A new ID may occupy an empty slot. If full, consider the smallest retained
   ID. If the new ID is no larger, return ESTALE rather than execute an
   unretainable request. If the smallest record is INFLIGHT, return EAGAIN
   without execution or eviction. Otherwise retire that COMPLETE record,
   advance the floor to its ID and insert the new INFLIGHT record atomically.
4. Never advance the floor across an in-flight request. Capacity pressure may
   reject new work; it must not forget accepted work or create an unbounded
   waiter list. Ordering and worker-pool bounds remain separate constraints.
5. ESTALE is an unknown/expired outcome, not permission to retry the same
   mutation with a new ID. Clients must reconcile object state/generations
   first. Do not add blind automatic new-ID retries.

This defines finite retention explicitly. It cannot promise replay of every
request ever made by an indefinitely running process in bounded storage.
The existing design's reconnect replay promise must be qualified by retention
when this contract is approved and implemented.

## Durable ordering

Persist admission/intent before starting a kernel mutation. A completion
transaction must atomically record the semantic result with committed object
state, generations, keeper-slot associations and Watch watermark/events.
Retirement floor and deletion/insertion must also share one transaction.
Helpers must not independently commit partial pieces.

A crash with an INFLIGHT record is a recovery task, not authorization to repeat
the operation. Reconcile retained descriptor identities and recorded intent;
finish or unwind through the operation's specified recovery state machine.
Only then publish COMPLETE and release its object-ordering keys. A failed
persistence step must not produce a successful client answer.

## Proposed OpenPortData acquisition rule

OpenPortData is a fenced acquisition, not a replayable scalar mutation result.
Its retained journal record binds the request ID to the exact
(instance_uuid, port_id, plug_gen) intent. Repeating that ID with another intent
is EINVAL; an expired ID is ESTALE under the same retention rules.

Each admitted attempt revalidates the current plug and invokes the exclusive
data acquisition through its operational descriptor on the ordered pool path.
While an earlier data description remains open, return EBUSY, as section 7.6
already requires. Once it has actually closed, acquisition may return a fresh
data description for the same current plug. A stale generation remains ESTALE;
a missing/mismatched object is refused. Do not cache an earlier success or
transient EBUSY as an eternal response, duplicate a handed-out descriptor, or
retain a data alias merely to service retries. The keeper holds the owning
interface, not an extra data description.

Thus same-ID retries preserve acquisition identity and exclusivity, not the
same numeric fd or unconditional replay of success. This exception must be
reviewed and reflected in the parent M6 wording and client documentation before
implementation. No current C/Python/libvirt automatic retry behavior is changed.

The C client closes a taken reply fd if the enclosing call fails. That source
path does not prove a failed reply left no descriptor reference in the
transport. The kernel's exclusive data-open check remains the authority; do
not force close or invalidate an existing holder after a timeout. Concurrent
same-ID attempts may produce one successful acquisition and EBUSY for the
other. Do not describe that as scalar-answer replay.

PortDataOpened/PortDataClosed describe actual acquisition/final-close events,
not replies or session teardown. A failed send can therefore be followed by an
actual close. Correct observation and restart reconciliation need a kernel
status/event mechanism that does not itself hold a data-open reference. Current
inspected interface descriptors report destruction only; IFNIOC_INFO has no
data-open state. Required follow-up is recorded in
5bsd-issues/2026-12-22-openstack-data-lifetime-observation-missing.md.

## Decisions still required before journal implementation

- **Descriptor replies:** review the acquisition exception above against
  single-open/transfer restrictions and qualify ambiguous delivery, retained
  transport references, final close, worker death and stale plug generations.
  Implement authoritative data-state observation before claiming Watch/recovery.
- **Client-instance retirement:** bound the total records across old uniqueids,
  not only each instance. Use authoritative launched-main replacement/death
  and session/accepted-job draining before reclamation. Mere disconnection
  cannot retire a live client's journal. Any global eviction must preserve a
  rejection fence rather than allowing retired operations to execute again.
- **Recovery transitions:** record the intent/phase and authoritative kernel
  observations for every mutating operation, including PF commit and partial
  bridge changes. A generic byte-result table does not supply these rules.
- **Client contract:** update C/Python/libvirt documentation and error handling
  together with provider retention. No automatic scalar retry policy has been
  changed by this draft.

## Required qualification

Boundary capacity and floor arithmetic; out-of-order first arrivals; matching
and conflicting retries; no duplicate dispatch for INFLIGHT; full oldest-pending
backpressure; atomic retirement+admission; byte/instance bounds; peer departure;
worker crash at each persistence/effect boundary; same-process reconnect;
new-process isolation; descriptor-reply ambiguity; expired-ID resynchronization.
Use independent source review before final guest/red/pair evidence. Current
configuration and client allocator checks do not establish any of these
provider persistence/recovery properties.


## Storage integrity prerequisite (2026-12-22 source finding)

libmapstate MAPSTATE_T_CRC treats a damaged record as ENOENT, increments
st_crc_mismatch, and its iterator skips the record. Journal admission must
never interpret such a miss as a new request: that could repeat a committed
mutation. Treat observed CRC damage as an unavailable authoritative store
until reconciliation; no replay or new dispatch may use that ambiguous state.
A per-open counter is not a persistent rejection fence across reopening,
salvage, rollback to an earlier commit, or journal rebuild. Those recovery
transitions must retain or establish a durable rejection epoch before admission.
Do not enable the journal using ordinary cache-miss semantics.

The existing Snapshot adapter now checks mapstate statistics before capture
and after ending its view and refuses any observed CRC mismatch or failed
statistics query. This prevents a skipped row from becoming a successful
partial capture; it does not implement journal recovery. The statistics
operation opens a temporary LMDB reader. Startup must budget these readers
from the maximum concurrent captures in addition to allocated persistent
views; the library's one extra internal reader slot is not enough for
arbitrarily many concurrent statistics operations. Insufficient slots must
remain an error, never a reason to bypass the integrity check.


## Open policy prerequisite (2026-12-22 implementation)

The isolated provider checkout now adds libmapstate open flag
`MAPSTATE_O_NO_PREVSNAPSHOT` (0x0040). When verification of the newest
snapshot returns MDB_CORRUPTED, the option refuses with EINTEGRITY before
trying or mapping the older snapshot. It uses the existing refused-open
epoch restoration path. The default policy for existing callers is unchanged.
This prerequisite compiles; its new ladder cases are guest-only and have
not run. It is not yet used by a live Fabric startup path.

Fabric's future journal open must combine PRIMARY and DURABLE schema policy
with this option, verified filesystem durability, and explicit initialization
versus reopening. A missing established store is not permission to recreate
an empty same-client journal. The option does not force verification of a
clean store, change the verifier's notion of the latest metadata, prevent
all storage loss, or disable derived-store rebuilds. CRC-as-miss detection
and operation reconciliation remain separate requirements.

## Transaction read/modify/write boundary

The inspected API has read views and write transactions but no transaction
lookup. A journal operation must acquire the store's writer transaction
first, then begin a fresh read view before making any writes. The writer
lock excludes concurrent commits, so that view supplies the committed
pre-state for this one operation. Never reuse an older view or read after
staging journal changes expecting read-your-writes: the separate read view
cannot see them. End the view before commit/abort and never retain mapped
pointers afterward. One journal transition per transaction unless the
implementation explicitly tracks its staged changes.

Admission commits its intent before a kernel mutation begins. Completion
shares the caller's transaction with object records, generations, slots
and events. Do not keep the writer transaction or a read view open during
kernel operations, descriptor transfer, reply delivery or waits. A duplicate
in-flight request joins bounded event-loop waiters, never occupies a pool
thread waiting for another operation (which could exhaust the pool).
