#!/usr/bin/env python3.12
"""Check pre-join service policy for the disposable native worker image."""
import shlex
import os
import subprocess
import sys
from pathlib import Path

from worker_boot_config import (DEFAULT_PAUSE_IMAGE, parse_pause_image,
                                prejoin_rc_conf, prejoin_sysctl_conf)


TOOLS = Path(__file__).parent
builder = (TOOLS / 'build-worker.py').read_text()
launcher = (TOOLS / 'run-worker.py').read_text()
values = dict(item.split('=', 1) for item in shlex.split(prejoin_rc_conf('5bsd-worker-r1')))
assert values == {'hostname': '5bsd-worker-r1', 'ifconfig_vtnet0': 'DHCP', 'sshd_enable': 'YES', 'ntpd_enable': 'YES', 'crio_enable': 'YES', 'kubelet_enable': 'NO'}, values
cluster_values = dict(item.split('=', 1) for item in
                      shlex.split(prejoin_rc_conf('5bsd-worker-r1', '172.30.55.2')))
assert cluster_values == {
    'hostname': '5bsd-worker-r1', 'ifconfig_vtnet0': 'DHCP',
    'ifconfig_vtnet1': 'up', 'ifconfig_vtnet1_alias0': 'inet 172.30.55.2/24',
    'sshd_enable': 'YES', 'ntpd_enable': 'YES', 'crio_enable': 'YES', 'kubelet_enable': 'NO',
}, cluster_values
assert "add_argument('--hostname', required=True" in builder
assert "add_argument('--cluster-ip'" in builder
assert "add_argument('--local-workdisk', action='store_true'" in builder
assert "add_argument('--source-root-receipt-path'" in builder
assert "receipt_stage_root=a.source_root_receipt_path" in builder
assert "add_argument('--local-ports-root'" in builder
assert "local_ports_root=a.local_ports_root" in builder
assert 'prejoin_rc_conf(a.hostname, a.cluster_ip))' in builder
assert 'enable_ipv4_forwarding=a.cluster_ip is not None' in builder
assert prejoin_sysctl_conf('foo=bar\n', enable_ipv4_forwarding=True) == (
    'foo=bar\nkern.elf64.fallback_brand=3\nnet.link.bridge.pfil_member=1\nnet.inet.ip.forwarding=1\n')
assert prejoin_sysctl_conf('net.inet.ip.forwarding=0\nfoo=bar\n', True) == (
    'foo=bar\nkern.elf64.fallback_brand=3\nnet.link.bridge.pfil_member=1\nnet.inet.ip.forwarding=1\n')
assert prejoin_sysctl_conf('net.inet.ip.forwarding=1\nfoo=bar\n') == (
    'net.inet.ip.forwarding=1\nfoo=bar\nkern.elf64.fallback_brand=3\nnet.link.bridge.pfil_member=1\n')
assert "'builder_inputs_sha256':builder_inputs" in builder
for name in ('worker_kernel.py', 'worker_packages.py', 'worker_base_repository.py',
             'worker_provenance.py', 'worker_boot_config.py', 'worker_mtree.py',
             'worker_rootfs.py', 'worker_package_build_provenance.py',
             'crio_build_provenance.py', 'crio_full_source_gate.py', 'guest-worker.sh'):
    assert "'" + name + "'" in builder
assert prejoin_sysctl_conf('kern.elf64.fallback_brand=0\nfoo=bar\n') == 'foo=bar\nkern.elf64.fallback_brand=3\nnet.link.bridge.pfil_member=1\n'
assert prejoin_sysctl_conf('# keep this comment\n') == '# keep this comment\nkern.elf64.fallback_brand=3\nnet.link.bridge.pfil_member=1\n'
assert prejoin_sysctl_conf('net.link.bridge.pfil_member=0\nfoo=bar\n') == 'foo=bar\nkern.elf64.fallback_brand=3\nnet.link.bridge.pfil_member=1\n'
for invalid in ('', 'UpperCase', 'bad.name', '-bad', 'x' * 64):
    try:
        prejoin_rc_conf(invalid)
    except ValueError:
        pass
    else:
        raise AssertionError('accepted invalid worker hostname: ' + repr(invalid))
