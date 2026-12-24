"""Owned Kubernetes fixture lifecycle; API callbacks must authenticate the cluster."""
import copy
import secrets
import time

LABEL = '5bsd.io/storage-qualification-owner'

class OwnershipError(RuntimeError):
 pass

def create_owned(api, objects, persist, token=None):
 """Create individually, never apply. Persist each server-confirmed UID immediately.

 A lost create response is ambiguous: do not adopt by name or clean up automatically.
 The caller must preserve the intent record and resolve it against authenticated API.
 """
 token = token or secrets.token_hex(16)
 owned = []
 for source in objects:
  obj = copy.deepcopy(source)
  meta = obj.setdefault('metadata', {})
  if not meta.get('name') or not meta.get('namespace') or LABEL in meta.get('labels', {}):
   raise OwnershipError('invalid fixture identity or reserved label')
  meta.setdefault('labels', {})[LABEL] = token
  intent = {'kind': obj['kind'], 'name': meta['name'], 'namespace': meta['namespace'], 'token': token, 'state': 'creating'}
  persist(intent)
  made = api.create(obj)
  m = made.get('metadata', {})
  if made.get('kind') != obj['kind'] or m.get('name') != meta['name'] or m.get('namespace') != meta['namespace'] or m.get('labels', {}).get(LABEL) != token or not m.get('uid'):
   raise OwnershipError('create response identity mismatch')
  intent.update(uid=m['uid'], state='created')
  persist(intent)
  owned.append(copy.deepcopy(intent))
 return owned

def require_owned(api, item):
 current = api.get(item['kind'], item['namespace'], item['name'])
 m = current.get('metadata', {})
 if current.get('kind') != item['kind'] or m.get('name') != item['name'] or m.get('namespace') != item['namespace'] or m.get('uid') != item['uid'] or m.get('labels', {}).get(LABEL) != item['token']:
  raise OwnershipError('object identity changed')
 return current

def delete_owned(api, item):
 require_owned(api, item)
 # Server-side precondition closes the GET-to-delete replacement race.
 return api.delete(item['kind'], item['namespace'], item['name'], {'apiVersion':'v1','kind':'DeleteOptions','preconditions':{'uid':item['uid']}})

def begin(journal, cluster_uid, objects, api, token=None):
 if not cluster_uid or api.expected_uid != cluster_uid or not api.binding:raise OwnershipError('cluster binding missing')
 journal.append({'state':'header','version':1,'cluster_uid':cluster_uid,'control':api.control,'credentials':api.binding})
 return create_owned(api,objects,journal.append,token)

