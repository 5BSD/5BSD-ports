# Copyright (c) 2026 5BSD Foundation
# Licensed under the Apache License, Version 2.0.

"""Neutron event processing for the native 5BSD network fabric.

The service runner and oslo.messaging consumer lifecycle are intentionally
separate.  This processor is called by port/network/security-group event
callbacks and never discovers devices by polling the host.
"""

from __future__ import annotations

import errno
import functools
import threading

import oslo_messaging

from oslo_log import log as logging

from networking_5bsd.fabric import (
    FABRIC_FEATURE_ARP_SPA,
    FABRIC_FEATURE_FLAT,
    FABRIC_FEATURE_LOCAL,
    FABRIC_FEATURE_MAC_SPOOF,
    FABRIC_FEATURE_VLAN,
    EVENT_PORT_BOUND,
    EVENT_PORT_FAILED,
    EVENT_NETWORK_FAILED,
    EVENT_RECONCILED,
    ISOLATION_VNET,
    NETWORK_FLAT,
    NETWORK_LOCAL,
    NETWORK_VLAN,
    PORT_BOUND,
)

LOG = logging.getLogger(__name__)


def build_agent_state(fabric, *, host, physnet_mappings):
    """Build Neutron's L2 agent state from negotiated broker capabilities."""
    if not isinstance(host, str) or not host:
        raise ValueError("agent host must be configured")
    if not isinstance(physnet_mappings, dict):
        raise ValueError("physnet mappings must be a dictionary")

    info = fabric.info
    native_physnets = {item.name: item for item in info.physnets}
    mappings = {}
    ranges = {}
    for name, interface in physnet_mappings.items():
        if (not isinstance(name, str) or not isinstance(interface, str) or
                not name or not interface):
            raise ValueError("invalid physnet mapping")
        physnet = native_physnets.get(name)
        if physnet is None:
            raise ValueError(f"physnet {name!r} is not offered by Fabric")
        mappings[name] = interface
        if physnet.vlan_min:
            ranges[name] = [(physnet.vlan_min, physnet.vlan_max)]

    features = set()
    for bit, name in ((FABRIC_FEATURE_FLAT, "FLAT"),
                      (FABRIC_FEATURE_VLAN, "VLAN"),
                      (FABRIC_FEATURE_LOCAL, "LOCAL"),
                      (FABRIC_FEATURE_MAC_SPOOF, "MAC_SPOOF"),
                      (FABRIC_FEATURE_ARP_SPA, "ARP_SPA")):
        if info.features & bit:
            features.add(name)

    return {
        "agent_type": "5BSD fabric agent",
        "binary": "neutron-5bsd-agent",
        "host": host,
        "topic": "q-agent-notifier",
        "configurations": {
            "bsd_fabric_version": 1,
            "features": sorted(features),
            "physnet_mappings": mappings,
            "vlan_ranges": ranges,
        },
        "start_flag": True,
    }


