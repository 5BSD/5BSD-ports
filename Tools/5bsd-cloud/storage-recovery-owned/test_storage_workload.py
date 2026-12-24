import copy,hashlib,json,pathlib,subprocess,tempfile,unittest
import lab_api,runtime_cleanup,storage_workload
from test_lifecycle import Fake

class Cluster(Fake):
 def __init__(self):super().__init__();self.seq=0;self.data={};self.pending_reads=2
 def create(self,obj):
  self.seq+=1;obj=copy.deepcopy(obj)
  if obj['kind']=='Pod':
   cid=str(self.seq)*64;obj['status']={'podIP':'10.245.1.'+str(self.seq),'conditions':[{'type':'Ready','status':'True'}],'containerStatuses':[{'containerID':'cri-o://'+cid,'restartCount':0}]}
  made=super().create(obj);key=(made['kind'],made['metadata']['namespace'],made['metadata']['name']);made['metadata']['uid']='uid-'+str(self.seq);self.objects[key]=copy.deepcopy(made);return made
 def get(self,kind,ns,name):
  obj=super().get(kind,ns,name)
  if kind=='Pod' and name=='native' and self.pending_reads:
   self.pending_reads-=1;obj['status']={'conditions':[{'type':'Ready','status':'False'}],'containerStatuses':[{}]}
  return obj
 def get_runtime_class(self,name):return {'metadata':{'name':name,'uid':'rc-uid'},'handler':'linux'}
 def exec_probe(self,ns,name,args):
  if args[1]=='/config/value':
   if args[0]=='write':raise RuntimeError('read-only file system')
   return 'config-fixture'
  if args[0]=='write':self.data[name]=args[2];return ''
  return self.data[name]

class Tests(unittest.TestCase):
 def test_full_storage_flow_with_owned_cleanup(self):
  with tempfile.TemporaryDirectory() as d:
   root=pathlib.Path(d);binding={}
   for n in ('known_hosts','id_ed25519'):
    data=n.encode();p=root/n;p.write_bytes(data);p.chmod(0o600);binding[n]=hashlib.sha256(data).hexdigest()
   api=Cluster();journal=lab_api.Journal(root/'journal');counts={'stop':0,'crash':True}
   def runner(cmd,**kwargs):
    command=cmd[-1];out=''
    if 'hostname' in command:out='worker\n'
    elif 'ifconfig' in command:out='inet 172.30.56.3 netmask 0xffffff00\n'
    elif 'crictl' in command and ' ps ' in command:
     out=json.dumps({'containers':[{'id':p['status']['containerStatuses'][0]['containerID'].removeprefix('cri-o://'),'labels':{'io.kubernetes.pod.uid':p['metadata']['uid']}} for p in api.objects.values() if p['kind']=='Pod']})
    elif 'crictl' in command and ' stop ' in command:
     counts['stop']+=1;cid=command.split()[-1]
     for p in api.objects.values():
      if p['kind']=='Pod' and p['status']['containerStatuses'][0]['containerID']=='cri-o://'+cid:
       old=p['status']['containerStatuses'][0];p['status']['containerStatuses']=[{'containerID':'cri-o://'+('d' if p['metadata']['name']=='native' else 'e')*64,'restartCount':1,'lastState':{'terminated':{'containerID':old['containerID']}}}];break
     if counts['crash']:
      counts['crash']=False;raise RuntimeError('simulated process loss after CRI stop')
    elif 'crictl' in command and ' pods ' in command:
     out=json.dumps({'items':[{'id':p['metadata']['uid'][-1]*64,'metadata':{'uid':p['metadata']['uid']}} for p in api.objects.values() if p['kind']=='Pod']})
    elif 'crictl' in command and ' inspectp ' in command:
     sid=command.split()[-1];p=next(p for p in api.objects.values() if p['kind']=='Pod' and p['metadata']['uid'][-1]*64==sid);out=json.dumps({'status':{'id':sid,'metadata':{'uid':p['metadata']['uid']},'network':{'ip':p['status']['podIP']},'state':'SANDBOX_READY','runtimeHandler':'linux' if p['spec'].get('runtimeClassName')=='linux' else ''}})
    elif 'crictl' in command and ' inspect ' in command:
     cid=command.split()[-1];p=next(p for p in api.objects.values() if p['kind']=='Pod' and p['status']['containerStatuses'][0]['containerID']=='cri-o://'+cid);out=json.dumps({'status':{'id':cid,'state':'CONTAINER_RUNNING','imageRef':p['spec']['containers'][0]['image']},'info':{'sandboxID':p['metadata']['uid'][-1]*64}})
    else:out='absent'
    return subprocess.CompletedProcess(cmd,0,out,'')
   factory=lambda evidence:runtime_cleanup.WorkerVerifier(root/'known_hosts',root/'id_ed25519',binding,'worker',evidence,runner)
   pod=lambda name:{'kind':'Pod','metadata':{'name':name,'namespace':'test'},'spec':{'nodeName':'node1','containers':[{'image':'probe@sha256:'+'a'*64,'imagePullPolicy':'Never','securityContext':{'runAsUser':1000,'runAsGroup':1000,'runAsNonRoot':True},'volumeMounts':[{'name':'data','mountPath':'/data'},{'name':'configuration','mountPath':'/config','readOnly':True}]}],'volumes':[{'name':'data','emptyDir':{}},{'name':'configuration','configMap':{'name':'fixture-config','defaultMode':438}}]}}
   objects=[{'kind':'ConfigMap','metadata':{'name':'fixture-config','namespace':'test'},'data':{'value':'config-fixture'}},pod('native'),pod('linux')];objects[2]['spec']['runtimeClassName']='linux'
   work=storage_workload.Workload(api,journal,'node1','node-uid','10.245.1.0/24','172.30.56.3','worker',binding,factory,{'native':{'class':'','handler':''},'linux':{'class':'linux','handler':'linux'}},clock=iter(range(1000)).__next__,sleep=lambda _:None)
   with self.assertRaisesRegex(RuntimeError,'process loss'):work.run(objects)
   journal.close();journal=lab_api.Journal(root/'journal',resume=True)
   work=storage_workload.Workload(api,journal,'node1','node-uid','10.245.1.0/24','172.30.56.3','worker',binding,factory,{'native':{'class':'','handler':''},'linux':{'class':'linux','handler':'linux'}},clock=iter(range(1000)).__next__,sleep=lambda _:None)
   changed=copy.deepcopy(objects);changed[0]['data']['value']='different'
   with self.assertRaises(ValueError):work.resume(changed)
   self.assertEqual(counts['stop'],1)
   result=work.resume(objects);self.assertEqual(len(result),2);self.assertEqual(counts['stop'],2);self.assertEqual(api.objects,{});self.assertEqual(len(api.deletes),3);journal.close()
 def test_rejects_unpinned_fixture_before_creation(self):
  class NoAPI:pass
  work=storage_workload.Workload(NoAPI(),None,'node','uid','10.0.0.0/24','172.30.56.3','worker',{},None,{})
  objects=[{'kind':'ConfigMap','metadata':{'name':'cfg'},'data':{'value':'config-fixture'}},{'kind':'Pod'},{'kind':'Pod'}]
  with self.assertRaises(ValueError):work.run(objects)
if __name__=='__main__':unittest.main()
