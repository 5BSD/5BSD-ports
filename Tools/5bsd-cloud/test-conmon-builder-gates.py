import importlib.util
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
spec = importlib.util.spec_from_file_location('builder', Path(__file__).with_name('build-conmon-package.py'))
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)

class Gates(unittest.TestCase):
 def setUp(self):
  self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
  self.tools = self.root / 'tools'; self.tools.mkdir()
  self.copy = self.root / 'snapshot'; self.copy.mkdir()
  for name in b.GATE_FILES:
   p = self.tools / name; p.write_text(name); p.chmod(0o755)
   shutil.copy2(p, self.copy / name)
  self.pins = b.gate_pins(self.tools)
  self.src = self.root / 'source'; (self.src / 'src').mkdir(parents=True)
  for name in ('ctr_exit.c', 'pid_map.h', 'other.c'):
   (self.src / 'src' / name).write_text(name)
 def tearDown(self): self.tmp.cleanup()
 def test_pass(self): b.verify_gates(self.tools, self.copy, self.pins)
 def test_source_fixture_drift(self):
  (self.tools / b.GATE_FILES[0]).write_text('changed')
  with self.assertRaises(ValueError): b.verify_gates(self.tools, self.copy, self.pins)
 def test_snapshot_mode_drift(self):
  (self.copy / b.GATE_FILES[-1]).chmod(0o644)
  with self.assertRaises(ValueError): b.verify_gates(self.tools, self.copy, self.pins)
 def test_missing_pin(self):
  with self.assertRaises(ValueError): b.verify_gates(self.tools, self.copy, {})
 def test_source_drift_and_new_source(self):
  old = b.source_pins(self.src)
  (self.src / 'src' / 'other.c').write_text('changed')
  self.assertNotEqual(old, b.source_pins(self.src))
  (self.src / 'src' / 'extra.h').write_text('new')
  self.assertIn('src/extra.h', b.source_pins(self.src))
 def test_source_symlink_refused(self):
  (self.src / 'src' / 'evil.c').symlink_to(self.src / 'src' / 'other.c')
  with self.assertRaises(ValueError): b.source_pins(self.src)
 def test_missing_required_source(self):
  (self.src / 'src' / 'pid_map.h').unlink()
  with self.assertRaises(ValueError): b.source_pins(self.src)
if __name__ == '__main__': unittest.main()
