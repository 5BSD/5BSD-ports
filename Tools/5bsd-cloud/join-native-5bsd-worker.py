#!/usr/bin/env python3.12
"""Join one disposable 5BSD worker to the prepared native lab control plane."""
import argparse
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import shlex
import subprocess
import time
import yaml


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def private_input(path):
    return path.is_file() and not path.is_symlink() and (path.stat().st_mode & 0o077) == 0


def re_full_sha256(value):
    return (isinstance(value, str) and value.startswith('sha256:') and
            len(value) == 71 and all(c in '0123456789abcdef' for c in value[7:]))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--control-plane', type=Path, required=True)
    p.add_argument('--worker', type=Path, required=True)
    p.add_argument('--configuration', type=Path, required=True)
    p.add_argument('--control-plane-key', type=Path)
    p.add_argument('--worker-key', type=Path)
    p.add_argument('--work', type=Path, required=True,
                   help='new private evidence directory; token material is never copied here')
    p.add_argument('--control-plane-port', type=int, default=22242)
    p.add_argument('--worker-port', type=int, default=22383)
    p.add_argument('--api-endpoint', default='172.30.56.1:6443')
    p.add_argument('--node-ip', default='172.30.56.3')
    p.add_argument('--node-name', default='5bsd-native-worker')
    p.add_argument('--register-only', action='store_true',
                   help='record registered node and assigned CIDR; configure CNI, then verify Ready separately')
    a = p.parse_args()

    cp, worker, config = (a.control_plane.resolve(), a.worker.resolve(),
                          a.configuration.resolve())
    cp_key = (a.control_plane_key or cp / 'id_ed25519').resolve()
    key = (a.worker_key or worker / 'id_ed25519').resolve()
    work = a.work.resolve()
    if not all(x.is_relative_to('/usr/obj') for x in
               (cp, worker, config, cp_key, key, work)):
        p.error('lab artifacts must be under /usr/obj')
    if work.exists() or not work.parent.is_dir():
        p.error('new evidence directory with existing parent required')
    if not all(1024 <= port <= 65535 for port in
               (a.control_plane_port, a.worker_port)) or a.control_plane_port == a.worker_port:
        p.error('distinct unprivileged SSH ports required')
    if a.api_endpoint != '172.30.56.1:6443':
        p.error('endpoint must match the prepared native lab control plane')
    try:
        node_ip = ipaddress.IPv4Address(a.node_ip)
        cp_ip = ipaddress.IPv4Address(a.api_endpoint.rsplit(':', 1)[0])
    except ValueError:
        p.error('private IPv4 API and node addresses required')
    if node_ip == cp_ip or not node_ip.is_private:
        p.error('worker address must be a distinct private IPv4 address')
    if not a.node_name or len(a.node_name) > 253 or any(
            not part or len(part) > 63 or not part[0].isalnum() or
            not part[-1].isalnum() or any(not (c.islower() or c.isdigit() or c == '-')
                                          for c in part)
            for part in a.node_name.split('.')):
        p.error('DNS-subdomain node name required')

    result_path = config / 'result.json'
    files = {
        'bootstrap.yaml': config / 'bootstrap.yaml',
        'join.yaml': config / 'join.yaml',
        'kubeletconfiguration0+merge.yaml': config / 'kubeletconfiguration0+merge.yaml',
    }
    try:
        prepared = json.loads(result_path.read_text())
        if (prepared.get('result') != 'PREPARED' or
                prepared.get('worker_os') != '5bsd' or
                prepared.get('node_ip') != str(node_ip) or
                prepared.get('node_name') != a.node_name or
                (config.stat().st_mode & 0o077) != 0 or
                not private_input(result_path) or
                not re_full_sha256(prepared.get('ca_public_key_hash')) or
                not all(private_input(f) for f in files.values())):
            p.error('private prepared 5BSD worker configuration does not match this invocation')
        expected = {
            'bootstrap.yaml': prepared.get('bootstrap_sha256'),
            'join.yaml': prepared.get('join_sha256'),
            'kubeletconfiguration0+merge.yaml': prepared.get('kubelet_patch_sha256'),
        }
        if any(not expected[name] or digest(path) != expected[name]
               for name, path in files.items()):
            p.error('prepared worker configuration digest mismatch')
        bootstrap_docs = list(yaml.safe_load_all(files['bootstrap.yaml'].read_bytes()))
        join = yaml.safe_load(files['join.yaml'].read_bytes())
        if (len(bootstrap_docs) != 2 or
                not all(isinstance(doc, dict) for doc in bootstrap_docs) or
                not isinstance(join, dict)):
            p.error('prepared kubeadm configuration documents are malformed')
        init, cluster = bootstrap_docs
        discovery = join.get('discovery')
        discovery = discovery if isinstance(discovery, dict) else {}
        bootstrap_token = discovery.get('bootstrapToken')
        bootstrap_token = bootstrap_token if isinstance(bootstrap_token, dict) else {}
        registration = join.get('nodeRegistration')
        registration = registration if isinstance(registration, dict) else {}
        patches = join.get('patches')
        patches = patches if isinstance(patches, dict) else {}
        token_entries = init.get('bootstrapTokens')
        token_entries = token_entries if isinstance(token_entries, list) else []
        if (init.get('apiVersion') != 'kubeadm.k8s.io/v1beta4' or
                init.get('kind') != 'InitConfiguration' or
                cluster.get('apiVersion') != 'kubeadm.k8s.io/v1beta4' or
                cluster.get('kind') != 'ClusterConfiguration' or
                cluster.get('controlPlaneEndpoint') != a.api_endpoint or
                len(token_entries) != 1 or not isinstance(token_entries[0], dict) or
                not isinstance(token_entries[0].get('token'), str) or
                token_entries[0]['token'] != bootstrap_token.get('token') or
                bootstrap_token.get('apiServerEndpoint') != a.api_endpoint or
                bootstrap_token.get('caCertHashes') != [prepared['ca_public_key_hash']] or
                patches.get('directory') != '/usr/local/etc/kubernetes/5bsd-lab-patches' or
                registration.get('name') != a.node_name or
                registration.get('criSocket') != 'unix:///var/run/crio/crio.sock' or
                registration.get('kubeletExtraArgs') !=
                [{'name': 'node-ip', 'value': str(node_ip)}]):
            p.error('prepared JoinConfiguration does not match the requested worker')
    except (OSError, ValueError, yaml.YAMLError) as e:
        p.error('cannot validate prepared worker configuration: ' + type(e).__name__)

    os.umask(0o077)
    work.mkdir(mode=0o700)
    report = {
        'result': 'RUNNING',
        'scope': 'native 5BSD API bootstrap phases and one 5BSD kubeadm join; runtime qualification requires independent authenticated Node, CNI and workload checks',
        'api_endpoint': a.api_endpoint,
        'node_ip': str(node_ip),
        'node_name': a.node_name,
        'worker_os': '5bsd',
        'configuration_report_sha256': digest(result_path),
        'bootstrap_sha256': expected['bootstrap.yaml'],
        'join_sha256': expected['join.yaml'],
        'kubelet_patch_sha256': expected['kubeletconfiguration0+merge.yaml'],
        'runner_sha256': digest(Path(__file__)),
        'stages': [],
    }
    if a.register_only:
        hostkey_path = worker / 'known_hosts'
        if hostkey_path.is_symlink() or not hostkey_path.is_file():
            p.error('registered join requires a pinned worker host key')
        report['worker_known_hosts_sha256'] = digest(hostkey_path)
    cp_bootstrap = '/root/5bsd-worker-bootstrap.yaml'
    worker_join = '/root/5bsd-worker-join.yaml'
    worker_patch_dir = '/usr/local/etc/kubernetes/5bsd-lab-patches'
    worker_patch = worker_patch_dir + '/kubeletconfiguration0+merge.yaml'
    written = {'cp:' + cp_bootstrap: False, 'worker:' + worker_join: False,
               'worker:' + worker_patch: False}

    def save():
        (work / 'result.json').write_text(json.dumps(report, indent=2) + '\n')

    def remote(which, command, data=None):
        if which == 'cp':
            port, hostdir, identity = a.control_plane_port, cp, cp_key
        else:
            port, hostdir, identity = a.worker_port, worker, key
        cmd = ['ssh', '-F', '/dev/null', '-o', 'IdentitiesOnly=yes',
               '-o', 'ForwardAgent=no', '-o', 'ClearAllForwardings=yes',
               '-o', 'GlobalKnownHostsFile=/dev/null', '-o', 'BatchMode=yes',
               '-o', 'ConnectTimeout=120',
               '-o', 'StrictHostKeyChecking=yes',
               '-o', 'UserKnownHostsFile=' + str(hostdir / 'known_hosts'),
               '-i', str(identity), '-p', str(port), 'root@127.0.0.1',
               'sh -c ' + shlex.quote(command)]
        return subprocess.run(cmd, input=data, text=True, capture_output=True, check=True)

    def begin(name):
        nonlocal stage
        stage = name
        report['stages'].append(name)
        save()

    save()
    stage = 'preflight'
    try:
        remote('cp', 'set -eu; test -f /tests/5bsd-cloud-disposable; '
               'test -f /usr/local/etc/kubernetes/admin.conf; '
               'test ! -e ' + shlex.quote(cp_bootstrap) + '; '
               'KUBECONFIG=/usr/local/etc/kubernetes/admin.conf '
               '/usr/local/bin/kubectl get --raw=/readyz >/dev/null')
        cp_ca_hash = remote('cp', 'set -eu; openssl x509 -in '
                            '/usr/local/etc/kubernetes/pki/ca.crt -pubkey -noout | '
                            'openssl pkey -pubin -outform DER | sha256 -q').stdout.strip()
        if cp_ca_hash != prepared['ca_public_key_hash'].removeprefix('sha256:'):
            raise ValueError('native control-plane CA does not match prepared worker bundle')
        remote('worker', 'set -eu; test -f /tests/5bsd-cloud-disposable; '
               'test -S /var/run/crio/crio.sock; '
               'test "$(sysctl -n net.pf.filter_local)" = 1; '
               'test "$(sysrc -n kubelet_enable)" = NO; '
               'test ! -e /usr/local/etc/kubernetes/kubelet.conf; '
               'test ! -e /var/db/kubelet/config.yaml; '
               'test ! -e ' + shlex.quote(worker_join) + '; '
               'test ! -e ' + shlex.quote(worker_patch) + '; '
               'if pgrep -x kubelet >/dev/null 2>&1; then exit 1; '
               'else rc=$?; test "$rc" -eq 1; fi')
        begin('stage-bootstrap')
        written['cp:' + cp_bootstrap] = True
        remote('cp', 'set -eu; umask 077; install -o root -g wheel -m 0600 /dev/stdin ' +
               shlex.quote(cp_bootstrap), files['bootstrap.yaml'].read_text())
        begin('upload-config')
        remote('cp', 'KUBECONFIG=/usr/local/etc/kubernetes/admin.conf '
               '/usr/local/bin/kubeadm init phase upload-config all --config ' +
               shlex.quote(cp_bootstrap))
        begin('bootstrap-token')
        remote('cp', 'KUBECONFIG=/usr/local/etc/kubernetes/admin.conf '
               '/usr/local/bin/kubeadm init phase bootstrap-token --skip-token-print --config ' +
               shlex.quote(cp_bootstrap))
        begin('stage-worker-config')
        written['worker:' + worker_join] = True
        remote('worker', 'set -eu; umask 077; mkdir -p ' + shlex.quote(worker_patch_dir) + '; '
               'install -o root -g wheel -m 0600 /dev/stdin ' + shlex.quote(worker_join),
               files['join.yaml'].read_text())
        written['worker:' + worker_patch] = True
        remote('worker', 'set -eu; umask 077; install -o root -g wheel -m 0600 /dev/stdin ' +
               shlex.quote(worker_patch), files['kubeletconfiguration0+merge.yaml'].read_text())
        # kubeadm writes its config before restarting the FreeBSD rc service.
        # Enable it now, but do not start it before that config exists.  On
        # failure preserve the partial join and rc state for inspection.
        begin('enable-kubelet')
        remote('worker', 'set -eu; sysrc kubelet_enable=YES >/dev/null; '
               'test "$(sysrc -n kubelet_enable)" = YES')
        begin('kubeadm-join')
        remote('worker', 'set -eu; export PATH=/sbin:/bin:/usr/sbin:/usr/bin:/usr/local/bin; '
               '/usr/local/bin/kubeadm join --config ' + shlex.quote(worker_join) +
               ' > /var/log/kubeadm-native-worker-join.log 2>&1')
        report['kubeadm_join_succeeded'] = True
        save()
        begin('kubelet-service')
        remote('worker', 'service kubelet status')
        if a.register_only:
            begin('node-assignment')
            cluster_cidr = ipaddress.IPv4Network(cluster['networking']['podSubnet'], strict=True)
            deadline = time.monotonic() + 600
            while True:
                try:
                    node = remote('cp', 'KUBECONFIG=/usr/local/etc/kubernetes/admin.conf '
                                  '/usr/local/bin/kubectl get node ' + shlex.quote(a.node_name) + ' -o json').stdout
                    info = json.loads(node)
                except (subprocess.CalledProcessError, json.JSONDecodeError):
                    info = {}
                if info:
                    osname = info.get('status', {}).get('nodeInfo', {}).get('operatingSystem')
                    addresses = [x.get('address') for x in info.get('status', {}).get('addresses', [])
                                 if x.get('type') == 'InternalIP']
                    if (info.get('metadata', {}).get('name') != a.node_name or
                            (osname and osname != 'freebsd') or (addresses and str(node_ip) not in addresses)):
                        raise ValueError('registered Node identity, OS or address mismatch')
                    assigned = info.get('spec', {}).get('podCIDR')
                    if assigned and osname == 'freebsd' and str(node_ip) in addresses:
                        subnet = ipaddress.IPv4Network(assigned, strict=True)
                        if subnet.prefixlen != 24 or not subnet.subnet_of(cluster_cidr):
                            raise ValueError('assigned node pod CIDR outside cluster /24 policy')
                        report['node_info'] = {'name': a.node_name, 'operating_system': 'freebsd',
                                               'internal_ip': str(node_ip), 'pod_cidr': str(subnet)}
                        report['result'] = 'NODE_REGISTERED_NOT_READY_QUALIFIED'
                        break
                if time.monotonic() >= deadline:
                    raise TimeoutError('node assignment did not appear')
                time.sleep(5)
        else:
            begin('node-ready')
            remote('cp', 'set -eu; export KUBECONFIG=/usr/local/etc/kubernetes/admin.conf; '
                   '/usr/local/bin/kubectl wait --for=condition=Ready node/' +
                   shlex.quote(a.node_name) + ' --timeout=10m >/dev/null')
            node = remote('cp', 'KUBECONFIG=/usr/local/etc/kubernetes/admin.conf '
                          '/usr/local/bin/kubectl get node ' + shlex.quote(a.node_name) +
                          ' -o json').stdout
            info = json.loads(node)
            if (info.get('metadata', {}).get('name') != a.node_name or
                    info.get('status', {}).get('nodeInfo', {}).get('operatingSystem') != 'freebsd' or
                    not any(address.get('type') == 'InternalIP' and
                            address.get('address') == str(node_ip)
                            for address in info.get('status', {}).get('addresses', [])) or
                    not any(condition.get('type') == 'Ready' and condition.get('status') == 'True'
                            for condition in info.get('status', {}).get('conditions', []))):
                raise ValueError('authenticated Node identity, OS, address or Ready condition mismatch')
            report['node_info'] = {
                'name': info.get('metadata', {}).get('name'),
                'operating_system': 'freebsd',
                'internal_ip': str(node_ip),
                'ready': True,
            }
            report['result'] = 'NODE_READY'
    except Exception as e:
        report.update(result='FAILED_INSPECT_BEFORE_RETRY', failed_stage=stage,
                      error_type=type(e).__name__,
                      note='A remote operation may have completed; inspect guest and API state before retrying.')
    finally:
        for which, path in (('cp', cp_bootstrap), ('worker', worker_join),
                            ('worker', worker_patch)):
            if not written[which + ':' + path]:
                continue
            try:
                remote(which, 'rm -f ' + shlex.quote(path))
                report.setdefault('transient_files_removed', []).append(which + ':' + path)
            except Exception:
                report.setdefault('transient_cleanup_failed', []).append(which + ':' + path)
                if report['result'] in ('NODE_READY', 'NODE_REGISTERED_NOT_READY_QUALIFIED'):
                    report['result'] += '_WITH_CREDENTIAL_CLEANUP_FAILURE'
        report['stages'].append(stage)
        save()
    print(json.dumps(report, indent=2))
    return 0 if report['result'] in ('NODE_READY', 'NODE_REGISTERED_NOT_READY_QUALIFIED') else 1


if __name__ == '__main__':
    raise SystemExit(main())
