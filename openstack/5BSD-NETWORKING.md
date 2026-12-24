# 5BSD native Neutron integration: research and implementation direction

Status: research findings below remain useful, but the candidate architecture
and first-slice proposal have been superseded by the owner-approved design at
`/home/koryheard/5bsd-designs/network-stacks-and-broker.md` (rev 1.3a).
Applies to Neutron 29.0.0, Nova 34.1.0 and os-vif 5.2.1 release sources.
The branch contains an unqualified `bsd_tap` VIF conversion, a `vif_plug_bsd`
plugin calling libnetworkcmp, Nova plug-before-XML ordering, destination
migration-role propagation through Nova to a versioned os-vif field, and a
fail-closed `5bsd` ML2 mechanism driver. The `neutron-5bsd-agent` entry point
and service lifecycle are implemented, with explicit `workers=1, no_fork=True`
to keep the serving process in the launched main identity under either
oslo.service backend. BSDNetwork still has no serving Fabric endpoint, and
libvirt has no descriptor-only tap fd handoff. Native SwitchBoard unit
packaging and live service integration remain incomplete; the legacy Nova
and libvirt rc scripts still daemonize. Removing those flags without a
native supervisor path would block legacy rc startup. The network service
recipes remain BROKEN and no end-to-end deployment is qualified.

The libvirt 12.9.0 source audit narrows the handoff gap: its bhyve command
builder supports `network` and `bridge` by creating/opening a tap through
`virNetDevTapCreateInBridgePort`, then passes the resulting interface name
to bhyve. Its `ethernet` type falls through to `VIR_ERR_CONFIG_UNSUPPORTED`.
The current Nova VIF patch renders a libvirt host-backend `ethernet`
interface and now includes the broker port UUID and plug generation on its
`<source>` element. This prepares the per-interface metadata libvirt needs,
but libvirt 12.9.0 does not parse those attributes yet, so it still does not
provide a working interface path or call
`networkcmp_fabric_open_port_data`.
The first bhyve `tapfd:<fd>` backend now consumes an inherited tap data
descriptor without reopening its device path and requires a stable
`checkpoint_identity` for migration. Libvirt does not yet request or pass that
descriptor, and BSDNetwork still does not serve the Fabric endpoint. Keep the
VIF unqualified until those paths are implemented and tested.

## Findings

* The historical Neutron fork patch only disables database transaction
  guards; it is not a networking driver. Neither that patch nor a privilege
  bypass solves native networking and neither should be applied.
* Neutron's SimpleAgentMechanismDriverBase refuses unavailable/dead agents,
  selects compatible segments, and calls context.set_binding only after its
  segment check succeeds. L2 agent RPC has report_state, get_device_details,
  update_device_up, and update_device_down operations. These are useful
  integration points, but inheriting the Linux common agent without review
  may pull in Linux networking and privilege assumptions.
* Native 5BSD has if_bridge, tuntap, VNET, VLAN, packet filtering, and bhyve's
  tap backend in the source tree. Their availability in a given kernel, and
  the ownership and security of any combination, still require testing.
* Nova 34.1.0 rejects binding:vif_type=bridge in both
  nova/network/neutron.py:_nw_info_build_network and
  nova/network/os_vif_util.py:nova_to_osvif_vif. The remaining
  libvirt/vif.py VIFBridge XML path does not override those rejections. The
  historical bhyve model addition is not sufficient.
* Nova libvirt's _create_guest_with_network constructs Neutron plug event
  waits only for virt_type kvm or qemu. A bhyve backend needs a reviewed
  readiness contract and corresponding guest-launch integration; simply
  expanding the tuple is not proof the driver can pause and order bhyve
  safely.
* if_bridge defaults pfil_bridge and pfil_member to zero (also observed
  on this host). IP pfil hooks do not automatically enforce ARP anti-spoof
  rules; bridge code passes ARP after optional layer-2 hooks. A bridge is not
  security-group or port-security enforcement. Neither CAP_PORT_FILTER=false
  nor advertising port binding ensures Neutron's requested policy is enforced.
* Interface names are limited by IF_NAMESIZE=16 including NUL. UUID prefix
  truncation must not be used as proof of identity. Source analysis of a
  separate 5BSD CNI implementation found bridge addm can change member MTU;
  a correct implementation must verify both endpoints and handle existing
  bridges rather than assume requested MTU survives attachment.
* Existing Neutron DHCP and router agents are Linux-oriented. Native L2 alone
  will not deliver DHCP, routing, metadata, floating IPs, security groups,
  multi-host overlay, or deployable OpenStack networks.

## ML2 binding unit checks

The mechanism driver's fail-closed segment checks have focused unit tests in
`openstack/tests/test_networking_5bsd.py`. With Neutron and neutron-lib staged
in `OPENSTACK_SITE`, run them from the ports worktree with:

```sh
EVENTLET_NO_GREENDNS=yes \
PYTHONPATH="$OPENSTACK_SITE:$PWD/openstack/networking-5bsd" \
python3.12 openstack/tests/test_networking_5bsd.py -v
```

