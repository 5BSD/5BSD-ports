#!/usr/bin/env python3.12
"""Credential refresh target selection and pre-mutation guard regressions."""
import contextlib,io,json,runpy,subprocess,sys,unittest
from pathlib import Path
from unittest.mock import patch
HELPER=Path(__file__).with_name('refresh-proxy-token-lab.py')
class RefreshTests(unittest.TestCase):
 def invoke(self,server='https://172.30.57.1:6443',file_mode=False,guard_fail=False,extra=()):
  self.calls=[];self.output=io.StringIO()
  config={'users':[{'name':'proxy','user':{'tokenFile':'/usr/local/etc/kubernetes/kube-proxy.token'} if file_mode else {'token':'old-test-token'}}],'clusters':[{'cluster':{'server':server}}]}
  def fake(cmd,**kw):
   self.calls.append((cmd,kw));command=cmd[-1];out='';code=0
   if command=='cat /usr/local/etc/kubernetes/kube-proxy.kubeconfig':out=json.dumps(config)
   elif 'create token kube-proxy' in command:out='new-test-token\n'
   elif guard_fail and 'kern.mac_capability_isolation.enforce' in command:code=1
   return subprocess.CompletedProcess(cmd,code,out,'')
  args=[str(HELPER),'--control-plane','/usr/obj/test-cp','--worker','/usr/obj/test-worker','--worker-key','/usr/obj/test-key','--cp-port','22245','--worker-port','22247','--api-address','172.30.57.1','--node','5bsd-pf-worker']
  args.extend(extra)
  with patch.object(sys,'argv',args),patch('subprocess.run',side_effect=fake),contextlib.redirect_stdout(self.output):runpy.run_path(str(HELPER),run_name='__main__')
 def test_migration_targets_and_secret_output(self):
  self.invoke()
  for cmd,kw in self.calls:
   worker=cmd[-2]=='root@127.0.0.1'
   self.assertEqual(cmd[cmd.index('-p')+1],'22247' if worker else '22245')
   self.assertEqual(cmd[cmd.index('-i')+1],'/usr/obj/test-key' if worker else '/usr/obj/test-cp/id_ed25519')
  starts=[cmd[-1] for cmd,_ in self.calls if 'kill -TERM' in cmd[-1]]
  self.assertEqual(len(starts),1);self.assertIn('--hostname-override=5bsd-pf-worker',starts[0])
  self.assertNotIn('test-token',self.output.getvalue())
  self.assertTrue(json.loads(self.output.getvalue())['token_file_migration'])
 def test_shared_connections_keep_api_deadline(self):
  self.invoke(file_mode=True,extra=['--cp-control-path','/usr/obj/cp.sock','--worker-control-path','/usr/obj/worker.sock','--ssh-timeout','240'])
  for cmd,kw in self.calls:
   worker=cmd[-2]=='root@127.0.0.1'
   self.assertIn('ControlPath=/usr/obj/'+('worker.sock' if worker else 'cp.sock'),cmd)
   self.assertIn('ConnectTimeout=45',cmd)
   self.assertEqual(kw['timeout'],240)
   if 'create token' in cmd[-1]:self.assertIn('--request-timeout=20s',cmd[-1])
  self.assertNotIn('test-token',self.output.getvalue())
 def test_invalid_connection_options_prevent_calls(self):
  for extra in (['--cp-control-path','/tmp/cp.sock'],['--ssh-timeout','1']):
   with contextlib.redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):self.invoke(extra=extra)
   self.assertEqual(self.calls,[])
 def test_existing_tokenfile_never_restarts(self):
  self.invoke(file_mode=True)
  self.assertFalse(any('kill -TERM' in cmd[-1] for cmd,_ in self.calls))
  self.assertFalse(json.loads(self.output.getvalue())['token_file_migration'])
 def test_wrong_api_fails_before_issuance_or_write(self):
  with self.assertRaises(AssertionError):self.invoke(server='https://192.0.2.1:6443')
  self.assertFalse(any('create token' in cmd[-1] or kw.get('input') for cmd,kw in self.calls))
 def test_guard_failure_prevents_issuance_or_write(self):
  with self.assertRaises(RuntimeError):self.invoke(guard_fail=True)
  self.assertFalse(any('create token' in cmd[-1] or kw.get('input') for cmd,kw in self.calls))
if __name__=='__main__':unittest.main()
