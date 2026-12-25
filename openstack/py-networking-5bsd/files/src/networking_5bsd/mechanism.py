# Copyright (c) 2026 5BSD Foundation
# Licensed under the Apache License, Version 2.0.

"""Fail-closed ML2 binding for the native 5BSD network fabric."""

from neutron_lib.api.definitions import portbindings
from neutron_lib.plugins.ml2 import api
from neutron.plugins.ml2.drivers import mech_agent


AGENT_TYPE = "5BSD fabric agent"
VIF_TYPE = "bsd_tap"
FEATURE_FLAT = "FLAT"
FEATURE_VLAN = "VLAN"
FEATURE_LOCAL = "LOCAL"
FEATURE_MAC_SPOOF = "MAC_SPOOF"
FEATURE_ARP_SPA = "ARP_SPA"
# Security group enforcement. The Fabric client ABI has no feature bit for it
# yet, so no agent reports it and only ports without port security are bound.
FEATURE_PORT_FILTER = "PORT_FILTER"
FABRIC_VERSION = 1


class FiveBSDMechanismDriver(mech_agent.SimpleAgentMechanismDriverBase):
    """Bind only segments and port-security modes the live agent proves."""

    def __init__(self):
        super().__init__(
            AGENT_TYPE,
            VIF_TYPE,
            {portbindings.CAP_PORT_FILTER: False,
             "bsd_fabric_version": FABRIC_VERSION},
            supported_vnic_types=[portbindings.VNIC_NORMAL])

    def get_allowed_network_types(self, agent=None):
        return ("flat", "vlan", "local")

    def get_mappings(self, agent):
        config = agent.get("configurations", {})
        if not isinstance(config, dict):
            return {}
        return config.get("physnet_mappings", {})

    def check_segment_for_agent(self, segment, agent):
        if (not agent.get("admin_state_up", False) or
                not agent.get("alive", False)):
            return False

        network_type = segment.get(api.NETWORK_TYPE)
        if network_type not in self.get_allowed_network_types(agent):
            return False

        config = agent.get("configurations", {})
        if not isinstance(config, dict):
            return False
        version = config.get("bsd_fabric_version")
        if type(version) is not int or version != FABRIC_VERSION:
            return False
        features = config.get("features", ())
        if (not isinstance(features, (tuple, list, set, frozenset)) or
                any(not isinstance(feature, str) for feature in features)):
            return False

        if network_type == "local":
            return FEATURE_LOCAL in features

        physnet = segment.get(api.PHYSICAL_NETWORK)
        mappings = self.get_mappings(agent)
        if (not physnet or not isinstance(mappings, dict) or
                not isinstance(mappings.get(physnet), str) or
                not mappings[physnet]):
            return False
        needed = FEATURE_FLAT if network_type == "flat" else FEATURE_VLAN
        if needed not in features:
            return False

        if network_type == "vlan":
            vlan_id = segment.get(api.SEGMENTATION_ID)
            ranges = config.get("vlan_ranges", {})
            if (type(vlan_id) is not int or not 1 <= vlan_id <= 4094 or
                    not isinstance(ranges, dict)):
                return False
            allowed = ranges.get(physnet, ())
            if not isinstance(allowed, (tuple, list)) or not any(
                    isinstance(pair, (tuple, list)) and len(pair) == 2 and
                    type(pair[0]) is int and type(pair[1]) is int and
                    1 <= pair[0] <= pair[1] <= 4094 and
                    pair[0] <= vlan_id <= pair[1] for pair in allowed):
                return False

        return True

    def try_to_bind_segment_for_agent(self, context, segment, agent):
        port = context.current
        if not self.check_segment_for_agent(segment, agent):
            return False

        port_security = port.get("port_security_enabled", True)
        if port_security:
            features = agent.get("configurations", {}).get("features", ())
            if not {FEATURE_MAC_SPOOF, FEATURE_ARP_SPA,
                    FEATURE_PORT_FILTER}.issubset(features):
                return False

        context.set_binding(
            segment[api.ID], VIF_TYPE,
            {portbindings.VIF_DETAILS_CONNECTIVITY:
             portbindings.CONNECTIVITY_L2,
             portbindings.CAP_PORT_FILTER: port_security,
             "bsd_fabric_version": FABRIC_VERSION})
        return True