These checks cover live/admin agent state, supported segment and physnet,
valid VLAN ranges and IDs, malformed agent feature/configuration payloads,
both required protected-port enforcement features, and the binding payload.
They do not exercise Neutron RPC, a live agent,
BSDNetwork, or kernel networking, and do not qualify the driver for runtime.

## Current implementation direction

Implement the native Neutron ML2 mechanism driver and foreground agent from
the approved contract in design sections 7-8. The privileged broker is part
of BSDNetwork's existing `system.Network` provider, exposed through typed
Fabric and Stack endpoints over SwitchBoard channels. Broker authorization
uses the authenticated service identity and design policy; it is not an
arbitrary command runner and does not bypass oslo privilege checks. Persist
object identity and generations, reconcile after worker restart, and never
adopt or delete an interface based only on its short name.

The Fabric client protocol now defines a cursor-based `Watch` call. Its
`PORT_BOUND` event carries the exact binding and port generations, allowing
the agent to finish Neutron readiness after either ordering of tap creation
and policy bind. A zero cursor establishes a baseline; an expired cursor
requires object resync. The client ABI and Neutron-side watch loop are
implemented. BSDNetwork still needs to retain and emit these events.

Nova uses the new `bsd_tap` VIF type and a matching 5BSD os-vif plugin. The
ML2 driver binds only when the live agent reports compatible features and
physnet. Protected ports remain unbound/down until the required bridge input
filtering, security policy, anti-spoof checks, and lifecycle contract are
implemented. The accepted v1 configuration uses config drive with static
network data. Qualification proceeds through NS0-NS6, OC-1, SB1, NB0-NB2,
BV1, then OS1-OS3 in the design's stated order. VM boot and migration require
the physical VT-x/AMD-V qualification gate; TCG did not provide nested SVM.

## Historical first-slice proposal (superseded)

The numbered proposal below is retained as source-analysis context. Its
out-of-tree broker recommendation, defer-to-future decisions, and suggested
slice order are not the current plan; use the approved design's NS/NB/BV/OS
sequence and decisions instead.

1. Specify the port lifecycle and its exact Neutron/Nova responsibilities:
   bind generation, host and network mapping, allocation, broker authorization,
   interface readiness, policy-before-forwarding, UP/DOWN reporting, rollback,
   retries, deletion, crash recovery, migration, MTU and stale event handling.
   Decide how the agent receives work before Nova creates a tap; don't depend
   on a tap-observation event that can only happen after Nova needs the bridge.
2. Implement the ML2 agent/mechanism binding handshake and its versioned
   capabilities with dependency-injected, unprivileged tests. Protected and
   unsupported ports must remain refused until policy support is real. Test
   no agent, dead agent, wrong host/segment/VNIC, absent or obsolete capability,
   duplicate/stale generations, policy failures and loss of broker. Preserve
   transaction and provisioning guards.
3. In parallel implement the matching Nova/os-vif conversion and lifecycle,
   with tests for native/bhyve and regression tests retaining upstream rejection
   on other platforms. Model guest readiness and cleanup explicitly.
4. Exercise a scoped broker and real kernel networking inside a disposable
   privileged 5BSD guest. Test two local VMs for connectivity and tenant
   isolation, link and bridge cleanup, reboot/reconcile, parallel creates,
   name collision, MTU mismatch, denied/allowed traffic and ARP/ND spoofing;
   verify guest startup does not succeed with policy missing. Host tests may
   use fakes only and must not alter live networking.
5. Add DHCP/routing and multi-host transport only after their security and
   lifecycle design is supported and tested. Then validate a full create,
   configure, network, access and delete workflow.

## Evidence paths

* /usr/obj/5BSD-ports/openstack/reference/neutron-xena-freebsd.patch
* Neutron 29.0.0: neutron/plugins/ml2/drivers/mech_agent.py
* Neutron 29.0.0: neutron/agent/rpc.py
* Nova 34.1.0: nova/network/neutron.py
* Nova 34.1.0: nova/network/os_vif_util.py
* Nova 34.1.0: nova/virt/libvirt/driver.py
* /usr/src/sys/net/if_bridge.c, /usr/src/sys/net/if_tuntap.c,
  /usr/src/usr.sbin/bhyve/net_backends.c, /usr/src/sys/net/if.h
* /home/koryheard/k8s-cni-mtu-r1/STATUS.md (separate CNI research; not proof
  of this Neutron implementation)

## Handshake and privilege follow-up

The stock ML2 L2 provisioning barrier is useful but is not a versioned
commit token. In neutron/plugins/ml2/rpc.py, update_device_up is keyed by
device, agent ID and host; it has no port revision or binding-generation
argument. In the nonmatching-host branch, compute-port migration can directly
notify Nova that the port is active. A native implementation must establish
how delayed completions, same-host rebinding, migration, policy updates and
broker restart are fenced end-to-end; an agent-local generation alone cannot
prove that the stock server accepts only current completions. Treat migration
as unsupported until this is designed and tested. Do not claim that adding a
client-side number to the existing RPC changes the server's semantics.

