#!/usr/bin/env python3.12
"""Join a marked disposable 5BSD worker to an explicitly selected stock lab API."""
import argparse
import hashlib
import importlib.util
import ipaddress
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys
import time

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--control-plane', type=Path, required=True)
p.add_argument('--worker', type=Path, required=True)
p.add_argument('--worker-key', type=Path)
p.add_argument('--work', type=Path, help='new private evidence directory; never contains the join token')
p.add_argument('--control-plane-port', type=int, default=22240)
p.add_argument('--worker-port', type=int, default=22241)
p.add_argument('--api-endpoint', default='172.30.55.1:6443')
p.add_argument('--node-ip', default='172.30.55.2')
p.add_argument('--node-name', default='5bsd-worker')
p.add_argument('--diagnostic-missing-pf-sysctl', action='store_true', help='lab only: skip the FreeBSD-specific PF sysctl check; leaves networking qualification incomplete')
p.add_argument('--pf-sample', type=Path, help='PF ruleset to apply to the worker (native-pf-phases.py pf phase) before kubeadm join, so the net.pf.filter_local preflight passes')
p.add_argument('--cni-supernet', help='cluster pod network (for example 10.244.0.0/16); after the join, write the worker CNI conflist for its assigned PodCIDR (needs --pf-sample)')
p.add_argument('--loopback-registry', action='store_true', help='lab only: before the join run guest-loopback-registry.sh so CRI-O may pull from the authenticated loopback registry tunnel (the tunnel itself is started by the caller)')
p.add_argument('--cp-pod-route', action='store_true', help='with --cni-supernet: add the worker PodCIDR route via the worker on the control plane (non-persistent ip route replace)')
p.add_argument('--kube-proxy', action='store_true', help='with --cni-supernet and --work: after the node is Ready run configure-matching-proxy.py (PF kube-proxy with a one-hour token)')
p.add_argument('--kube-proxy-sha256', help='expected sha256 of /usr/local/bin/kube-proxy on the worker (default: the observed value, which proves nothing about provenance)')
p.add_argument('--api-retries', type=int, default=4, help='attempts for each idempotent post-join control-plane API call (an overloaded lab API server answers late)')
p.add_argument('--api-retry-delay', type=float, default=20, help='seconds between those attempts')
p.add_argument('--worker-hostname', help='guest hostname checked by the PF phase (required with --pf-sample)')
a = p.parse_args()
if bool(a.pf_sample) != bool(a.worker_hostname):
    p.error('--pf-sample and --worker-hostname go together')
if a.kube_proxy and not (a.cni_supernet and a.work):
    p.error('--kube-proxy needs --cni-supernet and --work')
if a.cp_pod_route and not a.cni_supernet:
    p.error('--cp-pod-route needs --cni-supernet')
if a.cni_supernet and not a.pf_sample:
    p.error('--cni-supernet needs --pf-sample')
if a.pf_sample and a.diagnostic_missing_pf_sysctl:
    p.error('--pf-sample replaces --diagnostic-missing-pf-sysctl')
cp, worker = a.control_plane.resolve(), a.worker.resolve()
key = (a.worker_key or cp / 'id_ed25519').resolve()
paths = [cp, worker, key] + ([a.work.resolve()] if a.work else [])
if not all(path.is_relative_to('/usr/obj') for path in paths):
    p.error('lab artifacts must be under /usr/obj')
if not all(1024 <= port <= 65535 for port in (a.control_plane_port, a.worker_port)):
    p.error('unprivileged SSH ports required')
if not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', a.node_name):
    p.error('DNS-label node name required')
try:
    endpoint_ip, endpoint_port = a.api_endpoint.rsplit(':', 1)
    addresses = [ipaddress.IPv4Address(endpoint_ip), ipaddress.IPv4Address(a.node_ip)]
except ValueError:
    p.error('IPv4 API endpoint and node address required')
