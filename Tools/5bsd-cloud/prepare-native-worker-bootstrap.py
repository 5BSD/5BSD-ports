#!/usr/bin/env python3.12
"""Prepare private standard kubeadm bootstrap/join configs for the native lab."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile
import ipaddress
import yaml

ENDPOINT = '172.30.56.1:6443'
FILES = ('usr/local/etc/kubernetes/kubeadm.yaml', 'usr/local/etc/kubernetes/pki/ca.crt',
         'usr/local/etc/kubernetes/pki/apiserver.crt')


def check_api_certificates(ca, leaf):
    # Verify the exact receipt-checked bytes, not paths that could be replaced
    # between hashing and OpenSSL reading them. This is an offline preflight;
    # it does not establish the identity or health of a running API server.
    with tempfile.TemporaryDirectory(prefix='native-api-pki-') as temp:
        ca_path, leaf_path = Path(temp) / 'ca.crt', Path(temp) / 'apiserver.crt'
        ca_path.write_bytes(ca)
        leaf_path.write_bytes(leaf)
        for path in (ca_path, leaf_path):
            subprocess.run(['openssl', 'x509', '-in', str(path), '-noout',
                            '-checkend', '300'], capture_output=True, check=True)
        subprocess.run(['openssl', 'verify', '-purpose', 'sslserver',
                        '-verify_ip', ENDPOINT.rsplit(':', 1)[0], '-CAfile',
                        str(ca_path), str(leaf_path)], capture_output=True, check=True)


def read_prepared(src):
    report_bytes = (src / 'result.json').read_bytes()
    report = json.loads(report_bytes)
    if report.get('result') != 'PREPARED':
        raise ValueError('configuration was not prepared successfully')
    root_path = src / 'root'
    if root_path.is_symlink():
        raise ValueError('prepared root must not be a symlink')
    root = root_path.resolve(strict=True)
    if not root.is_relative_to(src.resolve(strict=True)):
        raise ValueError('prepared root escapes configuration directory')
    contents = []
    for name in FILES:
        path = (root / name).resolve(strict=True)
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError('input is not a file within prepared root: ' + name)
        content = path.read_bytes()
        expected = report.get('file_sha256', {}).get(name)
        if hashlib.sha256(content).hexdigest() != expected:
            raise ValueError('configuration digest mismatch: ' + name)
        contents.append(content)
    docs = list(yaml.safe_load_all(contents[0]))
    if len(docs) != 2 or not all(isinstance(d, dict) for d in docs):
        raise ValueError('expected two kubeadm configuration documents')
    init, cluster = docs
    if (init.get('apiVersion'), init.get('kind')) != ('kubeadm.k8s.io/v1beta4', 'InitConfiguration'):
        raise ValueError('unexpected init configuration')
    if (cluster.get('apiVersion'), cluster.get('kind')) != ('kubeadm.k8s.io/v1beta4', 'ClusterConfiguration'):
        raise ValueError('unexpected cluster configuration')
    if cluster.get('controlPlaneEndpoint') != ENDPOINT:
        raise ValueError('unexpected native lab control plane endpoint')
    check_api_certificates(contents[1], contents[2])
    return hashlib.sha256(report_bytes).hexdigest(), init, cluster, contents[1]


def prepare(src, work, worker_os='linux', node_ip='172.30.56.2', node_name=None):
    if worker_os not in ('linux', '5bsd'):
        raise ValueError('worker OS must be linux or 5bsd')
    node_name = node_name or ('linux-native-worker' if worker_os == 'linux' else '5bsd-native-worker')
    if not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', node_name):
        raise ValueError('node name must be a DNS label')
    try:
        address = ipaddress.IPv4Address(node_ip)
        endpoint = ipaddress.IPv4Address(ENDPOINT.rsplit(':', 1)[0])
    except ValueError as exc:
        raise ValueError('node IP must be a private IPv4 address') from exc
    private = tuple(ipaddress.IPv4Network(cidr) for cidr in
                    ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))
    if address == endpoint or not any(address in network for network in private):
        raise ValueError('node IP must be a distinct private IPv4 address')
    report_hash, init, cluster, ca = read_prepared(src)
    # Hash the exact CA bytes whose recorded digest was checked; do not reopen it.
    pub = subprocess.run(['openssl', 'x509', '-pubkey', '-noout'], input=ca,
                         capture_output=True, check=True).stdout
    der = subprocess.run(['openssl', 'pkey', '-pubin', '-outform', 'DER'], input=pub,
                         capture_output=True, check=True).stdout
    pin = 'sha256:' + hashlib.sha256(der).hexdigest()
    token = secrets.token_hex(3) + '.' + secrets.token_hex(8)
    init['bootstrapTokens'] = [{'token': token, 'ttl': '1h0m0s',
                                'description': 'Disposable native control-plane ' + worker_os + ' worker qualification'}]
    join = {'apiVersion': 'kubeadm.k8s.io/v1beta4', 'kind': 'JoinConfiguration',
            'patches': {'directory': ('/etc/kubernetes/5bsd-lab-linux-patches' if worker_os == 'linux'
                                      else '/usr/local/etc/kubernetes/5bsd-lab-patches')},
            'discovery': {'bootstrapToken': {'apiServerEndpoint': ENDPOINT, 'token': token, 'caCertHashes': [pin]}},
            'nodeRegistration': {'name': node_name,
                                 'kubeletExtraArgs': [{'name': 'node-ip', 'value': str(address)}]}}
    if worker_os == 'linux':
        join['nodeRegistration']['criSocket'] = 'unix:///run/containerd/containerd.sock'
        patch = {'authentication': {'x509': {'clientCAFile': '/etc/kubernetes/pki/ca.crt'}},
                 'staticPodPath': '/etc/kubernetes/manifests'}
    else:
        join['nodeRegistration'].update({
            'criSocket': 'unix:///var/run/crio/crio.sock',
            'taints': [{'key': '5bsd.io/os', 'value': 'freebsd', 'effect': 'NoSchedule'}],
            'kubeletExtraArgs': [{'name': 'node-ip', 'value': str(address)}],
        })
        patch = {'featureGates': {'PodAndContainerStatsFromCRI': True},
                 'authentication': {'x509': {'clientCAFile': '/usr/local/etc/kubernetes/pki/ca.crt'}},
                 'staticPodPath': '/usr/local/etc/kubernetes/manifests',
                 'resolvConf': '/etc/resolv.conf'}
    os.umask(0o077)
    work.mkdir(mode=0o700)
    for name, data in (('bootstrap.yaml', yaml.safe_dump_all([init, cluster], sort_keys=False)),
                       ('join.yaml', yaml.safe_dump(join, sort_keys=False)),
                       ('kubeletconfiguration0+merge.yaml', yaml.safe_dump(patch, sort_keys=False))):
        (work / name).write_text(data)
    sha = lambda name: hashlib.sha256((work / name).read_bytes()).hexdigest()
    out = {'result': 'PREPARED', 'scope': 'Standard short-lived bootstrap token and CA-pinned ' + worker_os + ' JoinConfiguration; credentials are private, no cluster mutation',
           'worker_os': worker_os, 'node_name': node_name, 'node_ip': str(address),
           'configuration_report_sha256': report_hash, 'bootstrap_sha256': sha('bootstrap.yaml'),
           'join_sha256': sha('join.yaml'), 'kubelet_patch_sha256': sha('kubeletconfiguration0+merge.yaml'),
           'ca_public_key_hash': pin}
    if worker_os == 'linux':
        out['linux_kubelet_patch_sha256'] = out['kubelet_patch_sha256']
    (work / 'result.json').write_text(json.dumps(out, indent=2) + '\n')
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--work', type=Path, required=True)
    p.add_argument('--configuration', type=Path, required=True)
    p.add_argument('--worker-os', choices=('linux', '5bsd'), default='linux')
    p.add_argument('--node-ip', default=None)
    p.add_argument('--node-name', default=None)
    a = p.parse_args()
    w, src = a.work.resolve(), a.configuration.resolve()
    if w.exists() or not w.is_relative_to('/usr/obj') or not src.is_relative_to('/usr/obj'):
        p.error('new /usr/obj work and prepared configuration required')
    try:
        ip_default = a.node_ip or ('172.30.56.2' if a.worker_os == 'linux' else '172.30.56.3')
        print(json.dumps(prepare(src, w, a.worker_os, ip_default, a.node_name), indent=2))
    except (ValueError, OSError, subprocess.CalledProcessError, yaml.YAMLError) as e:
        p.exit(1, type(e).__name__ + ': ' + str(e) + '\n')


if __name__ == '__main__':
    main()
