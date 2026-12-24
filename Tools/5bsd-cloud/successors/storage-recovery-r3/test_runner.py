import copy,importlib.util,json,tempfile,unittest,subprocess,shlex,sys,hashlib
from pathlib import Path
from unittest.mock import patch
from test_storage_recovery import pod
spec=importlib.util.spec_from_file_location('runner',Path(__file__).with_name('check-storage-recovery.py'));runner=importlib.util.module_from_spec(spec);spec.loader.exec_module(runner)
class Runner(unittest.TestCase):
 def execute(self,*,wrong_read=False,timed_stop=False,wait_ready=False,restart_unavailable=None):
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp);cp=root/'cp';w=root/'worker';imgs=root/'images'
   for d in [cp,w,imgs]:d.mkdir()
   (cp/'known_hosts').write_text('pinned CP');(w/'known_hosts').write_text('pinned worker');(root/'key').write_text('test-only')
   for kind in ['native','linux']:(imgs/(kind+'-pod.json')).write_text(json.dumps({'kind':'Pod','spec':{'containers':[{'name':'probe'}]}}))
   output=root/'result.json';current={k:pod() for k in ['native-storage','linux-storage']};values={};stops=[];clock=[0.0];self.ready_timeouts=[];pending={};self.restart_timeouts=[]
   def run(argv,**kw):
    args=shlex.split(argv[-1]);text='';code=0;err=''
    if 'namespace' in args:text='cluster'
    elif 'create' in args:pass
    elif 'get' in args and 'pod' in args:
     item=current[args[args.index('pod')+1]]
     if wait_ready:
      item['status']['containerStatuses'][0]['ready']=False
      self.ready_timeouts.append(kw['timeout']);clock[0]+=kw['timeout']
     name=args[args.index('pod')+1]
     if name in pending and pending[name]:
      item=copy.deepcopy(item);self.restart_timeouts.append(kw['timeout'])
      count=pending[name]
      if restart_unavailable=='persistent':
       clock[0]+=kw['timeout'];item['status'].pop('containerStatuses')
      else:
       clock[0]+=1;pending[name]-=1
       if count==3:item['status'].pop('containerStatuses')
       elif count==2:item['status']['containerStatuses']=[]
       else:item['status']['containerStatuses'][0].pop('containerID')
     text=json.dumps(item)
    elif 'exec' in args:
     name=args[args.index('exec')+1];command=args[args.index('/probe')+1:]
     if command==['read','/config/value']:text='config-fixture\n'
     elif command[:2]==['write','/config/value']:code=1;err='read-only file system'
     elif command[:2]==['write','/data/value']:values[name]=command[2]
     elif command==['read','/data/value']:text=values[name]+ ('extra\n' if wrong_read else '\n')
     else:raise AssertionError(args)
    elif 'inspect' in args:text=json.dumps({'status':{'id':'a'*64,'labels':{'io.kubernetes.pod.uid':'pod-uid'},'metadata':{'name':'probe'}}})
    elif 'stop' in args:
     # Durable stop intent must exist before any disruption.
     record=json.loads(output.read_text());intent=record['cases'][-1];self.assertTrue(intent['name'].endswith('-stop-intent'));self.assertIn(intent['value'],values.values());stops.append(args)
     if timed_stop:raise subprocess.TimeoutExpired(argv,60)
     name=intent['name'].removesuffix('-stop-intent');current[name]=pod('b',1)
     if restart_unavailable:pending[name]=3
    elif args!=['test','-f','/tests/5bsd-cloud-disposable']:raise AssertionError(args)
    return subprocess.CompletedProcess(argv,code,text,err)
   args=['runner','--control-plane',str(cp),'--worker',str(w),'--probe-images',str(imgs),'--output',str(output),'--ssh-key',str(root/'key'),'--control-plane-port','22245','--worker-port','22247','--node-name','worker','--cluster-uid','cluster']
   original=Path.is_relative_to
   def labpath(p,other):return True if str(other)=='/usr/obj' else original(p,other)
   with patch.object(sys,'argv',args),patch.object(Path,'is_relative_to',labpath),patch.object(runner.subprocess,'run',run),patch.object(runner.time,'monotonic',lambda:clock[0]),patch.object(runner.time,'sleep',lambda n:clock.__setitem__(0,clock[0]+n)),patch('builtins.print'):
    status=runner.main()
   return status,json.loads(output.read_text()),stops
 def test_complete_runner(self):
  status,r,stops=self.execute();self.assertEqual(status,0);self.assertEqual(r['result'],'PASS');self.assertEqual(len(stops),2)
  vals=[x['value'] for x in r['cases'] if x['name'].endswith('-stop-intent')];self.assertEqual(len(set(vals)),2)
 def test_exact_readback(self):
  status,r,stops=self.execute(wrong_read=True);self.assertTrue(status);self.assertEqual(r['result'],'FAIL');self.assertEqual(stops,[])
 def test_readiness_total_budget(self):
  status,r,stops=self.execute(wait_ready=True);self.assertTrue(status);self.assertEqual(r['result'],'INCONCLUSIVE');self.assertEqual(self.ready_timeouts,[60,60,54]);self.assertEqual(stops,[])
 def test_restart_transient_then_valid(self):
  status,r,stops=self.execute(restart_unavailable='transient');self.assertEqual(status,0);self.assertEqual(r['result'],'PASS');self.assertEqual(len(stops),2);self.assertEqual(len(self.restart_timeouts),6)
 def test_restart_unavailable_deadline(self):
  status,r,stops=self.execute(restart_unavailable='persistent');self.assertTrue(status);self.assertEqual(r['result'],'INCONCLUSIVE');self.assertEqual(len(stops),1);self.assertEqual(self.restart_timeouts,[60,60,54]);self.assertFalse(any(x['name'].endswith('restart-retains-emptydir') for x in r['cases']))
 def test_timeout_preserves_intent(self):
  status,r,stops=self.execute(timed_stop=True);self.assertTrue(status);self.assertEqual(r['result'],'INCONCLUSIVE');self.assertEqual(len(stops),1);self.assertTrue(r['cases'][-1]['name'].endswith('-stop-intent'))
if __name__=='__main__':unittest.main()