for invalid in ('not-an-ip', '172.30.55.0', '172.30.55.1', '172.30.55.255', '172.30.56.1'):
    try:
        prejoin_rc_conf('5bsd-worker-r1', invalid)
    except ValueError:
        pass
    else:
        raise AssertionError('accepted invalid lab cluster IP: ' + repr(invalid))
invalid_work = Path('/usr/obj/5BSD-kubernetes-upstream/invalid-worker-hostname-contract-' + str(os.getpid()))
assert not invalid_work.exists(), 'unexpected existing test work path'
check = subprocess.run([
    sys.executable, str(TOOLS / 'build-worker.py'), '--work', str(invalid_work),
    '--package-set-result', '/tmp/not-read-package-set.json',
    '--source-root', '/tmp/not-read-source', '--source-provenance', '/tmp/not-read-source.json',
    '--base-repository-provenance', '/tmp/not-read-base.json',
    '--authorized-key', '/tmp/not-read-key.pub', '--hostname', 'bad.name',
], capture_output=True, text=True, check=False)
assert check.returncode == 2 and 'DNS label' in check.stderr, check.stderr
assert not invalid_work.exists(), 'invalid hostname must be rejected before worker-tree mutation'
invalid_cluster_work = Path('/usr/obj/5BSD-kubernetes-upstream/invalid-worker-cluster-ip-contract-' + str(os.getpid()))
assert not invalid_cluster_work.exists(), 'unexpected existing invalid cluster-IP test path'
check = subprocess.run([
    sys.executable, str(TOOLS / 'build-worker.py'), '--work', str(invalid_cluster_work),
    '--package-set-result', '/tmp/not-read-package-set.json',
    '--source-root', '/tmp/not-read-source', '--source-provenance', '/tmp/not-read-source.json',
    '--base-repository-provenance', '/tmp/not-read-base.json',
    '--authorized-key', '/tmp/not-read-key.pub', '--hostname', '5bsd-worker-r1',
    '--cluster-ip', '172.30.55.1',
], capture_output=True, text=True, check=False)
assert check.returncode == 2 and 'cluster IP' in check.stderr, check.stderr
assert not invalid_cluster_work.exists(), 'invalid cluster IP must be rejected before worker-tree mutation'
# Run-25 gaps: marker, kubelet static-pod directory, pause image, no stale plane text.
assert "write_generated_file(r / 'tests/5bsd-cloud-disposable'" in builder
assert 'plane off' not in builder
from worker_mtree import worker_generated_ownership
_paths, _metadata, _ = worker_generated_ownership()
for name, kind in (('tests/5bsd-cloud-disposable', 'file'),
                   ('usr/local/etc/kubernetes/manifests', 'dir')):
    assert name in _paths and _metadata[name][0] == kind, name
assert parse_pause_image(DEFAULT_PAUSE_IMAGE) == DEFAULT_PAUSE_IMAGE
assert 'a.pause_image' in builder and 'quay.io' not in builder
local_pause = '127.0.0.1:5000/5bsd/pause@sha256:' + '9' * 64
assert parse_pause_image(local_pause) == local_pause
for invalid in ('pause@sha256:' + '9' * 64, 'r/pause:latest', 'r/pause@sha256:abc',
                'r/pause@sha256:' + '9' * 64 + '"\n[crio]'):
    try:
        parse_pause_image(invalid)
    except ValueError:
        pass
    else:
        raise AssertionError('accepted invalid pause image: ' + repr(invalid))
assert "worker_boot_config_sha256" in builder
assert "virtio_random_load=\"YES\"" in builder
assert "virtio-rng-pci,rng=rng0" in launcher and "/dev/urandom" in launcher
assert 'copy_staged_root(a.source_root, r, staged_owners, staged_modes, copy)' in builder
assert "add_argument('--oci-root'" not in builder
assert 'copy_staged_base(' not in builder
print('PASS: worker hostname, SSH/CRI-O pre-join policy, and optional persistent private-link configuration')
print('PASS: cluster IP validation, forwarding policy, and kubelet deferral until kubeadm config')
print('PASS: image root starts from the exact provenance-verified full base stage')
