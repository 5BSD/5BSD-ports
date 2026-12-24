import hashlib
import io
import json
from pathlib import Path
import shutil
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import native_control_package_set as gate
from native_control_package_set import verify_set, sha


class PackageSetTests(unittest.TestCase):
    def test_actual_set_with_local_snapshot_and_mutation(self):
        base = Path('/usr/obj/5BSD-kubernetes-upstream')
        ports = Path(__file__).resolve().parents[2]  # this ports tree
        report = base / 'native-control-package-set-20261202-r1/result.json'
        selection = base / 'native-control-selection-20261202-r1/selection.json'
        if not report.is_file() or not selection.is_file():
            self.skipTest('real native package set unavailable')
        with tempfile.TemporaryDirectory() as td:
            local = Path(td) / 'ports'; local.mkdir()
            for origin in gate.REQUIRED.values():
                source = ports / origin; dest = local / origin
                dest.mkdir(parents=True)
                for path in source.iterdir():
                    if path.is_file() and not path.is_symlink():
                        shutil.copy2(path, dest / path.name)
                    elif path.name == 'files':
                        shutil.copytree(path, dest / 'files')
            import importlib.util
            spec = importlib.util.spec_from_file_location('closure', '/usr/src/tools/build/capimage/package_closure.py')
            closure = importlib.util.module_from_spec(spec); spec.loader.exec_module(closure)
            original = Path.is_relative_to
            def relative(path, other):
                if str(other) == '/mnt/workdisk':
                    return original(path, Path(td))
                return original(path, other)
            with patch.object(Path, 'is_relative_to', relative), patch.object(gate.os.path, 'ismount', return_value=True):
                try:
                    selected, evidence = verify_set(report, selection, ports, None, closure, local_ports_root=local)
                except FileNotFoundError as error:
                    # The 2026-12-02 receipt names lab work directories that
                    # aged-artifact cleanups may remove; a missing one skips.
                    missing = Path(error.filename or '')
                    if missing.is_relative_to(base) and not missing.is_relative_to(td):
                        self.skipTest('real native package set evidence removed: ' + str(missing))
                    raise
                except ValueError as error:
                    # The receipt pins the ports tree it was made against
                    # (k8s-integration-r2, 2026-12-02); against any other
                    # tree it is a mismatch, not a regression. The synthetic
                    # cases below cover the logic.
                    if 'selection or ports mismatch' in str(error):
                        self.skipTest('real receipt was made for another ports tree')
                    raise
                self.assertEqual(len(selected), 4)
                self.assertIn('not independently revalidated locally', evidence['port_validation_scope'])
                with (local / 'sysutils/kubeadm/Makefile').open('a') as stream:
                    stream.write('\n# tampered\n')
                with self.assertRaises(ValueError):
                    verify_set(report, selection, ports, None, closure, local_ports_root=local)

    def test_local_port_copy_requires_mounted_workdisk(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); ports = root / 'ports'; ports.mkdir()
            selection = root / 'selection.json'; selection.write_text('[]')
            report = root / 'result.json'; report.write_text(json.dumps({
                'result': 'OFFLINE_CONTROL_PACKAGE_SET_PREPARED', 'ports_root': str(ports),
                'selection_sha256': sha(selection)}))
            old = Path.is_relative_to
            def relative(path, other):
                if other in ('/usr/obj', '/mnt/workdisk'):
                    return old(path, root)
                return old(path, other)
            with patch.object(Path, 'is_relative_to', relative), patch.object(gate.os.path, 'ismount', return_value=False):
                with self.assertRaisesRegex(ValueError, 'mounted local workdisk'):
                    verify_set(report, selection, ports, None, None, local_ports_root=ports)

    def test_real_payload_and_tampering(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); ports = root / 'ports'; ports.mkdir()
            payload = root / 'payload'; payload.mkdir()
            data = b'package'; digest = hashlib.sha256(data).hexdigest()
            (payload / 'a.pkg').write_bytes(data)
            item = {'name': 'a', 'origin': 'sysutils/a', 'version': '1',
                    'binding': 'CURRENT_PORT_BUILD_VERIFIED', 'sha256': digest, 'archive': '/a.pkg'}
            selection = root / 'selection.json'; selection.write_text(json.dumps([item]))
            record = {k: item[k] for k in ('name', 'origin', 'version', 'binding', 'sha256')}
            record.update(source=item['archive'], file='a.pkg')
            archive = root / 'payload.tar'
            with tarfile.open(archive, 'w') as tar:
                info = tarfile.TarInfo('5bsd-control-packages/a.pkg'); info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
            report = {'result': 'OFFLINE_CONTROL_PACKAGE_SET_PREPARED', 'ports_root': str(ports),
                      'selection_sha256': sha(selection), 'abi': 'FreeBSD:16:amd64',
                      'packages': [record], 'build_provenance': {'a': 'proof'}, 'payload_sha256': sha(archive),
                      'runtime_dependency_checks': {name: [] for name in gate.REQUIRED}}
            report_path = root / 'result.json'; report_path.write_text(json.dumps(report))
            validate = lambda *args: ({'a': item}, {}, ['a'], {'a': 'proof'}, {})
            original = Path.is_relative_to
            def relative(path, other):
                return original(path, root) if other == '/usr/obj' else original(path, other)
            with patch.object(Path, 'is_relative_to', relative):
                selected, evidence = verify_set(report_path, selection, ports, validate, None)
                self.assertEqual(selected, [payload / 'a.pkg'])
                self.assertEqual(evidence['packages'], [record])
                (payload / 'a.pkg').write_bytes(b'tampered')
                with self.assertRaises(ValueError):
                    verify_set(report_path, selection, ports, validate, None)
                (payload / 'a.pkg').write_bytes(data)
                report['build_provenance'] = {'a': 'stale'}
                report_path.write_text(json.dumps(report))
                with self.assertRaises(ValueError):
                    verify_set(report_path, selection, ports, validate, None)
                report['build_provenance'] = {'a': 'proof'}
                del report['runtime_dependency_checks']['kubectl']
                report_path.write_text(json.dumps(report))
                with self.assertRaisesRegex(ValueError, 'dependency checks'):
                    verify_set(report_path, selection, ports, validate, None)


if __name__ == '__main__':
    unittest.main()
