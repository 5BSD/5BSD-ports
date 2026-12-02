#!/usr/bin/env python3
"""Read-only guest runtime, route, and cleanup inventory for disposable cross-node labs."""
import argparse,hashlib,ipaddress,json,os,re,stat,subprocess,sys
from pathlib import Path

def require(value,msg):
 if not value:raise RuntimeError(msg)

class Incomplete(RuntimeError):
 def __init__(self, evidence, missing):
  self.evidence=evidence;self.missing=missing
  super().__init__('required observations unavailable: '+', '.join(missing))

def default_runtime_evidence(data,node_os='Linux'):
 if node_os=='Linux':
  config=(data.get('config') or {}).get('containerd') or {};name=config.get('defaultRuntimeName')
  require(isinstance(name,str) and bool(name),'containerd default runtime missing')
  runtime=(config.get('runtimes') or {}).get(name) or {};runtime_type=runtime.get('runtimeType')
  require(isinstance(runtime_type,str) and bool(runtime_type),'containerd default runtime type missing')
  evidence={'default_runtime_name':name,'runtime_type':runtime_type}
 elif node_os=='FreeBSD':
  config=(data.get('config') or {}).get('crio') or {};name=config.get('DefaultRuntime')
  require(name=='ocijail','CRI-O default runtime is not ocijail')
  runtime=(config.get('Runtimes') or {}).get(name) or {};path=runtime.get('RuntimePath')
  require(isinstance(path,str) and os.path.isabs(path),'CRI-O default runtime path missing')
  evidence={'default_runtime_name':name,'runtime_path':path}
 else:raise RuntimeError('unsupported default runtime platform')
 require(any(x.get('name')==name for x in (data.get('runtimeHandlers') or [])),'default runtime not advertised by CRI')
 return evidence

def verify_default_unchanged(observed,previous):
 require(observed==previous,'containerd default runtime changed')

def verify_default_sandbox(sandbox,expected):
 actual=(sandbox.get('info') or {}).get('runtimeType')
 require(actual==expected['runtime_type'],'sandbox runtime type differs from configured default')
 return actual

def image_evidence(data,reference,expected_os):
 require(isinstance(data,dict),'invalid image inspect')
 status=data.get('status') or {};spec=(data.get('info') or {}).get('imageSpec') or {}
 require(reference in (status.get('repoDigests') or []),'requested digest absent from CRI image inspection')
 image_id=status.get('id');require(isinstance(image_id,str) and re.fullmatch(r'(?:sha256:)?[0-9a-f]{64}',image_id),'image ID unavailable')
 require(spec.get('os')==expected_os and spec.get('architecture') in ('amd64','arm64'),'image platform mismatch or unavailable')
 return {'reference':reference,'image_id':image_id,'os':spec['os'],'architecture':spec['architecture']}

def sandbox_evidence(data,uid,ip,expected_handler):
 status=data.get('status') or {};metadata=status.get('metadata') or {}
 require(metadata.get('uid')==uid and (status.get('network') or {}).get('ip')==ip,'sandbox UID/IP mismatch')
 require(status.get('state')=='SANDBOX_READY','sandbox not ready')
 require('runtimeHandler' in status and status['runtimeHandler']==expected_handler,'runtime handler missing or mismatched')
 require(isinstance(status.get('id'),str) and bool(status['id']),'sandbox ID missing')
 return {'sandbox_id':status['id'],'runtime_handler':status['runtimeHandler']}

