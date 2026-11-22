import errno
import tempfile
import json
import pathlib
import resource
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parent

_build = None
BINARY = None

def setUpModule():
    global _build, BINARY
    _build = tempfile.TemporaryDirectory(prefix='rctl-workload-test-')
    BINARY = pathlib.Path(_build.name) / 'rctl-workload'
    subprocess.run(['cc','-O2','-Wall','-Wextra','-Werror','-o',str(BINARY),
                    str(ROOT/'rctl-workload.c')], check=True, timeout=60)

def tearDownModule():
    if _build is not None:
        _build.cleanup()

class Workload(unittest.TestCase):
    def run_work(self, args, limit=None):
        def restrict():
            resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
        p = subprocess.run([str(BINARY), *args],
                           capture_output=True, text=True, timeout=30,
                           preexec_fn=restrict if limit else None)
        return p, [json.loads(x) for x in p.stdout.splitlines()]

    def test_bad_bounds_before_children(self):
        for args in [('cpu','0','1'), ('cpu','1','61'), ('cpu','-1','1'),
                     ('cpu','184467440737095516160','1'),
                     ('memory','8','256','4','0','0')]:
            with self.subTest(args=args):
                p, rows = self.run_work(args)
                self.assertEqual(p.returncode, 2)
                self.assertEqual(rows, [])

    def test_forked_touch_and_reap(self):
        p, rows = self.run_work(('memory','2','1','256','0','0'))
        self.assertEqual(p.returncode, 0, p.stderr)
        reaped = [r for r in rows if r['event']=='reaped']
        self.assertEqual(len(reaped), 2)
        for r in reaped:
            self.assertEqual((r['exit'],r['signal']), (0,0))
            touched = [t['bytes'] for t in rows if t['event']=='touched' and t['pid']==r['pid']]
            self.assertEqual(touched, [262144,524288,786432,1048576])

    def test_real_allocation_failure_retained(self):
        p, rows = self.run_work(('memory','1','128','1024','0','0'), 48*1024*1024)
        self.assertEqual(p.returncode, 1)
        failed = [r for r in rows if r['event']=='allocation_failed']
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0]['errno'], errno.ENOMEM)
        self.assertEqual([r['exit'] for r in rows if r['event']=='reaped'], [3])

    def test_cpu_reports_measurements_not_ratio_verdict(self):
        p, rows = self.run_work(('cpu','1','1'))
        self.assertEqual(p.returncode, 0, p.stderr)
        done = [r for r in rows if r['event']=='cpu_done']
        self.assertEqual(len(done), 1)
        self.assertGreater(done[0]['cpu'], 0)
        self.assertGreaterEqual(done[0]['wall'], 1)
        self.assertGreater(done[0]['rounds'], 0)

    def test_host_refused_before_mutation(self):
        # Actual local hostname cannot match the deliberately impossible fixture.
        p = subprocess.run(['sh',str(ROOT/'guest-rctl-matrix.sh'),
                            '/tmp/k-s1-test','5bsd-ks1-not-this-host',
                            '00000000-0000-0000-0000-000000000000'],
                           capture_output=True, text=True, timeout=10)
        self.assertEqual(p.returncode, 2)
        self.assertIn('hostname mismatch', p.stderr)

    def test_missing_identity_refused(self):
        p = subprocess.run(['sh',str(ROOT/'guest-rctl-matrix.sh')],
                           capture_output=True, text=True, timeout=10)
        self.assertEqual(p.returncode, 2)
        self.assertIn('expected hostname', p.stderr)

    def test_cleanup_failure_attempts_remaining_owned_resources(self):
        source = (ROOT/'guest-rctl-matrix.sh').read_text()
        cleanup = source[source.index('cleanup() {'):source.index('on_exit() {')]
        with tempfile.TemporaryDirectory() as d:
            pathlib.Path(d, 'results').mkdir()
            script = cleanup + """
work=$1; parent=owned; child=owned.child; rule_added=1
jail() { echo "jail $*"; [ "$2" != owned.child ]; }
rctl() { echo "rctl $*"; return 0; }
cleanup
"""
            p = subprocess.run(['sh','-c',script,'sh',d],capture_output=True,text=True)
            self.assertEqual(p.returncode, 1)
            self.assertEqual(p.stdout.splitlines(),
                             ['jail -r owned.child','rctl -r jail:owned','jail -r owned'])
            self.assertEqual(pathlib.Path(d,'results/cleanup.status').read_text(), '1\n')

    def test_exit_preserves_failure_and_marks_cleanup_error(self):
        source = (ROOT/'guest-rctl-matrix.sh').read_text()
        handler = source[source.index('on_exit() {'):source.index('trap on_exit EXIT')]
        for original, cleanup_rc, expected in [(0,1,1),(7,0,7),(0,0,0)]:
            with self.subTest(original=original, cleanup=cleanup_rc), tempfile.TemporaryDirectory() as d:
                pathlib.Path(d,'results').mkdir()
                script = handler + f"\nwork=$1; cleanup() {{ return {cleanup_rc}; }}; trap on_exit EXIT; exit {original}\n"
                p = subprocess.run(['sh','-c',script,'sh',d])
                self.assertEqual(p.returncode, expected)
                self.assertEqual(pathlib.Path(d,'results/run.status').read_text(), str(expected)+'\n')

    def test_matrix_shell_syntax(self):
        subprocess.run(['sh','-n',str(ROOT/'guest-rctl-matrix.sh')], check=True)

if __name__ == '__main__':
    unittest.main()
