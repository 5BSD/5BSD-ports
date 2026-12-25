"""Unprivileged tests for the Neutron-to-Fabric event processor."""

import errno
import unittest
from unittest import mock
from types import SimpleNamespace

from networking_5bsd.agent import (
    FabricEventProcessor,
    FabricRpcCallbacks,
    build_agent_state,
)
from networking_5bsd.fabric import (
    EVENT_PORT_BOUND,
    FabricEvent,
    FabricSnapshot,
    SnapshotPort,
    FABRIC_FEATURE_ARP_SPA,
    FABRIC_FEATURE_FLAT,
    FABRIC_FEATURE_MAC_SPOOF,
    FABRIC_FEATURE_VLAN,
    PORT_BOUND,
    PORT_QUARANTINED,
    Physnet,
    ProtocolInfo,
    _policy_from_neutron,
)


PORT_ID = "00000000-0000-0000-0000-000000000001"
NETWORK_ID = "00000000-0000-0000-0000-000000000002"
GROUP_ID = "00000000-0000-0000-0000-000000000003"


class FakeFabric:
    def __init__(self, *, state=None):
        self.state = state or SimpleNamespace(
            state=PORT_BOUND, binding_gen=17, port_gen=23)
        self.calls = []

    def update_remote_group(self, *args):
        self.calls.append(("remote", args))

    def ensure_network(self, *args):
        self.calls.append(("ensure", args))
        return 11

    def bind_port(self, *args):
        self.calls.append(("bind", args))
        return 23

    def get_port(self, *_args):
        self.calls.append(("get", _args))
        return self.state

    def unbind_port(self, *args):
        self.calls.append(("unbind", args))

    def delete_network(self, *args):
        self.calls.append(("delete_network", args))


class FakePluginRpc:
    def __init__(self, details=None, up_result=None):
        self.details = details or {
            "device": PORT_ID,
            "port_id": PORT_ID,
            "network_id": NETWORK_ID,
            "network_type": "flat",
            "physical_network": "provider",
            "segmentation_id": None,
            "mtu": 1450,
            "binding_generation": 17,
            "binding_state": "BOUND",
            "binding_host": "compute-1",
            "binding_role": "ACTIVE",
            "mac_address": "fa:16:3e:00:00:01",
            "fixed_ips": [{"ip_address": "192.0.2.7"}],
            "allowed_address_pairs": [],
            "port_security_enabled": True,
            "admin_state_up": True,
        }
        self.up_result = up_result or {
            "accepted": True, "binding_generation": 18}
        self.up_calls = []
        self.down_calls = []
        self.up_roles = []
        self.ports = [{"id": PORT_ID, "binding:vif_type": "bsd_tap"},
                      {"id": NETWORK_ID, "binding:vif_type": "other"}]

    def get_fabric_port_details(self, _context, port_id, *_args):
        if port_id != PORT_ID:
            return {"device": port_id, "binding_state": "FOREIGN"}
        return self.details

    def update_device_up_fenced(self, *args, role="ACTIVE"):
        self.up_calls.append(args)
        self.up_roles.append(role)
        return self.up_result

    def update_device_down_fenced(self, *args):
        self.down_calls.append(args)

    def get_ports_by_vnic_type_and_host(self, *_args):
        return self.ports


class FakeSecurityGroupRpc:
    def __init__(self, result=None):
        self.result = result or {
            "devices": {PORT_ID: {"security_groups": [GROUP_ID]}},
            "security_groups": {GROUP_ID: [{
                "direction": "ingress", "ethertype": "IPv4",
                "protocol": "tcp", "port_range_min": 22,
                "port_range_max": 22, "remote_ip_prefix": "192.0.2.0/24",
            }]},
            "sg_member_ips": {},
        }

    def security_group_info_for_devices(self, *_args):
        return self.result


