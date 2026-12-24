"""Strict build-evidence gate for native control-plane package selections.

This gate is not a dependency-closure, package-set, image or runtime verifier.
"""
from pathlib import Path
from worker_package_build_provenance import verify_port_package_build

ORIGINS = {
    'kubernetes-control-plane': 'sysutils/kubernetes-control-plane',
    'coreos-etcd36': 'devel/etcd36',
}


def verify_native_control_plane_builds(selections, ports_root):
    """Require exactly one current-port build proof for each required daemon.

    Each selection uses the worker verifier's archive, sha256 and build_report
    fields. The caller must independently verify package identity, payload,
    complete dependencies and compatibility with its selected base.
    """
    if not isinstance(selections, list):
        raise ValueError('control-plane package selections must be a list')
    selected = {}
    for item in selections:
        if not isinstance(item, dict):
            raise ValueError('invalid control-plane package selection')
        name = item.get('name')
        if name not in ORIGINS or name in selected:
            raise ValueError('unknown or duplicate control-plane package identity')
        if item.get('origin') != ORIGINS[name]:
            raise ValueError('control-plane package origin mismatch')
        if item.get('binding') != 'CURRENT_PORT_BUILD_VERIFIED':
            raise ValueError('control-plane package requires current port build proof')
        if not isinstance(item.get('archive'), str) or not isinstance(item.get('sha256'), str):
            raise ValueError('control-plane archive and digest required')
        selected[name] = item
    if set(selected) != set(ORIGINS):
        raise ValueError('both native control-plane package proofs are required')
    root = Path(ports_root)
    return {name: verify_port_package_build(selected[name], root / origin)
            for name, origin in ORIGINS.items()}
