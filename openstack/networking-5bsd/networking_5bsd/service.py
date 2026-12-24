# Copyright (c) 2026 5BSD Foundation
# Licensed under the Apache License, Version 2.0.

"""Foreground Neutron agent service for the native 5BSD Fabric."""

from __future__ import annotations

import errno
import logging
import sys
import threading

from neutron.agent import rpc as agent_rpc
from neutron.api.rpc.handlers import securitygroups_rpc
from neutron.common import config as neutron_config
from neutron_lib import context
from neutron_lib.agent import topics
from oslo_config import cfg
from oslo_log import log as oslo_logging
from oslo_service import loopingcall
from oslo_service import service

from networking_5bsd.agent import (
    FabricEventProcessor,
    FabricRpcCallbacks,
    build_agent_state,
    start_neutron_consumers,
)
from networking_5bsd.fabric import FabricClient


_OPTS = [cfg.ListOpt(
    "physical_interface_mappings", default=[], item_type=str,
    help="Physnet-to-interface mappings in physnet:interface form."),
    cfg.IntOpt("snapshot_max_networks", default=256, min=1,
               help="Maximum networks allocated during Fabric recovery."),
    cfg.IntOpt("snapshot_max_ports", default=1024, min=1,
               help="Maximum ports allocated during Fabric recovery.")]

cfg.CONF.register_opts(_OPTS, group="5BSD")
LOG = logging.getLogger(__name__)


def _parse_mappings(values):
    mappings = {}
    for value in values:
        if not isinstance(value, str) or value.count(":") != 1:
            raise ValueError("each 5BSD mapping must be physnet:interface")
        physnet, interface = value.split(":", 1)
        if not physnet or not interface or physnet in mappings:
            raise ValueError("invalid or duplicate 5BSD physnet mapping")
        mappings[physnet] = interface
    return mappings


class FabricAgentService(service.Service):
    """Own Neutron RPC, periodic state reporting, and the Fabric client."""

    def __init__(self, *, fabric=None, watch_client=None, host=None,
                 physnet_mappings=None):
        super().__init__()
        self.host = host or cfg.CONF.host
        configured = (physnet_mappings if physnet_mappings is not None else
                      cfg.CONF["5BSD"].physical_interface_mappings)
        self.physnet_mappings = _parse_mappings(configured)
        self.fabric = fabric
        self.watch_client = watch_client
        self._watch_stop = threading.Event()
        self._watch_thread = None
        self.context = None
        self.connection = None
        self.heartbeat = None
        self.state_rpc = None
        self.agent_state = None
        self.agent_id = None

    def start(self):
        super().start()
        try:
            if self.fabric is None:
                self.fabric = FabricClient()
            self.context = context.get_admin_context_without_session()
            plugin_rpc = agent_rpc.PluginApi(topics.PLUGIN)
            security_rpc = securitygroups_rpc.SecurityGroupServerRpcApi(
                topics.PLUGIN)
            self.state_rpc = agent_rpc.PluginReportStateAPI(topics.REPORTS)
            self.agent_state = build_agent_state(
                self.fabric, host=self.host,
                physnet_mappings=self.physnet_mappings)
            report = self.state_rpc.report_state(
                self.context, dict(self.agent_state), use_call=True)
            if not isinstance(report, tuple) or len(report) != 2:
                raise RuntimeError("Neutron did not return agent identity")
            _status, reported_state = report
            self.agent_id = reported_state.get("id")
            if not isinstance(self.agent_id, str) or not self.agent_id:
                raise RuntimeError("Neutron returned an invalid agent ID")

            self.processor = FabricEventProcessor(
                self.fabric, plugin_rpc, security_rpc,
                host=self.host, agent_id=self.agent_id,
                physnet_mappings=self.physnet_mappings)
            callbacks = FabricRpcCallbacks(self.processor)
            self.connection = start_neutron_consumers(
                callbacks, start_listening=False)
            if self.watch_client is None:
                self.watch_client = FabricClient()
            cursor = self._resync_fabric()
            self._watch_stop.clear()
            self._watch_thread = threading.Thread(
                target=self._watch_fabric, args=(cursor,),
                name="5bsd-fabric-watch", daemon=True)
            self._watch_thread.start()
            self.agent_state.pop("start_flag", None)
            self.connection.consume_in_threads()

            interval = cfg.CONF.AGENT.report_interval
            if interval:
                self.heartbeat = loopingcall.FixedIntervalLoopingCall(
                    self._report_state)
                self.heartbeat.start(interval=interval)
        except Exception:
            self.stop()
            raise

    def _report_state(self):
        try:
            self.state_rpc.report_state(
                self.context, dict(self.agent_state), use_call=False)
        except Exception:
            LOG.exception("Failed to report 5BSD Neutron agent state")

    def _resync_fabric(self):
        capture = self.watch_client.snapshot(
            max_networks=cfg.CONF["5BSD"].snapshot_max_networks,
            max_ports=cfg.CONF["5BSD"].snapshot_max_ports)
        self.processor.resync(self.context, snapshot=capture)
        self.processor.process_fabric_reconciled(self.context)
        return capture.high_watermark

    def _watch_fabric(self, cursor):
        """Resume from the capture, including changes made during resync."""
        while not self._watch_stop.is_set():
            try:
                if self.watch_client is None:
                    self.watch_client = FabricClient()
                if cursor is None:
                    cursor = self._resync_fabric()
                events, watermark = self.watch_client.watch(
                    cursor, timeout_ms=25000, max_events=64)
                if events:
                    for event in events:
                        self.processor.process_fabric_event(self.context, event)
                    cursor = events[-1].sequence
                else:
                    cursor = watermark
            except OSError as exc:
                cursor = None
                if exc.errno == errno.ESTALE:
                    LOG.info("Fabric cursor expired; taking a new Snapshot")
                else:
                    LOG.exception("Fabric recovery or Watch failed; reconnecting")
                    broken, self.watch_client = self.watch_client, None
                    if broken is not None:
                        try:
                            broken.close()
                        except Exception:
                            LOG.exception("Failed to close broken Fabric watch")
                self._watch_stop.wait(1.0)
            except Exception:
                # A partial reconciliation must never establish a new cursor.
                cursor = None
                LOG.exception("Unexpected Fabric recovery or Watch failure")
                self._watch_stop.wait(1.0)

    def stop(self, graceful=True):
        self._watch_stop.set()
        if self._watch_thread is not None:
            self._watch_thread.join()
            self._watch_thread = None
        if self.watch_client is not None:
            self.watch_client.close()
            self.watch_client = None
        if self.heartbeat is not None:
            self.heartbeat.stop()
            self.heartbeat = None
        if self.connection is not None:
            self.connection.close()
            self.connection = None
        if self.fabric is not None:
            self.fabric.close()
            self.fabric = None
        super().stop(graceful=graceful)


def main(argv=None):
    """Run the native Fabric agent using Neutron's standard config files."""
    oslo_logging.register_options(cfg.CONF)
    neutron_config.init(args=sys.argv[1:] if argv is None else argv)
    oslo_logging.setup(cfg.CONF, "neutron-5bsd-agent")
    # Fabric roles belong to the launched main process.  The threading
    # backend otherwise uses a worker process even with one worker.
    launcher = service.launch(cfg.CONF, FabricAgentService(),
                              workers=1, no_fork=True)
    launcher.wait()
