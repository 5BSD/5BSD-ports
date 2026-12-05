import ast
from pathlib import Path
import time
import unittest
import importlib.util
import subprocess
import sys
import json
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('pod_smoke',Path(__file__).with_name('linux-bound-pod-smoke.py'))
pod_smoke=importlib.util.module_from_spec(spec);spec.loader.exec_module(pod_smoke)

source=Path(__file__).with_name('linux-bound-pod-smoke.py').read_text()
module=ast.parse(source)
function=next(n for n in module.body if isinstance(n,ast.FunctionDef) and n.name=='wait_sandbox_cleanup')
namespace={'time':time}
exec(compile(ast.Module(body=[function],type_ignores=[]),'<cleanup>','exec'),namespace)
wait=namespace['wait_sandbox_cleanup']

class Tests(unittest.TestCase):
 def test_proxy_startup_timeout(self):
  p=subprocess.Popen([sys.executable,'-c','import time; time.sleep(10)'],stdout=subprocess.PIPE)
  try:
   with self.assertRaisesRegex(RuntimeError,'timed out'): pod_smoke.proxy_address(p,timeout=0.05)
  finally:
   p.terminate();p.wait(timeout=5);p.stdout.close()
 def test_proxy_early_exit(self):
  p=subprocess.Popen([sys.executable,'-c','pass'],stdout=subprocess.PIPE)
  try:
   with self.assertRaisesRegex(RuntimeError,'exited before readiness'): pod_smoke.proxy_address(p,timeout=5)
  finally:
   p.wait(timeout=5);p.stdout.close()
 def test_main_reaps_proxy_after_startup_failure(self):
  image='registry.example/pause@sha256:'+'a'*64
  args=['--node','linux-cp','--pod-cidr','10.244.0.0/24','--crictl','/tmp/crictl','--runtime-endpoint','unix:///run/containerd/containerd.sock','--image',image,'--lease-dir','/tmp/leases']
  def run(*cmd):
   if cmd[0]=='hostname': return 'linux-cp'
   if cmd[0]=='kubectl': return json.dumps({'metadata':{'name':'linux-cp'},'spec':{'unschedulable':True,'podCIDR':'10.244.0.0/24'}})
   return json.dumps({'images':[{'repoDigests':[image]}]})
  p=subprocess.Popen([sys.executable,'-c','pass'],stdout=subprocess.PIPE)
  with patch.object(pod_smoke.os,'geteuid',return_value=0), patch.object(pod_smoke.os,'access',return_value=True), patch.object(Path,'is_file',return_value=True), patch.object(Path,'is_dir',return_value=True), patch.object(Path,'is_symlink',return_value=False), patch.object(pod_smoke,'run',side_effect=run), patch.object(pod_smoke.subprocess,'Popen',return_value=p), patch('builtins.print'):
   self.assertEqual(pod_smoke.main(args),1)
  self.assertIsNotNone(p.poll());self.assertTrue(p.stdout.closed)
 def test_parameter_validation(self):
  args=['--node','linux-cp','--pod-cidr','10.244.0.0/24','--crictl','/tmp/crictl','--runtime-endpoint','unix:///run/containerd/containerd.sock','--image','registry.example/pause@sha256:'+'a'*64,'--lease-dir','/var/lib/cni/networks/lab']
  parsed=pod_smoke.parse_args(args); self.assertEqual(str(parsed.pod_cidr),'10.244.0.0/24')
  for flag,value in [('--node','bad name'),('--pod-cidr','10.244.1.0/33'),('--image','registry.example/pause:latest'),('--runtime-endpoint','tcp://host:1234'),('--lease-dir','relative'),('--timeout','0')]:
   invalid=list(args)
   if flag in invalid: invalid[invalid.index(flag)+1]=value
   else: invalid.extend([flag,value])
   with self.subTest(flag=flag), self.assertRaises(SystemExit): pod_smoke.parse_args(invalid)
 def test_waits_for_both_owned_sandbox_and_lease(self):
  reports={}; snapshots=iter([[{'id':'owned','metadata':{'uid':'u'}},{'id':'other','metadata':{'uid':'v'}}],[],[]]); leases=iter([True,True,False]); sleeps=[]
  wait(lambda:next(snapshots),lambda:next(leases),'u',reports,clock=lambda:0,sleep=lambda n:sleeps.append(n))
  self.assertEqual(reports['immediate_remaining_sandboxes'],['owned']);self.assertTrue(reports['immediate_lease_exists'])
  self.assertEqual(reports['remaining_sandboxes'],[]);self.assertFalse(reports['lease_exists']);self.assertEqual(sleeps,[5,5])
 def test_timeout_preserves_residual_evidence(self):
  report={}; ticks=iter([0,1,181])
  with self.assertRaisesRegex(RuntimeError,'timed out'):
   wait(lambda:[{'id':'owned','metadata':{'uid':'u'}}],lambda:False,'u',report,clock=lambda:next(ticks),sleep=lambda n:None)
  self.assertEqual(report['remaining_sandboxes'],['owned'])

if __name__=='__main__': unittest.main()
