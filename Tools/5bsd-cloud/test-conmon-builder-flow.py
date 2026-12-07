import contextlib
import importlib.util
import io
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
HERE = Path(__file__).parent

class Flow(unittest.TestCase):
 def setUp(self):
  self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
  self.tools = self.root / 'Tools/5bsd-cloud'; self.tools.mkdir(parents=True)
  for path in HERE.glob('*'):
   if path.is_file() and (path.name == 'build-conmon-package.py' or path.name.startswith(('conmon-', 'test-conmon-'))):
    shutil.copy2(path, self.tools / path.name)
  spec = importlib.util.spec_from_file_location('candidate_builder', self.tools / 'build-conmon-package.py')
  self.b = importlib.util.module_from_spec(spec); spec.loader.exec_module(self.b)
  self.work = self.root / 'work'; self.port = self.root / 'sysutils/conmon'; self.port.mkdir(parents=True)
  self.wrksrc = self.root / 'source'; (self.wrksrc / 'src').mkdir(parents=True)
  for name in ('ctr_exit.c','pid_map.h'): (self.wrksrc / 'src' / name).write_text(name)
  self.stage = self.work / 'workdirs' / str(self.port).lstrip('/') / 'work/stage/usr/local/bin/conmon'
  self.pkg = self.work / 'workdirs' / str(self.port).lstrip('/') / 'work/pkg/conmon.pkg'
  self.failure = None; self.port_drift = False
 def tearDown(self): self.tmp.cleanup()
 def inputs(self, unused): return {'port': 'changed' if self.port_drift else 'initial'}
 def output(self, command, **kwargs):
  if command[:3] == ['/sbin/sysctl','-n','hw.ncpu']: return '2\n'
  if '-V' in command: return str(self.wrksrc) + '\n'
  if command[:2] == ['/usr/bin/tar','-xOf']: return b'other' if self.failure == 'package_mismatch' else b'binary'
  raise AssertionError(command)
 def fake_run(self, command, **kwargs):
  out = kwargs['stdout']
  if command[-1] == 'stage':
   self.stage.parent.mkdir(parents=True); self.stage.write_bytes(b'binary')
   if self.failure == 'stage_drift': (self.wrksrc/'src/pid_map.h').write_text('changed')
  if command[-1] == 'package':
   self.pkg.parent.mkdir(parents=True); self.pkg.write_bytes(b'pkg')
   if self.failure == 'port_drift': self.port_drift = True
   if self.failure == 'source_drift': (self.wrksrc/'src/pid_map.h').write_text('changed')
   if self.failure == 'binary_drift': self.stage.write_bytes(b'changed')
  if 'test-conmon-pid-map.py' in ' '.join(command):
   out.write(b'PASS distinct and reused PIDs, mutable globals, cached status; pid_t=4 sig_atomic_t=8\nPASS actual child dispatch, callback mutation, reused PID, unknown-child cache\n')
  if 'test-conmon-terminal.py' in ' '.join(command):
   if self.failure == 'terminal_failure': raise subprocess.CalledProcessError(1,command)
   out.write(b'PASS passthrough early terminal False\nPASS passthrough delayed terminal False\nPASS passthrough early terminal True\nPASS passthrough delayed terminal True\nPASS delayed attach small input\nPASS delayed attach backpressure\n')
  return subprocess.CompletedProcess(command,0)
 def execute(self):
  with patch.object(Path,'is_relative_to',return_value=True), patch.object(self.b,'port_inputs',self.inputs), patch.object(self.b.subprocess,'check_output',self.output), patch.object(self.b.subprocess,'run',self.fake_run), contextlib.redirect_stdout(io.StringIO()):
   try: self.b.main(['--ports',str(self.root),'--work',str(self.work)])
   except (subprocess.CalledProcessError,RuntimeError): pass
  import json
  return json.loads((self.work/'result.json').read_text())
 def test_success(self):
  result = self.execute(); self.assertEqual(result['result'],'PASS'); self.assertTrue(result['package_payload_matches_stage']); self.assertEqual(result['test-terminal'],'PASS')
 def test_terminal_failure(self):
  self.failure='terminal_failure'; result=self.execute(); self.assertEqual(result['result'],'FAIL'); self.assertNotIn('package',result)
 def test_port_drift(self):
  self.failure='port_drift'; result=self.execute(); self.assertEqual(result['result'],'FAIL'); self.assertIn('port inputs changed',result['error'])
 def test_stage_drift(self):
  self.failure='stage_drift'; result=self.execute(); self.assertEqual(result['result'],'FAIL'); self.assertIn('source changed during stage',result['error'])
 def test_source_drift(self):
  self.failure='source_drift'; result=self.execute(); self.assertEqual(result['result'],'FAIL'); self.assertIn('source or staged binary',result['error'])
 def test_binary_drift(self):
  self.failure='binary_drift'; result=self.execute(); self.assertEqual(result['result'],'FAIL'); self.assertIn('source or staged binary',result['error'])
 def test_package_mismatch(self):
  self.failure='package_mismatch'; result=self.execute(); self.assertEqual(result['result'],'FAIL'); self.assertIn('payload differs',result['error'])
if __name__ == '__main__': unittest.main()