private = [ipaddress.IPv4Network(value) for value in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')]
if endpoint_port != '6443' or addresses[0] == addresses[1] or not all(any(ip in network for network in private) for ip in addresses):
    p.error('distinct private node/API addresses and API port 6443 required')
w = a.work.resolve() if a.work else None
if w:
    if w.exists():
        p.error('new evidence directory required')
    w.mkdir(mode=0o700)
report = {'result': 'RUNNING', 'scope': 'kubeadm join and kubelet service start; authenticated node identity, Ready and workloads require separate verification',
          'api_endpoint': a.api_endpoint, 'node_ip': a.node_ip, 'node_name': a.node_name,
          'runner_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
          'diagnostic_missing_pf_sysctl': a.diagnostic_missing_pf_sysctl, 'pf_phase_applied': False}
def save():
    if w:
        (w / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
def ssh(which, command, data=None):
    port, user, directory, identity = ((a.control_plane_port, 'tester', cp, cp / 'id_ed25519') if which == 'cp'
                                     else (a.worker_port, 'root', worker, key))
    return subprocess.run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=120',
        '-o', 'StrictHostKeyChecking=yes', '-o', 'UserKnownHostsFile=' + str(directory / 'known_hosts'),
        '-i', str(identity), '-p', str(port), user + '@127.0.0.1', 'sh -c ' + shlex.quote(command)],
        input=data, text=True, capture_output=True, check=True)
written = False
def post(stage, which, command, data=None):
    # Idempotent post-join call: bounded retries, and the failing stage is recorded in the report.
    report['stage'] = stage
    for attempt in range(1, max(a.api_retries, 1) + 1):
        try:
            result = ssh(which, command, data)
            report.setdefault('retries', {})[stage] = attempt - 1
            return result
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            if attempt >= max(a.api_retries, 1):
                raise
            time.sleep(a.api_retry_delay)
