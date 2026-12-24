"""Authenticated lab transports; only CreateVolume is exposed on the CSI side."""
import json,re,sys
from pathlib import Path
sys.path.append(str(Path(__file__).resolve().parent.parent/'storage-recovery-owned'))
from lab_api import API,pinned_ssh,NAME
RES={'Pod':'pods','PersistentVolume':'persistentvolumes','PersistentVolumeClaim':'persistentvolumeclaims'}
class ClusterAPI(API):
 def path(self,kind,namespace,name=None):
  if kind not in RES or (name is not None and (not isinstance(name,str) or not NAME.fullmatch(name))):raise ValueError('invalid object path')
  if kind=='PersistentVolume':
   if namespace!='':raise ValueError('PV is cluster scoped')
   prefix='/api/v1/'+RES[kind]
  else:
   if namespace!='default':raise ValueError('unexpected namespace')
   prefix='/api/v1/namespaces/default/'+RES[kind]
  return prefix if name is None else prefix+'/'+name
 def create(self,obj):
  self.authenticate();return self.request('create',self.path(obj['kind'],obj['metadata'].get('namespace','')),obj)
 def get_optional(self,kind,namespace,name):
  self.authenticate();self.path(kind,namespace,name)
  cmd=self.kubectl()+([] if kind=='PersistentVolume' else ['-n',namespace])+['get',RES[kind],name,'--ignore-not-found','-o','json']
  text=self.execute(cmd);return json.loads(text) if text.strip() else None
 def logs(self,namespace,name):
  self.authenticate();self.path('Pod',namespace,name)
  return self.execute(self.kubectl()+['-n',namespace,'logs',name,'-c','probe'])
class CSICreate:
 def __init__(self,known_hosts,key,binding,runner=None):
  self.known_hosts=known_hosts;self.key=key;self.binding=binding;self.runner=runner
 def create(self,name):
  if not re.fullmatch(r'csi-cross-[0-9a-f]{24}',name):raise ValueError('invalid CSI name')
  # The fixed root-owned lab path and its parent are trusted; hash and identity
  # checks are point-in-time, not a fence against privileged mutation.
  script='''set -eu
[ "$(hostname)" = 5bsd-native-worker ]
[ "$(sysctl -n kern.hostuuid)" = 24d1a9c8-f76d-46b0-9efb-4d5ab74368ab ]
[ -f /tests/5bsd-cloud-disposable ]
[ "$(sha256 -q /tmp/csi-r20-qual-r1/volume-control)" = 303c7950bc76e75edbd00dec49c8d5950636d180d409ebedb11a694bda4e453d ]
exec /tmp/csi-r20-qual-r1/volume-control create /var/lib/kubelet/plugins/hostpath.csi.k8s.io/csi.sock "$1"
'''
  kw={} if self.runner is None else {'runner':self.runner}
  return json.loads(pinned_ssh(self.known_hosts,self.key,self.binding,'25443','root',['/bin/sh','-c',script,'csi-create',name],None,**kw))
