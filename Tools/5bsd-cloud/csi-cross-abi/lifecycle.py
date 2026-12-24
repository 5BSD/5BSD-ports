"""One-shot retained-volume experiment. Failure leaves all owned state intact."""
import time,ipaddress
from owned import create_volume,create_object,delete_object,OwnershipError,LABEL

def require(api,r):
 o=api.get(r['kind'],r['namespace'],r['name']);m=o.get('metadata',{})
 if o.get('kind')!=r['kind'] or m.get('uid')!=r['uid'] or m.get('name')!=r['name'] or m.get('namespace','')!=r['namespace'] or m.get('labels',{}).get(LABEL)!=r['owner']:raise OwnershipError('object identity changed')
 return o

def wait_for(check,timeout,clock,sleep):
 deadline=clock()+timeout
 while True:
  x=check()
  if x:return x
  if clock()>=deadline:raise OwnershipError('timed out; resources retained')
  sleep(3)

def run(journal,api,driver,token,preflight,worker_factory,clock=time.monotonic,sleep=time.sleep):
 # Caller supplies a concrete read-only preflight that must raise on failure.
 binding=preflight()
 if not isinstance(binding,dict) or not binding:raise OwnershipError('preflight binding required')
 journal.append({'state':'header','version':1,'binding':binding,'owner':token})
 pv,pvc,pods,value=create_volume(journal,driver,token)
 pvrec=create_object(journal,api,pv,token);pvcrec=create_object(journal,api,pvc,token)
 def bound():
  p=require(api,pvrec);c=require(api,pvcrec)
  claim=p.get('spec',{}).get('claimRef',{})
  return c.get('status',{}).get('phase')=='Bound' and c.get('spec',{}).get('volumeName')==pvrec['name'] and claim.get('uid')==pvcrec['uid'] and p.get('spec',{}).get('csi',{}).get('volumeHandle')==pv['spec']['csi']['volumeHandle']
 wait_for(bound,300,clock,sleep)
 for index,pod in enumerate(pods):
  if not bound():raise OwnershipError('PV/PVC binding changed')
  rec=create_object(journal,api,pod,token)
  def terminal():
   o=require(api,rec);phase=o.get('status',{}).get('phase')
   if phase=='Failed':raise OwnershipError('Pod failed; resources retained')
   return o if phase=='Succeeded' else None
  o=wait_for(terminal,900,clock,sleep)
  expected=pod['spec']; actual=o.get('spec',{})
  if actual.get('nodeName')!=expected['nodeName'] or actual.get('volumes')!=expected['volumes'] or actual.get('containers',[{}])[0].get('image')!=expected['containers'][0]['image'] or actual.get('containers',[{}])[0].get('command')!=expected['containers'][0]['command'] or actual.get('containers',[{}])[0].get('imagePullPolicy')!='Never':raise OwnershipError('Pod spec changed')
  statuses=o.get('status',{}).get('containerStatuses',[])
  if len(statuses)!=1 or statuses[0].get('name')!='probe' or statuses[0].get('state',{}).get('terminated',{}).get('exitCode')!=0:raise OwnershipError('Pod exit not verified')
  # Recheck immediately before logs and again before trusting result.
  require(api,rec);out=api.logs(rec['namespace'],rec['name']);require(api,rec)
  if index and out.strip()!=value:raise OwnershipError('readback mismatch')
  ip=o.get('status',{}).get('podIP','')
  try:
   if ipaddress.ip_address(ip) not in ipaddress.ip_network('10.245.1.0/24'):raise ValueError('outside CIDR')
  except ValueError as e:raise OwnershipError('invalid Pod IP') from e
  evidence={'kind':'Pod','name':rec['name'],'namespace':rec['namespace'],'uid':rec['uid'],'token':token,'ip':ip,'node':'5bsd-native-worker','node_uid':'c7732114-c4ed-470c-a2fd-e759255862be','pod_cidr':'10.245.1.0/24','worker_node_ip':'172.30.56.3','worker_hostname':'5bsd-native-worker','worker_binding':binding['worker_credentials']}
  verifier=worker_factory(evidence);verifier.verify_worker()
  node=api.get_node('5bsd-native-worker')
  if node.get('metadata',{}).get('uid')!=evidence['node_uid'] or node.get('spec',{}).get('podCIDR')!=evidence['pod_cidr'] or not any(x.get('type')=='InternalIP' and x.get('address')==evidence['worker_node_ip'] for x in node.get('status',{}).get('addresses',[])):raise OwnershipError('node identity changed before delete')
  journal.append(dict(evidence,state='pod-evidence'))
  journal.append({'state':'pod-verified','uid':rec['uid'],'name':rec['name'],'phase':'Succeeded','readback':index>0})
  delete_object(journal,api,rec)
  def gone():
   node=api.get_node('5bsd-native-worker')
   if node.get('metadata',{}).get('uid')!=evidence['node_uid'] or node.get('spec',{}).get('podCIDR')!=evidence['pod_cidr'] or not any(x.get('type')=='InternalIP' and x.get('address')==evidence['worker_node_ip'] for x in node.get('status',{}).get('addresses',[])):raise OwnershipError('node identity changed during cleanup')
   current=api.get_optional('Pod',rec['namespace'],rec['name'])
   if current is not None and current.get('metadata',{}).get('uid')!=rec['uid']:raise OwnershipError('Pod name reused')
   return current is None and verifier({'kind':'Pod','name':rec['name'],'namespace':rec['namespace'],'uid':rec['uid'],'token':token}) is True
  wait_for(gone,300,clock,sleep);journal.append(dict(rec,state='verified-deleted'))
 # Delete API objects only; CSI data remains retained. Verify UID-bound deletion.
 if not bound():raise OwnershipError('PV/PVC binding changed before cleanup')
 for rec in (pvcrec,pvrec):
  delete_object(journal,api,rec)
  def absent():
   o=api.get_optional(rec['kind'],rec['namespace'],rec['name'])
   if o is not None and o.get('metadata',{}).get('uid')!=rec['uid']:raise OwnershipError('object name reused')
   return o is None
  wait_for(absent,300,clock,sleep);journal.append(dict(rec,state='verified-deleted'))
 journal.append({'state':'workload-complete','volume_id':pv['spec']['csi']['volumeHandle'],'retained':True})
 return {'result':'PASS','volume_id':pv['spec']['csi']['volumeHandle'],'retained':True}
