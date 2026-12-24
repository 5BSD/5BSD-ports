# 5BSD OpenStack port handoff

Updated: 2026-12-22 UTC  
Goal: finish the port, including kernel/network integration, broker and VIF integration, qualification, and publication preparation.

## Current state

The port is **not finished and Fabric remains disabled**. Most of the 5BSD network-stack groundwork and many isolated broker components exist, but the production service is not wired end to end. `networkcmp_config_runtime_supported()` in the isolated provider still rejects Fabric/Stack/PF configuration. No cloud-readiness or publication claim is justified.

Current isolated provider checkout:

- Path: `/usr/obj/5BSD-openstack-fabric`
- Branch: `openstack/fabric-provider`
- HEAD: `90639ab3d1a650f22e6e18b6b4e09c090b6ad0a2`
- It contains many uncommitted in-progress changes. Do not reset, clean, or commit the whole tree as a unit.
- Owner `/usr/src` changes are not to be edited. The networking import is staged in the isolated provider, with merge inputs under `/usr/obj/5BSD-openstack-work/integration/netstack-20261222-r1`.

## Implemented component work

The isolated provider has components for admission and identity checks, request dispatch, session and resource budgets, handoffs, spawner/supervisor/worker process lifecycle, authenticated READY, keeper tables, owner inspection, inventory protocol and scan/server state machines, bounded snapshots, and storage adapters. These mostly have pure mocked component checks and diagnostic builds. They are not yet composed by the live daemon.

Latest component evidence: `openstack-inventory-server-evidence-20261222.json` records four responder and nine supervisor checks passing and provider r38 building with NOW/PIE and no RPATH/RUNPATH. These tests mock keeper/channel behavior. They do not prove real kernel descriptors, process protection, IPC, persistence, or recovery.

A source integration imported 84 networking prerequisites and added six public libsys exports. Network gate code and guest-only test program were added; the gate kernel object compiled. The NS4/NS5 plane-on guest run passed 29/29 with zero skips and VM_CLEAN, but it used a staged `/usr/src` source tree, not the current isolated provider/kernel combination. Evidence files include:

- `openstack-netstack-integration-evidence-20261222.json`
- `openstack-network-gate-evidence-20261222.json`
- `openstack-network-gate-tests-evidence-20261222.json`
- `openstack-netstack-plane-on-evidence-20261222.json`
- `openstack-inventory-scan-evidence-20261222.json`

## Required work, in order

1. **Resolve CP1 authorization before changing credential semantics.** The design's 2026-12-21 owner-status section says Q14 was accepted, but the prior automatic review rejected the proposed CP1 kernel edit for changing NOPRIVS credential propagation without specific authorization. Verify that the recorded owner decision is the required authorization and get the proposed change through review. Do not bypass automatic review or apply the saved proposal by another route. A later attempted escalation was not executed because automatic review reported a usage limit, not a code-safety finding.
2. **Make keeper admission trustworthy.** Current `fabric_keeper_accept()` takes an enum kind from its caller and stores the fd; the header says the admission path must validate actual type and ownership. There is no unified operation that validates kernel metadata and required rights before accepting. Incoming owner transfer and operation intent must be authenticated, validated and generation fenced before the keeper table changes. A planned admission edit did not execute because approval review hit its usage limit; no source changes from it were applied.
3. **Wire main and worker recovery.** Instantiate the supervisor and worker in `networkcmp.c`; connect BOOTSTRAP-only inventory requests to the responder; connect the worker scan to recovery; serialize keeper mutations against a complete scan; transfer derived operational descriptors with typed, correlated protocol; preserve ownership on every failed send. Current responder/scan callbacks are not wired into the daemon.
4. **Implement durable reconciliation and journal semantics.** Inventory alone cannot authorize READY. Reconcile descriptor identities and operation intents with persistent network/port state; atomically commit recovery state and Reconciled watermark/events; call `fabric_worker_recovered()` only after successful durable commit. Implement bounded replay/retirement, CRC/rollback fencing, operation recovery state machines and client retry rules from `openstack-fabric-journal-contract.md`.
5. **Complete all NB1 operation handlers and network behavior.** Create/update/delete networks and ports, VIF plug/unplug, static config drive behavior, bridge/VLAN/ARP policy, pf programming, events and quotas must be connected to actual descriptors and transactions. Resolve the documented OpenPortData exclusive lifetime/recovery issue using an authoritative kernel observation mechanism; interface INFO alone does not report final data-descriptor close. DHCP/metadata are explicitly follow-up work; v1 uses force_config_drive and static network data.
6. **Integrate the OpenStack side.** Complete and qualify Nova/Neutron ML2/os-vif/libvirt changes, config drive v1, secure role/service identity, descriptor handoff, errors and retries. The working tenant VIF path is a required outcome.
7. **Review, build, qualify and prepare publication.** Follow `/home/koryheard/5bsd-designs/process.md` and `implementer-checklist.md`: independent source review before final guest evidence; red pins for new behavior; branch-vs-dev pairs; matching source/world/kernel; VM qualification; hardware qualification for migration. Keep `/usr/src` untouched. Review maintained `build-bsd` frontend/backend effects on each implementation turn. Publication must follow the `/usr/src` build rules in the home `AGENTS.md`; no package publication, merge, push, host install or reboot has been authorized by this handoff.