def resume(journal, cluster_uid, api, allow_pending=False):
 """Read a complete journal and revalidate known objects; never adopt uncertain creates."""
 rows=journal.records()
 if not rows or rows[0] != {'state':'header','version':1,'cluster_uid':cluster_uid,'control':api.control,'credentials':api.binding} or api.expected_uid != cluster_uid:
  raise OwnershipError('journal cluster binding mismatch')
 entries={};phases={};plan_seen=False
 for row in rows[1:]:
  if not isinstance(row,dict):raise OwnershipError('invalid record')
  state=row.get('state');base={'kind','name','namespace','token','state'}
  if state=='workload-plan':
   if plan_seen or set(row)!={'state','sha256'} or not isinstance(row['sha256'],str) or len(row['sha256'])!=64:raise OwnershipError('invalid workload plan')
   plan_seen=True;continue
  if state in ('workload-stop-intent','workload-verified'):
   required={'state','uid','old_container_id','value','runtime'}|({'new_container_id'} if state=='workload-verified' else set())
   if not plan_seen or set(row)!=required or not isinstance(row['runtime'],dict) or not all(isinstance(row[x],str) and row[x] for x in ('uid','old_container_id','value')) or not any(e.get('uid')==row['uid'] and e.get('state')=='created' for e in entries.values()):raise OwnershipError('invalid workload record')
   previous=phases.get(row['uid'])
   if state=='workload-stop-intent':
    if previous is not None:raise OwnershipError('duplicate workload intent')
   elif previous is None or previous.get('state')!='workload-stop-intent' or any(row[k]!=previous[k] for k in ('uid','old_container_id','value','runtime')) or not isinstance(row['new_container_id'],str) or not row['new_container_id'] or row['new_container_id']==row['old_container_id']:raise OwnershipError('invalid workload completion')
   phases[row['uid']]=row
   continue
  if state=='pod-evidence':
   if set(row)!=base|{'uid','ip','node','node_uid','pod_cidr','worker_node_ip','worker_hostname','worker_binding'}:raise OwnershipError('invalid pod evidence')
   key=(row['kind'],row['namespace'],row['name']);prev=entries.get(key)
   if prev is None or prev['state']!='created' or any(prev[k]!=row[k] for k in ('kind','namespace','name','token','uid')) or row['kind']!='Pod' or not isinstance(row['worker_binding'],dict) or set(row['worker_binding'])!={'known_hosts','id_ed25519'} or any(not isinstance(row[k],str) or not row[k] for k in ('ip','node','node_uid','pod_cidr','worker_node_ip','worker_hostname')):raise OwnershipError('pod evidence identity mismatch')
   continue
  if state not in ('creating','created','deleting','delete-accepted','verified-deleted') or set(row)!=(base if state=='creating' else base|{'uid'}):raise OwnershipError('invalid record schema')
  if any(not isinstance(row[k],str) or not row[k] for k in base):raise OwnershipError('invalid record identity')
  if state!='creating' and (not isinstance(row['uid'],str) or not row['uid']):raise OwnershipError('invalid UID')
  key=(row['kind'],row['namespace'],row['name']);previous=entries.get(key)
  if state=='creating':
   if previous is not None:raise OwnershipError('duplicate creation')
  else:
   expected={'created':'creating','deleting':'created','delete-accepted':'deleting','verified-deleted':'delete-accepted'}[state]
   if previous is None or previous['state']!=expected or any(previous[k]!=row[k] for k in ('kind','namespace','name','token')) or (expected!='creating' and previous['uid']!=row['uid']):raise OwnershipError('invalid lifecycle transition')
  entries[key]=row
 if not allow_pending and any(x['state'] in ('creating','deleting','delete-accepted') for x in entries.values()):raise OwnershipError('ambiguous operation or accepted deletion requires inspection')
 owned=[x for x in entries.values() if x['state']=='created']
 for item in owned:require_owned(api,item)
 return owned

def pod_evidence(journal, item):
 rows=[r for r in journal.records() if r.get('state')=='pod-evidence' and all(r.get(k)==item.get(k) for k in ('kind','name','namespace','token','uid'))]
 if len(rows)!=1:raise OwnershipError('exactly one Pod evidence record required')
 return rows[0]

def check_pod_evidence(api,item,evidence):
 import ipaddress
 pod=require_owned(api,item);node=api.get_node(evidence['node']);meta=node.get('metadata',{});spec=node.get('spec',{})
 if meta.get('name')!=evidence['node'] or meta.get('uid')!=evidence['node_uid'] or spec.get('podCIDR')!=evidence['pod_cidr'] or not any(a.get('type')=='InternalIP' and a.get('address')==evidence['worker_node_ip'] for a in node.get('status',{}).get('addresses',[]) if isinstance(a,dict)) or pod.get('spec',{}).get('nodeName')!=evidence['node'] or pod.get('status',{}).get('podIP')!=evidence['ip']:
  raise OwnershipError('Pod or node evidence changed')
 try:
  network=ipaddress.ip_network(evidence['pod_cidr'],strict=True);ip=ipaddress.ip_address(evidence['ip'])
  if ip.version!=4 or ip not in network:raise ValueError('invalid address')
 except ValueError as e:raise OwnershipError('invalid Pod evidence address') from e

