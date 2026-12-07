import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
spec = importlib.util.spec_from_file_location('builder', Path(__file__).with_name('build-ocijail-package.py'))
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)

class Gates(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.tools = root / 'tools'
        self.tools.mkdir()
        self.work = root / 'work'
        self.work.mkdir()
        for name in b.USER_GATE_FILES:
            (self.tools / name).write_text(name)
        self.pins = b.snapshot_user_gates(self.tools, self.work)

    def test_snapshot_and_exact_pin_set(self):
        b.verify_user_gates(self.tools, self.work / 'user-gates', self.pins)
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            b.verify_user_gates(self.tools, self.work / 'user-gates', {})

    def test_original_drift_fails(self):
        (self.tools / b.USER_GATE_FILES[0]).write_text('changed')
        with self.assertRaisesRegex(ValueError, 'user gate input changed'):
            b.verify_user_gates(self.tools, self.work / 'user-gates', self.pins)

    def test_snapshot_drift_fails(self):
        (self.work / 'user-gates' / b.USER_GATE_FILES[-1]).write_text('changed')
        with self.assertRaisesRegex(ValueError, 'user gate input changed'):
            b.verify_user_gates(self.tools, self.work / 'user-gates', self.pins)

    def test_process_source_drift_fails(self):
        source = self.work / 'source'
        (source / 'ocijail').mkdir(parents=True)
        process = source / 'ocijail/process.cpp'
        process.write_text('original')
        pin = b.sha(process)
        b.verify_process_source(source, pin)
        process.write_text('changed')
        with self.assertRaisesRegex(ValueError, 'tested process source changed'):
            b.verify_process_source(source, pin)

class Headers(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.roots = [Path(self.tmp.name) / name for name in ('source', 'json', 'cli')]
        for root in self.roots:
            root.mkdir()
            (root / 'dependency.hpp').write_text('original')
        self.pins = b.source_header_pins(*self.roots)

    def test_modified_removed_and_added_headers_fail(self):
        for root in self.roots:
            path = root / 'dependency.hpp'
            path.write_text('changed')
            with self.assertRaisesRegex(ValueError, 'header inputs changed'):
                b.verify_source_headers(*self.roots, self.pins)
            path.write_text('original')
            path.unlink()
            with self.assertRaises(ValueError):
                b.verify_source_headers(*self.roots, self.pins)
            path.write_text('original')
            added = root / 'new.hpp'
            added.write_text('new')
            with self.assertRaisesRegex(ValueError, 'header inputs changed'):
                b.verify_source_headers(*self.roots, self.pins)
            added.unlink()
        b.verify_source_headers(*self.roots, self.pins)

    def test_symlink_fails(self):
        (self.roots[0] / 'link.hpp').symlink_to(self.roots[0] / 'dependency.hpp')
        with self.assertRaisesRegex(ValueError, 'symlink in header tree'):
            b.verify_source_headers(*self.roots, self.pins)

if __name__ == '__main__':
    unittest.main()
