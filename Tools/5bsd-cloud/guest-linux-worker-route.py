#!/usr/bin/env python3
"""Add one API-observed worker PodCIDR route on a disposable Linux lab VM.

Run as root on the control plane. This configures a static route, not CNI,
forwarding, policy, or proof of cross-node traffic. Netplan/networkd required.
"""
import argparse
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import socket
import select
import time

MARKER = Path('/etc/5bsd-cloud-disposable')
OVERLAY = Path('/etc/netplan/90-5bsd-worker-route.yaml')
GENERATED = Path('/run/systemd/network/10-netplan-cluster0.network')


def run(*args):
    return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT).strip()


def wait_networkd(interface):
    run('/usr/lib/systemd/systemd-networkd-wait-online', '--interface=' + interface, '--timeout=120')


def wait_for_route(pod, gateway, interface, reload_action, timeout=120):
    """Listen before networkd is signalled, then inspect after each route event."""
    with socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, socket.NETLINK_ROUTE) as monitor:
        monitor.bind((0, 0x40))  # RTMGRP_IPV4_ROUTE
        reload_action()
        deadline = time.monotonic() + timeout
        while True:
            actual = json.loads(run('ip', '-j', '-4', 'route', 'show', 'exact', str(pod)))
            if (len(actual) == 1 and actual[0].get('dst') == str(pod)
                    and actual[0].get('gateway') == str(gateway) and actual[0].get('dev') == interface):
                lookup = json.loads(run('ip', '-j', '-4', 'route', 'get', str(pod.network_address + 1)))
                if len(lookup) == 1 and lookup[0].get('gateway') == str(gateway) and lookup[0].get('dev') == interface:
                    return
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError('timed out waiting for networkd route and lookup')
            readable, _, _ = select.select([monitor], [], [], remaining)
            if readable:
                monitor.recv(65536)


def configure(node, cluster, pod, link, local, gateway, interface):
    if not re.fullmatch(r'[a-z0-9]([-a-z0-9.]*[a-z0-9])?', node) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,15}', interface):
        raise ValueError('invalid node or interface name')
    cluster, pod, link = (ipaddress.IPv4Network(x, strict=True) for x in (cluster, pod, link))
    local, gateway = map(ipaddress.IPv4Address, (local, gateway))
    if (not cluster.is_private or not link.is_private or not pod.subnet_of(cluster)
            or pod.prefixlen != 24 or cluster.overlaps(link) or local == gateway
            or any(x not in link or x in (link.network_address, link.broadcast_address) for x in (local, gateway))):
        raise ValueError('expected a private cluster /24 and distinct usable addresses on a disjoint private link')
    if os.geteuid() != 0 or not MARKER.is_file():
        raise RuntimeError('root and disposable guest marker required')
    if interface != 'cluster0':
        raise RuntimeError('netplan generated-file check supports cluster0 only')
    data = json.loads(run('kubectl', '--kubeconfig=/etc/kubernetes/admin.conf', '--request-timeout=90s', 'get', 'node', node, '-o', 'json'))
    if data.get('metadata', {}).get('name') != node or data.get('spec', {}).get('podCIDR') != str(pod):
        raise RuntimeError('node PodCIDR does not match API')
    addresses = data.get('status', {}).get('addresses', [])
    if not any(x.get('type') == 'InternalIP' and x.get('address') == str(gateway) for x in addresses):
        raise RuntimeError('node InternalIP does not match gateway')
    links = json.loads(run('ip', '-j', '-4', 'address', 'show', 'dev', interface))
    if len(links) != 1 or not any(x.get('local') == str(local) and x.get('prefixlen') == link.prefixlen for x in links[0].get('addr_info', [])):
        raise RuntimeError('link address mismatch')
    peer_route = json.loads(run('ip', '-j', '-4', 'route', 'get', str(gateway)))
    if len(peer_route) != 1 or peer_route[0].get('dev') != interface or peer_route[0].get('gateway'):
        raise RuntimeError('gateway is not directly reachable through requested interface')
    routes = json.loads(run('ip', '-j', '-4', 'route', 'show', 'exact', str(pod)))
    if routes or OVERLAY.exists():
        raise RuntimeError('route or owned netplan overlay already exists; inspect before retry')
    content = ('network:\n  version: 2\n  ethernets:\n    ' + interface + ':\n      routes:\n'
               + '        - to: ' + str(pod) + '\n          via: ' + str(gateway) + '\n')
    created = False
    try:
        fd = os.open(OVERLAY, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        created = True
        with os.fdopen(fd, 'w') as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        run('netplan', 'generate')
        generated = GENERATED.read_text()
        sections = re.split(r'(?m)^\[', generated)
        if not any(section.startswith('Route]') and {'Destination=' + str(pod), 'Gateway=' + str(gateway)} <= set(section.splitlines()[1:]) for section in sections):
            raise RuntimeError('generated networkd route mismatch')
        def reload_config():
            run('networkctl', 'reload')
            wait_networkd(interface)
        wait_for_route(pod, gateway, interface, reload_config)
        wait_networkd(interface)
        active = json.loads(run('ip', '-j', '-4', 'route', 'show', 'exact', str(pod)))
        lookup = json.loads(run('ip', '-j', '-4', 'route', 'get', str(pod.network_address + 1)))
        if (len(active) != 1 or active[0].get('dst') != str(pod) or active[0].get('gateway') != str(gateway)
                or active[0].get('dev') != interface or len(lookup) != 1
                or lookup[0].get('gateway') != str(gateway) or lookup[0].get('dev') != interface):
            raise RuntimeError('route changed after networkd reported configured')
    except Exception as exc:
        errors = []
        if created:
            try:
                if OVERLAY.read_text() != content:
                    raise RuntimeError('overlay changed concurrently; retained')
                OVERLAY.unlink()
                run('netplan', 'generate')
                run('networkctl', 'reload')
                wait_networkd(interface)
                remaining = json.loads(run('ip', '-j', '-4', 'route', 'show', 'exact', str(pod)))
                if remaining:
                    raise RuntimeError('route remains after rollback; inspect before retry')
            except Exception as e:
                errors.append('netplan rollback: ' + str(e))
        if errors:
            raise RuntimeError('configuration failed; rollback incomplete: ' + '; '.join(errors)) from exc
        raise
    print('Persistent route installed and verified; cross-node traffic not tested')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('node', 'cluster', 'pod', 'link', 'local', 'gateway', 'interface'):
        p.add_argument('--' + name, required=True)
    a = p.parse_args()
    configure(a.node, a.cluster, a.pod, a.link, a.local, a.gateway, a.interface)


if __name__ == '__main__':
    main()
