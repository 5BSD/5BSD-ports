# 5BSD native Neutron integration: research and initial slice

Status: source analysis, not implemented or verified. Applies to Neutron
29.0.0 and Nova 34.1.0 release sources. Existing
service recipes remain BROKEN. This document does not authorize deployment.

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

## Candidate architecture

Use an out-of-tree, versioned native L2 package, with a Neutron ML2 mechanism
driver, a host agent and a small privileged network broker. The broker accepts
narrow typed operations using authenticated caller identity; it does not expose
an arbitrary command runner or remove oslo privilege checks. Evaluate 5BSD
capability channels and SwitchBoard for transport and confinement; verify
their availability and how service restart affects outstanding operations
before choosing them. The broker keeps owned-object identity, request
idempotency, operation generation, and reconciles after process/host restart.
Never delete or adopt an interface merely because its short name matches.
The agent reports capabilities only after verifying the matching broker and
policy backend. A missing, stale, failed, or unsupported security backend must
leave protected ports unbound or down, not silently remove the requested
policy. Reconciliation must withdraw readiness if policy installation fails.

Start with single-host local-segment test networks in a disposable guest,
with two bhyve guests and no external bridge uplink. The first slice needs a
real, explicit policy contract before any port is reported usable. Either
implement the required security-group, allowed-address-pair and anti-spoof
semantics for the requested port, or refuse it. An explicitly unprotected
port may only be considered as a separate administrator-controlled test case
after confirming the complete Neutron contract; it is not a substitute for
supporting default protected ports. Do not change global firewall sysctls on
the host as a side effect of the test.

Use a coordinated Nova VIF and 5BSD os-vif driver contract; avoid reporting an
OVS binding when OVS is not actually in use. Decide whether to introduce a
new VIF type or explicitly reintroduce bridge support scoped to a native
backend only after examining Nova, neutron-lib API extension/versioning,
os-vif plugin discovery, libvirt bhyve XML and live capabilities. Keep the
Neutron mechanism driver independent of exact OS interface names, or make
any mapping allocated, collision-detected, ownership-checked and durable.

## First concrete implementation and qualification slice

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