def container_evidence(data,container_id,sandbox_id,image_id,name,node_os='FreeBSD',image_reference=None):
 status=data.get('status') or {};info=data.get('info') or {};metadata=status.get('metadata') or {}
 require(status.get('id')==container_id and info.get('sandboxID')==sandbox_id,'container/sandbox identity mismatch')
 require(metadata.get('name')==name and status.get('state')=='CONTAINER_RUNNING','container name or state mismatch')
 observed=status.get('imageId')
 if isinstance(observed,str) and observed:
  require(observed.removeprefix('sha256:')==image_id.removeprefix('sha256:'),'running container image ID mismatch')
  proof={'image_id':observed,'image_identity_source':'CRI imageId'}
 else:
  require(node_os=='Linux' and image_reference is not None and status.get('imageRef')==image_reference,'running container image reference mismatch or unavailable')
  proof={'image_id':None,'image_ref':image_reference,'image_identity_source':'CRI imageRef; container imageId unavailable'}
 root=((info.get('runtimeSpec') or {}).get('root') or {}).get('path')
 if isinstance(root,str) and os.path.isabs(root) and os.path.realpath(root)==root:
  proof.update({'root':root,'root_source':'runtimeSpec'})
 else:
  pid=info.get('pid');require(node_os=='Linux' and root=='rootfs' and isinstance(pid,int) and pid>1,'unavailable container root and process identity')
  proof.update({'pid':pid,'root_source':'linux-proc-pid-root'})
 proof.update({'id':container_id,'name':name})
 return proof

def proc_start(pid):
 require(isinstance(pid,int) and pid>1,'invalid process PID')
 content=Path('/proc/%d/stat'%pid).read_text();idx=content.rfind(')')
 require(idx>0,'malformed proc stat')
 fields=content[idx+1:].split();require(len(fields)>19 and fields[19].isdigit(),'missing proc start time')
 return fields[19]

def hash_proc_file(pid,name):
 require(name in ('probe','udp-probe') and hasattr(os,'O_NOFOLLOW'),'unsafe probe name or open flags')
 before_start=proc_start(pid)
 rootfd=os.open('/proc/%d/root'%pid,os.O_RDONLY|os.O_DIRECTORY)
 try:
  filefd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=rootfd)
  try:
   before=os.fstat(filefd);require(stat.S_ISREG(before.st_mode),'probe is not regular');h=hashlib.sha256()
   while True:
    block=os.read(filefd,1048576)
    if not block:break
    h.update(block)
   after=os.fstat(filefd)
   require((before.st_ino,before.st_dev,before.st_size,before.st_mtime_ns,before.st_ctime_ns)==(after.st_ino,after.st_dev,after.st_size,after.st_mtime_ns,after.st_ctime_ns),'probe file changed during measurement')
   require(proc_start(pid)==before_start,'container process changed during measurement')
   return h.hexdigest()
  finally:os.close(filefd)
 finally:os.close(rootfd)

def hash_root_file(root,name):
 require(name in ('probe','udp-probe'),'unexpected probe name')
 # Open each component without following symlinks; fail on runtimes that do not
 # expose a canonical local root. This measures the present file, not exec pages.
 flags=os.O_RDONLY|getattr(os,'O_DIRECTORY',0)|getattr(os,'O_NOFOLLOW',0)
 require(hasattr(os,'O_NOFOLLOW') and hasattr(os,'O_DIRECTORY'),'safe open flags unavailable')
 fd=os.open('/',flags)
 try:
  for part in Path(root).parts[1:]:
   nxt=os.open(part,flags,dir_fd=fd);os.close(fd);fd=nxt
  filefd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=fd)
  try:
   before=os.fstat(filefd);require(stat.S_ISREG(before.st_mode),'probe is not regular')
   h=hashlib.sha256()
   while True:
    block=os.read(filefd,1048576)
    if not block:break
    h.update(block)
   after=os.fstat(filefd)
   require((before.st_ino,before.st_dev,before.st_size,before.st_mtime_ns,before.st_ctime_ns)==(after.st_ino,after.st_dev,after.st_size,after.st_mtime_ns,after.st_ctime_ns),'probe file changed during measurement')
   return h.hexdigest()
  finally:os.close(filefd)
 finally:os.close(fd)