save()
try:
    ssh('cp', 'test -f /etc/5bsd-cloud-disposable')
    ssh('worker', 'set -eu; test -f /tests/5bsd-cloud-disposable; '
        'test ! -e /usr/local/etc/kubernetes/kubelet.conf; test ! -e /etc/kubernetes/kubelet.conf; '
        'test "$(sysrc -n kubelet_enable)" = NO; '
        'test ! -e /root/join-config.json; test ! -e /root/kubeadm-patches/kubeletconfiguration0+merge.json; '
        'probe_status=0; pgrep -x kubelet > /dev/null || probe_status=$?; test "$probe_status" = 1; '
        'probe_status=0; pgrep -x critest > /dev/null || probe_status=$?; test "$probe_status" = 1')
    if a.pf_sample:
        # The PF phase belongs before the join: kubeadm preflight requires
        # net.pf.filter_local=1, and its guards want an idle worker.
        spec = importlib.util.spec_from_file_location('native_pf_phases', Path(__file__).with_name('native-pf-phases.py'))
        phases = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(phases)
        pf_pre, pf_apply, report['pf_sha256'] = phases.pf_phase(a.worker_hostname, a.pf_sample.read_text())
        ssh('worker', 'sh -s', pf_pre)
        ssh('worker', 'sh -s', pf_apply)
        report['pf_phase_applied'] = True
    if a.loopback_registry:
        # Needs an idle CRI-O (no pods) and writes only the registries.conf.d drop-in.
        ssh('worker', 'sh -s', Path(__file__).with_name('guest-loopback-registry.sh').read_text())
        report['loopback_registry_configured'] = True
    # A reused address or node name can make the API target a different guest.
    # Refuse before issuing credentials; the API snapshot is not a reservation,
    # so the caller must still prevent concurrent joins during this lab run.
    node_list = json.loads(ssh('cp', 'sudo kubectl get nodes -o json').stdout)
    if node_list.get('apiVersion') != 'v1' or node_list.get('kind') not in ('NodeList', 'List') or not isinstance(node_list.get('items'), list):
        raise ValueError('invalid node inventory')
    for node in node_list['items']:
        if node['metadata']['name'] == a.node_name:
            raise ValueError('node name already exists')
        for address in node.get('status', {}).get('addresses', []):
            if address.get('type') in ('InternalIP', 'ExternalIP') and address.get('address') == a.node_ip:
                raise ValueError('node IP already exists')
    report['node_inventory_checked'] = True
    result = ssh('cp', 'sudo kubeadm token create --ttl 30m --print-join-command')
    words = shlex.split(result.stdout)
    if len(words) != 7 or words[:3] != ['kubeadm', 'join', a.api_endpoint] or words[3] != '--token' or words[5] != '--discovery-token-ca-cert-hash':
        raise ValueError('unexpected join response')
    token, ca_hash = words[4], words[6]
    if not re.fullmatch(r'[a-z0-9]{6}\.[a-z0-9]{16}', token) or not re.fullmatch(r'sha256:[0-9a-f]{64}', ca_hash):
        raise ValueError('invalid bootstrap credentials')
    config = {'apiVersion': 'kubeadm.k8s.io/v1beta4', 'kind': 'JoinConfiguration',
        'discovery': {'bootstrapToken': {'apiServerEndpoint': a.api_endpoint, 'token': token, 'caCertHashes': [ca_hash]}},
        'patches': {'directory': '/root/kubeadm-patches'},
        'nodeRegistration': {'name': a.node_name, 'criSocket': 'unix:///var/run/crio/crio.sock',
            'taints': [{'key': '5bsd.io/os', 'value': 'freebsd', 'effect': 'NoSchedule'}],
            'kubeletExtraArgs': [{'name': 'node-ip', 'value': a.node_ip}]}}
    # FreeBSD cAdvisor provides host statistics only. Select the standard CRI
    # provider so CRI-O jail/container statistics reach the kubelet summary.
    patch = {'featureGates': {'PodAndContainerStatsFromCRI': True},
             'authentication': {'x509': {'clientCAFile': '/usr/local/etc/kubernetes/pki/ca.crt'}},
             'staticPodPath': '/usr/local/etc/kubernetes/manifests', 'resolvConf': '/etc/resolv.conf'}
    if a.diagnostic_missing_pf_sysctl:
        config['nodeRegistration']['ignorePreflightErrors'] = ['Sysctl-net.pf.filter_local']
    ssh('worker', 'set -eu; umask 077; mkdir -p /root/kubeadm-patches; set -C; cat > /root/kubeadm-patches/kubeletconfiguration0+merge.json', json.dumps(patch))
    written = True
    ssh('worker', 'set -eu; umask 077; set -C; cat > /root/join-config.json', json.dumps(config))
    # kubeadm writes config and flags before its FreeBSD init adapter runs
    # `service kubelet restart`.  Enable the rc service first; starting it here
    # would be premature because its required kubelet config does not yet exist.
    # A failure can leave a partially joined node: preserve it for inspection.
    ssh('worker', 'set -eu; sysrc kubelet_enable=YES >/dev/null; test "$(sysrc -n kubelet_enable)" = YES')
    ssh('worker', 'PATH=/sbin:/bin:/usr/sbin:/usr/bin:/usr/local/bin; export PATH; '
        'umask 077; kubeadm join --config /root/join-config.json > /root/kubeadm-join.log 2>&1')
    ssh('worker', 'service kubelet status')
    if a.cni_supernet:
        # The node's PodCIDR is assigned by the controller manager after the join;
        # wait for it with the API's own watch (no polling), then write the
        # conflist while the PF phase's pinned ruleset is still the active one.
        post('wait-podcidr', 'cp', 'sudo kubectl wait --for=jsonpath={.spec.podCIDR} node/' + shlex.quote(a.node_name) + ' --timeout=180s')
        pod_cidr = post('get-podcidr', 'cp', 'sudo kubectl get node ' + shlex.quote(a.node_name) + ' -o jsonpath={.spec.podCIDR}').stdout.strip()
        rules = ssh('worker', 'set -eu; test "$(sha256 -q /etc/pf.conf)" = ' + shlex.quote(report['pf_sha256']) + '; pfctl -sr').stdout
        report['rules_sha256'] = hashlib.sha256((rules.rstrip('\n') + '\n').encode()).hexdigest()
        ssh('worker', 'sh -s', phases.cni_phase(a.worker_hostname, pod_cidr, report['pf_sha256'], report['rules_sha256'], a.cni_supernet))
        report['cni_conflist_written'] = pod_cidr
        if a.cp_pod_route:
            network = str(ipaddress.IPv4Network(pod_cidr))
            # /etc/5bsd/pod-routes is re-applied at control-plane boot by 5bsd-pod-routes.service.
            post('cp-pod-route', 'cp', 'sudo sh -c ' + shlex.quote(
                'install -d /etc/5bsd && touch /etc/5bsd/pod-routes && sed -i "\\#^' + network + ' #d" /etc/5bsd/pod-routes && '
                'echo "' + network + ' via ' + a.node_ip + '" >> /etc/5bsd/pod-routes && ip route replace ' + network + ' via ' + a.node_ip))
            report['cp_pod_route'] = network + ' via ' + a.node_ip + ' (persistent)'
            # Reverse direction: the control plane's own PodCIDR (CoreDNS) via the control plane.
            cp_cidr = post('get-cp-podcidr', 'cp', 'sudo kubectl get nodes -l node-role.kubernetes.io/control-plane -o jsonpath={.items[0].spec.podCIDR}').stdout.strip()
            if cp_cidr:
                cp_network, gateway = str(ipaddress.IPv4Network(cp_cidr)), str(ipaddress.IPv4Address(endpoint_ip))
                post('worker-cp-route', 'worker', 'set -eu; route -n delete -net ' + cp_network + ' > /dev/null 2>&1 || true; route -n add -net ' + cp_network + ' ' + gateway +
                    '; cur=$(sysrc -n static_routes 2>/dev/null || true); if [ -z "$cur" ] || [ "$cur" = cppods ]; then '
                    'sysrc static_routes=cppods > /dev/null; sysrc route_cppods="-net ' + cp_network + ' ' + gateway + '" > /dev/null; fi')
                report['worker_cp_pod_route'] = cp_network + ' via ' + gateway
    if a.kube_proxy:
        post('wait-node-ready', 'cp', 'sudo kubectl wait --for=condition=Ready node/' + shlex.quote(a.node_name) + ' --timeout=300s')
        proxy_sha = a.kube_proxy_sha256 or ssh('worker', 'sha256 -q /usr/local/bin/kube-proxy').stdout.strip()
        report['stage'] = 'kube-proxy'
        proxy = subprocess.run([sys.executable, str(Path(__file__).with_name('configure-matching-proxy.py')),
            '--control-plane', str(cp), '--worker', str(worker), '--key', str(key), '--work', str(w / 'kube-proxy'),
            '--cp-port', str(a.control_plane_port), '--worker-port', str(a.worker_port), '--cp-address', endpoint_ip,
            '--worker-address', a.node_ip, '--cluster-cidr', a.cni_supernet, '--node', a.node_name, '--proxy-sha256', proxy_sha],
            capture_output=True, text=True, check=True)
        report['kube_proxy'] = json.loads(proxy.stdout)['result']
    report['result'] = 'JOIN_AND_KUBELET_START_PASS'
    report.pop('stage', None)
except Exception:
    # SSH errors can leave a remote command active. Do not retry automatically
    # and do not print exceptions that might include bootstrap response text.
    report.update(result='FAILED_INSPECT_BEFORE_RETRY', error='Inspect guest state and /root/kubeadm-join.log; remote completion may be unknown' + (' (failed stage: ' + report['stage'] + ')' if report.get('stage') else ''))
finally:
    if written:
        try:
            ssh('worker', 'rm -f /root/join-config.json')
            report['credential_file_removed'] = True
        except Exception:
            report.update(result='FAILED_INSPECT_BEFORE_RETRY', credential_file_removed=False)
    save()
print(json.dumps(report, indent=2))
raise SystemExit(report['result'] != 'JOIN_AND_KUBELET_START_PASS')