## Decisions and approval facts

`network-stacks-and-broker.md` rev 1.3a is the design source. Its owner-status section (2026-12-21) says Q1-Q9, Q12 and Q14 recommendations were accepted; Q10 implementation ordering remains owner drafts, then OC-1 and NB1; Q11 requires physical VT-x/AMD-V hosts because T0 failed; Q13 requires config drive/static data in v1. Q14 therefore has a recorded owner answer, but CP1 still needs the explicit code-review path resolved because automatic review rejected the prior edit and no edit was applied. Treat this as an authorization/review discrepancy, not as permission to route around review.

The design says AMD nested SVM on this host is experimental and does not substitute for Q11's hardware qualification. QEMU TCG cannot qualify bhyve VM boot/live migration.

## Job and artifact status

At handoff creation, `q-status.sh` showed **no live OpenStack queue**. Its board still contains stale dead entries, including an old tuntap guest step marked START/DEAD. Earlier notes that the tuntap continuation was queued are no longer current. Re-check process state and queue logs before resuming; do not infer a running process from a lock or old START line.

Several unrelated jobs currently occupy or wait for the shared heavy-build lock (including `image-amd64`, `libdir`, and `s5`). Check `sh /usr/obj/5BSD-queue/q-status.sh` and live PIDs before scheduling a kernel/world build. The latest OpenStack NS4/NS5 boot image was removed after clean shutdown; its logs/results remain. Diagnostic images and historical result artifacts are retained.

The last cleanup manifest is `/home/koryheard/5bsd-designs/openstack-cleanup-20261222-r7.json` (2.91 GiB reclaimed in that pass). Preserve evidence, diagnostic images and active job inputs unless individually verified disposable.

## Useful source and status files

- Design: `/home/koryheard/5bsd-designs/network-stacks-and-broker.md`
- Provider status chronology: `/home/koryheard/5bsd-designs/openstack-fabric-admission-integration.md`
- Journal/recovery contract: `/home/koryheard/5bsd-designs/openstack-fabric-journal-contract.md`
- Main status report: `/home/koryheard/Desktop/5BSD-OpenStack-port-status-2026-12-20.md`
- OpenStack issue/design/evidence files: `/home/koryheard/5bsd-issues/` and `/home/koryheard/5bsd-designs/openstack-*`
- Process and review rules: `/home/koryheard/5bsd-designs/process.md`, `/home/koryheard/5bsd-designs/implementer-checklist.md`
- Isolated provider sources: `/usr/obj/5BSD-openstack-fabric/usr.sbin/BSDNetwork/`
- Ports checkout: `/usr/obj/5BSD-ports-openstack` (do not confuse with the owner ports tree)

## First actions for the next session

1. Re-read the two process/review files and inspect current PIDs plus the queue board.
2. Check the CP1/Q14 approval discrepancy against the actual owner record and automatic-review state; do not alter credentials until resolved.
3. Continue with kernel-validated typed keeper admission and its tests/review, then integrate one vertical recovery path through main, worker, keeper, mapstate and authenticated READY.
4. Keep the runtime gate disabled until the full path, required security cases and matching guest evidence pass.
