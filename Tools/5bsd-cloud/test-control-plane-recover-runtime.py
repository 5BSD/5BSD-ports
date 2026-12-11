#!/usr/bin/env python3.12
"""Mocked test of `bootstrap-control-plane recover-runtime`: stub systemctl/ctr/timeout and check the sequence."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

script = Path(__file__).with_name('linux-control-plane-bootstrap.sh').read_text()
function = re.search(r'# BEGIN recover_runtime\n(.*?)# END recover_runtime', script, re.S).group(1)


class RecoverRuntime(unittest.TestCase):
    def run_function(self, ctr_fails=False):
        with tempfile.TemporaryDirectory() as d:
            bindir, log = Path(d) / 'bin', Path(d) / 'log'
            bindir.mkdir()
            (bindir / 'systemctl').write_text('#!/bin/sh\necho "systemctl $*" >> ' + str(log) + '\n')
            (bindir / 'timeout').write_text('#!/bin/sh\nshift\nexec "$@"\n')
            (bindir / 'ctr').write_text('''#!/bin/sh
case "$*" in
 "-n k8s.io tasks ls") printf 'TASK PID STATUS\\naaa 0 UNKNOWN\\nbbb 12 STOPPED\\n';;
 "-n k8s.io containers ls -q") printf 'aaa\\nbbb\\nccc\\n';;
 *) echo "ctr $*" >> ''' + str(log) + '''; ''' + ('exit 1' if ctr_fails else 'exit 0') + ''';;
esac
''')
            for tool in bindir.iterdir():
                tool.chmod(0o755)
            env = dict(os.environ, PATH=str(bindir) + ':' + os.environ['PATH'])
            subprocess.run(['bash', '-c', 'set -euo pipefail\n' + function + 'recover_runtime\n'], env=env, check=True)
            return log.read_text().splitlines()

    def test_sequence(self):
        self.assertEqual(self.run_function(), [
            'systemctl stop kubelet',
            'ctr -n k8s.io tasks delete -f aaa', 'ctr -n k8s.io tasks delete -f bbb',
            'ctr -n k8s.io containers delete aaa', 'ctr -n k8s.io containers delete bbb', 'ctr -n k8s.io containers delete ccc',
            'systemctl restart containerd', 'systemctl start kubelet'])

    def test_failing_deletes_do_not_stop_recovery(self):
        lines = self.run_function(ctr_fails=True)
        self.assertEqual(lines[0], 'systemctl stop kubelet')
        self.assertEqual(lines[-2:], ['systemctl restart containerd', 'systemctl start kubelet'])

    def test_dispatch_and_etcd_untouched(self):
        self.assertIn('recover-runtime ]; then recover_runtime', script)
        self.assertNotIn('/var/lib/etcd', re.sub(r'(?m)^ *#.*$', '', function))


if __name__ == '__main__':
    unittest.main()