Implementation update (2026-12-21): the maintained Neutron port now carries
an opt-in RPC 1.10 extension for binding-generation fencing.
`get_device_details` returns the port's current revision as
`binding_generation`; `update_device_up_fenced` and
`update_device_down_fenced` send it back. Neutron requires the generation for
`bsd_tap`, and `update_port_status_if_revision` locks the port row, compares
the current revision, and checks the requesting host's active or inactive
binding before accepting a status completion. Missing and stale generations
do not update status; other VIF types retain the stock RPC path. Focused RPC
tests pass. The native agent does not yet use this extension, and the DB
integration tests for the row lock have not run because the host staging
overlay lacks Neutron's `WebTest` test dependency. This is server-side
groundwork, not end-to-end fencing qualification; migration notifications and
broker restart still need integration tests.

Neutron's port details include fixed IPs, allowed address pairs, security
groups and port_security_enabled, with missing security state defaulting to
true in the resource-cache path. Security decisions must be based on current
complete policy, not just a capability bit or an empty/omitted dictionary.
Check port admin state and agent administrative state as well as liveness;
inspect the whole binding path instead of assuming host_agents filters all
administratively disabled agents.

5BSD's libservice exposes a service identity containing authenticated caller
label, rights and image identity, and direct sessions through SwitchBoard.
This is a candidate authenticated transport for an L2 broker, not sufficient
in itself to authorize network-object mutations. BSDNetwork/libnetworkcmp
currently offer socket brokering and a narrowed, read-only PF-state descriptor;
these do not implement bridge, tap, or firewall policy management. The
existing system gate constants do not name an interface configuration gate.
Before implementation, prove the actual kernel authority needed for each
operation and choose a sufficiently constrained design; do not describe an
ambient-authority broker as capability-confined merely because it accepts a
capability channel. Review any required base changes with the normal 5BSD
build and test integration.

## Decisions for the owner (2026-12-19)

Neutron stays BROKEN until these are decided; the finish plan (README.5BSD)
packages and tests everything that does not depend on them.

### N1. Network backend

* **A. Native ML2 mechanism driver and agent (recommended).**  An
  out-of-tree, versioned 5BSD driver: if_bridge per network, tap per port
  (bhyve's tap backend), pf anchors for security groups and anti-spoofing,
  a host agent that reports capabilities only after the policy backend is
  verified (the "Candidate architecture" above).  Smallest attack surface
  and the only option that uses 5BSD's own networking; most new code.
* **B. Open vSwitch with the stock ML2/OVS agent.**  Needs net/openvswitch
  3.x (the tree has 2.17.12) and devel/py-ovs >3.3 (tree 2.9.0).  The stock
  agent's firewall (iptables hybrid) and the DHCP/L3 agents assume Linux
  network namespaces and iptables; each would need a 5BSD rewrite, and
  OVS's FreeBSD datapath is userspace only.
* **C. OVN.**  Same OVS 3.x requirement plus ovn-northd/ovn-controller,
  which have no FreeBSD support upstream.
* **D. API server only (interim, recommended in addition to A).**  Package
  neutron-server with ML2 and no mechanism driver that binds ports, so the
  API, database, policy and Keystone integration can be tested and used by
  Nova's control plane while A is built.  Ports stay unbound; nothing claims
  connectivity.

### N2. Privilege separation for network changes

* **A. A narrow typed broker (recommended).**  A small privileged service
  per host with fixed operations (create/destroy bridge, attach/detach tap,
  load a pf anchor for one port), reached over a SwitchBoard/libservice
  channel and authorizing callers by audit token; Neutron's agent runs
  unprivileged.  Needs an interface-configuration authority on the base
  side (the ifnet descriptor work, network-interface-descriptors.md, is the
  natural carrier) - a base design item, not a ports change.
* **B. oslo.privsep as is.**  Its daemon drops Linux capabilities with
  capset(2); FreeBSD has none, so the daemon would keep full root.  Not
  acceptable as the privilege boundary.
* **C. oslo.rootwrap with 5BSD filters.**  Command filters over a root
  helper (sudo); coarse, string-matched, historically bypassable.  Not
  recommended.

Recommendation: N1 = A, with D as the first package; N2 = A.

## Owner decisions (2026-12-19)

The owner accepted the recommendations above: **N1 = A** (a native 5BSD
ML2 mechanism driver and host agent), with **D** (neutron-server with ML2
and no port-binding driver: API, database, policy and Keystone only) as the
first Neutron package; **N2 = A** (a narrow typed network broker reached
over a SwitchBoard/libservice channel, authorizing callers by audit token).
The broker's base side builds on the network interface descriptor work and
is a base design item, recorded in
/home/koryheard/5bsd-issues/2026-12-19-openstack-network-broker-base-design.md.
Order: neutron-server (D) after Keystone, Placement and Glance; the ML2
driver, agent and broker follow.