def _serialized(method):
    @functools.wraps(method)
    def call(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return call


class FabricEventProcessor:
    """Apply current Neutron state to the fabric before reporting port up."""

    _NETWORK_TYPES = {
        "flat": NETWORK_FLAT,
        "vlan": NETWORK_VLAN,
        "local": NETWORK_LOCAL,
    }

    def __init__(self, fabric, plugin_rpc, security_group_rpc, *, host,
                 agent_id, physnet_mappings):
        self.fabric = fabric
        self.plugin_rpc = plugin_rpc
        self.security_group_rpc = security_group_rpc
        self.host = host
        self.agent_id = agent_id
        self.physnet_mappings = dict(physnet_mappings)
        self._network_generations = {}
        self._pending_bindings = {}
        self._lock = threading.RLock()

    def _network(self, details):
        network_id = details.get("network_id")
        network_type = details.get("network_type")
        if not isinstance(network_id, str) or network_type not in self._NETWORK_TYPES:
            raise ValueError("missing or unsupported Neutron network details")
        physnet = details.get("physical_network") or ""
        segmentation_id = details.get("segmentation_id") or 0
        if network_type == "local":
            if physnet or segmentation_id:
                raise ValueError("local network has provider segment fields")
        elif not physnet or physnet not in self.physnet_mappings:
            raise ValueError("Neutron physnet is not configured on this host")
        mtu = details.get("mtu") or 1500
        return (network_id, self._NETWORK_TYPES[network_type], physnet,
                segmentation_id, mtu)

    @staticmethod
    def _security_policy(port, security_info):
        devices = security_info.get("devices", {})
        device = devices.get(port["port_id"])
        if not isinstance(device, dict):
            raise ValueError("Neutron did not return current port policy")
        security_groups = device.get("security_groups", ())
        if not isinstance(security_groups, (list, tuple)):
            raise ValueError("invalid port security group list")
        all_groups = security_info.get("security_groups", {})
        if not isinstance(all_groups, dict):
            raise ValueError("invalid security group rules")
        rules = list(device.get("security_group_rules", ()))
        for group_id in security_groups:
            group_rules = all_groups.get(group_id)
            if group_rules is None:
                raise ValueError("missing current security group rules")
            if not isinstance(group_rules, (list, tuple)):
                raise ValueError("invalid security group rule list")
            for source in group_rules:
                if not isinstance(source, dict):
                    raise ValueError("security group rule is not a mapping")
                rules.append(dict(source))
        port_security = port.get("port_security_enabled", True)
        if port_security and not security_info:
            raise ValueError("protected port policy is unavailable")
        policy = dict(port)
        policy["security_group_rules"] = rules
        return policy, device

    def _update_remote_groups(self, security_info):
        members = security_info.get("sg_member_ips", {})
        if not isinstance(members, dict):
            raise ValueError("invalid remote security group membership")
        for group_id, families in members.items():
            if not isinstance(families, dict):
                raise ValueError("invalid remote group address families")
            prefixes = []
            for entries in families.values():
                for entry in entries:
                    address = entry[0] if isinstance(entry, (tuple, list)) else entry
                    if not isinstance(address, str):
                        raise ValueError("invalid remote group member address")
                    prefixes.append(address)
            self.fabric.update_remote_group(group_id, prefixes)

    def _port_details(self, context, port_id):
        details = self.plugin_rpc.get_fabric_port_details(
            context, port_id, self.agent_id, self.host)
        if (not isinstance(details, dict) or details.get("device") != port_id or
                details.get("binding_state") not in
                ("ABSENT", "PENDING", "FOREIGN", "BOUND")):
            raise OSError(errno.EPROTO, "Invalid host-specific Fabric binding")
        if details["binding_state"] == "BOUND":
            if (details.get("binding_host") != self.host or
                    details.get("binding_role") not in ("ACTIVE", "STANDBY") or
                    type(details.get("binding_generation")) is not int or
                    details["binding_generation"] <= 0):
                raise OSError(errno.EPROTO, "Invalid host binding identity")
        return details

    @_serialized
    def process_port_update(self, context, port_id):
        """Fetch the host's active or standby policy without changing status."""
        details = self._port_details(context, port_id)
        if details["binding_state"] in ("ABSENT", "FOREIGN"):
            return self._revoke_lost_binding(context, port_id)
        return self._apply_or_isolate(context, port_id, details)

    def _revoke_lost_binding(self, context, port_id):
        """Take the port off this host after its binding moved away."""
        self._pending_bindings.pop(port_id, None)
        try:
            state = self.fabric.get_port(port_id)
        except OSError as exc:
            if exc.errno == errno.ENOENT:
                return False
            raise
        # Neutron may have bound the port here again since the first read.
        # Ask again now that the generation to revoke is known.
        details = self._port_details(context, port_id)
        if details["binding_state"] not in ("ABSENT", "FOREIGN"):
            return self._apply_or_isolate(context, port_id, details)
        if state.binding_gen and state.port_gen:
            self.fabric.unbind_port(port_id, state.port_gen)
        return False

    def _apply_or_isolate(self, context, port_id, details):
        """Apply one port's policy; cut the port off if it cannot be applied.

        A policy that cannot be converted concerns one tenant's port. It must
        neither leave that port on its previous policy nor stop the refresh of
        the others. Broker and RPC failures still propagate, for recovery.
        """
        try:
            return self._apply_port_details(context, port_id, details)
        except (TypeError, ValueError):
            LOG.exception("Policy of port %s cannot be applied; unbinding it",
                          port_id)
            self._pending_bindings.pop(port_id, None)
            self.process_port_delete(port_id)
            if details["binding_role"] == "ACTIVE":
                self.plugin_rpc.update_device_down_fenced(
                    context, port_id, self.agent_id, self.host,
                    details["binding_generation"])
            return False

    def _apply_port_details(self, context, port_id, details):
        if details["binding_state"] != "BOUND":
            return False
        generation = details["binding_generation"]
        role = details["binding_role"]

        network_id, network_type, physnet, seg_id, mtu = self._network(details)
        security_info = self.security_group_rpc.security_group_info_for_devices(
            context, [port_id])
        policy, _device = self._security_policy(details, security_info)
        self._update_remote_groups(security_info)
        net_gen = self.fabric.ensure_network(
            network_id, network_type, physnet, seg_id, mtu,
            ISOLATION_VNET)
        self._network_generations[network_id] = net_gen
        self.fabric.bind_port(port_id, network_id, generation,
                              {**policy, "role": role})
        self._pending_bindings[port_id] = (generation, role,
                                           details.get("admin_state_up", True))
        # A single exact-generation read closes the race where the tap became
        # ready just before the bind event was emitted. If it is not ready,
        # the later PORT_BOUND Watch event completes the transition.
        self.process_port_ready(context, port_id)
        return True

    @_serialized
    def process_port_ready(self, context, port_id):
        """Complete a pending bind only after the Fabric emits readiness."""
        pending = self._pending_bindings.get(port_id)
        if pending is None:
            return False
        generation, role, admin_up = pending
        state = self.fabric.get_port(port_id)
        if state.state != PORT_BOUND or state.binding_gen != generation:
            return False
        if not admin_up:
            del self._pending_bindings[port_id]
            return True

        result = self.plugin_rpc.update_device_up_fenced(
            context, port_id, self.agent_id, self.host, generation, role=role)
        if not isinstance(result, dict) or not result.get("accepted"):
            del self._pending_bindings[port_id]
            # The port was changed after the bind. Neutron does not notify
            # agents of every change that ends a generation (a new name does,
            # for example), so fetch the current one instead of waiting.
            details = self._port_details(context, port_id)
            if (details["binding_state"] == "BOUND" and
                    (details["binding_generation"], details["binding_role"])
                    != (generation, role)):
                self._apply_or_isolate(context, port_id, details)
            return False
        refreshed = result.get("binding_generation")
        if type(refreshed) is not int or refreshed <= 0:
            raise OSError(errno.EPROTO,
                          "Neutron returned no refreshed binding generation")
        del self._pending_bindings[port_id]
        return True

    @_serialized
    def process_port_delete(self, port_id):
        """Remove only the generation that the Fabric currently reports."""
        try:
            state = self.fabric.get_port(port_id)
        except OSError as exc:
            if exc.errno == errno.ENOENT:
                return False
            raise
        if state.port_gen == 0:
            # Plugged by the compute service but never bound.
            return False
        self.fabric.unbind_port(port_id, state.port_gen)
        self._pending_bindings.pop(port_id, None)
        return True

    @_serialized
    def resync(self, context, *, snapshot=None):
        """Re-fetch current host bindings after an agent restart/reconcile."""
        ports = self.plugin_rpc.get_ports_by_vnic_type_and_host(
            context, "normal", self.host)
        if not isinstance(ports, (list, tuple)):
            raise OSError(errno.EPROTO, "Neutron returned an invalid port snapshot")
        if snapshot is not None:
            # Preserve any generation learned by an RPC after capture. These
            # tokens fence later deletes; a stale token must fail, not be refreshed.
            for network in snapshot.networks:
                self._network_generations.setdefault(network.net_id,
                                                     network.net_gen)
        candidates = {}
        for port in ports:
            if not isinstance(port, dict):
                raise OSError(errno.EPROTO, "Neutron returned an invalid port")
            port_id = port.get("id")
            if not isinstance(port_id, str) or not port_id:
                raise OSError(errno.EPROTO, "Neutron returned a port without an ID")
            # The list projects the active binding's vif_type even when this
            # host owns an inactive binding. Resolve each candidate by host.
            candidates[port_id] = None
        captured = {port.port_id: port for port in snapshot.ports} \
            if snapshot is not None else {}
        for port_id in captured:
            candidates.setdefault(port_id, None)
        prepared = []
        for port_id in candidates:
            details = self._port_details(context, port_id)
            if self._apply_or_isolate(context, port_id, details):
                prepared.append(port_id)
                continue
            old = captured.get(port_id)
            if (details["binding_state"] not in ("ABSENT", "FOREIGN") or
                    old is None or old.binding_gen == 0 or old.port_gen == 0):
                continue
            # Only revoke the captured expectation. A concurrent newer bind
            # must fail the fence and force another capture, never be deleted.
            try:
                self.fabric.unbind_port(port_id, old.port_gen)
            except OSError as exc:
                if exc.errno != errno.ENOENT:
                    raise
            self._pending_bindings.pop(port_id, None)
        return tuple(prepared)

    @_serialized
    def process_fabric_reconciled(self, context):
        """Handle the fabric's Reconciled event without periodic polling."""
        return tuple(port_id for port_id in tuple(self._pending_bindings)
                     if self.process_port_ready(context, port_id))

    @_serialized
    def process_fabric_event(self, context, event):
        """Apply readiness and reconciliation events from the Fabric stream."""
        if event.kind == EVENT_RECONCILED:
            return self.process_fabric_reconciled(context)
        if event.kind == EVENT_PORT_BOUND:
            if not event.port_id:
                raise OSError(errno.EPROTO, "PORT_BOUND has no port ID")
            pending = self._pending_bindings.get(event.port_id)
            if pending is not None and pending[0] != event.binding_gen:
                return False
            return self.process_port_ready(context, event.port_id)
        if event.kind in (EVENT_PORT_FAILED, EVENT_NETWORK_FAILED):
            return False
        return False

    @_serialized
    def process_network_delete(self, network_id):
        """Delete a network only with the generation created by this process."""
        net_gen = self._network_generations.get(network_id)
        if net_gen is None:
            return False
        self.fabric.delete_network(network_id, net_gen)
        del self._network_generations[network_id]
        return True


class FabricRpcCallbacks:
    """Neutron fanout endpoint; no Linux device or firewall helpers used."""

    # The highest version among the methods below: Neutron sends
    # security_groups_* as 1.1, network_update as 1.4 and
    # binding_activate/deactivate as 1.5.  Without a target the endpoint is
    # 1.0 and the dispatcher rejects those calls.
    target = oslo_messaging.Target(version="1.5")

    def __init__(self, processor):
        self.processor = processor

    def port_update(self, context, port=None, **kwargs):
        port = port or kwargs.get("port") or {}
        port_id = port.get("id")
        if isinstance(port_id, str):
            return self.processor.process_port_update(context, port_id)
        return False

    def port_delete(self, context, port_id=None, **kwargs):
        port_id = port_id or kwargs.get("port_id")
        if isinstance(port_id, str):
            return self.processor.process_port_delete(port_id)
        return False

    def network_update(self, context, network=None, **_kwargs):
        # MTU/provider segment changes require refreshing every local binding.
        return self.processor.resync(context)

    def network_delete(self, context, network_id=None, **kwargs):
        network_id = network_id or kwargs.get("network_id")
        if isinstance(network_id, str):
            return self.processor.process_network_delete(network_id)
        return False

    def binding_activate(self, context, port_id=None, host=None, **kwargs):
        port_id = port_id or kwargs.get("port_id")
        host = host or kwargs.get("host")
        if host == self.processor.host and isinstance(port_id, str):
            return self.processor.process_port_update(context, port_id)
        return False

    def binding_deactivate(self, context, port_id=None, host=None, **kwargs):
        port_id = port_id or kwargs.get("port_id")
        host = host or kwargs.get("host")
        if host == self.processor.host and isinstance(port_id, str):
            return self.processor.process_port_delete(port_id)
        return False

    def security_groups_rule_updated(self, context, **_kwargs):
        return self.processor.resync(context)

    def security_groups_member_updated(self, context, **_kwargs):
        return self.processor.resync(context)

    def address_group_updated(self, context, **_kwargs):
        return self.processor.resync(context)

    def address_group_deleted(self, context, **_kwargs):
        return self.processor.resync(context)


def start_neutron_consumers(callbacks, *, start_listening=True):
    """Create Neutron event consumers, optionally leaving start to caller."""
    from neutron.agent import rpc
    from neutron_lib.agent import topics

    details = [
        (topics.PORT, topics.UPDATE),
        (topics.PORT, topics.DELETE),
        (topics.NETWORK, topics.UPDATE),
        (topics.NETWORK, topics.DELETE),
        (topics.PORT_BINDING, topics.ACTIVATE),
        (topics.PORT_BINDING, topics.DEACTIVATE),
        (topics.SECURITY_GROUP, topics.UPDATE),
    ]
    return rpc.create_consumers([callbacks], topics.AGENT, details,
                                start_listening=start_listening)
