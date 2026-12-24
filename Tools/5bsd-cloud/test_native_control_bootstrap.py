import importlib.util
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('bootstrap', Path(__file__).with_name('bootstrap-native-control-image.py'))
bootstrap = importlib.util.module_from_spec(spec); spec.loader.exec_module(bootstrap)


class BootstrapTests(unittest.TestCase):
    def test_exact_module_set_and_tampering(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); local = root / 'local'; canonical = root / 'canonical'
            local.mkdir(); canonical.mkdir()
            for name in bootstrap.FILES:
                (local / name).write_text(name); (canonical / name).write_text(name)
            bootstrap.check_modules(local, canonical)
            (local / bootstrap.FILES[2]).write_text('changed')
            with self.assertRaises(ValueError): bootstrap.check_modules(local, canonical)
            (local / bootstrap.FILES[2]).unlink()
            (local / bootstrap.FILES[2]).symlink_to(canonical / bootstrap.FILES[2])
            with self.assertRaises(ValueError): bootstrap.check_modules(local, canonical)
            (local / bootstrap.FILES[2]).unlink()
            (local / bootstrap.FILES[2]).write_text(bootstrap.FILES[2])
            (canonical / bootstrap.FILES[0]).write_text('changed canonical')
            with self.assertRaises(ValueError): bootstrap.check_modules(local, canonical)
            (canonical / bootstrap.FILES[0]).unlink()
            with self.assertRaises(ValueError): bootstrap.check_modules(local, canonical)


class CanonicalRootTests(unittest.TestCase):
    """The trust root is the committed tree the bootstrap runs from."""

    def tree(self, td):
        objroot = Path(td) / 'obj'
        tools = objroot / 'ports' / 'Tools' / '5bsd-cloud'
        tools.mkdir(parents=True)
        script = tools / 'bootstrap-native-control-image.py'
        script.write_text('bootstrap\n')
        for name in bootstrap.FILES:
            (tools / name).write_text(name + '\n')
        git = ['git', '-C', str(objroot / 'ports')]
        subprocess.run([*git, 'init', '-q'], check=True)
        subprocess.run([*git, 'add', '-A'], check=True)
        subprocess.run([*git, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'tree'], check=True)
        return objroot, tools, script

    def test_committed_tree_accepted(self):
        with tempfile.TemporaryDirectory() as td:
            objroot, tools, script = self.tree(td)
            self.assertEqual(bootstrap.canonical_root(script, objroot), tools)

    def test_copy_outside_object_root_refused(self):
        with tempfile.TemporaryDirectory() as td:
            objroot, tools, script = self.tree(td)
            outside = Path(td) / 'copy'
            shutil.copytree(tools, outside)
            with self.assertRaisesRegex(ValueError, 'ports tree under'):
                bootstrap.canonical_root(outside / script.name, objroot)

    def test_symlinked_invocation_refused(self):
        with tempfile.TemporaryDirectory() as td:
            objroot, tools, script = self.tree(td)
            link = objroot / 'link'
            link.symlink_to(tools, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, 'symlink'):
                bootstrap.canonical_root(link / script.name, objroot)

    def test_modified_or_untracked_module_refused(self):
        with tempfile.TemporaryDirectory() as td:
            objroot, tools, script = self.tree(td)
            (tools / bootstrap.FILES[3]).write_text('local edit\n')
            with self.assertRaisesRegex(ValueError, 'differ from the committed'):
                bootstrap.canonical_root(script, objroot)
        with tempfile.TemporaryDirectory() as td:
            objroot, tools, script = self.tree(td)
            subprocess.run(['git', '-C', str(tools), 'rm', '-q', '--cached', bootstrap.FILES[0]], check=True)
            with self.assertRaisesRegex(ValueError, 'tracked'):
                bootstrap.canonical_root(script, objroot)

    def test_untracked_tree_refused(self):
        with tempfile.TemporaryDirectory() as td:
            objroot = Path(td) / 'obj'
            tools = objroot / 'plain'
            tools.mkdir(parents=True)
            script = tools / 'bootstrap-native-control-image.py'
            script.write_text('bootstrap\n')
            with self.assertRaisesRegex(ValueError, 'tracked'):
                bootstrap.canonical_root(script, objroot)


if __name__ == '__main__':
    unittest.main()
