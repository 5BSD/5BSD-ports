# Copyright (c) 2026 5BSD Foundation
# Licensed under the Apache License, Version 2.0.

"""Configuration options of the 5BSD Fabric agent."""

from oslo_config import cfg

GROUP = "5BSD"
OPTS = [
    cfg.ListOpt(
        "physical_interface_mappings", default=[],
        help="Physical networks this host serves, in physnet:interface "
             "form. The Fabric must offer each of them."),
    cfg.IntOpt(
        "snapshot_max_networks", default=256, min=1,
        help="Maximum number of networks in a Fabric snapshot."),
    cfg.IntOpt(
        "snapshot_max_ports", default=1024, min=1,
        help="Maximum number of ports in a Fabric snapshot."),
]


def register_opts(conf):
    conf.register_opts(OPTS, group=GROUP)


def list_opts():
    """Entry point for oslo-config-generator."""
    return [(GROUP, OPTS)]
