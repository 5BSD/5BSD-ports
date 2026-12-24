#!/usr/bin/env python3.12
"""Mocked SSH test: bounded retries of the post-join control-plane calls and the failing-stage report."""
import contextlib
import io
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

source = Path(__file__).with_name('join-worker.py')
token = 'abcdef.0123456789abcdef'
ca = 'sha256:' + 'a' * 64


def run_join(fail_marker, failures):
    """Fail the first `failures` calls whose command contains fail_marker (None = every call)."""
    seen = {'n': 0}
    calls = []
    tmp = Path(tempfile.mkdtemp(prefix='join-retry-', dir='/usr/obj'))
    try:
        for d in ('cp', 'worker'):
            (tmp / d).mkdir()
        (tmp / 'key').write_text('k')
        (tmp / 'pf.conf').write_text('pass all\n')

        def fake_run(command, **kwargs):
            remote = command[-1]
            calls.append(remote)
            if 'configure-matching-proxy.py' in command[1]:
                return subprocess.CompletedProcess(command, 0, json.dumps({'result': 'START_REQUESTED_NOT_QUALIFIED'}), '')
            if fail_marker in remote:
                seen['n'] += 1
                if failures is None or seen['n'] <= failures:
                    raise subprocess.CalledProcessError(255, command)
            if 'kubectl get nodes -o json' in remote:
                return subprocess.CompletedProcess(command, 0, json.dumps({'apiVersion': 'v1', 'kind': 'NodeList', 'items': []}), '')
            if 'kubeadm token create' in remote:
                return subprocess.CompletedProcess(command, 0, 'kubeadm join 172.30.57.1:6443 --token ' + token + ' --discovery-token-ca-cert-hash ' + ca + '\n', '')
            if 'node-role.kubernetes.io/control-plane' in remote and 'jsonpath' in remote:
                return subprocess.CompletedProcess(command, 0, '10.244.0.0/24', '')
            if 'jsonpath={.spec.podCIDR}' in remote and 'kubectl get node' in remote:
                return subprocess.CompletedProcess(command, 0, '10.244.2.0/24', '')
            if 'pfctl -sr' in remote and 'sha256 -q /etc/pf.conf' in remote:
                return subprocess.CompletedProcess(command, 0, 'pass all\n', '')
            if 'sha256 -q /usr/local/bin/kube-proxy' in remote:
                return subprocess.CompletedProcess(command, 0, 'a' * 64 + '\n', '')
            return subprocess.CompletedProcess(command, 0, '', '')

        out = tmp / 'out'
        args = [str(source), '--control-plane', str(tmp / 'cp'), '--worker', str(tmp / 'worker'), '--worker-key', str(tmp / 'key'),
                '--work', str(out), '--control-plane-port', '22245', '--worker-port', '22244', '--api-endpoint', '172.30.57.1:6443',
                '--node-ip', '172.30.57.3', '--node-name', 'w', '--pf-sample', str(tmp / 'pf.conf'), '--worker-hostname', 'w',
                '--cni-supernet', '10.244.0.0/16', '--cp-pod-route', '--kube-proxy', '--api-retries', '3', '--api-retry-delay', '0']
        code = 0
        with patch.object(sys, 'argv', args), patch('subprocess.run', side_effect=fake_run), contextlib.redirect_stdout(io.StringIO()):
            try:
                runpy.run_path(str(source), run_name='__main__')
            except SystemExit as error:
                code = error.code
        return code, json.loads((out / 'result.json').read_text()), calls
    finally:
        shutil.rmtree(tmp)


class Retry(unittest.TestCase):
    def test_transient_api_failures_are_retried(self):
        code, result, calls = run_join('kubectl get node w -o jsonpath', 2)
        self.assertEqual(code, 0)
        self.assertEqual(result['result'], 'JOIN_AND_KUBELET_START_PASS')
        self.assertEqual(result['retries']['get-podcidr'], 2)
        self.assertNotIn('stage', result)
        self.assertEqual(sum('kubectl get node w -o jsonpath' in c for c in calls), 3)

    def test_exhausted_retries_name_the_stage(self):
        code, result, calls = run_join('wait --for=condition=Ready', None)
        self.assertEqual(code, 1)
        self.assertEqual(result['result'], 'FAILED_INSPECT_BEFORE_RETRY')
        self.assertEqual(result['stage'], 'wait-node-ready')
        self.assertIn('failed stage: wait-node-ready', result['error'])
        self.assertEqual(sum('wait --for=condition=Ready' in c for c in calls), 3)
        self.assertTrue(result['credential_file_removed'])

    def test_join_itself_is_not_retried(self):
        code, result, calls = run_join('kubeadm join --config', None)
        self.assertEqual(code, 1)
        self.assertEqual(sum('kubeadm join --config' in c for c in calls), 1)


if __name__ == '__main__':
    unittest.main()