class FabricEventProcessorTests(unittest.TestCase):
    def setUp(self):
        self.fabric = FakeFabric()
        self.plugin = FakePluginRpc()
        self.security = FakeSecurityGroupRpc()
        self.processor = FabricEventProcessor(
            self.fabric, self.plugin, self.security, host="compute-1",
            agent_id="agent-1", physnet_mappings={"provider": "ix0"})
        self.callbacks = FabricRpcCallbacks(self.processor)

    def test_installs_policy_before_fenced_up_notification(self):
        self.assertTrue(self.processor.process_port_update("ctx", PORT_ID))
        self.assertEqual(["ensure", "bind", "get"],
                         [call[0] for call in self.fabric.calls])
        bind_call = self.fabric.calls[1][1]
        self.assertEqual(17, bind_call[2])
        self.assertEqual(1, len(self.plugin.up_calls))
        self.assertEqual(17, self.plugin.up_calls[0][-1])

    def test_never_reports_up_for_wrong_or_stale_fabric_generation(self):
        self.fabric.state.state = PORT_QUARANTINED
        self.assertTrue(self.processor.process_port_update("ctx", PORT_ID))
        self.fabric.state.binding_gen = 16
        self.assertFalse(self.processor.process_port_ready("ctx", PORT_ID))
        self.assertEqual([], self.plugin.up_calls)

    def test_address_group_rule_is_left_out_of_the_policy(self):
        self.security.result["security_groups"][GROUP_ID][0].pop(
            "remote_ip_prefix")
        self.security.result["security_groups"][GROUP_ID][0][
            "remote_address_group_id"] = GROUP_ID
        with self.assertLogs("networking_5bsd.fabric", "WARNING"):
            self.assertTrue(self.processor.process_port_update("ctx", PORT_ID))
            policy = next(args for op, args in self.fabric.calls
                          if op == "bind")[3]
            native, _keepalive = _policy_from_neutron(policy)
        self.assertEqual(0, native.nsecurity_rules)

    def test_delete_uses_fabric_port_generation(self):
        self.assertTrue(self.processor.process_port_delete(PORT_ID))
        self.assertEqual(("unbind", (PORT_ID, 23)), self.fabric.calls[1])

    def test_port_that_cannot_be_applied_is_cut_off_and_reported(self):
        self.plugin.details["physical_network"] = "unknown"
        with self.assertLogs("networking_5bsd.agent", "ERROR"):
            self.assertFalse(
                self.processor.process_port_update("ctx", PORT_ID))
        self.assertEqual(["get", "unbind"],
                         [call[0] for call in self.fabric.calls])
        self.assertEqual([("ctx", PORT_ID, "agent-1", "compute-1", 17)],
                         self.plugin.down_calls)
        self.assertEqual([], self.plugin.up_calls)

    def test_cutting_off_a_port_that_was_never_bound(self):
        self.plugin.details["physical_network"] = "unknown"
        self.fabric.state.port_gen = 0
        with self.assertLogs("networking_5bsd.agent", "ERROR"):
            self.assertFalse(
                self.processor.process_port_update("ctx", PORT_ID))
        self.assertEqual(["get"], [call[0] for call in self.fabric.calls])

    def test_one_bad_port_does_not_stop_the_resync(self):
        good = self.plugin.details
        bad = {**good, "device": NETWORK_ID, "port_id": NETWORK_ID,
               "physical_network": "unknown"}
        self.plugin.ports.reverse()
        self.plugin.get_fabric_port_details = (
            lambda _ctx, port_id, *_args: bad if port_id == NETWORK_ID
            else good)
        with self.assertLogs("networking_5bsd.agent", "ERROR"):
            self.assertEqual((PORT_ID,), self.processor.resync("ctx"))

    def test_port_edited_after_the_bind_is_applied_again(self):
        # The edit changed the generation without an RPC to the agent.
        edited = {**self.plugin.details, "binding_generation": 18}

        def edit(*_args, **_kwargs):
            self.plugin.details = edited
            self.fabric.state.binding_gen = 18
            self.plugin.update_device_up_fenced = up
            return {"accepted": False, "binding_generation": 18}

        up = mock.Mock(return_value={"accepted": True,
                                     "binding_generation": 19})
        self.plugin.update_device_up_fenced = mock.Mock(side_effect=edit)
        self.processor.process_port_update("ctx", PORT_ID)
        self.assertEqual([17, 18], [args[2] for op, args in self.fabric.calls
                                    if op == "bind"])
        self.assertEqual(18, up.call_args.args[4])

    def test_rejected_unchanged_generation_is_not_repeated(self):
        self.plugin.up_result = {"accepted": False,
                                 "binding_generation": None}
        self.processor.process_port_update("ctx", PORT_ID)
        self.assertEqual(1, len(self.plugin.up_calls))

    def test_update_of_a_port_bound_elsewhere_revokes_it_here(self):
        self.plugin.details = {"device": PORT_ID, "binding_state": "FOREIGN"}
        self.assertFalse(self.processor.process_port_update("ctx", PORT_ID))
        self.assertEqual(("unbind", (PORT_ID, 23)), self.fabric.calls[-1])

    def test_update_of_a_port_unknown_here_does_nothing(self):
        self.plugin.details = {"device": PORT_ID, "binding_state": "ABSENT"}
        self.fabric.get_port = mock.Mock(
            side_effect=OSError(errno.ENOENT, "no port"))
        self.assertFalse(self.processor.process_port_update("ctx", PORT_ID))
        self.assertEqual([], self.fabric.calls)

    def test_resync_prepares_only_native_ports_then_uses_reconciled_event(self):
        self.fabric.state.state = PORT_QUARANTINED
        self.assertEqual((PORT_ID,), self.processor.resync("ctx"))
        self.assertEqual([], self.plugin.up_calls)
        self.fabric.state.state = PORT_BOUND
        self.assertEqual((PORT_ID,),
                         self.processor.process_fabric_reconciled("ctx"))
        self.assertEqual(1, len(self.plugin.up_calls))

    def test_port_bound_event_completes_only_matching_generation(self):
        self.fabric.state.state = PORT_QUARANTINED
        self.processor.process_port_update("ctx", PORT_ID)
        self.fabric.state.state = PORT_BOUND
        stale = FabricEvent(1, 0, EVENT_PORT_BOUND, PORT_ID, NETWORK_ID,
                            3, 16, 23, 0)
        self.assertFalse(self.processor.process_fabric_event("ctx", stale))
        ready = FabricEvent(2, 0, EVENT_PORT_BOUND, PORT_ID, NETWORK_ID,
                            3, 17, 23, 0)
        self.assertTrue(self.processor.process_fabric_event("ctx", ready))
        self.assertEqual(1, len(self.plugin.up_calls))

    def test_rpc_callbacks_scope_binding_events_to_this_host(self):
        self.assertTrue(self.callbacks.port_update(
            "ctx", port={"id": PORT_ID}))
        self.assertFalse(self.callbacks.binding_activate(
            "ctx", PORT_ID, "other-host"))
        self.assertTrue(self.callbacks.binding_activate(
            "ctx", PORT_ID, "compute-1"))
        self.assertEqual(2, len([call for call in self.fabric.calls
                                 if call[0] == "bind"]))

    def test_agent_state_advertises_only_negotiated_capabilities(self):
        self.fabric.info = ProtocolInfo(
            FABRIC_FEATURE_FLAT | FABRIC_FEATURE_VLAN |
            FABRIC_FEATURE_MAC_SPOOF | FABRIC_FEATURE_ARP_SPA,
            (Physnet("provider", 100, 200),))
        state = build_agent_state(
            self.fabric, host="compute-1",
            physnet_mappings={"provider": "ix0"})
        self.assertEqual("5BSD fabric agent", state["agent_type"])
        self.assertEqual({"FLAT", "VLAN", "MAC_SPOOF", "ARP_SPA"},
                         set(state["configurations"]["features"]))
        self.assertEqual({"provider": [(100, 200)]},
                         state["configurations"]["vlan_ranges"])

    def test_agent_state_refuses_mapping_absent_from_fabric(self):
        self.fabric.info = ProtocolInfo(0, ())
        with self.assertRaises(ValueError):
            build_agent_state(
                self.fabric, host="compute-1",
                physnet_mappings={"provider": "ix0"})