def linux_route_evidence(exact,lookup,peer_cidr,gateway,interface):
 peer=ipaddress.IPv4Network(peer_cidr,strict=True)
 require(peer.num_addresses>2,'peer CIDR requires usable IPv4 addresses')
 require(isinstance(exact,list) and len(exact)==1 and exact[0].get('dst')==str(peer) and exact[0].get('gateway')==gateway and exact[0].get('dev')==interface,'exact route mismatch')
 require(isinstance(lookup,list) and len(lookup)==1 and lookup[0].get('gateway')==gateway and lookup[0].get('dev')==interface,'route lookup mismatch')
 return {'peer_cidr':str(peer),'sample_destination':str(peer.network_address+1),'gateway':gateway,'interface':interface}

def bsd_route_evidence(output,peer_cidr,gateway,interface):
 peer=ipaddress.IPv4Network(peer_cidr,strict=True);require(peer.num_addresses>2,'peer CIDR requires usable IPv4 addresses')
 fields={}
 for line in output.splitlines():
  m=re.match(r'^\s*(route to|destination|mask|gateway|interface):\s*(\S+)\s*$',line)
  if m:
   require(m.group(1) not in fields,'duplicate route field');fields[m.group(1)]=m.group(2)
 require(fields.get('route to')==str(peer.network_address+1) and fields.get('destination')==str(peer.network_address) and fields.get('mask')==str(peer.netmask) and fields.get('gateway')==gateway and fields.get('interface')==interface,'5BSD route mismatch')
 return {'peer_cidr':str(peer),'sample_destination':fields['route to'],'gateway':gateway,'interface':interface}

def sandbox_ids(data,uid):
 require(isinstance(data,dict) and isinstance(data.get('items'),list),'malformed CRI pod inventory')
 result=[]
 for pod in data['items']:
  require(isinstance(pod,dict) and isinstance(pod.get('metadata'),dict) and isinstance(pod['metadata'].get('uid'),str) and pod['metadata']['uid'] and isinstance(pod.get('id'),str) and pod['id'],'malformed sandbox identity')
  if pod['metadata']['uid']==uid:result.append(pod['id'])
 return result

def lease_present(directory,ip):
 ip=str(ipaddress.IPv4Address(ip))
 require(directory.is_absolute(),'absolute lease directory required')
 for p in [directory]+list(directory.parents)[:-1]:
  st=os.lstat(p);require(not stat.S_ISLNK(st.st_mode),'symlink in lease directory path')
  require(stat.S_ISDIR(st.st_mode),'lease path component not directory')
 try:
  st=os.lstat(directory/ip)
 except FileNotFoundError:return False
 require(stat.S_ISREG(st.st_mode),'unexpected IP lease file type')
 return True

