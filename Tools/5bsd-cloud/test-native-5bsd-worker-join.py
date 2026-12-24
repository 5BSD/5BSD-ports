#!/usr/bin/env python3.12
"""Mock the native 5BSD worker join phases and failure cleanup."""
import argparse
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
from unittest.mock import patch


HELPER = Path(__file__).with_name('join-native-5bsd-worker.py')
TOKEN = '012345abcdef.0123456789abcdef'
CA_HASH = 'a' * 64


def prepared_config(root, case):
    config = root / 'configuration'
    config.mkdir(mode=0o700)
    if case == 'bad-worker-os':
        worker_os = 'linux'
    else:
        worker_os = '5bsd'
    endpoint = '172.30.56.99:6443' if case == 'bootstrap-endpoint-mismatch' else '172.30.56.1:6443'
    token = 'abcdef.0123456789abcdef' if case == 'bootstrap-token-mismatch' else TOKEN
    ca_hashes = ['sha256:' + 'b' * 64] if case == 'ca-pin-mismatch' else ['sha256:' + CA_HASH]
    if case == 'malformed-join':
        join = ('apiVersion: kubeadm.k8s.io/v1beta4\nkind: JoinConfiguration\n'
                'discovery: null\n')
    else:
        join = ('apiVersion: kubeadm.k8s.io/v1beta4\nkind: JoinConfiguration\n'
            'discovery:\n  bootstrapToken:\n    apiServerEndpoint: 172.30.56.1:6443\n'
            '    token: ' + token + '\n    caCertHashes:\n    - ' + ca_hashes[0] + '\n'
            'patches:\n  directory: /usr/local/etc/kubernetes/5bsd-lab-patches\n'
            'nodeRegistration:\n'
            '  name: 5bsd-native-worker\n  criSocket: unix:///var/run/crio/crio.sock\n'
            '  kubeletExtraArgs:\n  - name: node-ip\n    value: 172.30.56.3\n')
    files = {
        'bootstrap.yaml': ('apiVersion: kubeadm.k8s.io/v1beta4\nkind: InitConfiguration\n'
                          'bootstrapTokens:\n- token: ' + TOKEN + '\n---\n'
                          'apiVersion: kubeadm.k8s.io/v1beta4\nkind: ClusterConfiguration\n'
                          'controlPlaneEndpoint: ' + endpoint + '\nnetworking:\n  podSubnet: 10.245.0.0/16\n'),
        'join.yaml': join,
        'kubeletconfiguration0+merge.yaml':
            'featureGates:\n  PodAndContainerStatsFromCRI: true\n',
    }
    digests = {}
    for name, value in files.items():
        path = config / name
        path.write_text(value)
        path.chmod(0o600)
        digests[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    if case == 'tampered-config':
        with (config / 'join.yaml').open('a') as stream:
            stream.write('# tampered after preparation\n')
    report = {
        'result': 'PREPARED', 'worker_os': worker_os,
        'node_ip': '172.30.56.3', 'node_name': '5bsd-native-worker',
        'ca_public_key_hash': 'sha256:' + CA_HASH,
        'bootstrap_sha256': digests['bootstrap.yaml'],
        'join_sha256': digests['join.yaml'],
        'kubelet_patch_sha256': digests['kubeletconfiguration0+merge.yaml'],
    }
    result = config / 'result.json'
    result.write_text(json.dumps(report))
    result.chmod(0o600)
    return config


def execute_case(parent, case):
    root = parent / case
    root.mkdir(mode=0o700)
    config = prepared_config(root, case)
    work = root / 'evidence'
    calls = []
    joined = False
    enabled = False

    def fake_run(command, **kwargs):
        nonlocal joined, enabled
        remote = command[-1]
        role = 'cp' if command[command.index('-p') + 1] == '22245' else 'worker'
        calls.append({'role': role, 'remote': remote, 'input': kwargs.get('input'),
                      'argv': command})
        if case == 'worker-preflight-fails' and role == 'worker' and '5bsd-cloud-disposable' in remote:
            raise subprocess.CalledProcessError(1, command, output='', stderr='preflight denied')
        if case == 'kubelet-enabled-preflight-fails' and role == 'worker' and '5bsd-cloud-disposable' in remote:
            raise subprocess.CalledProcessError(1, command, output='', stderr='kubelet enabled before join')
        if case == 'readyz-fails' and 'readyz' in remote:
            raise subprocess.CalledProcessError(1, command, output='', stderr='unavailable')
        if 'sha256 -q' in remote:
            reported_hash = 'b' * 64 if case == 'cp-ca-mismatch' else CA_HASH
            return subprocess.CompletedProcess(command, 0, reported_hash + '\n', '')
        if case == 'upload-fails' and 'upload-config all' in remote:
            raise subprocess.CalledProcessError(1, command, output='', stderr='token=' + TOKEN)
        if case == 'bootstrap-fails' and 'bootstrap-token --skip-token-print' in remote:
            raise subprocess.CalledProcessError(1, command, output='', stderr='token=' + TOKEN)
        if 'sysrc kubelet_enable=YES' in remote:
            if case == 'enable-fails':
                raise subprocess.CalledProcessError(1, command, output='', stderr='enable failed')
            enabled = True
        if case == 'join-fails' and 'kubeadm join --config' in remote:
            raise subprocess.CalledProcessError(1, command, output='', stderr='token=' + TOKEN)
        if 'kubeadm join --config' in remote:
            assert enabled, 'join before service enable'
            joined = True
        if 'service kubelet status' in remote:
            assert joined, 'status checked before successful join'
            if case == 'kubelet-fails':
                raise subprocess.CalledProcessError(1, command, output='', stderr='not running')
        if case == 'cleanup-fails' and 'rm -f ' in remote:
            raise subprocess.CalledProcessError(1, command, output='', stderr='cleanup failed')
        if 'kubectl get node ' in remote and '-o json' in remote:
            operating_system = 'linux' if case == 'wrong-node-os' else 'freebsd'
            address = '172.30.99.9' if case == 'wrong-node-ip' else '172.30.56.3'
            ready = 'False' if case == 'node-not-ready' else 'True'
            node = {'spec': {'podCIDR': '10.246.0.0/24' if case == 'register-bad-cidr' else '10.245.1.0/24'}, 'metadata': {'name': 'different-worker' if case == 'wrong-node-name' else '5bsd-native-worker'}, 'status': {
                'nodeInfo': {'operatingSystem': operating_system},
                'addresses': [{'type': 'InternalIP', 'address': address}],
                'conditions': [{'type': 'Ready', 'status': ready}]}}
            return subprocess.CompletedProcess(command, 0, json.dumps(node), '')
        return subprocess.CompletedProcess(command, 0, 'ok\n', '')

    args = [str(HELPER), '--control-plane', str(root / 'control-plane'),
            '--worker', str(root / 'worker'), '--configuration', str(config),
            '--control-plane-key', str(root / 'control-plane-key'),
            '--worker-key', str(root / 'worker-key'), '--work', str(work),
            '--control-plane-port', '22245', '--worker-port', '22244']
    if case.startswith('register-'):
        (root / 'worker').mkdir(); (root / 'worker' / 'known_hosts').write_text('fixture-host-key')
        args.append('--register-only')
    stdout, stderr = io.StringIO(), io.StringIO()
    status = None
    original_relative = Path.is_relative_to
    def test_relative(path, other):
        return original_relative(path, parent) if other == '/usr/obj' else original_relative(path, other)
    with patch.object(sys, 'argv', args), patch('subprocess.run', side_effect=fake_run), \
            patch.object(Path, 'is_relative_to', test_relative), \
            contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        try:
            runpy.run_path(str(HELPER), run_name='__main__')
        except SystemExit as exc:
            status = exc.code
    output = stdout.getvalue()
    report_path = work / 'result.json'
    if not report_path.exists():
        # Invalid configuration must fail before creating the evidence directory.
        assert case in ('bad-worker-os', 'tampered-config', 'bootstrap-endpoint-mismatch',
                        'bootstrap-token-mismatch', 'ca-pin-mismatch', 'malformed-join'), (case, output)
        assert not work.exists()
        assert TOKEN not in output
        assert TOKEN not in stderr.getvalue()
        return {'case': case, 'result': 'REJECTED_BEFORE_SSH', 'ssh_calls': len(calls)}

    report_text = report_path.read_text()
    report = json.loads(report_text)
    assert TOKEN not in output and TOKEN not in report_text, 'credential leaked to output/report'
    assert TOKEN not in stderr.getvalue(), 'credential leaked to stderr'
    assert all(TOKEN not in call['remote'] and TOKEN not in ' '.join(call['argv'])
               for call in calls), 'credential leaked into SSH command arguments'
    assert status == (0 if case in ('success','register-success') else 1), (case, status, report)
    assert calls, 'expected SSH protocol to run'
    assert all('StrictHostKeyChecking=yes' in call['remote'] or
               call['remote'].startswith('sh -c ') for call in calls)
    for call in calls:
        assert call['argv'][call['argv'].index('-F') + 1] == '/dev/null'
        for option in ('IdentitiesOnly=yes', 'ForwardAgent=no', 'ClearAllForwardings=yes',
                       'GlobalKnownHostsFile=/dev/null', 'StrictHostKeyChecking=yes'):
            assert option in call['argv']
        expected_key = 'control-plane-key' if call['role'] == 'cp' else 'worker-key'
        expected_port = '22245' if call['role'] == 'cp' else '22244'
        assert call['argv'][call['argv'].index('-i') + 1] == str(root / expected_key)
        assert call['argv'][call['argv'].index('-p') + 1] == expected_port
    commands = [call['remote'] for call in calls]
    assert any(call['role'] == 'cp' and '5bsd-cloud-disposable' in call['remote'] for call in calls)
    if case not in ('readyz-fails', 'cp-ca-mismatch'):
        assert any(call['role'] == 'worker' and '5bsd-cloud-disposable' in call['remote'] for call in calls)

    if case == 'success':
        positions = {}
        for stage, needle, role in (
                ('readyz', 'readyz', 'cp'),
                ('upload', 'upload-config all', 'cp'),
                ('bootstrap', 'bootstrap-token --skip-token-print', 'cp'),
                ('enable', 'sysrc kubelet_enable=YES', 'worker'),
                ('join', 'kubeadm join --config', 'worker'),
                ('status', 'service kubelet status', 'worker'),
                ('wait', 'kubectl wait --for=condition=Ready', 'cp'),
                ('node', 'kubectl get node ', 'cp')):
            positions[stage] = next(i for i, call in enumerate(calls)
                                    if call['role'] == role and needle in call['remote'])
        assert list(positions.values()) == sorted(positions.values()), positions
        assert 'test "$(sysrc -n kubelet_enable)" = YES' in calls[positions['enable']]['remote']
        assert not any('service kubelet onestart' in c for c in commands)
        assert calls[positions['upload']]['input'] is None
        bootstrap_copy = next(call for call in calls if call['role'] == 'cp' and
                              'install -o root -g wheel -m 0600 /dev/stdin' in call['remote'])
        assert TOKEN in bootstrap_copy['input']
        assert '/readyz' in calls[0]['remote']
        worker_preflight = next(call for call in calls if call['role'] == 'worker' and
                                '5bsd-cloud-disposable' in call['remote'])
        assert 'net.pf.filter_local' in worker_preflight['remote']
        assert 'test "$(sysctl -n net.pf.filter_local)" = 1' in worker_preflight['remote']
        assert 'test "$(sysrc -n kubelet_enable)" = NO' in worker_preflight['remote']
        worker_config_copies = [call for call in calls if call['role'] == 'worker' and
                                'install -o root -g wheel -m 0600 /dev/stdin' in call['remote']]
        assert len(worker_config_copies) == 2
        assert TOKEN in worker_config_copies[0]['input']
        assert '/usr/local/etc/kubernetes/5bsd-lab-patches/kubeletconfiguration0+merge.yaml' in worker_config_copies[1]['remote']
        assert 'PodAndContainerStatsFromCRI' in worker_config_copies[1]['input']
        cleanup = [call for call in calls if 'rm -f ' in call['remote']]
        assert len(cleanup) == 3
        assert report['result'] == 'NODE_READY'
        assert report['node_info'] == {'name': '5bsd-native-worker',
                                       'operating_system': 'freebsd',
                                       'internal_ip': '172.30.56.3', 'ready': True}
    if case == 'register-success':
        assert report['result'] == 'NODE_REGISTERED_NOT_READY_QUALIFIED'
        assert report['node_info']['pod_cidr'] == '10.245.1.0/24'
        assert report['kubeadm_join_succeeded'] is True
        assert sum('kubeadm join --config' in c for c in commands) == 1
        assert not any('kubectl wait --for=condition=Ready' in c for c in commands)
    if case == 'register-bad-cidr':
        assert report['result'] == 'FAILED_INSPECT_BEFORE_RETRY'
        assert report['failed_stage'] == 'node-assignment'
        assert report['kubeadm_join_succeeded'] is True
        assert sum('kubeadm join --config' in c for c in commands) == 1
    if case == 'cleanup-fails':
        assert report['result'] == 'NODE_READY_WITH_CREDENTIAL_CLEANUP_FAILURE'
        assert report.get('transient_cleanup_failed')
    if case in ('worker-preflight-fails', 'kubelet-enabled-preflight-fails', 'readyz-fails'):
        assert not any('upload-config all' in c or 'kubeadm join --config' in c for c in commands)
    if case == 'cp-ca-mismatch':
        assert not any('upload-config all' in c or 'kubeadm join --config' in c for c in commands)
    if case == 'wrong-node-name':
        assert report['result'] == 'FAILED_INSPECT_BEFORE_RETRY'
        assert report['failed_stage'] == 'node-ready'
        assert 'node_info' not in report
    if case in ('enable-fails', 'join-fails', 'kubelet-fails'):
        assert report['result'] == 'FAILED_INSPECT_BEFORE_RETRY'
        assert report['failed_stage'] == {'enable-fails': 'enable-kubelet',
                                          'join-fails': 'kubeadm-join',
                                          'kubelet-fails': 'kubelet-service'}[case]
        assert len([c for c in commands if 'rm -f ' in c]) == 3
        assert not any('kubelet_enable=NO' in c or 'service kubelet stop' in c for c in commands)
        if case == 'enable-fails':
            assert not any('kubeadm join --config' in c for c in commands)
        if case in ('enable-fails', 'join-fails'):
            assert not any('service kubelet status' in c for c in commands)
        assert not any('kubectl wait --for=condition=Ready' in c for c in commands)
    return {'case': case, 'result': report['result'], 'ssh_calls': len(calls)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', type=Path, required=True)
    args = parser.parse_args()
    work = args.work.resolve()
    if work.exists() or not (work.is_relative_to('/usr/obj') or work.is_relative_to('/tmp')):
        parser.error('new /usr/obj or /tmp work directory required')
    if not HELPER.is_file():
        parser.error('join-native-5bsd-worker.py is not present')
    work.mkdir(mode=0o700, parents=True)
    cases = ('success', 'register-success', 'register-bad-cidr', 'worker-preflight-fails', 'kubelet-enabled-preflight-fails', 'readyz-fails', 'upload-fails',
             'bootstrap-fails', 'enable-fails', 'join-fails', 'kubelet-fails', 'node-not-ready',
             'wrong-node-os', 'wrong-node-ip', 'wrong-node-name', 'cp-ca-mismatch', 'cleanup-fails', 'bad-worker-os',
             'tampered-config', 'bootstrap-endpoint-mismatch', 'bootstrap-token-mismatch',
             'ca-pin-mismatch', 'malformed-join')
    results = []
    for case in cases:
        results.append(execute_case(work, case))
    result = {'result': 'PASS', 'scope': 'Mock SSH sequencing, private configuration integrity, bootstrap endpoint/token/CA binding, node identity, cleanup and redaction; no guest or cluster is contacted',
              'helper_sha256': hashlib.sha256(HELPER.read_bytes()).hexdigest(),
              'cases': results}
    (work / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
