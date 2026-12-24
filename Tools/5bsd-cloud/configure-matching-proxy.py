#!/usr/bin/env python3.12
"""Start installed PF kube-proxy on a joined disposable worker; preserve root PF.
Uses a one-hour standard service-account token. Not service traffic qualification.
"""
import argparse
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import shlex
import subprocess


def preflight(expected):
    return '''set -eu
PATH=/sbin:/bin:/usr/sbin:/usr/bin:/usr/local/sbin:/usr/local/bin
export PATH
test -f /tests/5bsd-cloud-disposable
enforce=$(sysctl -n kern.mac_capability_isolation.enforce); test "$enforce" = 1
local_filter=$(sysctl -n net.pf.filter_local); test "$local_filter" = 1
forward=$(sysctl -n net.inet.ip.forwarding); test "$forward" = 1
actual=$(sha256 -q /usr/local/bin/kube-proxy); test "$actual" = ''' + shlex.quote(expected) + '''
pgrep -x kubelet >/dev/null
status=0; pgrep -x kube-proxy >/dev/null || status=$?; test "$status" = 1
test -f /usr/local/etc/kubernetes/kubelet.conf
test -f /usr/local/etc/cni/net.d/10-matching.conflist
test -d /usr/local/etc/kubernetes
test ! -e /usr/local/etc/kubernetes/kube-proxy.kubeconfig
test ! -e /usr/local/etc/kubernetes/kube-proxy.yaml
test ! -e /var/run/kube_proxy.pid
test ! -e /tmp/5bsd-matching-proxy
info=$(pfctl -si); printf '%s\n' "$info" | grep -q '^Status: Enabled'
rules=$(pfctl -sr)
printf '%s\n' "$rules" | grep -Fq 'anchor "cni-rdr/*"'
test -f /etc/pf.conf
'''


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('control-plane', 'worker', 'key', 'work'):
        p.add_argument('--' + name, type=Path, required=True)
    for name in ('cp-port', 'worker-port'):
        p.add_argument('--' + name, type=int, required=True)
    for name in ('cp-address', 'worker-address', 'cluster-cidr', 'node', 'proxy-sha256'):
        p.add_argument('--' + name, required=True)
    a = p.parse_args()
    paths = [a.control_plane, a.worker, a.key, a.work]
    if a.work.exists() or not all(x.resolve().is_relative_to('/usr/obj') for x in paths):
        p.error('lab inputs and new work directory under /usr/obj required')
    if not all(1024 <= port <= 65535 for port in (a.cp_port, a.worker_port)):
        p.error('invalid lab SSH ports')
    if not re.fullmatch('[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?', a.node):
        p.error('invalid node name')
    if not re.fullmatch('[0-9a-f]{64}', a.proxy_sha256):
        p.error('expected qualified proxy SHA256 required')
    cpip, workerip = [ipaddress.IPv4Address(x) for x in (a.cp_address, a.worker_address)]
    network = ipaddress.IPv4Network(a.cluster_cidr)
    if (cpip == workerip or not network.is_private or
            any(not ip.is_private or ip.is_loopback or ip.is_unspecified or ip in network for ip in (cpip, workerip))):
        p.error('distinct private lab addresses outside private pod CIDR required')
    os.umask(0o077)
    a.work.mkdir(mode=0o700)
    (a.work/'runner.py').write_bytes(Path(__file__).read_bytes())
    result = {'result': 'RUNNING', 'scope': __doc__, 'node': a.node,
              'proxy_sha256': a.proxy_sha256, 'credential_duration': '1h'}
    def save():
        (a.work/'result.json').write_text(json.dumps(result, indent=2)+'\n')
    def run(target, argv, data=None):
        directory, port, user = ((a.control_plane, a.cp_port, 'tester') if target == 'cp'
                                 else (a.worker, a.worker_port, 'root'))
        key = directory/'id_ed25519' if target == 'cp' else a.key
        cmd = ['ssh', '-T', '-o', 'BatchMode=yes', '-o', 'IdentitiesOnly=yes',
               '-o', 'StrictHostKeyChecking=yes', '-o', 'UserKnownHostsFile='+str(directory/'known_hosts'),
               '-o', 'ConnectTimeout=120', '-o', 'ServerAliveInterval=30',
               '-o', 'ServerAliveCountMax=6', '-i', str(key), '-p', str(port),
               user+'@127.0.0.1', shlex.join(argv)]
        proc = subprocess.run(cmd, input=data, capture_output=True, text=True, timeout=300)
        if proc.returncode:
            # Neither remote stdout nor stderr is included: credentials may be in flight.
            raise RuntimeError(target+' operation failed, exit '+str(proc.returncode))
        return proc.stdout
    save()
    try:
        guard = preflight(a.proxy_sha256)
        (a.work/'preflight.sh').write_text(guard)
        run('worker', ['sh', '-s'], guard)
        kubectl = ['sudo', 'kubectl', '--kubeconfig=/etc/kubernetes/admin.conf', '--request-timeout=30s']
        node = json.loads(run('cp', kubectl+['get', 'node', a.node, '-o', 'json']))
        if node['status']['nodeInfo']['operatingSystem'] != 'freebsd':
            raise ValueError('registered node is not FreeBSD')
        if not any(x.get('type') == 'InternalIP' and x.get('address') == str(workerip)
                   for x in node['status'].get('addresses', [])):
            raise ValueError('registered node address mismatch')
        ready = [x for x in node['status'].get('conditions', []) if x['type'] == 'Ready']
        if len(ready) != 1 or ready[0]['status'] != 'True':
            raise ValueError('registered node is not Ready')
        token = run('cp', kubectl+['-n', 'kube-system', 'create', 'token', 'kube-proxy', '--duration=1h']).strip()
        ca = run('cp', kubectl+['config', 'view', '--raw', '-o', 'jsonpath={.clusters[0].cluster.certificate-authority-data}']).strip()
        if not token or not ca:
            raise ValueError('empty standard service-account credential or CA')
        config = {'apiVersion': 'v1', 'kind': 'Config',
                  'clusters': [{'name': 'lab', 'cluster': {'server': 'https://'+str(cpip)+':6443', 'certificate-authority-data': ca}}],
                  'users': [{'name': 'proxy', 'user': {'token': token}}],
                  'contexts': [{'name': 'lab', 'context': {'cluster': 'lab', 'user': 'proxy'}}], 'current-context': 'lab'}
        proxy = {'apiVersion': 'kubeproxy.config.k8s.io/v1alpha1', 'kind': 'KubeProxyConfiguration',
                 'mode': 'pf', 'bindAddress': str(workerip), 'healthzBindAddress': '127.0.0.1:10256',
                 'metricsBindAddress': '127.0.0.1:10249', 'clusterCIDR': str(network), 'detectLocalMode': 'ClusterCIDR',
                 'clientConnection': {'kubeconfig': '/usr/local/etc/kubernetes/kube-proxy.kubeconfig'}}
        script = guard + '''umask 077
mkdir -m 700 /tmp/5bsd-matching-proxy
pfctl -sr > /tmp/5bsd-matching-proxy/rules.before
sha256 -q /etc/pf.conf > /tmp/5bsd-matching-proxy/pf.before
sha256 -q /usr/local/etc/cni/net.d/10-matching.conflist > /tmp/5bsd-matching-proxy/cni.before
'''
        for filename, value in [('kube-proxy.kubeconfig', config), ('kube-proxy.yaml', proxy)]:
            script += 'printf %s '+shlex.quote(json.dumps(value)+'\n')+' > /usr/local/etc/kubernetes/'+filename+'\n'
        script += 'daemon -f -H -o /var/log/kube_proxy.log -p /var/run/kube_proxy.pid /usr/local/bin/kube-proxy --config=/usr/local/etc/kubernetes/kube-proxy.yaml --hostname-override='+shlex.quote(a.node)+' --v=2\n'
        script += '''pfctl -sr > /tmp/5bsd-matching-proxy/rules.after
sha256 -q /etc/pf.conf > /tmp/5bsd-matching-proxy/pf.after
sha256 -q /usr/local/etc/cni/net.d/10-matching.conflist > /tmp/5bsd-matching-proxy/cni.after
for name in rules pf cni; do
 cmp /tmp/5bsd-matching-proxy/$name.before /tmp/5bsd-matching-proxy/$name.after
done
'''
        run('worker', ['sh', '-s'], script)
        result.update(result='START_REQUESTED_NOT_QUALIFIED', node_uid=node['metadata']['uid'],
                      preflight_sha256=hashlib.sha256(guard.encode()).hexdigest())
    except Exception as error:
        result.update(result='FAILED_INSPECT_BEFORE_RETRY', error=type(error).__name__+': '+str(error))
    save()
    print(json.dumps(result, indent=2))
    return int(result['result'] != 'START_REQUESTED_NOT_QUALIFIED')


if __name__ == '__main__':
    raise SystemExit(main())
