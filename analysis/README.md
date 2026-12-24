# CNI failed-ADD recovery: non-production model

This isolated worktree starts at cb757b1bfe. No port or kernel code has been
changed. The production defect and negative reproduction remain documented in
`/home/koryheard/k8s-cni-epair-cleanup-r1/DESIGN.md` and `negative.log`.

`recovery_model.py` is an executable specification of one intended invariant:
never release a lease while its owned epair is still alive, never discard its
receipt while either resource remains, and refuse operations from older
generations. Its exhaustive bounded interleaving tests cover abstract crashes
and retries, but the operations are atomic assumptions, not implemented APIs.
In particular actual code must persist intent before side effects, recover an
allocation after a crash before result publication, preserve an unknown/ambiguous
result instead of treating it as absent, and apply the ownership and generation
checks atomically to actual kernel and IPAM operations. A process-local model
cannot prove any of those facts or a durable filesystem journal.

The existing kernel fragments do not provide a callable, verified atomic
claim-and-pair-create or identity-conditioned pair retirement, and current IPAM
DEL is not generation-fenced. The existing CNI DEL has no durable receipt and
can release IPAM for missing/malformed results. Thus this model is not a port
fix and must not be integrated as such. Name, MAC and ifindex checks separated
from destruction do not supply the required identity guarantee. An actual fix
needs reviewed kernel ABI and VNET/lifetime behavior, durable receipts and
migration for existing attachments, IPAM allocation/release fencing, crash and
concurrency tests, then independent kernel/guest validation. No VM was launched.
