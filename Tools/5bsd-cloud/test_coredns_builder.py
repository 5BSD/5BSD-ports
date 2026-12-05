import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('builder', HERE / 'build-coredns-package.py')
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


class BuilderTests(unittest.TestCase):
    def test_plugins_require_exact_bare_names(self):
        builder.verify_plugins('cache\nforward\nhealth\nkubernetes\nready\n')
        with self.assertRaisesRegex(ValueError, 'missing compiled plugin: kubernetes'):
            builder.verify_plugins('cache\nforward\nhealth\ndns.kubernetes\nready\n')
        with self.assertRaisesRegex(ValueError, 'missing compiled plugin: ready'):
            builder.verify_plugins('cache\nforward\nhealth\nkubernetes\n')

    def test_requires_passed_case_for_each_selected_plugin(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / 'tests'
            packages = ['github.com/coredns/coredns/' + p[2:] for p in builder.TEST_PACKAGES]
            rows = []
            for package in packages:
                rows += [{'Action': 'pass', 'Package': package, 'Test': 'TestExample'}, {'Action': 'pass', 'Package': package}]
            log.write_text('\n'.join(json.dumps(x) for x in rows))
            self.assertEqual(builder.verify_tests(log), sorted(packages))
            log.write_text('\n'.join(json.dumps(x) for x in rows[2:]))
            with self.assertRaisesRegex(ValueError, 'incomplete'): builder.verify_tests(log)
            rows.append({'Action': 'fail', 'Package': packages[0], 'Test': 'TestBroken'})
            log.write_text('\n'.join(json.dumps(x) for x in rows))
            with self.assertRaisesRegex(ValueError, 'failures'): builder.verify_tests(log)

    def test_rejects_changed_and_escaping_cache_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); file = root / 'file'; file.write_text('data')
            receipt = {'scope': 'offline full proxy cache input snapshot; not build qualification', 'modules': [None] * 359, 'files': {'file': {'size': 4, 'sha256': builder.sha(file)}}}
            historical = root / 'pkg/mod/cache/download/github.com/golang-jwt/jwt/v4/@v/v4.5.0.mod'; historical.parent.mkdir(parents=True); historical.write_text('meta')
            receipt['files'][str(historical.relative_to(root))] = {'size': 4, 'sha256': builder.sha(historical)}
            builder.verify_cache(root, receipt)
            file.write_text('bad!')
            with self.assertRaisesRegex(ValueError, 'changed'): builder.verify_cache(root, receipt)
            receipt['files'] = {'../escape': {'size': 0, 'sha256': '0' * 64}}
            with self.assertRaises((FileNotFoundError, ValueError)): builder.verify_cache(root, receipt)

    def test_private_cache_is_independent_and_pinned(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); source = root / 'source'; source.mkdir()
            item = source / 'module.zip'; item.write_bytes(b'content')
            historical = source / 'pkg/mod/cache/download/github.com/golang-jwt/jwt/v4/@v/v4.5.0.mod'; historical.parent.mkdir(parents=True); historical.write_text('meta')
            receipt = {'scope': 'offline full proxy cache input snapshot; not build qualification', 'modules': [None] * 359, 'files': {'module.zip': {'size': 7, 'sha256': builder.sha(item)}, str(historical.relative_to(source)): {'size': 4, 'sha256': builder.sha(historical)}}}
            private = root / 'private'
            builder.copy_pinned_cache(source, private, receipt)
            item.write_bytes(b'changed')
            builder.verify_cache(private, receipt)
            with self.assertRaisesRegex(ValueError, 'changed'): builder.verify_cache(source, receipt)


if __name__ == '__main__': unittest.main()
