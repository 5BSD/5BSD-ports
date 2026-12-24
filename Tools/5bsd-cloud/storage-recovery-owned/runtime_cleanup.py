"""Read-only CRI and host-local cleanup verifier for the pinned lab worker."""
import ipaddress,json,re,subprocess
from pathlib import Path
from lab_api import pinned_ssh

HOSTNAME=re.compile(r'^[a-zA-Z0-9][a-zA-Z0-9.-]*$')
LEASE_ROOT='/var/run/cni/networks/matching-lab'
class WorkerVerifier:
 def __init__(self,known_hosts,key,binding,hostname,evidence,runner=subprocess.run):
  if not HOSTNAME.fullmatch(hostname):raise ValueError('invalid expected hostname')
  self.known_hosts=Path(known_hosts);self.key=Path(key);self.binding=binding;self.hostname=hostname;self.evidence=evidence;self.worker_ip=ipaddress.ip_address(evidence['worker_node_ip']);self.network=ipaddress.ip_network(evidence['pod_cidr'],strict=True);self.ip=ipaddress.ip_address(evidence['ip']);self.runner=runner
  if self.ip.version!=4 or self.ip not in self.network or self.worker_ip.version!=4:raise ValueError('invalid worker or Pod address')
  if evidence['worker_hostname']!=hostname or evidence['worker_binding']!=binding:raise ValueError('worker identity binding mismatch')
 def run(self,command):return pinned_ssh(self.known_hosts,self.key,self.binding,'25443','root',command,None,self.runner)
 def verify_worker(self):
  identity=self.run(['sh','-c','test -f /tests/5bsd-cloud-disposable && hostname'])
  if identity.strip()!=self.hostname:raise RuntimeError('worker identity mismatch')
  output=self.run(['/sbin/ifconfig','-a'])
  ips=re.findall(r'(?m)^\s*inet\s+(\d+\.\d+\.\d+\.\d+)(?:\s|$)',output)
  if str(self.worker_ip) not in ips:raise RuntimeError('worker node IP mismatch')
 def verify_runtime(self,item,handler,container_id,image_ref):
  self.verify_worker()
  data=json.loads(self.run(['crictl','--runtime-endpoint','unix:///var/run/crio/crio.sock','pods','-o','json']))
  if not isinstance(data,dict) or not isinstance(data.get('items'),list):raise RuntimeError('invalid CRI sandbox listing')
  matches=[s for s in data['items'] if isinstance(s,dict) and (s.get('metadata') or {}).get('uid')==item['uid']]
  if len(matches)!=1 or not re.fullmatch(r'[0-9a-f]{64}',matches[0].get('id','')):raise RuntimeError('unique Pod sandbox missing')
  sid=matches[0]['id'];data=json.loads(self.run(['crictl','--runtime-endpoint','unix:///var/run/crio/crio.sock','inspectp',sid]));status=data.get('status') or {}
  if status.get('id')!=sid or (status.get('metadata') or {}).get('uid')!=item['uid'] or (status.get('network') or {}).get('ip')!=self.evidence['ip'] or status.get('state')!='SANDBOX_READY' or status.get('runtimeHandler')!=handler:raise RuntimeError('sandbox runtime identity mismatch')
  if not re.fullmatch(r'[0-9a-f]{64}',container_id):raise RuntimeError('invalid container ID')
  obj=json.loads(self.run(['crictl','--runtime-endpoint','unix:///var/run/crio/crio.sock','inspect',container_id]));container=obj.get('status') or {};info=obj.get('info') or {}
  if container.get('id')!=container_id or container.get('state')!='CONTAINER_RUNNING' or container.get('imageRef')!=image_ref or info.get('sandboxID')!=sid:raise RuntimeError('container image or sandbox identity mismatch')
  return sid
 def stop_container(self,item,container_id):
  if any(item.get(k)!=self.evidence.get(k) for k in ('kind','name','namespace','token','uid')):raise RuntimeError('Pod identity evidence mismatch')
  if not re.fullmatch(r'[0-9a-f]{64}',container_id):raise ValueError('invalid CRI container ID')
  self.verify_worker()
  data=json.loads(self.run(['crictl','--runtime-endpoint','unix:///var/run/crio/crio.sock','ps','-o','json']))
  if not isinstance(data,dict) or not isinstance(data.get('containers'),list):raise RuntimeError('invalid CRI container listing')
  matches=[c for c in data['containers'] if isinstance(c,dict) and c.get('id')==container_id]
  if len(matches)!=1 or matches[0].get('labels',{}).get('io.kubernetes.pod.uid')!=item['uid']:raise RuntimeError('CRI container ownership mismatch')
  return self.run(['crictl','--runtime-endpoint','unix:///var/run/crio/crio.sock','stop','--timeout','10',container_id])
 def __call__(self,item):
  if not isinstance(item.get('uid'),str) or not item['uid'] or any(item.get(k)!=self.evidence.get(k) for k in ('kind','name','namespace','token','uid')):raise RuntimeError('Pod identity evidence mismatch')
  self.verify_worker()
  output=self.run(['crictl','--runtime-endpoint','unix:///var/run/crio/crio.sock','pods','-o','json'])
  data=json.loads(output)
  if not isinstance(data,dict) or not isinstance(data.get('items'),list):raise RuntimeError('invalid CRI sandbox listing')
  for sandbox in data['items']:
   if not isinstance(sandbox,dict) or not isinstance(sandbox.get('metadata'),dict) or not isinstance(sandbox['metadata'].get('uid'),str):raise RuntimeError('invalid CRI sandbox metadata')
   if sandbox['metadata']['uid']==item['uid']:return False
  script='test -d "$1" && test ! -L "$1" || exit 3; if test -e "$2" || test -L "$2"; then printf present; else printf absent; fi'
  lease=self.run(['sh','-c',script,'sh',LEASE_ROOT,LEASE_ROOT+'/'+str(self.ip)])
  if lease not in ('present','absent'):raise RuntimeError('invalid lease response')
  return lease=='absent'
