"""Dispatch every Neutron notification through oslo.messaging's dispatcher."""
import unittest
from unittest import mock

from oslo_messaging.rpc import dispatcher

from networking_5bsd.agent import FabricRpcCallbacks

# Method and version as sent by neutron/plugins/ml2/rpc.py (AgentNotifierApi)
# and neutron/api/rpc/handlers/securitygroups_rpc.py.
NOTIFICATIONS = (
    ("port_update", None, {"port": {"id": "p"}}),
    ("port_delete", None, {"port_id": "p"}),
    ("network_delete", None, {"network_id": "n"}),
    ("security_groups_rule_updated", "1.1", {"security_groups": ["g"]}),
    ("security_groups_member_updated", "1.1", {"security_groups": ["g"]}),
    ("network_update", "1.4", {"network": {"id": "n"}}),
    ("binding_deactivate", "1.5", {"port_id": "p", "host": "h"}),
    ("binding_activate", "1.5", {"port_id": "p", "host": "h"}),
)


class RpcVersionTests(unittest.TestCase):
    def test_neutron_notifications_reach_the_processor(self):
        for method, version, args in NOTIFICATIONS:
            with self.subTest(method=method):
                processor = mock.Mock(host="h")
                rpc = dispatcher.RPCDispatcher(
                    [FabricRpcCallbacks(processor)],
                    dispatcher.DefaultRPCAccessPolicy)
                message = {"method": method, "args": args}
                if version is not None:
                    message["version"] = version
                rpc.dispatch(mock.Mock(ctxt={}, message=message))
                self.assertEqual(1, len(processor.method_calls))


if __name__ == "__main__":
    unittest.main()
