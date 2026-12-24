"""Read-only r16 identity checks; caller must supply pinned transports."""
import json
from manifests import NODE
NODE_UID='c7732114-c4ed-470c-a2fd-e759255862be'
CLUSTER='1d8a7c22-a67d-40c1-9091-b2bed0761ac2'
BASELINE={'r16-local-linux-v2':'e597eb4f-3f18-4728-abc0-995d20b35110','r16-local-native-v2':'1fb5fb6f-0ceb-4689-ade8-ad803cbf1dda'}
IMAGES=[('freebsd','7a6df689b11c7faa47fd8e4a1ee48a898da5dbcee7107a2178e1857e06402e74','localhost/5bsd-r16-native@sha256:ea21dcf744d640ec861110001a00579822eb60b67d04d720bca59068abd99515'),('linux','0d07263a90a639446854dd87b561e654402207317feacb76a4711b0f9ca07771','localhost/5bsd-r16-linux@sha256:0acfacc1a5f92e17496c3a820496889f3016a27e60100e4458a4f34f26178406')]
def verify(api,worker,graph,worker_binding):
 if api.expected_uid!=CLUSTER or api.control!={'endpoint':'127.0.0.1:25441','user':'root','kubeconfig':'/usr/local/etc/kubernetes/admin.conf','sudo':False} or api.binding!={'known_hosts':'0f687db422c5d2600bc558b60ede7029f8d33ffd9b1bc0cdcc6eb5f34baf9e54','id_ed25519':'9df1c7b98f11b90c2a14bb086e6d7c648a4d7ad8ccf35fe35e073fac7157c047'} or worker_binding!={'known_hosts':'991987f0c4320ffac76447e1b12e461c62b2b8a87f1984776c3bf5b70ece914b','id_ed25519':api.binding.get('id_ed25519')}:raise RuntimeError('transport binding mismatch')
 api.authenticate();n=api.get_node(NODE);m=n.get('metadata',{});s=n.get('status',{})
 if m.get('uid')!=NODE_UID or n.get('spec',{}).get('podCIDR')!='10.245.1.0/24' or not any(x.get('type')=='Ready' and x.get('status')=='True' for x in s.get('conditions',[])) or not any(x.get('type')=='InternalIP' and x.get('address')=='172.30.56.3' for x in s.get('addresses',[])):raise RuntimeError('node identity/readiness mismatch')
 c=api.request('get','/apis/storage.k8s.io/v1/csinodes/'+NODE)
 if not any(x.get('name')=='hostpath.csi.k8s.io' and x.get('nodeID')==NODE for x in c.get('spec',{}).get('drivers',[])):raise RuntimeError('CSI node registration missing')
 for name,uid in BASELINE.items():
  p=api.get('Pod','default',name)
  if p.get('metadata',{}).get('uid')!=uid or p.get('spec',{}).get('nodeName')!=NODE or p.get('status',{}).get('phase')!='Running':raise RuntimeError('baseline Pod changed')
 if graph().get('result')!='PASS':raise RuntimeError('probe graph mismatch')
 if worker(['sh','-c','test -f /tests/5bsd-cloud-disposable && hostname && sysctl -n kern.hostuuid']).splitlines()!=[NODE,'24d1a9c8-f76d-46b0-9efb-4d5ab74368ab']:raise RuntimeError('worker identity mismatch')
 for osname,imgid,digest in IMAGES:
  x=json.loads(worker(['crictl','--runtime-endpoint','unix:///var/run/crio/crio.sock','inspecti',imgid]));s=x['status'];spec=x['info']['imageSpec']
  if s.get('id')!=imgid or digest not in s.get('repoDigests',[]) or spec.get('os')!=osname or spec.get('architecture')!='amd64' or spec.get('config',{}).get('Cmd')!=['/probe','serve']:raise RuntimeError('image mismatch')
 return {'cluster_uid':CLUSTER,'node_uid':NODE_UID,'control':api.control,'credentials':api.binding,'worker_credentials':worker_binding}
