import copy
import contextlib
import hashlib
import importlib.util
import io
import json
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('preparer', Path(__file__).with_name('prepare-native-control-packages.py'))
preparer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(preparer)
spec = importlib.util.spec_from_file_location('closure', '/usr/src/tools/build/capimage/package_closure.py')
closure = importlib.util.module_from_spec(spec)
spec.loader.exec_module(closure)


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.items, self.manifests = [], {}
        for name, origin in preparer.REQUIRED.items():
            path = self.root / (name + '.pkg')
            path.write_bytes(name.encode())
            self.items.append({'name': name, 'origin': origin, 'version': '1',
                               'binding': 'CURRENT_PORT_BUILD_VERIFIED',
                               'archive': str(path), 'sha256': hashlib.sha256(name.encode()).hexdigest(),
                               'build_report': '/usr/obj/build.json'})
            self.manifests[name] = {'name': name, 'origin': origin, 'version': '1',
                                    'abi': 'FreeBSD:16:amd64', 'prefix': '/usr/local'}

    def validate(self, items):
        original = Path.is_relative_to
        def relative(path, other):
            return original(path, self.root) if other == '/usr/obj' else original(path, other)
        with patch.object(Path, 'is_relative_to', relative), \
                patch.object(preparer, 'manifest', side_effect=lambda p: self.manifests[p.stem]), \
                patch.object(preparer, 'check_required_ports', return_value={}), \
                patch.object(preparer, 'verify_native_control_plane_builds', return_value={'cp': 'pass'}), \
                patch.object(preparer, 'verify_port_package_build', return_value={'client': 'pass'}):
            return preparer.validate(items, self.root, 'FreeBSD:16:amd64', closure)

    def test_selection_and_dependency_order(self):
        self.manifests['kubectl']['deps'] = {'kubeadm': {'origin': 'sysutils/kubeadm', 'version': '1'}}
        _, _, order, evidence, _ = self.validate(self.items)
        self.assertLess(order.index('kubeadm'), order.index('kubectl'))
        self.assertIn('kubectl', evidence)

    def test_reject_missing_duplicate_wrong_binding_and_digest(self):
        weak = copy.deepcopy(self.items); weak[0]['binding'] = 'HASH_PINNED_EXISTING_ARCHIVE'
        wrong = copy.deepcopy(self.items); wrong[0]['sha256'] = '0' * 64
        for items in (self.items[:-1], self.items + self.items[:1], weak, wrong):
            with self.subTest(items=items), self.assertRaises(ValueError):
                self.validate(items)

    def test_reject_manifest_mismatch_missing_dependency_and_cycle(self):
        self.manifests['kubectl']['abi'] = 'FreeBSD:15:amd64'
        with self.assertRaises(ValueError):
            self.validate(self.items)

    def test_full_preparation_outputs_hash_checked_archive_and_receipt(self):
        selection = self.root / 'selection.json'
        selection.write_text(json.dumps(self.items))
        work = self.root / 'work'
        original = Path.is_relative_to
        def relative(path, other):
            return original(path, self.root) if other == '/usr/obj' else original(path, other)
        argv = ['preparer', '--ports', str(self.root), '--selection', str(selection),
                '--work', str(work), '--expected-abi', 'FreeBSD:16:amd64']
        with patch.object(sys, 'argv', argv), patch.object(Path, 'is_relative_to', relative), \
                patch.object(preparer, 'manifest', side_effect=lambda p: self.manifests[p.stem]), \
                patch.object(preparer, 'check_required_ports', return_value={}), \
                patch.object(preparer, 'verify_native_control_plane_builds', return_value={}), \
                patch.object(preparer, 'verify_port_package_build', return_value={}), \
                contextlib.redirect_stdout(io.StringIO()):
            preparer.main()
        report = json.loads((work / 'result.json').read_text())
        self.assertEqual(report['result'], 'OFFLINE_CONTROL_PACKAGE_SET_PREPARED')
        self.assertEqual(report['payload_sha256'], preparer.sha(work / 'payload.tar'))
        self.assertIn('no solver', report['scope'])
        with tarfile.open(work / 'payload.tar') as tar:
            for record in report['packages']:
                data = tar.extractfile('5bsd-control-packages/' + record['file']).read()
                self.assertEqual(hashlib.sha256(data).hexdigest(), record['sha256'])
        self.manifests['kubectl']['abi'] = 'FreeBSD:16:amd64'
        self.manifests['kubectl']['deps'] = {'absent': {'origin': 'x/y', 'version': '1'}}
        with self.assertRaises(ValueError):
            self.validate(self.items)
        self.manifests['kubectl']['deps'] = {'kubeadm': {'origin': 'sysutils/kubeadm', 'version': '1'}}
        self.manifests['kubeadm']['deps'] = {'kubectl': {'origin': 'sysutils/kubectl', 'version': '1'}}
        with self.assertRaisesRegex(ValueError, 'cyclic'):
            self.validate(self.items)


if __name__ == '__main__':
    unittest.main()
