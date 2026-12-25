"""Neutron 29 foreground service lifecycle tests."""

import errno
import unittest
from unittest import mock

from networking_5bsd import service
from networking_5bsd.fabric import FabricSnapshot, ProtocolInfo


class FakeFabric:
    def __init__(self):
        self.info = ProtocolInfo(0, ())
        self.closed = False

    def close(self):
        self.closed = True


class FakeConnection:
    def __init__(self, order):
        self.order = order
        self.closed = False

    def consume_in_threads(self):
        self.order.append("consume")

    def close(self):
        self.closed = True
        self.order.append("close")


class FakeWatchClient:
    def __init__(self):
        self.closed = False
        self.calls = []
        self.snapshots = []

    def snapshot(self, **limits):
        self.snapshots.append(limits)
        return FabricSnapshot(1, 8, (), ())

    def watch(self, cursor, *, timeout_ms, max_events):
        self.calls.append((cursor, timeout_ms, max_events))
        return (), 8

    def close(self):
        self.closed = True


class InertThread:
    def __init__(self, **_kwargs):
        pass

    def start(self):
        pass

    def join(self):
        pass


class FabricAgentServiceTests(unittest.TestCase):
    def test_main_keeps_service_in_launched_process(self):
        agent = object()
        with mock.patch.object(service.oslo_logging, "register_options"), \
                mock.patch.object(service.neutron_config, "init") as init, \
                mock.patch.object(service.oslo_logging, "setup"), \
                mock.patch.object(service, "FabricAgentService",
                                  return_value=agent), \
                mock.patch.object(service.service, "launch") as launch:
            service.main(["--config-file", "/example/neutron.conf"])
        init.assert_called_once_with(
            args=["--config-file", "/example/neutron.conf"])
        launch.assert_called_once_with(service.cfg.CONF, agent,
                                       workers=1, no_fork=True)
        launch.return_value.wait.assert_called_once_with()

    def test_options_are_registered(self):
        # A mocked CONF hides an option that nothing registers.
        self.assertGreater(service.cfg.CONF.AGENT.report_interval, 0)
        self.assertEqual(
            [], service.cfg.CONF["5BSD"].physical_interface_mappings)

    def test_mapping_parser_rejects_malformed_and_duplicate_names(self):
        self.assertEqual({"provider": "ix0"},
                         service._parse_mappings(["provider:ix0"]))
        for values in (["provider"], [":ix0"], ["provider:"],
                       ["provider:ix0", "provider:ix1"]):
            with self.subTest(values=values), self.assertRaises(ValueError):
                service._parse_mappings(values)

    def test_start_reports_resyncs_then_starts_consumers(self):
        order = []
        fabric = FakeFabric()
        watch_client = FakeWatchClient()
        connection = FakeConnection(order)
        agent = service.FabricAgentService(
            fabric=fabric, watch_client=watch_client, host="compute-1",
            physnet_mappings={})
        state_rpc = mock.Mock()
        state_rpc.report_state.return_value = (
            "AGENT_NEW", {"id": "agent-1"})
        processor = mock.Mock()
        processor.resync.side_effect = lambda _ctx, **_kw: order.append("resync")
        with mock.patch.object(service.context,
                               "get_admin_context_without_session",
                               return_value=object()), \
                mock.patch.object(service.agent_rpc, "PluginApi"), \
                mock.patch.object(service.securitygroups_rpc,
                                  "SecurityGroupServerRpcApi"), \
                mock.patch.object(service.agent_rpc,
                                  "PluginReportStateAPI",
                                  return_value=state_rpc), \
                mock.patch.object(service, "FabricEventProcessor",
                                  return_value=processor), \
                mock.patch.object(service, "FabricRpcCallbacks"), \
                mock.patch.object(service, "start_neutron_consumers",
                                  side_effect=lambda *_a, **_k: connection) as consumers, \
                mock.patch.object(service.threading, "Thread", InertThread), \
                mock.patch.object(
                    service.cfg, "CONF",
                    mock.MagicMock(AGENT=mock.Mock(report_interval=0))):
            agent.start()
            consumers.assert_called_once()
            self.assertFalse(consumers.call_args.kwargs["start_listening"])
            self.assertEqual(["resync", "consume"], order)
            state_rpc.report_state.assert_called_once()
            self.assertTrue(state_rpc.report_state.call_args.kwargs["use_call"])
            self.assertEqual("agent-1", agent.agent_id)
            self.assertNotIn("start_flag", agent.agent_state)
            self.assertEqual([], watch_client.calls)
            self.assertEqual(1, len(watch_client.snapshots))
            self.assertEqual(8, processor.resync.call_args.kwargs[
                "snapshot"].high_watermark)
            agent.stop()

        self.assertTrue(connection.closed)
        self.assertTrue(fabric.closed)
        self.assertTrue(watch_client.closed)
        self.assertEqual(["resync", "consume", "close"], order)

    def test_start_fails_closed_and_closes_fabric_when_neutron_report_fails(self):
        fabric = FakeFabric()
        agent = service.FabricAgentService(
            fabric=fabric, host="compute-1", physnet_mappings={})
        with mock.patch.object(service.context,
                               "get_admin_context_without_session",
                               return_value=object()), \
                mock.patch.object(service.agent_rpc, "PluginApi"), \
                mock.patch.object(service.securitygroups_rpc,
                                  "SecurityGroupServerRpcApi"), \
                mock.patch.object(service.agent_rpc,
                                  "PluginReportStateAPI") as report_api, \
                mock.patch.object(
                    service.cfg, "CONF",
                    mock.MagicMock(AGENT=mock.Mock(report_interval=0))):
            report_api.return_value.report_state.side_effect = RuntimeError(
                "Neutron unavailable")
            with self.assertRaisesRegex(RuntimeError, "Neutron unavailable"):
                agent.start()
        self.assertTrue(fabric.closed)


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.agent = service.FabricAgentService(
            fabric=FakeFabric(), watch_client=mock.Mock(),
            host="compute-1", physnet_mappings={})
        self.agent.context = object()
        self.agent.processor = mock.Mock()
        # Synchronous loop with a bounded iteration budget, no sleeping.
        self.agent._watch_stop = mock.Mock()
        self.agent._watch_stop.is_set.side_effect = [False] * 4 + [True]
        self.agent.watch_client.snapshot.return_value = FabricSnapshot(
            1, 8, (), ())

    def test_capture_precedes_resync_and_watch_uses_capture_watermark(self):
        order = []
        client = self.agent.watch_client
        client.snapshot.side_effect = lambda **_kw: (
            order.append("capture") or FabricSnapshot(1, 8, (), ()))
        self.agent.processor.resync.side_effect = lambda *_a, **_kw: (
            order.append("resync"))
        self.agent._watch_stop.is_set.side_effect = [False, True]
        client.watch.return_value = ((), 10)
        self.agent._watch_fabric(None)
        self.assertEqual(["capture", "resync"], order)
        client.watch.assert_called_once_with(8, timeout_ms=25000, max_events=64)
        self.assertEqual(8, self.agent.processor.resync.call_args.kwargs[
            "snapshot"].high_watermark)

    def test_expired_cursor_requires_new_capture_before_watch(self):
        client = self.agent.watch_client
        self.agent._watch_stop.is_set.side_effect = [False, False, True]
        client.watch.side_effect = [OSError(errno.ESTALE, "expired"), ((), 9)]
        self.agent._watch_fabric(3)
        self.assertEqual([3, 8], [c.args[0] for c in client.watch.call_args_list])
        client.snapshot.assert_called_once()
        self.agent.processor.resync.assert_called_once()
        client.close.assert_not_called()

    def test_failed_resync_never_publishes_cursor(self):
        client = self.agent.watch_client
        self.agent._watch_stop.is_set.side_effect = [False, False, True]
        client.snapshot.side_effect = [FabricSnapshot(1, 8, (), ()),
                                       FabricSnapshot(2, 12, (), ())]
        self.agent.processor.resync.side_effect = [RuntimeError("retry"), None]
        client.watch.return_value = ((), 13)
        self.agent._watch_fabric(None)
        client.watch.assert_called_once_with(12, timeout_ms=25000, max_events=64)
        self.assertEqual(2, self.agent.processor.resync.call_count)

    def test_reconnect_failure_retries_open_then_resyncs(self):
        broken = self.agent.watch_client
        replacement = mock.Mock()
        replacement.snapshot.return_value = FabricSnapshot(2, 15, (), ())
        replacement.watch.return_value = ((), 16)
        broken.watch.side_effect = OSError(errno.ECONNRESET, "disconnected")
        self.agent._watch_stop.is_set.side_effect = [False, False, False, True]
        with mock.patch.object(service, "FabricClient", side_effect=[
                OSError(errno.ECONNREFUSED, "not ready"), replacement]) as open_:
            self.agent._watch_fabric(3)
        self.assertEqual(2, open_.call_count)
        broken.close.assert_called_once()
        replacement.snapshot.assert_called_once()
        replacement.watch.assert_called_once_with(
            15, timeout_ms=25000, max_events=64)

    def test_snapshot_failure_never_calls_resync_or_watch(self):
        client = self.agent.watch_client
        client.snapshot.side_effect = OSError(errno.E2BIG, "inventory limit")
        self.agent._watch_stop.is_set.side_effect = [False, True]
        self.agent._watch_fabric(None)
        client.watch.assert_not_called()
        self.agent.processor.resync.assert_not_called()
        client.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
