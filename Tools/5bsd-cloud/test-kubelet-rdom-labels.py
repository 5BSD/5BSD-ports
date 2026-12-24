#!/usr/bin/env python3.12
"""Tests of the kubelet boot/runtime resource-feature check (E5-0).

The check reports and never enables.  Each case builds a private directory with
a fake `ocijail` and a fake `sysctl`, runs the real script from the port and
checks the label it prints and the report it writes.  No host state is read.
"""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[2] / 'sysutils/kubelet/files/kubelet-rdom-labels.sh'
RC = Path(__file__).resolve().parents[2] / 'sysutils/kubelet/files/kubelet.in'


def run(ocijail_lines, sysctl_value, *, ocijail_present=True, ocijail_fails=False, args=()):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        oci = tmp / 'ocijail'
        if ocijail_present:
            body = '#!/bin/sh\n'
            if ocijail_fails:
                body += 'echo "unknown subcommand" >&2\nexit 1\n'
            else:
                body += '[ "$1 $2" = "rdom check" ] || exit 2\n'
                for line in ocijail_lines:
                    body += "echo '%s'\n" % line
            oci.write_text(body)
            oci.chmod(0o755)
        sysctl = tmp / 'sysctl'
        sysctl.write_text('#!/bin/sh\n[ "$2" = kern.rdom.features ] || exit 1\n' +
                          ('exit 1\n' if sysctl_value is None else 'echo %s\n' % sysctl_value))
        sysctl.chmod(0o755)
        env = dict(os.environ, KUBELET_RDOM_OCIJAIL=str(oci), KUBELET_RDOM_SYSCTL=str(sysctl))
        p = subprocess.run(['/bin/sh', str(SCRIPT), *args], env=env, capture_output=True, text=True)
        return p.returncode, p.stdout.strip(), p.stderr


def check(kernel, enforce, client='resources,rdom-sweep,readback,stop_requested'):
    return ['kernel_features=%s' % kernel, 'needs=0', 'enforce=%s' % enforce,
            'client=%s' % client, 'ok=1']


