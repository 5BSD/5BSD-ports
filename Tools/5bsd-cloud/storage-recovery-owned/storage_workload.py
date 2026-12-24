"""Isolated emptyDir/ConfigMap recovery flow; not a live entry point."""
import hashlib,json,re,time
import ownership
from storage_lifecycle import FixtureRun

class Workload:
 def __init__(self,api,journal,node,node_uid,cidr,worker_ip,worker_hostname,worker_binding,worker_factory,runtime_expectations,clock=time.monotonic,sleep=time.sleep):
  self.api=api;self.journal=journal;self.node=node;self.node_uid=node_uid;self.cidr=cidr;self.worker_ip=worker_ip;self.worker_hostname=worker_hostname;self.worker_binding=worker_binding;self.worker_factory=worker_factory;self.runtime_expectations=runtime_expectations;self.clock=clock;self.sleep=sleep;self.fixture=FixtureRun(api,journal)
 def wait_ready(self,item,old=None,timeout=180):
  end=self.clock()+timeout
  while True:
   pod=ownership.require_owned(self.api,item);status=pod.get('status',{});containers=status.get('containerStatuses',[])
   if len(containers)==1 and any(c.get('type')=='Ready' and c.get('status')=='True' for c in status.get('conditions',[])):
    cs=containers[0];cid=cs.get('containerID','')
    if cid.startswith('cri-o://') and (old is None or (cid!=old and cs.get('restartCount',0)>0 and cs.get('lastState',{}).get('terminated',{}).get('containerID')==old)):return pod,cs
   if self.clock()>=end:raise RuntimeError('Pod readiness deadline')
   self.sleep(3)
 def probe(self,item,args):
  ownership.require_owned(self.api,item)
  return self.api.exec_probe(item['namespace'],item['name'],args)
 def runtime_binding(self,item,evidence,verifier):
  expected=self.runtime_expectations.get(item['name'])
  if not isinstance(expected,dict) or set(expected)!={'class','handler'}:raise ValueError('explicit runtime expectation required')
  pod=ownership.require_owned(self.api,item);name=expected['class'];handler=expected['handler']
  planned=self.expected_pods.get(item['name']);spec=pod.get('spec',{});actual=spec.get('containers',[])
  if planned is None or spec.get('nodeName')!=self.node or len(actual)!=1 or actual[0].get('image')!=planned['image'] or actual[0].get('imagePullPolicy')!='Never':raise RuntimeError('Pod image or node changed')
  statuses=pod.get('status',{}).get('containerStatuses',[])
  if len(statuses)!=1 or not statuses[0].get('containerID','').startswith('cri-o://'):raise RuntimeError('running container identity missing')
  if pod.get('spec',{}).get('runtimeClassName','')!=name:raise RuntimeError('Pod runtime class changed')
  if actual[0].get('securityContext',{}).get('runAsUser')!=planned['uid'] or actual[0].get('securityContext',{}).get('runAsGroup')!=planned['gid'] or actual[0].get('securityContext',{}).get('runAsNonRoot') is not True:raise RuntimeError('Pod non-root identity changed')
  uid=''
  if name:
   rc=self.api.get_runtime_class(name);meta=rc.get('metadata',{})
   if meta.get('name')!=name or not meta.get('uid') or rc.get('handler')!=handler:raise RuntimeError('RuntimeClass identity or handler mismatch')
   uid=meta['uid']
  elif handler!='':raise RuntimeError('default runtime must use empty CRI handler')
  sid=verifier.verify_runtime(item,handler,statuses[0]['containerID'].removeprefix('cri-o://'),planned['image'])
  return {'class':name,'handler':handler,'class_uid':uid,'sandbox_id':sid}
 def recover_stop(self,item,evidence,verifier):
  rows=self.journal.records();matches=[r for r in rows if r.get('state')=='workload-stop-intent' and r.get('uid')==item['uid']]
  if len(matches)!=1:raise RuntimeError('unique workload stop intent required')
  intent=matches[0]
  if any(r.get('state')=='workload-verified' and r.get('uid')==item['uid'] for r in rows):raise RuntimeError('workload already verified')
  if self.runtime_binding(item,evidence,verifier)!=intent['runtime']:raise RuntimeError('runtime binding changed')
  _,new=self.wait_ready(item,intent['old_container_id'])
  if self.probe(item,['read','/data/value']).strip()!=intent['value']:raise RuntimeError('emptyDir was not retained')
  self.journal.append(dict(intent,state='workload-verified',new_container_id=new['containerID']))
  return new
 def plan_digest(self,objects):
  plan={'objects':objects,'node':self.node,'node_uid':self.node_uid,'cidr':self.cidr,'worker_ip':self.worker_ip,'worker_hostname':self.worker_hostname,'worker_binding':self.worker_binding,'runtime_expectations':self.runtime_expectations}
  return hashlib.sha256(json.dumps(plan,sort_keys=True,separators=(',',':')).encode()).hexdigest()
 def validate_plan(self,objects):
  if len(objects)!=3 or [x.get('kind') for x in objects]!=['ConfigMap','Pod','Pod']:raise ValueError('expected ConfigMap followed by two Pods')
  self.expected_pods={}
  config_name=objects[0].get('metadata',{}).get('name')
  if objects[0].get('data',{}).get('value')!='config-fixture' or not config_name:raise ValueError('invalid ConfigMap fixture')
  for obj in objects[1:]:
   spec=obj.get('spec',{});expected=self.runtime_expectations.get(obj.get('metadata',{}).get('name'))
   if not isinstance(expected,dict) or set(expected)!={'class','handler'} or spec.get('runtimeClassName','')!=expected['class']:raise ValueError('runtime class expectation mismatch')
   containers=spec.get('containers',[]);volumes=spec.get('volumes',[])
   if spec.get('nodeName')!=self.node or len(containers)!=1 or containers[0].get('imagePullPolicy')!='Never' or not re.fullmatch(r'[^\s@]+@sha256:[0-9a-f]{64}',containers[0].get('image','')):raise ValueError('invalid node, container or unpinned image')
   sec=containers[0].get('securityContext',{})
   if not isinstance(sec.get('runAsUser'),int) or sec['runAsUser']<=0 or not isinstance(sec.get('runAsGroup'),int) or sec['runAsGroup']<=0 or sec.get('runAsNonRoot') is not True:raise ValueError('explicit non-root identity required')
   self.expected_pods[obj['metadata']['name']]={'image':containers[0]['image'],'uid':sec['runAsUser'],'gid':sec['runAsGroup']}
   mounts=containers[0].get('volumeMounts',[])
   if not any(v.get('name')=='data' and v.get('emptyDir')=={} for v in volumes) or not any(v.get('name')=='configuration' and v.get('configMap',{}).get('name')==config_name and v['configMap'].get('defaultMode')==438 for v in volumes):raise ValueError('invalid fixture volumes')
   if not any(m.get('name')=='data' and m.get('mountPath')=='/data' and not m.get('readOnly',False) for m in mounts) or not any(m.get('name')=='configuration' and m.get('mountPath')=='/config' and m.get('readOnly') is True for m in mounts):raise ValueError('invalid fixture mounts')
 def exercise(self,item,index):
  rows=self.journal.records();evidence_rows=[r for r in rows if r.get('state')=='pod-evidence' and r.get('uid')==item['uid']]
  if len(evidence_rows)>1:raise RuntimeError('ambiguous Pod evidence')
  if evidence_rows:
   evidence=evidence_rows[0];ownership.check_pod_evidence(self.api,item,evidence)
  else:
   self.wait_ready(item)
   evidence=ownership.capture_pod_evidence(self.journal,self.api,item,self.node,self.node_uid,self.cidr,self.worker_ip,self.worker_hostname,self.worker_binding,self.worker_factory)
  verifier=self.worker_factory(evidence)
  rows=self.journal.records();intents=[r for r in rows if r.get('state')=='workload-stop-intent' and r.get('uid')==item['uid']];verified=[r for r in rows if r.get('state')=='workload-verified' and r.get('uid')==item['uid']]
  if len(intents)>1 or len(verified)>1 or (verified and not intents):raise RuntimeError('ambiguous workload phase')
  if verified:
   expected=dict(intents[0],state='workload-verified',new_container_id=verified[0].get('new_container_id'))
   if verified[0]!=expected or not expected['new_container_id'] or self.runtime_binding(item,evidence,verifier)!=intents[0]['runtime']:raise RuntimeError('verified workload binding changed')
   return verifier
  if intents:
   self.recover_stop(item,evidence,verifier);return verifier
  _,cs=self.wait_ready(item);old=cs['containerID'];runtime=self.runtime_binding(item,evidence,verifier)
  if self.probe(item,['read','/config/value']).strip()!='config-fixture':raise RuntimeError('ConfigMap read mismatch')
  try:self.probe(item,['write','/config/value','must-not-change'])
  except RuntimeError as e:
   if 'read-only file system' not in str(e).lower():raise
  else:raise RuntimeError('ConfigMap write unexpectedly succeeded')
  if self.probe(item,['read','/config/value']).strip()!='config-fixture':raise RuntimeError('ConfigMap changed')
  value='retained-'+str(index);self.probe(item,['write','/data/value',value])
  if self.probe(item,['read','/data/value']).strip()!=value:raise RuntimeError('emptyDir write mismatch')
  ownership.check_pod_evidence(self.api,item,evidence)
  self.journal.append({'state':'workload-stop-intent','uid':item['uid'],'old_container_id':old,'value':value,'runtime':runtime})
  verifier.stop_container(item,old.removeprefix('cri-o://'))
  self.recover_stop(item,evidence,verifier)
  return verifier
 def finish(self,owned,objects):
  byname={(x['kind'],x['namespace'],x['name']):x for x in owned};verifiers={}
  for index,obj in enumerate(objects[1:]):
   key=('Pod',obj['metadata']['namespace'],obj['metadata']['name'])
   if key in byname:verifiers[byname[key]['uid']]=self.exercise(byname[key],index)
  for obj in reversed(objects):
   key=(obj['kind'],obj['metadata']['namespace'],obj['metadata']['name']);item=byname.get(key)
   if item:self.fixture.remove_and_verify(item,verifiers.get(item['uid']))
  return [{'uid':r['uid'],'oldContainerID':r['old_container_id'],'newContainerID':r['new_container_id']} for r in self.journal.records() if r.get('state')=='workload-verified']
 def run(self,objects):
  self.validate_plan(objects);owned=self.fixture.start(objects);self.journal.append({'state':'workload-plan','sha256':self.plan_digest(objects)})
  return self.finish(owned,objects)
 def resume(self,objects):
  self.validate_plan(objects);rows=self.journal.records();plans=[r for r in rows if r.get('state')=='workload-plan']
  if plans!=[{'state':'workload-plan','sha256':self.plan_digest(objects)}]:raise RuntimeError('missing or changed workload plan')
  # A delete acknowledged before the process exited may be verified, never replayed.
  latest={}
  for row in rows:
   if row.get('state') in ('created','deleting','delete-accepted','verified-deleted'):latest[(row['kind'],row['namespace'],row['name'])]=row
  expected={(x['kind'],x['metadata']['namespace'],x['metadata']['name']) for x in objects}
  ownership.resume(self.journal,self.api.expected_uid,self.api,allow_pending=True)
  if set(latest)!=expected:raise RuntimeError('incomplete fixture creation')
  if any(r['state']=='deleting' for r in latest.values()):raise RuntimeError('ambiguous delete requires inspection')
  if any(r['state'] in ('delete-accepted','verified-deleted') for r in latest.values()):
   verified={r['uid'] for r in rows if r.get('state')=='workload-verified'}
   if any(r['kind']=='Pod' and r['uid'] not in verified for r in latest.values()):raise RuntimeError('cleanup started before workload verification')
  for row in latest.values():
   if row['state']=='delete-accepted':
    item=dict(row,state='created');verifier=self.worker_factory(ownership.pod_evidence(self.journal,item)) if item['kind']=='Pod' else None
    ownership.verify_cleanup(self.journal,self.api,item,verifier)
  owned=self.fixture.restore()
  return self.finish(owned,objects)