class SnapshotReconciliationTests(unittest.TestCase):
    setUp = FabricEventProcessorTests.setUp

    def capture(self):
        return FabricSnapshot(1, 9, (), (SnapshotPort(
            PORT_ID, NETWORK_ID, "", 0, 0, 17, 23, 0),))

    def test_inactive_destination_recovered_as_standby(self):
        self.plugin.details["binding_role"] = "STANDBY"
        # The host-list port dictionary can describe the source's VIF type.
        self.plugin.ports = [{"id": PORT_ID, "binding:vif_type": "other"}]
        self.assertEqual((PORT_ID,), self.processor.resync(
            "ctx", snapshot=self.capture()))
        binding = next(args for op, args in self.fabric.calls if op == "bind")
        self.assertEqual("STANDBY", binding[3]["role"])
        self.assertEqual(["STANDBY"], self.plugin.up_roles)

    def test_standby_notifies_only_after_matching_fabric_readiness(self):
        self.plugin.details["binding_role"] = "STANDBY"
        self.fabric.state.state = PORT_QUARANTINED
        self.processor.process_port_update("ctx", PORT_ID)
        self.assertEqual([], self.plugin.up_roles)
        self.fabric.state.state = PORT_BOUND
        self.fabric.state.binding_gen = 16
        self.assertFalse(self.processor.process_port_ready("ctx", PORT_ID))
        self.assertEqual([], self.plugin.up_roles)
        self.fabric.state.binding_gen = 17
        self.assertTrue(self.processor.process_port_ready("ctx", PORT_ID))
        self.assertEqual(["STANDBY"], self.plugin.up_roles)

    def test_standby_notification_error_keeps_readiness_pending(self):
        self.plugin.details["binding_role"] = "STANDBY"
        self.plugin.update_device_up_fenced = mock.Mock(side_effect=[
            RuntimeError("notification unavailable"),
            {"accepted": True, "binding_generation": 17}])
        with self.assertRaises(RuntimeError):
            self.processor.process_port_update("ctx", PORT_ID)
        self.assertTrue(self.processor.process_port_ready("ctx", PORT_ID))
        self.assertEqual(2, self.plugin.update_device_up_fenced.call_count)
        self.assertEqual("STANDBY", self.plugin.update_device_up_fenced.
                         call_args.kwargs["role"])

    def test_absent_binding_revokes_only_captured_generation(self):
        self.plugin.ports = []
        self.plugin.details = {"device": PORT_ID, "binding_state": "ABSENT"}
        self.fabric.state.port_gen = 999
        self.assertEqual((), self.processor.resync("ctx", snapshot=self.capture()))
        self.assertEqual([("unbind", (PORT_ID, 23))], self.fabric.calls)

    def test_stale_orphan_fence_forces_another_capture(self):
        self.plugin.ports = []
        self.plugin.details = {"device": PORT_ID, "binding_state": "ABSENT"}
        self.fabric.unbind_port = mock.Mock(
            side_effect=OSError(errno.ESTALE, "newer binding"))
        with self.assertRaises(OSError) as raised:
            self.processor.resync("ctx", snapshot=self.capture())
        self.assertEqual(errno.ESTALE, raised.exception.errno)
        self.fabric.unbind_port.assert_called_once_with(PORT_ID, 23)
        self.assertEqual([], self.fabric.calls)

    def test_compute_only_plug_is_not_unbound(self):
        self.plugin.ports = []
        self.plugin.details = {"device": PORT_ID, "binding_state": "ABSENT"}
        capture = FabricSnapshot(1, 9, (), (SnapshotPort(
            PORT_ID, "", "", PORT_QUARANTINED, 5, 0, 0, 0),))
        self.processor.resync("ctx", snapshot=capture)
        self.assertEqual([], self.fabric.calls)

    def test_pending_binding_is_preserved(self):
        self.plugin.ports = []
        self.plugin.details = {"device": PORT_ID, "binding_state": "PENDING"}
        self.assertEqual((), self.processor.resync("ctx", snapshot=self.capture()))
        self.assertEqual([], self.fabric.calls)

    def test_wrong_host_rejected_before_fabric_mutation(self):
        self.plugin.details["binding_host"] = "other-host"
        with self.assertRaises(OSError):
            self.processor.resync("ctx", snapshot=self.capture())
        self.assertEqual([], self.fabric.calls)


if __name__ == "__main__":
    unittest.main()