def cleanup(journal,api,item):
 if item['kind']=='Pod':check_pod_evidence(api,item,pod_evidence(journal,item))
 else:require_owned(api,item)
 pending=dict(item,state='deleting');journal.append(pending)
 # Conditional delete prevents removing a replacement after the identity read.
 api.delete(item['kind'],item['namespace'],item['name'],{'apiVersion':'v1','kind':'DeleteOptions','preconditions':{'uid':item['uid']}})
 journal.append(dict(item,state='delete-accepted'))


def verify_cleanup(journal,api,item,runtime_clean,timeout=180,clock=time.monotonic,sleep=time.sleep):
 """Wait for API absence and UID-specific CRI/IPAM cleanup; preserve on timeout."""
 rows=journal.records()
 header={'state':'header','version':1,'cluster_uid':api.expected_uid,'control':api.control,'credentials':api.binding}
 if not rows or rows[0]!=header or not any(row==dict(item,state='delete-accepted') for row in rows):raise OwnershipError('cleanup journal binding missing')
 if item['kind']=='Pod':
  from runtime_cleanup import WorkerVerifier
  evidence=pod_evidence(journal,item)
  if not isinstance(runtime_clean,WorkerVerifier) or runtime_clean.evidence!=evidence:raise OwnershipError('worker verifier does not match Pod evidence')
 deadline=clock()+timeout
 while True:
  current=api.get_optional(item['kind'],item['namespace'],item['name'])
  if current is not None and current.get('metadata',{}).get('uid')!=item['uid']:raise OwnershipError('deleted object name reused')
  if item['kind']=='Pod':
   node=api.get_node(evidence['node'])
   if node.get('metadata',{}).get('uid')!=evidence['node_uid'] or node.get('spec',{}).get('podCIDR')!=evidence['pod_cidr'] or not any(a.get('type')=='InternalIP' and a.get('address')==evidence['worker_node_ip'] for a in node.get('status',{}).get('addresses',[]) if isinstance(a,dict)):raise OwnershipError('node identity changed during cleanup')
  if current is None and (item['kind']!='Pod' or runtime_clean(item) is True):
   journal.append(dict(item,state='verified-deleted'));return
  if clock()>=deadline:raise OwnershipError('object, sandbox or lease cleanup not verified before timeout')
  sleep(3)


def capture_pod_evidence(journal,api,item,expected_node,expected_node_uid,pod_cidr,worker_ip,worker_hostname,worker_binding,worker_factory):
 import ipaddress
 if item.get('kind')!='Pod':raise OwnershipError('Pod required')
 pod=require_owned(api,item);node=api.get_node(expected_node)
 meta=node.get('metadata',{});spec=node.get('spec',{})
 if meta.get('name')!=expected_node or meta.get('uid')!=expected_node_uid or spec.get('podCIDR')!=str(ipaddress.ip_network(pod_cidr,strict=True)) or pod.get('spec',{}).get('nodeName')!=expected_node:
  raise OwnershipError('node identity or PodCIDR mismatch')
 try:ip=ipaddress.ip_address(pod['status']['podIP'])
 except (ValueError,KeyError,TypeError) as e:raise OwnershipError('invalid Pod IP') from e
 if ip.version!=4 or ip not in ipaddress.ip_network(pod_cidr,strict=True):raise OwnershipError('Pod IP outside node CIDR')
 if str(ipaddress.ip_address(worker_ip))!=worker_ip or not any(a.get('type')=='InternalIP' and a.get('address')==worker_ip for a in node.get('status',{}).get('addresses',[]) if isinstance(a,dict)):raise OwnershipError('node InternalIP mismatch')
 evidence=dict(item,state='pod-evidence',ip=str(ip),node=expected_node,node_uid=expected_node_uid,pod_cidr=str(ipaddress.ip_network(pod_cidr,strict=True)),worker_node_ip=worker_ip,worker_hostname=worker_hostname,worker_binding=worker_binding)
 from runtime_cleanup import WorkerVerifier
 verifier=worker_factory(evidence)
 if not isinstance(verifier,WorkerVerifier) or verifier.evidence!=evidence:raise OwnershipError('worker verifier binding mismatch')
 verifier.verify_worker()
 journal.append(evidence);return evidence