def handle(req,cfg,run):
 require(os.geteuid()==0,'root required')
 require(Path(cfg['marker']).is_file() and not Path(cfg['marker']).is_symlink(),'disposable marker absent')
 require(run(['hostname']).strip()==cfg['node'],'guest hostname mismatch')
 for field in ('node','runtime_endpoint'):
  require(req.get(field)==cfg[field],'request '+field+' mismatch')
 if req.get('mode') in ('preflight','cleanup'):require(req.get('pod_cidr')==cfg['pod_cidr'],'request pod_cidr mismatch')
 ipaddress.IPv4Network(cfg['pod_cidr'],strict=True)
 require(req.get('mode') in ('preflight','inspect','cleanup'),'unsupported inventory mode')
 if req.get('mode') in ('preflight','inspect'):
  actual_os=run(['uname','-s']).strip();require(actual_os==cfg['node_os'],'guest OS mismatch')
  require(req.get('runtime_handler')==cfg['runtime_handler'] and req.get('runtime_class')==cfg['runtime_class'] and req.get('image_os')==cfg['image_os'],'runtime class, handler or image OS expectation mismatch')
  ce=req.get('runtime_class_evidence') or {}
  cri=[cfg['crictl'],'--runtime-endpoint',cfg['runtime_endpoint'],'--timeout',str(cfg['cri_timeout'])+'s']
  default_runtime=None
  if cfg['runtime_class'] is None:
   require(actual_os in ('Linux','FreeBSD') and cfg['runtime_handler']=='' and ce=={'mode':'default-'+actual_os.lower()},'unsupported default runtime evidence')
   default_runtime=default_runtime_evidence(json.loads(run(cri+['info'])),actual_os)
   if req['mode']=='inspect':verify_default_unchanged(default_runtime,req.get('default_runtime_evidence'))
  else:
   require(ce.get('name')==cfg['runtime_class'] and ce.get('handler')==cfg['runtime_handler'] and bool(ce.get('uid')) and bool(ce.get('resourceVersion')),'coordinator RuntimeClass evidence mismatch')
  expected_image=cfg['image'];require(req.get('image')==expected_image,'image reference mismatch')
  image=image_evidence(json.loads(run(cri+['inspecti',expected_image])),expected_image,cfg['image_os'])
  evidence={'node':cfg['node'],'node_os':actual_os,'image':image,'coordinator_runtime_class':ce}
  if default_runtime is not None:evidence['default_runtime']=default_runtime
  if req['mode']=='inspect':
   uid=req.get('pod_uid');ip=req.get('pod_ip');require(isinstance(uid,str) and re.fullmatch(r'[0-9a-f-]{36}',uid),'invalid pod UID')
   require(ipaddress.IPv4Address(ip) in ipaddress.IPv4Network(cfg['pod_cidr']),'IP outside configured PodCIDR')
   pods=json.loads(run(cri+['pods','-o','json']));ids=sandbox_ids(pods,uid);require(len(ids)==1,'expected exactly one sandbox for UID')
   sandbox=json.loads(run(cri+['inspectp',ids[0]]))
   evidence.update(sandbox_evidence(sandbox,uid,ip,cfg['runtime_handler']))
   if default_runtime is not None:
    if actual_os=='Linux':
     actual_type=verify_default_sandbox(sandbox,default_runtime)
     evidence['sandbox_runtime_type']=actual_type
    else:evidence['handler_evidence']='CRI-O configured ocijail default; sandbox requested default; actual executed runtime binary not independently observed'
   require(evidence['sandbox_id']==ids[0],'sandbox ID mismatch')
   listing=json.loads(run(cri+['ps','-a','--pod',ids[0],'-o','json']))
   require(isinstance(listing,dict) and isinstance(listing.get('containers'),list),'invalid CRI container inventory')
   selected={}
   for item in listing['containers']:
    require(isinstance(item,dict) and isinstance(item.get('id'),str) and item['id'],'invalid CRI container ID')
    detail=json.loads(run(cri+['inspect',item['id']]))
    name=((detail.get('status') or {}).get('metadata') or {}).get('name')
    if name not in ('http','udp'):continue
    require(name not in selected,'duplicate probe container')
    selected[name]=container_evidence(detail,item['id'],ids[0],image['image_id'],name,actual_os,expected_image)
   require(set(selected)=={'http','udp'},'both probe containers required')
   for name,filename in (('http','probe'),('udp','udp-probe')):
    container=selected[name]
    if container['root_source']=='runtimeSpec':container['binary_sha256']=hash_root_file(container['root'],filename)
    else:
     container['binary_sha256']=hash_proc_file(container['pid'],filename)
     again=json.loads(run(cri+['inspect',container['id']]))
     observed=container_evidence(again,container['id'],ids[0],image['image_id'],name,actual_os,expected_image)
     require(observed=={k:v for k,v in container.items() if k!='binary_sha256'},'container changed during measurement')
   for name in ('http','udp'):
    require(selected[name]['binary_sha256']==req.get(name+'_sha256'),name+' binary measurement mismatch')
   evidence['containers']=selected
   evidence.setdefault('handler_evidence','CRI-reported requested handler matched expected configuration; executed runtime binary not independently observed')
   evidence.update({'pod_uid':uid,'pod_ip':ip,'handler_selection_verified':True,'http_binary_sha256':selected['http']['binary_sha256'],'udp_binary_sha256':selected['udp']['binary_sha256'],'binary_measurement':'runtime-root filesystem bytes; loaded executable pages not measured'})
   return evidence
  require(req.get('peer_cidr')==cfg['peer_cidr'],'peer CIDR mismatch')
  peer=ipaddress.IPv4Network(cfg['peer_cidr'],strict=True)
  require(not peer.overlaps(ipaddress.IPv4Network(cfg['pod_cidr'],strict=True)),'overlapping CIDRs')
  ipaddress.IPv4Address(cfg['peer_gateway'])
  require(re.fullmatch(r'[A-Za-z0-9_.-]{1,15}',cfg['peer_interface']) is not None,'invalid route interface')
  if actual_os=='Linux':
   require(Path(cfg['ip_command']).is_absolute(),'absolute ip executable required')
   exact=json.loads(run([cfg['ip_command'],'-j','-4','route','show','exact',str(peer)]))
   lookup=json.loads(run([cfg['ip_command'],'-j','-4','route','get',str(peer.network_address+1)]))
   evidence['route']=linux_route_evidence(exact,lookup,str(peer),cfg['peer_gateway'],cfg['peer_interface'])
  elif actual_os=='FreeBSD':
   require(Path(cfg['route_command']).is_absolute(),'absolute route executable required')
   output=run([cfg['route_command'],'-n','get',str(peer.network_address+1)])
   evidence['route']=bsd_route_evidence(output,str(peer),cfg['peer_gateway'],cfg['peer_interface'])
  else:raise Incomplete(evidence,['unsupported guest route format'])
  evidence.update({'runtime_endpoint':cfg['runtime_endpoint'],'pod_cidr':cfg['pod_cidr'],'disposable':True,'image_digests':[expected_image],'route_verified':True,'nat_source_preservation':'NOT_MEASURED'})
  return evidence
 uid=req.get('pod_uid');ip=req.get('pod_ip')
 require(isinstance(uid,str) and re.fullmatch(r'[0-9a-f-]{36}',uid),'invalid pod UID')
 require(ipaddress.IPv4Address(ip) in ipaddress.IPv4Network(cfg['pod_cidr']),'IP outside configured PodCIDR')
 require(Path(cfg['crictl']).is_absolute() and cfg['runtime_endpoint'].startswith('unix:///'),'invalid CRI configuration')
 data=json.loads(run([cfg['crictl'],'--runtime-endpoint',cfg['runtime_endpoint'],'--timeout',str(cfg['cri_timeout'])+'s','pods','-o','json']))
 return {'node':cfg['node'],'runtime_endpoint':cfg['runtime_endpoint'],'pod_cidr':cfg['pod_cidr'],'disposable':True,'pod_uid':uid,'pod_ip':ip,'sandboxes':sandbox_ids(data,uid),'lease_exists':lease_present(Path(cfg['lease_dir']),ip)}

