"""Unit tests for the native 5BSD ML2 segment-binding contract."""

import unittest

from neutron_lib.api.definitions import portbindings
from neutron_lib.plugins.ml2 import api

from networking_5bsd.mechanism import (
    AGENT_TYPE,
    FEATURE_ARP_SPA,
    FEATURE_FLAT,
    FEATURE_LOCAL,
    FEATURE_MAC_SPOOF,
    FEATURE_PORT_FILTER,
    FEATURE_VLAN,
    VIF_TYPE,
    FiveBSDMechanismDriver,
)


def make_agent(*, features=None, **overrides):
    config = {
        "bsd_fabric_version": 1,
        "features": [FEATURE_FLAT, FEATURE_VLAN, FEATURE_LOCAL,
                     FEATURE_MAC_SPOOF, FEATURE_ARP_SPA],
        "physnet_mappings": {"provider": "igb0"},
        "vlan_ranges": {"provider": [(100, 200)]},
    }
    if features is not None:
        config["features"] = features
    state = {"admin_state_up": True, "alive": True, "configurations": config}
    state.update(overrides)
    return state


def segment(network_type, **overrides):
    result = {api.ID: "segment-id", api.NETWORK_TYPE: network_type}
    result.update(overrides)
    return result


class BindingContext:
    current = {"port_security_enabled": True}

    def __init__(self):
        self.binding = None

    def set_binding(self, segment_id, vif_type, details):
        self.binding = (segment_id, vif_type, details)


class FiveBSDMechanismTests(unittest.TestCase):
    def setUp(self):
        self.driver = FiveBSDMechanismDriver()

    def test_accepts_only_live_agent_and_supported_network_types(self):
        self.assertTrue(self.driver.check_segment_for_agent(
            segment("flat", **{api.PHYSICAL_NETWORK: "provider"}), make_agent()))
        self.assertTrue(self.driver.check_segment_for_agent(
            segment("vlan", **{api.PHYSICAL_NETWORK: "provider",
                                api.SEGMENTATION_ID: 150}), make_agent()))
        self.assertTrue(self.driver.check_segment_for_agent(
            segment("local"), make_agent()))

        denied = [
            (segment("flat", **{api.PHYSICAL_NETWORK: "provider"}),
             make_agent(admin_state_up=False)),
            (segment("flat", **{api.PHYSICAL_NETWORK: "provider"}),
             make_agent(alive=False)),
            (segment("gre"), make_agent()),
            (segment("flat", **{api.PHYSICAL_NETWORK: "missing"}),
             make_agent()),
            (segment("flat", **{api.PHYSICAL_NETWORK: "provider"}),
             make_agent(configurations={"features": [FEATURE_FLAT],
                                        "physnet_mappings": {"provider": ""}})),
            (segment("flat", **{api.PHYSICAL_NETWORK: "provider"}),
             make_agent(configurations={"features": FEATURE_FLAT,
                                        "physnet_mappings": {"provider": "igb0"}})),
            (segment("flat", **{api.PHYSICAL_NETWORK: "provider"}),
             make_agent(configurations=[])),
            (segment("flat", **{api.PHYSICAL_NETWORK: "provider"}),
             make_agent(configurations={"features": [FEATURE_FLAT, {}],
                                        "physnet_mappings": {"provider": "igb0"}})),
        ]
        for candidate, agent in denied:
            with self.subTest(candidate=candidate, agent=agent):
                self.assertFalse(self.driver.check_segment_for_agent(candidate, agent))

    def test_requires_exact_fabric_protocol_version(self):
        candidate = segment("local")
        for version in (None, 0, 2, True, "1"):
            config = {**make_agent()["configurations"],
                      "bsd_fabric_version": version}
            with self.subTest(version=version):
                self.assertFalse(self.driver.check_segment_for_agent(
                    candidate, make_agent(configurations=config)))

    def test_vlan_id_and_agent_ranges_must_be_valid(self):
        agent = make_agent()
        for vlan_id in (0, 99, 201, 4095, True, "150", None):
            with self.subTest(vlan_id=vlan_id):
                self.assertFalse(self.driver.check_segment_for_agent(
                    segment("vlan", **{api.PHYSICAL_NETWORK: "provider",
                                        api.SEGMENTATION_ID: vlan_id}), agent))

        for ranges in ({"provider": [(0, 200)]},
                       {"provider": [(100, 4095)]},
                       {"provider": [(200, 100)]},
                       {"provider": "100-200"},
                       []):
            with self.subTest(ranges=ranges):
                bad_agent = make_agent(configurations={
                    **agent["configurations"], "vlan_ranges": ranges})
                self.assertFalse(self.driver.check_segment_for_agent(
                    segment("vlan", **{api.PHYSICAL_NETWORK: "provider",
                                        api.SEGMENTATION_ID: 150}), bad_agent))

    def test_protected_port_requires_every_enforcement_capability(self):
        candidate = segment("flat", **{api.PHYSICAL_NETWORK: "provider"})
        enforcing = [FEATURE_FLAT, FEATURE_MAC_SPOOF, FEATURE_ARP_SPA,
                     FEATURE_PORT_FILTER]
        context = BindingContext()
        self.assertTrue(self.driver.try_to_bind_segment_for_agent(
            context, candidate, make_agent(configurations={
                **make_agent()["configurations"], "features": enforcing})))
        self.assertEqual(("segment-id", VIF_TYPE, {
            portbindings.VIF_DETAILS_CONNECTIVITY: portbindings.CONNECTIVITY_L2,
            portbindings.CAP_PORT_FILTER: True,
            "bsd_fabric_version": 1,
        }), context.binding)

        for feature in enforcing[1:]:
            features = [name for name in enforcing if name != feature]
            context = BindingContext()
            self.assertFalse(self.driver.try_to_bind_segment_for_agent(
                context, candidate, make_agent(configurations={
                    **make_agent()["configurations"], "features": features})))
            self.assertIsNone(context.binding)

    def test_unprotected_port_does_not_require_security_features(self):
        candidate = segment("flat", **{api.PHYSICAL_NETWORK: "provider"})
        context = BindingContext()
        context.current = {"port_security_enabled": False}
        self.assertTrue(self.driver.try_to_bind_segment_for_agent(
            context, candidate, make_agent(features=[FEATURE_FLAT])))
        self.assertEqual(VIF_TYPE, context.binding[1])
        self.assertIs(False,
                      context.binding[2][portbindings.CAP_PORT_FILTER])

    def test_driver_identity(self):
        self.assertEqual(AGENT_TYPE, self.driver.agent_type)
        self.assertEqual(VIF_TYPE, self.driver.vif_type)


if __name__ == "__main__":
    unittest.main()
