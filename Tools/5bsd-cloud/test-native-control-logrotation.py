#!/usr/bin/env python3.12
"""Exercise packaged newsyslog rules in a private directory, dry-run only."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

PORTS = Path(__file__).resolve().parents[2]
RULES = {
    'sysutils/kubernetes-control-plane': ('kubernetes-control-plane', {
        'kube-apiserver': 'kube_apiserver',
        'kube-controller-manager': 'kube_controller_manager',
        'kube-scheduler': 'kube_scheduler',
    }),
    'devel/etcd36': ('etcd36', {'etcd36': 'etcd36'}),
}

class LogRotation(unittest.TestCase):
    def test_packaged_rules_and_supervisor_contract(self):
        for port, (name, services) in RULES.items():
            with self.subTest(port=port):
                directory = PORTS / port
                makefile = (directory / 'Makefile').read_text()
                self.assertIn('@sample etc/newsyslog.conf.d/' + name + '.conf.sample', makefile)
                self.assertIn('${FILESDIR}/' + name + '.newsyslog.conf', makefile)
                rows = [line.split() for line in (directory / 'files' / (name + '.newsyslog.conf')).read_text().splitlines() if line and not line.startswith('#')]
                self.assertEqual({row[0] for row in rows}, {'/var/log/' + n + '.log' for n in services})
                for row in rows:
                    service = services[Path(row[0]).name.removesuffix('.log')]
                    self.assertEqual(row[1:], ['root:wheel', '600', '7', '10240', '*', 'J', '/var/run/' + service + '.supervisor.pid', 'SIGHUP'])
                    rc = (directory / 'files' / (service + '.in')).read_text()
                    self.assertIn('-f -H -o ', rc)
                    self.assertIn('-P ${pidfile}', rc)
                    self.assertIn('pidfile="/var/run/${name}.supervisor.pid"', rc)

    def test_actual_newsyslog_dry_run_keeps_files_unchanged(self):
        for port, (name, _) in RULES.items():
            with self.subTest(port=port), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                lines = []
                originals = {}
                rules = (PORTS / port / 'files' / (name + '.newsyslog.conf')).read_text()
                for line in rules.splitlines():
                    if not line or line.startswith('#'):
                        continue
                    row = line.split()
                    logfile = root / Path(row[0]).name
                    pidfile = root / Path(row[7]).name
                    logfile.write_bytes(b'log line\n')
                    pidfile.write_text(str(os.getpid()) + '\n')
                    originals[logfile] = logfile.read_bytes()
                    originals[pidfile] = pidfile.read_bytes()
                    row[0], row[7] = str(logfile), str(pidfile)
                    lines.append(' '.join(row))
                config = root / 'newsyslog.conf'
                config.write_text('\n'.join(lines) + '\n')
                before = set(root.iterdir())
                result = subprocess.run(['/usr/sbin/newsyslog', '-n', '-v', '-F', '-f', str(config)], capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn('kill -1 ' + str(os.getpid()), result.stdout)
                for path, data in originals.items():
                    self.assertEqual(path.read_bytes(), data)
                    self.assertIn(str(path), result.stdout)
                self.assertEqual(set(root.iterdir()), before)

if __name__ == '__main__':
    unittest.main()
