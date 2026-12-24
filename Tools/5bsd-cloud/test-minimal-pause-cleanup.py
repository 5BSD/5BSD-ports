#!/usr/bin/env python3.12
"""Exercise cleanup ownership and timeout evidence without a guest."""
import ast
import copy
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from lab_evidence import owned_sandbox_ids, storage_workers

SOURCE = Path(__file__).with_name('check-minimal-pause.py')


def helper(name, namespace):
    tree = ast.parse(SOURCE.read_text())
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(SOURCE), 'exec'), namespace)
    return namespace[name]


class CleanupTest(unittest.TestCase):
    def setUp(self):
        self.metadata = dict(uid='owned-uid', name='test-pod', namespace='pause-test')
        self.requested = {'owned-uid': self.metadata}
        self.pod = dict(id='a' * 64, metadata=copy.copy(self.metadata))

    def test_foreign_pods_are_never_selected(self):
        foreign = dict(id='b' * 64, metadata=dict(self.metadata, uid='foreign'))
        self.assertEqual(owned_sandbox_ids([foreign, self.pod], self.requested), ['a' * 64])

    def test_owned_metadata_mismatch_rejects_whole_selection(self):
        for key in ('name', 'namespace'):
            bad = copy.deepcopy(self.pod)
            bad['metadata'][key] = 'different'
            with self.subTest(key=key), self.assertRaises(ValueError):
                owned_sandbox_ids([self.pod, bad], self.requested)

    def test_invalid_owned_ids_are_rejected(self):
        for value in ('', 'a' * 63, 'A' * 64, 'a' * 64 + '\n', '../other', None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                owned_sandbox_ids([dict(self.pod, id=value)], self.requested)

    def test_duplicate_inventory_is_deduplicated(self):
        self.assertEqual(owned_sandbox_ids([self.pod, self.pod], self.requested), ['a' * 64])

    def test_timeout_retains_partial_output_and_journal(self):
        def invoke(*args, **kwargs):
            raise subprocess.TimeoutExpired(args, 180, output=b'created\xff', stderr=b'timeout')
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            report, saves = {}, []
            function = helper('shell', dict(work=work, ssh=['ssh'], report=report,
                save=lambda: saves.append(copy.deepcopy(report)),
                subprocess=SimpleNamespace(run=invoke, TimeoutExpired=subprocess.TimeoutExpired)))
            with self.assertRaises(subprocess.TimeoutExpired):
                function('command', 'creation')
            self.assertEqual((work/'creation.stdout').read_text(), 'created\ufffd')
            self.assertEqual((work/'creation.stderr').read_text(), 'timeout')
            self.assertEqual(saves, [{'command_timeouts': [{'label': 'creation', 'seconds': 180}]}])

    def test_idle_check_rejects_each_kind_of_remaining_work(self):
        for remaining in (None, 'pods', 'containers', 'jails', 'processes'):
            with self.subTest(remaining=remaining):
                report, saves = {}, []
                def invoke(args, label):
                    kind = label.removeprefix('final-')
                    if kind == 'processes':
                        return '1 0 init\n2 1 storage-untar / /proc/self/fd/4\n' if remaining == kind else '1 0 init\n'
                    return 'leftover\n' if remaining == kind else ''
                function = helper('assert_idle', dict(run=invoke, cri=['crictl'],
                    storage_workers=storage_workers, report=report,
                    save=lambda: saves.append(copy.deepcopy(report))))
                if remaining is None:
                    function('final')
                else:
                    with self.assertRaisesRegex(RuntimeError, 'runtime is not idle'):
                        function('final')
                self.assertEqual(len(saves), 1)
                self.assertIn('final', report)


if __name__ == '__main__':
    unittest.main()
