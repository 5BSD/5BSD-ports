import contextlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('builder', Path(__file__).with_name('build-native-control-image.py'))
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


class ControlImageTests(unittest.TestCase):
    def run_fake(self, root, fail_install=False, changed_source=False, installed_master=None):
        ports = root / 'ports'; ports.mkdir()
        tools = ports / 'Tools/5bsd-cloud'; tools.mkdir(parents=True)
        prep = tools / 'prepare-native-control-packages.py'; prep.write_text('# fixture')
        stage = root / 'stage'; stage.mkdir()
        key = root / 'authorized-key'; key.write_text('ssh-ed25519 test\n')
        for name in ('source.json', 'base.json', 'set.json', 'selection.json'):
            (root / name).write_text('{}')
        (root / 'set.json').write_text(json.dumps({'preparer_sha256': builder.sha(prep),
            'closure_helper_sha256': builder.sha('/usr/src/tools/build/capimage/package_closure.py')}))
        work = root / 'output'
        commands = []
        def fake_copy(src, dest, *args):
            for name in ('etc/ssh', 'boot', 'rescue', 'tests'):
                (dest / name).mkdir(parents=True, exist_ok=True)
            (dest / 'etc/master.passwd').write_text('root:*:0:0::0:0:root:/root:/bin/zsh\n')
            (dest / 'rescue/rescue').write_bytes(b'rescue')
            (dest / 'boot/pmbr').write_bytes(b'boot')
            (dest / 'boot/gptboot').write_bytes(b'boot')
        def run(command, **kwargs):
            commands.append(command[0])
            if command[0] == 'pwd_mkdb':
                self.assertTrue(installed[0], 'password database must follow package installation')
                self.assertTrue(Path(command[-1]).read_text().splitlines()[0].endswith(':/bin/sh'))
            if command[0] == 'ssh-keygen':
                Path(command[-1] + '.pub').write_text('ssh-ed25519 ZmFrZQ== fixture\n')
            if command[0] in ('makefs', 'mkimg'):
                Path(command[-2] if command[0] == 'makefs' else command[-1]).write_bytes(b'image')
        installed = [False]
        def install(*args):
            if fail_install:
                raise ValueError('package install failed')
            master = work / 'root/etc/master.passwd'
            self.assertTrue(master.read_text().splitlines()[0].endswith(':/bin/zsh'))
            if installed_master is not None:
                master.write_text(installed_master)
            installed[0] = True
            return {'registered_packages': ['fixture']}
        old = Path.is_relative_to
        def relative(path, other):
            return old(path, root) if other == '/usr/obj' else old(path, other)
        argv = ['builder', '--work', str(work), '--ports', str(ports), '--source-root', str(stage),
                '--source-provenance', str(root / 'source.json'), '--base-repository-provenance', str(root / 'base.json'),
                '--package-set-result', str(root / 'set.json'), '--selection', str(root / 'selection.json'),
                '--authorized-key', str(key)]
        generated_paths = []
        def capture_mtree(*args):
            generated_paths.extend(args[5])
        with patch.object(sys, 'argv', argv), patch.object(Path, 'is_relative_to', relative), \
             patch.object(builder, 'module', return_value=SimpleNamespace(validate=None)), \
             patch.object(builder, 'verify_set', return_value=([], {'package': 'evidence'})), \
             patch.object(builder, 'verify_staged_source', side_effect=(
                 [{'stage': 'proof'}, {'stage': 'changed'}] if changed_source else
                 [{'stage': 'proof'}, {'stage': 'proof'}])), \
             patch.object(builder, 'verify_base_repository', return_value={'repository_root': '/verified'}), \
             patch.object(builder, 'read_metalog_owners', return_value=({}, {}, {}, {}, {}, {})), \
             patch.object(builder, 'copy_staged_root', side_effect=fake_copy), \
             patch.object(builder, 'apply_metalog_ownership'), \
             patch.object(builder, 'install_control_packages', side_effect=install), \
             patch.object(builder, 'copy_staged_kernel_tree', return_value={'kernel': 'verified'}), \
             patch.object(builder, 'write_root_ownership_mtree', side_effect=capture_mtree), \
             patch.object(builder.subprocess, 'run', side_effect=run), \
             contextlib.redirect_stdout(io.StringIO()):
            status = builder.main()
        return status, json.loads((work / 'result.json').read_text()), commands, generated_paths

    def test_build_protocol_and_owned_known_hosts(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            status, report, commands, generated = self.run_fake(root)
            self.assertEqual(status, 0)
            self.assertEqual(report['result'], 'BUILT_NOT_BOOTED')
            self.assertEqual(commands, ['pwd_mkdb', 'ssh-keygen', 'makefs', 'mkimg'])
            self.assertIn('[127.0.0.1]:22242 ssh-ed25519', (root / 'output/known_hosts').read_text())
            self.assertEqual(report['packages'], {'package': 'evidence'})
            self.assertTrue({'etc/rc.conf', 'etc/fstab', 'etc/resolv.conf'} <= set(generated))
            self.assertTrue((root / 'output/root/etc/master.passwd').read_text().splitlines()[0].endswith(':/bin/sh'))
            self.assertFalse((root / 'output/root/etc/master.passwd.pkgsave').exists())

    def test_install_failure_refuses_image_creation(self):
        with tempfile.TemporaryDirectory() as d:
            status, report, commands, _ = self.run_fake(Path(d), fail_install=True)
            self.assertEqual(status, 1)
            self.assertEqual(report['result'], 'FAIL')
            self.assertNotIn('makefs', commands)
            self.assertNotIn('guest_image_sha256', report)

    def test_invalid_root_account_refuses_image_creation(self):
        root_entry = 'root:*:0:0::0:0:root:/root:/bin/zsh\n'
        for contents in ('daemon:*:1:1::0:0:daemon:/nonexistent:/bin/sh\n',
                         root_entry + root_entry, 'root:bad:entry\n'):
            with self.subTest(contents=contents), tempfile.TemporaryDirectory() as d:
                status, report, commands, _ = self.run_fake(Path(d), installed_master=contents)
                self.assertEqual(status, 1)
                self.assertEqual(report['result'], 'FAIL')
                self.assertIn('root', report['error'])
                self.assertNotIn('pwd_mkdb', commands)
                self.assertNotIn('makefs', commands)
                self.assertNotIn('guest_image_sha256', report)

    def test_changed_source_fails_before_image_creation(self):
        with tempfile.TemporaryDirectory() as d:
            status, report, commands, _ = self.run_fake(Path(d), changed_source=True)
            self.assertEqual(status, 1)
            self.assertEqual(report['result'], 'FAIL')
            self.assertIn('source stage changed', report['error'])
            self.assertNotIn('makefs', commands)

    def test_unmounted_local_workdisk_refused_before_stage_or_install(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); stage = root / 'stage'; stage.mkdir()
            argv = ['builder', '--work', '/mnt/workdisk/cp-test', '--ports', str(root),
                    '--source-root', str(stage), '--source-provenance', str(root / 'p'),
                    '--base-repository-provenance', str(root / 'b'), '--package-set-result', str(root / 's'),
                    '--selection', str(root / 'selection'), '--authorized-key', str(root / 'key'), '--local-workdisk']
            with patch.object(sys, 'argv', argv), patch.object(builder.os.path, 'ismount', return_value=False), \
                    patch.object(builder, 'install_control_packages') as install, \
                    contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                builder.main()
            install.assert_not_called()


if __name__ == '__main__':
    unittest.main()
