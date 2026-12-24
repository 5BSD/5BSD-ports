#!/usr/bin/env python3.12
import contextlib,importlib.util,io,json,signal,subprocess,sys,tempfile,time,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('registry_tunnel',Path(__file__).with_name('connect-registry.py'));m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

class Child:
 def __init__(self,pid):self.pid=pid;self.done=False;self.terminated=0;self.killed=0
 def poll(self):return 0 if self.done else None
 def terminate(self):self.terminated+=1;self.done=True
 def kill(self):self.killed+=1;self.done=True
 def wait(self,timeout=None):return 0
class Response:
 status=200
 def __enter__(self):return self
 def __exit__(self,*args):pass

class Tests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);p=Path(self.tmp.name)
  self.a=SimpleNamespace(work=p/'evidence',cp_key=p/'cpkey',worker_key=p/'workerkey',cp_known_hosts=p/'cpknown',worker_known_hosts=p/'workerknown',cp_port=25431,worker_port=25428,local_port=25031)
 def test_command_isolation(self):
  tunnels,worker=m.commands(self.a)
  self.assertIn(str(self.a.cp_key),tunnels[0]);self.assertNotIn(str(self.a.worker_key),tunnels[0]);self.assertIn(str(self.a.worker_key),tunnels[1]);self.assertNotIn(str(self.a.cp_key),tunnels[1])
  self.assertIn('127.0.0.1:25031:127.0.0.1:5000',tunnels[0]);self.assertIn('127.0.0.1:5000:127.0.0.1:25031',tunnels[1])
  for c in tunnels:self.assertIn('StrictHostKeyChecking=yes',c);self.assertIn('ExitOnForwardFailure=yes',c);self.assertIn('GlobalKnownHostsFile=/dev/null',c);self.assertIn('/dev/null',c)
  self.assertIn(str(self.a.worker_known_hosts),' '.join(worker))
 def test_hosts_pinned_by_port(self):
  with patch.object(m.subprocess,'run') as run:
   m.check_keys(self.a)
   self.assertEqual([x.args[0][2] for x in run.call_args_list],['[127.0.0.1]:25431','[127.0.0.1]:25428'])
 def run_scenario(self,scenario):
  children=[];commands=[]
  def spawn(cmd,**kw):
   if scenario=='second_spawn_failure' and children:raise OSError('failed to spawn')
   c=Child(100+len(children));children.append(c)
   if scenario=='forward_exits' and len(children)==1:c.done=True
   return c
  def run(cmd,**kw):
   commands.append(cmd)
   if scenario=='marker_failure' and 'test -f /tests/5bsd-cloud-disposable' in cmd[-1]:raise subprocess.CalledProcessError(1,cmd)
   if scenario=='worker_health_failure' and 'fetch -qo' in cmd[-1]:raise subprocess.CalledProcessError(1,cmd)
  def sleep(_):raise m.StopRequested('test signal')
  with patch.object(m,'check_keys'),patch.object(m.subprocess,'run',side_effect=run),patch.object(m.subprocess,'Popen',side_effect=spawn),patch.object(m.urllib.request,'urlopen',return_value=Response()),patch.object(m.time,'sleep',side_effect=sleep):
   rc=m.run(self.a)
  record=json.loads((self.a.work/'result.json').read_text())
  return rc,record,children,commands
 def test_success_signal_reaps_both(self):
  rc,r,ch,cmd=self.run_scenario('success');self.assertEqual(rc,0);self.assertEqual(r['result'],'STOPPED');self.assertTrue(r['children_reaped']);self.assertEqual([x.terminated for x in ch],[1,1]);self.assertEqual(len(cmd),3)
 def test_marker_refusal_before_forwards(self):
  rc,r,ch,_=self.run_scenario('marker_failure');self.assertEqual(rc,1);self.assertEqual(r['result'],'FAILED');self.assertEqual(ch,[])
 def test_partial_spawn_cleanup(self):
  rc,r,ch,_=self.run_scenario('second_spawn_failure');self.assertEqual(rc,1);self.assertTrue(r['children_reaped']);self.assertEqual(ch[0].terminated,1)
 def test_worker_health_failure_cleans_both(self):
  rc,r,ch,_=self.run_scenario('worker_health_failure');self.assertEqual(rc,1);self.assertTrue(r['children_reaped']);self.assertEqual([x.terminated for x in ch],[1,1])
 def test_forward_failure_stops_peer(self):
  rc,r,ch,_=self.run_scenario('forward_exits');self.assertEqual(rc,1);self.assertEqual(r['result'],'FAILED');self.assertTrue(r['children_reaped']);self.assertEqual(ch[1].terminated,1)
 def test_host_health_timeout_cleans_both(self):
  children=[]
  def spawn(*args,**kwargs):
   c=Child(100+len(children));children.append(c);return c
  with patch.object(m,'check_keys'),patch.object(m.subprocess,'run'),patch.object(m.subprocess,'Popen',side_effect=spawn),patch.object(m.urllib.request,'urlopen',side_effect=OSError('unavailable')),patch.object(m.time,'monotonic',side_effect=[0,121]):
   rc=m.run(self.a)
  r=json.loads((self.a.work/'result.json').read_text());self.assertEqual(rc,1);self.assertEqual(r['result'],'FAILED');self.assertTrue(r['children_reaped']);self.assertEqual([x.terminated for x in children],[1,1])
 def test_missing_key_records_failure_before_opening_listener(self):
  with patch.object(m,'check_keys',side_effect=subprocess.CalledProcessError(1,['ssh-keygen'])),patch.object(m.subprocess,'Popen') as spawn:
   rc=m.run(self.a)
  r=json.loads((self.a.work/'result.json').read_text());self.assertEqual(rc,1);self.assertEqual(r['result'],'FAILED');self.assertTrue(r['children_reaped']);spawn.assert_not_called()
 def test_timeout_kills_and_reaps_real_child(self):
  with tempfile.TemporaryDirectory() as td:
   ready=Path(td)/'ready'
   program='import signal,time,pathlib,sys; signal.signal(signal.SIGTERM,signal.SIG_IGN); pathlib.Path(sys.argv[1]).touch(); time.sleep(60)'
   child=subprocess.Popen([sys.executable,'-c',program,str(ready)])
   try:
    deadline=time.monotonic()+5
    while not ready.exists() and time.monotonic()<deadline:time.sleep(.01)
    self.assertTrue(ready.exists());m.stop_children([child],timeout=.1);self.assertIsNotNone(child.poll())
   finally:
    if child.poll() is None:child.kill();child.wait()
 def test_invalid_ports_rejected(self):
  args=['--work','/usr/obj/x','--cp-key','/usr/obj/a','--cp-known-hosts','/usr/obj/b','--worker-key','/usr/obj/c','--worker-known-hosts','/usr/obj/d','--cp-port','22','--worker-port','25428','--local-port','25031']
  with contextlib.redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):m.parse(args)
 def test_all_guest_paths_and_ports_are_explicit(self):
  for path in (self.a.cp_key,self.a.worker_key,self.a.cp_known_hosts,self.a.worker_known_hosts):path.touch()
  args=['--work',str(self.a.work),'--cp-key',str(self.a.cp_key),'--cp-known-hosts',str(self.a.cp_known_hosts),'--worker-key',str(self.a.worker_key),'--worker-known-hosts',str(self.a.worker_known_hosts),'--cp-port','25431','--worker-port','25428','--local-port','25031']
  with patch.object(Path,'is_relative_to',return_value=True):
   parsed=m.parse(args);self.assertEqual((parsed.cp_port,parsed.worker_port,parsed.local_port),(25431,25428,25031))
   for option in ('--cp-key','--worker-key','--cp-known-hosts','--worker-known-hosts','--cp-port','--worker-port','--local-port'):
    index=args.index(option)
    with contextlib.redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):m.parse(args[:index]+args[index+2:])
if __name__=='__main__':unittest.main()