def validate_config(cfg):
 require(set(cfg)=={'node','runtime_endpoint','pod_cidr','marker','crictl','cri_timeout','lease_dir','node_os','image_os','image','runtime_handler','runtime_class','peer_cidr','peer_gateway','peer_interface','ip_command','route_command'},'unexpected config')
 require(cfg['marker'] in ('/etc/5bsd-cloud-disposable','/tests/5bsd-cloud-disposable'),'unrecognized marker')
 require(isinstance(cfg['cri_timeout'],int) and 1<=cfg['cri_timeout']<=3600,'invalid CRI timeout')
 return cfg

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--config',required=True);a=p.parse_args()
 cfg=validate_config(json.loads(Path(a.config).read_text()))
 request=json.load(sys.stdin)
 def run(argv):
  r=subprocess.run(argv,text=True,capture_output=True,timeout=cfg['cri_timeout']+30)
  require(r.returncode==0,'command failed: '+r.stderr[-500:]);return r.stdout
 print(json.dumps(handle(request,cfg,run)))
if __name__=='__main__':
 try:main()
 except Incomplete as e:print(json.dumps({'result':'INCOMPLETE','evidence':e.evidence,'missing':e.missing}),file=sys.stderr);raise SystemExit(1)
 except Exception as e:print(str(e),file=sys.stderr);raise SystemExit(1)