class KubeletRdomLabels(unittest.TestCase):
    def test_nothing_enforced_advertises_nothing(self):
        # E5-0: the runtime has the client and enforces nothing.
        rc, out, err = run(check(1, 'none'), 1)
        self.assertEqual((rc, out), (0, ''))
        self.assertIn('enforces no resource control yet', err)

    def test_missing_runtime(self):
        rc, out, err = run([], 1, ocijail_present=False)
        self.assertEqual((rc, out), (0, ''))
        self.assertIn('no runtime', err)

    def test_old_runtime_without_the_client(self):
        rc, out, err = run([], 1, ocijail_fails=True)
        self.assertEqual((rc, out), (0, ''))
        self.assertIn('old ocijail', err)

    def test_kernel_without_rdom(self):
        rc, out, err = run(check('none', 'none'), None)
        self.assertEqual((rc, out), (0, ''))
        self.assertIn('no resource domains', err)

    def test_runtime_and_sysctl_disagree(self):
        # A runtime that reports a different kernel than the running one is not
        # trusted: nothing is advertised.
        rc, out, err = run(check(5, 'cpu.quota'), 1)
        self.assertEqual((rc, out), (0, ''))
        self.assertIn('mismatch', err)
        rc, out, err = run(check(1, 'cpu.quota'), None)
        self.assertEqual((rc, out), (0, ''))
        self.assertIn('mismatch', err)

    def test_quota_enforced_on_a_kernel_with_the_bit(self):
        rc, out, err = run(check(1, 'cpu.quota'), 1)
        self.assertEqual(rc, 0)
        self.assertEqual(out, '--node-labels=5bsd.io/cpu-quota=enforced,5bsd.io/cpu-weight=none')
        self.assertIn('advertising', err)

    def test_memory_withheld_without_its_bit(self):
        rc, out, err = run(check(1, 'cpu.quota,memory.limit'), 1)
        self.assertEqual(out, '--node-labels=5bsd.io/cpu-quota=enforced,5bsd.io/cpu-weight=none')
        self.assertIn('withheld: memory.limit needs kernel bit 4', err)

    def test_every_label_with_every_bit(self):
        rc, out, err = run(check(5, 'cpu.quota,memory.limit'), 5)
        self.assertEqual(out, '--node-labels=5bsd.io/cpu-quota=enforced,'
                              '5bsd.io/memory-limit=enforced-swap-backed,5bsd.io/cpu-weight=none')

    def test_label_withheld_when_the_bit_is_missing(self):
        rc, out, err = run(check(0, 'cpu.quota'), 0)
        self.assertEqual(out, '')
        self.assertIn('withheld: cpu.quota needs kernel bit 1', err)

    def test_unknown_control_is_never_advertised(self):
        rc, out, err = run(check(1, 'pids.max'), 1)
        self.assertEqual(out, '')
        self.assertIn('unknown enforced control pids.max', err)

    def test_weight_label_only_with_the_quota(self):
        rc, out, err = run(check(4, 'memory.limit'), 4)
        self.assertEqual(out, '--node-labels=5bsd.io/memory-limit=enforced-swap-backed')

    # ---- E5-2: nested quotas ------------------------------------------------

    def test_nested_label_needs_both_kernel_bits(self):
        rc, out, err = run(check(9, 'cpu.quota,cpu.nested'), 9)
        self.assertEqual(out, '--node-labels=5bsd.io/cpu-quota=enforced,'
                              '5bsd.io/cpu-quota-nested=enforced,5bsd.io/cpu-weight=none')

    def test_nested_label_withheld_on_a_one_level_kernel(self):
        # The runtime says it nests; the kernel has the bandwidth bit only.
        rc, out, err = run(check(1, 'cpu.quota,cpu.nested'), 1)
        self.assertEqual(out, '--node-labels=5bsd.io/cpu-quota=enforced,5bsd.io/cpu-weight=none')
        self.assertIn('withheld: cpu.nested needs kernel bit 9, kernel has 1', err)

    def test_nested_bit_alone_advertises_nothing(self):
        rc, out, err = run(check(8, 'cpu.nested'), 8)
        self.assertEqual(out, '')
        self.assertIn('withheld: cpu.nested needs kernel bit 9, kernel has 8', err)

    def test_pod_quota_mode_prints_one_only_for_a_nesting_node(self):
        for kernel, enforce, want in [
            (9, 'cpu.quota,cpu.nested', '1'),
            (13, 'cpu.quota,cpu.nested,memory.limit', '1'),
            (1, 'cpu.quota,cpu.nested', '0'),
            (9, 'cpu.quota', '0'),
            (8, 'cpu.nested', '0'),
            (0, 'none', '0'),
        ]:
            rc, out, err = run(check(kernel, enforce), kernel, args=('--pod-quota',))
            self.assertEqual((rc, out), (0, want), (kernel, enforce))

    def test_pod_quota_mode_is_zero_when_nothing_can_be_checked(self):
        self.assertEqual(run([], 9, ocijail_present=False, args=('--pod-quota',))[:2], (0, '0'))
        self.assertEqual(run([], 9, ocijail_fails=True, args=('--pod-quota',))[:2], (0, '0'))
        # runtime and sysctl disagree: not trusted
        self.assertEqual(run(check(9, 'cpu.quota,cpu.nested'), 1, args=('--pod-quota',))[:2], (0, '0'))
        self.assertEqual(run(check('none', 'none'), None, args=('--pod-quota',))[:2], (0, '0'))

    def test_rc_script_passes_the_pod_quota_gate_to_the_kubelet(self):
        text = RC.read_text()
        self.assertIn('kubelet-rdom-labels --pod-quota 2>>"${kubelet_log}") || kubelet_pod_cpu_quota=0', text)
        # Always set explicitly (never inherited): the kubelet reads exactly "1".
        self.assertIn('/usr/bin/env KUBELET_FREEBSD_POD_CPU_QUOTA=${kubelet_pod_cpu_quota} '
                      'KUBELET_FREEBSD_POD_MEMORY_LIMIT=${kubelet_pod_memory_limit} ${kubelet_exec}', text)
        self.assertIn('kubelet_pod_cpu_quota=0', text)

    # E5-3 (K12): the pod memory limit is sent only from a node that enforces
    # memory limits.  Red before the E5-3 review 1 fix: no such mode existed.
    def test_pod_memory_mode_prints_one_only_with_the_memory_bit(self):
        for kernel, enforce, want in [
            (4, 'memory.limit', '1'),
            (13, 'cpu.quota,cpu.nested,memory.limit', '1'),
            (9, 'cpu.quota,cpu.nested', '0'),
            (0, 'memory.limit', '0'),
            (1, 'cpu.quota', '0'),
        ]:
            rc, out, err = run(check(kernel, enforce), kernel, args=('--pod-memory',))
            self.assertEqual((rc, out), (0, want), (kernel, enforce))
        self.assertEqual(run([], 4, ocijail_present=False, args=('--pod-memory',))[:2], (0, '0'))
        self.assertEqual(run(check(4, 'memory.limit'), 0, args=('--pod-memory',))[:2], (0, '0'))

    def test_rc_script_passes_the_pod_memory_gate_to_the_kubelet(self):
        text = RC.read_text()
        self.assertIn('kubelet-rdom-labels --pod-memory 2>>"${kubelet_log}") || kubelet_pod_memory_limit=0', text)
        self.assertIn('kubelet_pod_memory_limit=0', text)


    def test_rc_script_command_line_is_unchanged_without_labels(self):
        text = RC.read_text()
        # The check is added to the argument list and nothing else in the command
        # line moved: the empty result leaves the kubelet invocation as before.
        self.assertIn('kubelet_args="${KUBELET_KUBEADM_ARGS} ${kubelet_flags} ${kubelet_rdom_args}"', text)
        self.assertIn('--config=${kubelet_config} --kubeconfig=', text)
        self.assertIn('kubelet-rdom-labels 2>>"${kubelet_log}") || kubelet_rdom_args=""', text)
        self.assertEqual(subprocess.run(['/bin/sh', '-n', str(RC)]).returncode, 0)
        self.assertEqual(subprocess.run(['/bin/sh', '-n', str(SCRIPT)]).returncode, 0)


if __name__ == '__main__':
    unittest.main()
