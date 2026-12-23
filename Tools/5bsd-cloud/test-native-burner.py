#!/usr/bin/env python3.12
"""Host-safe tests for the native burner: program, image builder, registry entry, digest script.

No guest, no cluster, no root.  The image build runs in a new /usr/obj
directory that the test removes.  Run: python3.12 test-native-burner.py
"""
import importlib.util,json,os,shutil,signal,subprocess,sys,tempfile,threading,time,unittest,urllib.request,urllib.error
from pathlib import Path
here=Path(__file__).resolve().parent
def load(name,file):
 s=importlib.util.spec_from_file_location(name,here/file);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
class T(unittest.TestCase):
 @classmethod
 def setUpClass(c):
  c.tmp=Path(tempfile.mkdtemp());c.bin=c.tmp/'burner'
  subprocess.run(['cc','-O2','-static','-Wall','-Wextra','-Werror','-o',str(c.bin),str(here/'native-burner/burner.c'),'-lpthread'],check=True)
  c.work=Path('/usr/obj/5BSD-burner-test-%d'%os.getpid())
  subprocess.run([sys.executable,str(here/'build-burner-image.py'),'--work',str(c.work)],check=True,stdout=subprocess.DEVNULL)
 @classmethod
 def tearDownClass(c):
  shutil.rmtree(c.tmp,ignore_errors=True);shutil.rmtree(c.work,ignore_errors=True)
 def test_runs_one_second_two_threads(self):
  t=time.monotonic();r=subprocess.run([str(self.bin),'--threads','2','--duration','1'],capture_output=True,text=True,timeout=30)
  self.assertEqual(r.returncode,0);self.assertIn('ready threads=2',r.stdout);self.assertGreaterEqual(time.monotonic()-t,0.9)
 def test_busy_uses_cpu(self):
  r=subprocess.run(['/usr/bin/time','-p',str(self.bin),'--threads','2','--duration','1'],capture_output=True,text=True,timeout=30)
  user=float([l for l in r.stderr.splitlines() if l.startswith('user')][0].split()[1])
  sysu=float([l for l in r.stderr.splitlines() if l.startswith('sys')][0].split()[1])
  self.assertGreater(user+sysu,1.0)   # two spinning threads for 1 s: well over 1 CPU-second
 def test_idle_mode_uses_no_cpu(self):
  r=subprocess.run(['/usr/bin/time','-p',str(self.bin),'--mode','idle','--duration','1'],capture_output=True,text=True,timeout=30)
  user=float([l for l in r.stderr.splitlines() if l.startswith('user')][0].split()[1]);self.assertLess(user,0.3)
 def test_memory_anonymous_is_held_until_exit(self):
  r=subprocess.run([str(self.bin),'--mode','idle','--memory-mib','4','--memory-kind','anon','--duration','1'],capture_output=True,text=True,timeout=30)
  self.assertEqual(r.returncode,0,r.stderr);self.assertIn('memory_mib=4 memory_kind=anon',r.stdout)
 def test_memory_delay_announces_before_allocation(self):
  start=time.monotonic()
  with subprocess.Popen([str(self.bin),'--mode','idle','--memory-mib','4','--memory-kind','anon','--memory-delay-ms','700','--duration','1'],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True) as p:
   line=p.stdout.readline();self.assertIn('ready threads=0',line)
   time.sleep(0.2);self.assertIsNone(p.poll(),'burner exited before the delayed memory phase')
   self.assertEqual(p.wait(timeout=10),0,p.stderr.read())
  self.assertGreaterEqual(time.monotonic()-start,1.6)
 def test_memory_tmpfs_mapping_is_unlinked_and_held(self):
  with tempfile.TemporaryDirectory() as d:
   r=subprocess.run([str(self.bin),'--mode','idle','--memory-mib','4','--memory-kind','tmpfs','--memory-dir',d,'--duration','1'],capture_output=True,text=True,timeout=30)
   self.assertEqual(r.returncode,0,r.stderr);self.assertIn('memory_mib=4 memory_kind=tmpfs',r.stdout);self.assertEqual(list(Path(d).iterdir()),[])
 def test_sigterm_exits_zero(self):
  for sig in (signal.SIGTERM,signal.SIGINT):
   with subprocess.Popen([str(self.bin),'--threads','2'],stdout=subprocess.PIPE,text=True) as p:
    p.stdout.readline();time.sleep(0.2);p.send_signal(sig);self.assertEqual(p.wait(timeout=10),0)
 def test_bad_arguments(self):
  for args in (['--bogus'],['--threads'],['--threads','0'],['--threads','x'],['--threads','99999'],['--duration','-1'],['--mode','spin'],['--memory-mib','0'],['--memory-mib','513'],['--memory-kind','invalid'],['--memory-kind','tmpfs'],['--memory-dir','/tmp'],['--memory-mib','1','--memory-kind','anon','--memory-dir','/tmp'],['--memory-delay-ms','1'],['--memory-mib','1','--memory-delay-ms','60001']):
   self.assertEqual(subprocess.run([str(self.bin)]+args,capture_output=True,timeout=10).returncode,2,args)
 def test_image_layout_and_reproducible(self):
  j=json.loads((self.work/'image.json').read_text());self.assertEqual(j['user'],'65535:65535')
  reg=load('reg','probe-registry.py');self.assertEqual(j['manifest'],'sha256:'+reg.IMAGES['5bsd/native-burner'][1],'builder digest differs from the registry pin (rebuild is deterministic; update the pin)')
 def test_registry_entry(self):
  reg=load('reg2','probe-registry.py')
  one={'5bsd/native-burner':(str(self.work/'oci'),self.work and json.loads((self.work/'image.json').read_text())['manifest'].removeprefix('sha256:'))}
  cat=reg.build_catalog(one);srv=reg.Server(('127.0.0.1',0),reg.Handler);srv.catalog=cat
  th=threading.Thread(target=srv.serve_forever,daemon=True);th.start()
  try:
   checked=reg.selftest(srv);self.assertTrue(any(x.startswith('5bsd/native-burner/manifests/') for x in checked));self.assertEqual(len(checked),3)
   base='http://127.0.0.1:%d'%srv.server_address[1]
   with self.assertRaises(urllib.error.HTTPError) as e:urllib.request.urlopen(base+'/v2/5bsd/native-burner/manifests/sha256:'+'0'*64,timeout=5)
   self.assertEqual(e.exception.code,404)
  finally:srv.shutdown();srv.server_close();th.join()
  bad={'5bsd/native-burner':(str(self.work/'oci'),'0'*64)}
  with self.assertRaises(ValueError):reg.build_catalog(bad)
 def test_catalog_lists_burner(self):
  reg=load('reg3','probe-registry.py');self.assertEqual(set(reg.IMAGES),{'5bsd/native-probe','5bsd/native-agnhost','5bsd/pause','5bsd/native-burner'})
 def test_set_burner_digest(self):
  d=self.tmp/'m';d.mkdir();(d/'a.yaml').write_text('image: 127.0.0.1:5000/5bsd/native-burner@sha256:REPLACE_WITH_DIGEST\nother: 127.0.0.1:5000/5bsd/pause@sha256:'+'1'*64+'\n');(d/'b.yaml').write_text('x: 1\n')
  cmd=[sys.executable,str(here/'set-burner-digest.py'),'--image-json',str(self.work/'image.json'),'--manifests',str(d)]
  self.assertEqual(subprocess.run(cmd+['--check'],capture_output=True).returncode,1)
  self.assertEqual(subprocess.run(cmd,capture_output=True).returncode,0)
  self.assertEqual(subprocess.run(cmd+['--check'],capture_output=True).returncode,0)
  t=(d/'a.yaml').read_text();self.assertNotIn('REPLACE',t);self.assertIn('pause@sha256:'+'1'*64,t);self.assertEqual((d/'b.yaml').read_text(),'x: 1\n')
if __name__=='__main__':unittest.main(verbosity=2)
