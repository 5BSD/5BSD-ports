#!/usr/bin/env python3.12
"""Prepare private standard kubeadm bootstrap/join configs for the native lab."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import yaml

ENDPOINT = '172.30.56.1:6443'
FILES = ('usr/local/etc/kubernetes/kubeadm.yaml', 'usr/local/etc/kubernetes/pki/ca.crt')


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
    return hashlib.sha256(report_bytes).hexdigest(), init, cluster, contents[1]


def prepare(src, work):
    report_hash, init, cluster, ca = read_prepared(src)
    # Hash the exact CA bytes whose recorded digest was checked; do not reopen it.
    pub = subprocess.run(['openssl', 'x509', '-pubkey', '-noout'], input=ca,
                         capture_output=True, check=True).stdout
    der = subprocess.run(['openssl', 'pkey', '-pubin', '-outform', 'DER'], input=pub,
                         capture_output=True, check=True).stdout
    pin = 'sha256:' + hashlib.sha256(der).hexdigest()
    token = secrets.token_hex(3) + '.' + secrets.token_hex(8)
    init['bootstrapTokens'] = [{'token': token, 'ttl': '1h0m0s',
                                'description': 'Disposable native control-plane Linux worker qualification'}]
    join = {'apiVersion': 'kubeadm.k8s.io/v1beta4', 'kind': 'JoinConfiguration',
            'patches': {'directory': '/etc/kubernetes/5bsd-lab-linux-patches'},
            'discovery': {'bootstrapToken': {'apiServerEndpoint': ENDPOINT, 'token': token, 'caCertHashes': [pin]}},
            'nodeRegistration': {'name': 'linux-native-worker', 'criSocket': 'unix:///run/containerd/containerd.sock'}}
    patch = {'authentication': {'x509': {'clientCAFile': '/etc/kubernetes/pki/ca.crt'}},
             'staticPodPath': '/etc/kubernetes/manifests'}
    os.umask(0o077)
    work.mkdir(mode=0o700)
    for name, data in (('bootstrap.yaml', yaml.safe_dump_all([init, cluster], sort_keys=False)),
                       ('join.yaml', yaml.safe_dump(join, sort_keys=False)),
                       ('kubeletconfiguration0+merge.yaml', yaml.safe_dump(patch, sort_keys=False))):
        (work / name).write_text(data)
    sha = lambda name: hashlib.sha256((work / name).read_bytes()).hexdigest()
    out = {'result': 'PREPARED', 'scope': 'Standard short-lived bootstrap token and CA-pinned Linux JoinConfiguration; credentials are private, no cluster mutation',
           'configuration_report_sha256': report_hash, 'bootstrap_sha256': sha('bootstrap.yaml'),
           'join_sha256': sha('join.yaml'), 'linux_kubelet_patch_sha256': sha('kubeletconfiguration0+merge.yaml'),
           'ca_public_key_hash': pin}
    (work / 'result.json').write_text(json.dumps(out, indent=2) + '\n')
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--work', type=Path, required=True)
    p.add_argument('--configuration', type=Path, required=True)
    a = p.parse_args()
    w, src = a.work.resolve(), a.configuration.resolve()
    if w.exists() or not w.is_relative_to('/usr/obj') or not src.is_relative_to('/usr/obj'):
        p.error('new /usr/obj work and prepared configuration required')
    try:
        print(json.dumps(prepare(src, w), indent=2))
    except (ValueError, OSError, subprocess.CalledProcessError, yaml.YAMLError) as e:
        p.exit(1, type(e).__name__ + ': ' + str(e) + '\n')


if __name__ == '__main__':
    main()
