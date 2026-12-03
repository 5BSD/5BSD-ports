import json, os, socket, subprocess, tempfile, unittest
from pathlib import Path
import cross_node_remote as m

class Tests(unittest.TestCase):
 def setup_config(self,d):
  p=Path(d);(p/'key').write_text('x');(p/'hosts').write_text('key')
  c={'host':'127.0.0.1','port':25441,'user':'root','key':str(p/'key'),'known_hosts':str(p/'hosts'),'hostname':'5bsd-native-control-plane'}
  (p/'config').write_text(json.dumps(c));return c,p/'config'
 def test_validation_and_ssh_identity(self):
  with tempfile.TemporaryDirectory() as d:
   c,path=self.setup_config(d);self.assertEqual(m.load_config(path),c)
   args=m.ssh_args(c);self.assertIn('StrictHostKeyChecking=yes',args);self.assertIn('IdentityAgent=none',args);self.assertIn('ClearAllForwardings=yes',args)
   c['host']='example.org';path.write_text(json.dumps(c))
   with self.assertRaisesRegex(RuntimeError,'loopback'):m.load_config(path)
 def test_remote_kubectl_quotes_untrusted_args_and_retains_stdin(self):
  with tempfile.TemporaryDirectory() as d:
   c,_=self.setup_config(d);calls=[]
   def run(args,**kwargs):calls.append((args,kwargs));return subprocess.CompletedProcess(args,0,'ok', '')
   self.assertEqual(m.kubectl(c,['get','pod','a;touch /tmp/no'],data='abc',runner=run),'ok')
   self.assertIn("'a;touch /tmp/no'",calls[0][0][-1]);self.assertEqual(calls[0][1]['input'],'abc')
   self.assertIn('5bsd-cloud-disposable',calls[0][0][-1])
 def test_marker_failure_stops(self):
  with tempfile.TemporaryDirectory() as d:
   c,_=self.setup_config(d)
   with self.assertRaisesRegex(RuntimeError,'identity'):m.validate_guest(c,lambda args,**kwargs:subprocess.CompletedProcess(args,1,'',''))
 def test_local_socket_identity_and_permissions(self):
  with tempfile.TemporaryDirectory() as d:
   path=str(Path(d)/'socket');sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
   try:
    sock.bind(path);os.chmod(path,0o600);m.verify_local_socket(path)
    os.chmod(path,0o666)
    with self.assertRaisesRegex(RuntimeError,'unsafe local proxy socket'):m.verify_local_socket(path)
   finally:sock.close()
 def test_proxy_cleanup_and_timeout_are_reported(self):
  class Stream:
   closed=False
   def close(self):self.closed=True
  class Temp:
   cleaned=False
   def cleanup(self):self.cleaned=True
  class Proc:
   def __init__(self,timeout=False):self.stdin=Stream();self.stdout=Stream();self.timeout=timeout;self.terminated=False
   def wait(self,timeout=None):
    if self.timeout and not self.terminated:raise subprocess.TimeoutExpired('ssh',timeout)
    return 0
   def terminate(self):self.terminated=True
  p=Proc();t=Temp();m.close_proxy(p,t);self.assertTrue(p.stdin.closed and p.stdout.closed and t.cleaned)
  p=Proc(True);t=Temp()
  with self.assertRaisesRegex(RuntimeError,'timed out'):m.close_proxy(p,t)
  self.assertTrue(p.terminated and t.cleaned)
 def test_proxy_private_socket_and_forward_options(self):
  with tempfile.TemporaryDirectory() as d:
   c,_=self.setup_config(d);calls=[]
   def popen(args,**kwargs):calls.append((args,kwargs));return object()
   _,tmp,path,remote_path=m.proxy(c,popen);args=calls[0][0]
   try:
    self.assertEqual(Path(tmp.name).stat().st_mode & 0o777,0o700)
    self.assertIn('ClearAllForwardings=no',args);self.assertIn('ExitOnForwardFailure=yes',args)
    self.assertIn(path+':'+remote_path,args);self.assertIn('StreamLocalBindMask=0177',args)
    self.assertIn('--unix-socket=',args[-1]);self.assertIn('mkdir -m 700',args[-1]);self.assertIn('/tests/5bsd-cloud-disposable',args[-1])
   finally:tmp.cleanup()
if __name__=='__main__':unittest.main()
