"""File-scoped CRI-O build steps fail on a missing file instead of skipping.

Issue 2026-12-16-crio-builder-file-scoped-steps-skip-silently-on-missing-anchor.
"""
import ast
import importlib.util
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('builder', HERE / 'build-crio-package.py')
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


def module_tree(root):
    source = root / 'cri-o-1.36.0'
    (source / 'go.mod').parent.mkdir(parents=True)
    (source / 'go.mod').write_text('module github.com/cri-o/cri-o\n')
    for step in builder.FILE_SCOPED_STEPS:
        for name in step['files']:
            path = source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('package fixture\n')
    return source


class FileScopedSteps(unittest.TestCase):
    def test_all_present(self):
        with tempfile.TemporaryDirectory() as d:
            source = module_tree(Path(d))
            self.assertEqual(builder.module_root(Path(d)), source)
            steps = builder.file_scoped_steps(source)
            self.assertEqual([s['key'] for s in steps],
                             ['resource_validation', 'resource_identity_validation',
                              'resource_persistence_validation', 'resource_ordering_validation',
                              'resource_snapshot_validation'])

    def test_each_missing_file_fails(self):
        names = [(s['key'], n) for s in builder.FILE_SCOPED_STEPS for n in s['files']]
        self.assertGreaterEqual(len(names), 12)
        for key, name in names:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as d:
                source = module_tree(Path(d))
                (source / name).unlink()
                with self.assertRaisesRegex(ValueError, key + ': missing ' + name):
                    builder.file_scoped_steps(source)

    def test_symlink_or_directory_is_not_a_file(self):
        with tempfile.TemporaryDirectory() as d:
            source = module_tree(Path(d))
            name = builder.FILE_SCOPED_STEPS[0]['files'][0]
            target = source / name
            target.unlink()
            target.symlink_to(source / 'go.mod')
            with self.assertRaisesRegex(ValueError, 'missing'):
                builder.file_scoped_steps(source)
            target.unlink()
            target.mkdir()
            with self.assertRaisesRegex(ValueError, 'missing'):
                builder.file_scoped_steps(source)

    def test_module_root_must_be_unique(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaisesRegex(ValueError, 'exactly one'):
                builder.module_root(Path(d))
            module_tree(Path(d))
            (Path(d) / 'cri-o-other').mkdir()
            (Path(d) / 'cri-o-other/go.mod').write_text('module other\n')
            with self.assertRaisesRegex(ValueError, 'exactly one'):
                builder.module_root(Path(d))

    def test_no_optional_glob_steps_remain(self):
        # next(<glob>, None) followed by `if x is not None` was the silent
        # skip. Any such default-None next() in the builder reintroduces it.
        tree = ast.parse((HERE / 'build-crio-package.py').read_text())
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id == 'next' and len(node.args) == 2):
                self.fail('optional next() at line %d' % node.lineno)


if __name__ == '__main__':
    unittest.main()
