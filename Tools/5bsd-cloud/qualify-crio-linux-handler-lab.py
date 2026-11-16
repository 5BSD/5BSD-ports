#!/usr/bin/env python3.12
"""Prepare, or explicitly execute, owned dedicated-handler lab qualification.
No installation, global cleanup, image removal or automatic timeout retry.
"""
import argparse,base64,hashlib,json,os,re,shlex,subprocess,time,tomllib
from pathlib import Path
HEX=re.compile(r'^[0-9a-f]{64}$')

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def quote(x):return shlex.quote(str(x))
def image_id(value):
 value=value.removeprefix('sha256:')
 if not HEX.fullmatch(value):raise ValueError('invalid image/container ID')
 return value

def config_with_handler(raw,handler,drift=False):
 parsed=tomllib.loads(raw);runtime=parsed['crio']['runtime'];handlers=runtime['runtimes']
 if handler in handlers or handler==runtime['default_runtime']:raise ValueError('handler already exists or equals default')
 default=handlers[runtime['default_runtime']]
 if default.get('required_image_os'):raise ValueError('default must retain ordinary mixed/native policy')
 path=default['runtime_path'];root=default.get('runtime_root','')
 if path!='/usr/local/bin/ocijail' or not root.startswith('/var/run/'):raise ValueError('unsupported lab runtime configuration')
 policy={'runtime_path':path,'runtime_root':root+('/.' if drift else ''),'required_image_os':'linux'}
 # Only the dedicated new handler is added. Existing configuration is not rewritten.
 result=raw+'\n[crio.runtime.runtimes.'+handler+']\n'+''.join(k+' = '+json.dumps(v)+'\n' for k,v in policy.items())
 after=tomllib.loads(result);del after['crio']['runtime']['runtimes'][handler]
 if after!=parsed:raise ValueError('default or unrelated configuration changed')
 return result

def mutate_owned_spec(raw,kind,native_id):
 spec=json.loads(raw);ann=spec['annotations']
 if ann.get('io.kubernetes.cri-o.ContainerType')!='container':raise ValueError('not an owned workload container spec')
 if kind=='missing-id':ann.pop('io.kubernetes.cri-o.ImageRef',None)
 elif kind=='missing-image':ann['io.kubernetes.cri-o.ImageRef']='0'*64
 elif kind=='wrong-image':ann['io.kubernetes.cri-o.ImageRef']=native_id
 else:raise ValueError('unsupported owned spec mutation')
 return json.dumps(spec,sort_keys=True).encode()

def validate_configuration(c):
 for field in ('hostname','hostuuid','kern_version','boot_time','crio_sha256','ocijail_sha256','conmon_sha256','config_sha256','probe_sha256','probe_receipt_sha256'):
  if not isinstance(c.get(field),str) or not c[field]:raise ValueError('missing '+field)
 for field in ('crio_sha256','ocijail_sha256','conmon_sha256','config_sha256','probe_sha256','probe_receipt_sha256'):
  if not HEX.fullmatch(c[field]):raise ValueError('invalid '+field)
 if type(c.get('ssh_port')) is not int or not 1024<=c['ssh_port']<=65535:raise ValueError('invalid SSH port')
 if not re.fullmatch('qual-linux-[a-z0-9-]{1,30}',c.get('handler','')):raise ValueError('invalid dedicated handler')
 for kind in ('linux','native','pause'):
  image=c['images'][kind];image_id(image['id'])
  if not re.fullmatch(r'[a-z0-9._:/-]+@sha256:[0-9a-f]{64}',image['reference']):raise ValueError('image reference must be pinned')
 if c['images']['linux']['id']==c['images']['native']['id']:raise ValueError('native/Linux IDs must differ')
 if c.get('architecture') not in ('amd64','arm64'):raise ValueError('unsupported native architecture')
 if c.get('graphroot')!='/var/db/containers/storage':raise ValueError('only audited vfs graphroot supported')
 return c

def verify_mixed(c):
 """Local digest/layout pinning only; no registry publication or guest calls."""
 mixed=c.get('mixed_index')
 if mixed is None:return {}
 receipt=Path(mixed['receipt']);layout=Path(mixed['layout'])
 if receipt.is_symlink() or not receipt.is_file():raise ValueError('mixed receipt must be regular')
 with receipt.open('rb') as stream:raw=stream.read(4*1024*1024+1)
 if len(raw)>4*1024*1024 or hashlib.sha256(raw).hexdigest()!=mixed['receipt_sha256']:raise ValueError('mixed receipt changed or oversized')
 proof=json.loads(raw)
 pins={str(receipt):mixed['receipt_sha256']}
 source=Path(__file__).with_name('workload-probe.go')
 pins[str(source)]=mixed['fixture_source_sha256']
 helper=Path(__file__).with_name('oci_lab_graph.py')
 for path in (layout/'index.json',layout/'oci-layout',helper):
  if path.is_symlink() or not path.is_file() or path.stat().st_size>4*1024*1024:raise ValueError('mixed metadata/helper must be bounded regular file')
  pins[str(path)]=sha(path)
 if proof.get('result')!='LAYOUT_VERIFIED_NOT_PUBLISHED':raise ValueError('mixed layout receipt required')
 reference=mixed['reference']
 if not re.fullmatch(r'[a-z0-9._:/-]+@sha256:[0-9a-f]{64}',reference) or reference.split('@')[1]!=proof['root_digest']:raise ValueError('mixed reference digest mismatch')
 import oci_lab_graph
 if Path(oci_lab_graph.__file__).resolve()!=helper.resolve():raise ValueError('mixed helper import path mismatch')
 graph=oci_lab_graph.verify_layout(layout,expected=proof['root_digest'],mixed=True)
 if graph['images']!=proof['images'] or graph['blobs']!=proof['blobs']:raise ValueError('mixed receipt graph mismatch')
 for digest in graph['blobs']:
  pins[str(layout/'blobs/sha256'/image_id(digest))]=image_id(digest)
 expected={}
 for item in graph['images']:
  platform=item['platform'];osname=platform['os'];config_digest=item['config_digest']
  if platform['architecture']!=c['architecture']:raise ValueError('mixed platform mismatch')
  config=oci_lab_graph.load_blob(layout,graph['blobs'][config_digest],True)
  if config.get('config',{}).get('Cmd')!=['/probe','serve']:raise ValueError('mixed probe config mismatch')
  expected[osname]=image_id(config_digest)
 if mixed['ids']!=expected or expected['freebsd']==expected['linux']:raise ValueError('mixed expected image IDs differ from configs')
 for name,digest in pins.items():
  path=Path(name)
  if path.is_symlink() or not path.is_file() or sha(path)!=digest:raise ValueError('mixed input changed during validation: '+name)
 return pins


class Lab:
 def __init__(self,c,work):
  self.c=c;self.work=work;self.sequence=0;self.owned_pods={};self.owned_containers=set();self.backups={};self.prepared_specs={};self.remote='/tmp/'+work.name
  self.report={'result':'RUNNING','scope':'Owned standalone dedicated-handler CRI qualification; no Kubernetes OS admission claim','phases':[],'owned_pods':self.owned_pods,'owned_containers':[],'backups':self.backups}
  self.ssh=['ssh','-T','-i',c['key'],'-o','IdentitiesOnly=yes','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+c['known_hosts'],'-o','ConnectTimeout=120','-p',str(c['ssh_port']),'root@127.0.0.1']
 def save(self):
  self.report['owned_containers']=sorted(self.owned_containers)
  (self.work/'result.json').write_text(json.dumps(self.report,indent=2)+'\n')
 def run(self,command,data=None,timeout=660):
  self.sequence+=1;name=f'{self.sequence:04d}';(self.work/(name+'.host-load.json')).write_text(json.dumps({'load':os.getloadavg(),'monotonic':time.monotonic()})+'\n');(self.work/(name+'.command')).write_text(command+'\n')
  if data is not None:(self.work/(name+'.stdin')).write_bytes(data)
  self.report['last_command']=name;self.save()
  with (self.work/(name+'.stdout')).open('xb') as out,(self.work/(name+'.stderr')).open('xb') as err:
   result=subprocess.run([*self.ssh,'set -eu; '+command],input=data,stdout=out,stderr=err,timeout=timeout)
  raw=(self.work/(name+'.stdout')).read_bytes()
  if result.returncode:raise RuntimeError('guest command failed; inspect '+name)
  return raw
 def rpc(self,name,request=None,expected_error=None):
  raw=self.run(quote(self.remote+'/probe'),json.dumps({'rpc':name,'request':request or {},'timeout':600}).encode())
  result=json.loads(raw)
  if expected_error is not None:
   if not result.get('error') or expected_error not in result['error'] or result.get('code') in ('DeadlineExceeded','Unavailable','Canceled'):raise ValueError('expected specific CRI rejection missing: '+name)
   return result
  if result.get('error'):raise ValueError('CRI '+name+' failed: '+result['error'])
  return result['response']
 def identity(self):
  expected={'hostname':self.c['hostname'],'kern.hostuuid':self.c['hostuuid'],'kern.version':self.c['kern_version'],'kern.boottime':self.c['boot_time']}
  for key,value in expected.items():
   command='hostname' if key=='hostname' else 'sysctl -n '+key
   if self.run(command).decode().strip()!=value.strip():raise ValueError('guest identity changed: '+key)
  arch=self.run('sysctl -n hw.machine_arch').decode().strip()
  if {'amd64':'amd64','aarch64':'arm64'}.get(arch)!=self.c['architecture']:raise ValueError('guest native architecture changed')
  if self.run('sysctl -n hw.ncpu').strip()!=b'2':raise ValueError('requires exactly two CPUs')
  self.run('test -f /tests/5bsd-cloud-disposable; test "$(sysctl -n kern.mac_capability_isolation.enforce)" = 1')
  self.run('for p in kubelet critest; do set +e; pgrep -x "$p" >/dev/null; s=$?; set -e; test "$s" = 1 || exit 1; done')
  self.run('uptime; ps -axo pid= -o ppid= -o state= -o time= -o args=')
 def ids(self):
  pods={p['id'] for p in self.rpc('ListPodSandbox').get('items',[])}
  containers={p['id'] for p in self.rpc('ListContainers').get('containers',[])}
  return pods,containers
 def guard_owned(self):
  self.identity();pods,containers=self.ids()
  if pods!=set(self.owned_pods) or containers!=self.owned_containers:raise ValueError('unexpected/missing workload; no cleanup allowed')
 def upload(self,path,data,expected=None):
  if expected is not None:self.run('test ! -L '+quote(path)+'; test "$(realpath '+quote(path)+')" = '+quote(path)+'; test "$(sha256 -q '+quote(path)+')" = '+quote(expected))
  tmp=path+'.qualification-new'
  self.run('umask 077; set -C; cat > '+quote(tmp),data)
  if expected is not None:self.run('chown "$(stat -f %u:%g '+quote(path)+')" '+quote(tmp)+'; chmod "$(stat -f %Lp '+quote(path)+')" '+quote(tmp))
  self.run('test "$(sha256 -q '+quote(tmp)+')" = '+quote(hashlib.sha256(data).hexdigest())+' && mv '+quote(tmp)+' '+quote(path))
 def restart(self,configuration,edits=None):
  self.guard_owned()
  self.run('service crio onestop; set +e; pgrep -x crio >/dev/null; s=$?; set -e; test "$s" = 1')
  for path,data in (edits or {}).items():
   owner=path.split('/vfs-containers/',1)[1].split('/',1)[0]
   if owner not in self.owned_containers and owner not in self.owned_pods:raise ValueError('refuse mutation outside owned fixtures')
   self.run('test ! -L '+quote(path)+'; test "$(realpath '+quote(path)+')" = '+quote(path))
   before=self.run('cat '+quote(path));expected=hashlib.sha256(before).hexdigest()
   if path in self.backups and expected!=self.backups[path]['modified_sha256']:raise ValueError('owned spec changed externally; refuse restore overwrite')
   if path not in self.backups:
    if self.prepared_specs.get(path)!=expected:raise ValueError('owned spec changed after preparation; refuse mutation')
    local='backup-'+str(len(self.backups))+'.json';(self.work/local).write_bytes(before)
    self.backups[path]={'original_sha256':expected,'local':local};self.save()
   self.upload(path,data,expected);self.backups[path]['modified_sha256']=hashlib.sha256(data).hexdigest();self.save()
  self.upload('/usr/local/etc/crio/crio.conf',configuration.encode(),self.current_config_sha)
  self.current_config_sha=hashlib.sha256(configuration.encode()).hexdigest();self.report['current_config_sha256']=self.current_config_sha;self.save()
  self.run('service crio onestart; service crio onestatus')
  # A finite readiness wait is observation, not retry of any workload/mutation.
  self.run('n=0; while test ! -S /var/run/crio/crio.sock; do pgrep -x crio >/dev/null || exit 1; n=$((n+1)); test "$n" -lt 120 || exit 1; sleep 2; done',timeout=300)
  self.rpc('Status',{'verbose':True});self.guard_owned()
 def storage_snapshot(self):
  raw=self.run('find /var/db/containers/storage/vfs-containers -mindepth 1 -maxdepth 1 -type d -print; jls -n jid name')
  return sorted(raw.decode().splitlines())
 def pod(self,name,handler):
  annotations={'qualification.5bsd/name':name,'qualification.5bsd/run':self.work.name}
  config={'metadata':{'name':name,'namespace':'qualification','uid':name},'logDirectory':self.remote,'annotations':annotations,'linux':{'securityContext':{'namespaceOptions':{'network':'NODE','pid':'POD','ipc':'POD'}}}}
  result=self.rpc('RunPodSandbox',{'runtimeHandler':handler,'config':config});pid=image_id(result['podSandboxId']);self.owned_pods[pid]={'config':config,'handler':handler};self.save();return pid
 def create(self,pid,name,image,expected_error=None,command=None):
  req={'podSandboxId':pid,'sandboxConfig':self.owned_pods[pid]['config'],'config':{'metadata':{'name':name},'image':{'image':image},'command':command if command is not None else ['/bin/sh','-c','sleep 3600'],'logPath':name+'.log','linux':{'securityContext':{}}}}
  before=self.storage_snapshot() if expected_error else None
  result=self.rpc('CreateContainer',req,expected_error)
  if expected_error:
   if self.storage_snapshot()!=before:raise ValueError('rejected create retained storage/jail changes')
   self.guard_owned();return None
  cid=image_id(result['containerId']);self.owned_containers.add(cid);self.save();return cid
 def start(self,cid,expected_error=None):
  before=self.storage_snapshot() if expected_error else None
  result=self.rpc('StartContainer',{'containerId':cid},expected_error)
  if expected_error:
   if self.storage_snapshot()!=before:raise ValueError('rejected start changed storage/jails')
   return
  status=self.rpc('ContainerStatus',{'containerId':cid})['status']
  if status['state']!='CONTAINER_RUNNING':raise ValueError('started workload is not running')
  marker='QUALIFICATION_USERLAND_EXECUTED'
  output=self.rpc('ExecSync',{'containerId':cid,'cmd':['/bin/sh','-c',"printf '%s\\n' "+marker+" > /tmp/qualification-owned; cat /tmp/qualification-owned"],'timeout':120})
  if output['exitCode']!=0 or base64.b64decode(output['stdout']).decode()!=marker+'\n':raise ValueError('userland filesystem/exec workload failed')
 def mixed_pull_batch(self,handlers,label):
  # One owned SSH command launches two native probes concurrently; this proves
  # request isolation only, not that the server actually coalesced cache misses.
  reference=self.c['mixed_index']['reference'];commands=[];paths=[]
  for n,handler in enumerate(handlers):
   path=self.remote+'/mixed-'+label+'-'+str(n);paths.append(path)
   request=json.dumps({'rpc':'PullImage','request':{'image':{'image':reference,'runtimeHandler':handler}},'timeout':600})
   commands.append('(set +e; printf %s '+quote(request)+' | '+quote(self.remote+'/probe')+' > '+quote(path+'.out')+' 2> '+quote(path+'.err')+'; status=$?; printf "%s\\n" "$status" > '+quote(path+'.status')+') &')
  self.run('set -C; '+' '.join(commands)+' wait',timeout=660)
  results=[]
  for path in paths:
   status=self.run('cat '+quote(path+'.status')).strip()
   raw=self.run('cat '+quote(path+'.out'));self.run('cat '+quote(path+'.err'))
   if status!=b'0':raise ValueError('concurrent pull process failed')
   result=json.loads(raw)
   if result.get('error'):raise ValueError('concurrent pull failed: '+result['error'])
   results.append(image_id(result['response']['imageRef']))
  return results
 def mixed_qualification(self,default):
  mixed=self.c.get('mixed_index')
  if mixed is None:return
  if self.owned_pods or self.owned_containers:raise ValueError('mixed phase requires owned cleanup first')
  self.report['mixed_index']={'reference':mixed['reference'],'cases':[], 'coalescing_observed':False};self.save()
  for label,handlers,oses in [('cross',[default,self.c['handler']],['freebsd','linux']),('same-native',[default,default],['freebsd','freebsd']),('same-linux',[self.c['handler'],self.c['handler']],['linux','linux'])]:
   selected=self.mixed_pull_batch(handlers,label)
   if selected!=[mixed['ids'][osname] for osname in oses]:raise ValueError('mixed concurrent selection mismatch')
   self.report['mixed_index']['cases'].append({'batch':label,'handlers':handlers,'ids':selected});self.save()
  for osname,handler in [('freebsd',default),('linux',self.c['handler'])]:
   selected=image_id(self.rpc('PullImage',{'image':{'image':mixed['reference'],'runtimeHandler':handler}})['imageRef'])
   if selected!=mixed['ids'][osname]:raise ValueError('mixed sequential selection mismatch')
   pid=self.pod('mixed-'+osname,handler)
   cid=self.create(pid,'mixed-'+osname,selected,command=['/probe','serve'])
   self.rpc('StartContainer',{'containerId':cid})
   status=self.rpc('ContainerStatus',{'containerId':cid})['status']
   if status['state']!='CONTAINER_RUNNING':raise ValueError('mixed probe not running')
   if image_id(status.get('imageId',''))!=selected:raise ValueError('mixed runtime image ID mismatch')
   # runtime.GOOS is printed by the actual selected executable, not uname.
   proof=self.rpc('ExecSync',{'containerId':cid,'cmd':['/probe','exit','0'],'timeout':120})
   if proof['exitCode']!=0 or base64.b64decode(proof['stdout'],validate=True)!=('probe exit 0 os='+osname+'\n').encode():raise ValueError('mixed runtime GOOS proof mismatch')
   self.report['mixed_index']['cases'].append({'handler':handler,'id':selected,'status_image_id':status['imageId'],'status_image_ref':status.get('imageRef',''),'runtime_goos':osname});self.save()
   self.sandbox_metadata();self.cleanup() # /probe serve owns8080; only one at a time.
  self.report['phases'].append('mixed-index-selection-runtime-goos-concurrent-controls');self.save()
 def sandbox_metadata(self):
  listed={p['id']:p for p in self.rpc('ListPodSandbox').get('items',[])}
  for pid,owned in self.owned_pods.items():
   status=self.rpc('PodSandboxStatus',{'podSandboxId':pid,'verbose':True})['status']
   for projection in (listed[pid],status):
    if projection.get('annotations',{})!=owned['config']['annotations'] or projection.get('runtimeHandler','')!=owned['handler']:raise ValueError('caller annotations or standard runtime handler changed')
 def cleanup(self):
  self.guard_owned()
  for cid in sorted(self.owned_containers):
   self.rpc('StopContainer',{'containerId':cid,'timeout':30});self.rpc('RemoveContainer',{'containerId':cid});self.owned_containers.remove(cid);self.save()
  for pid in list(self.owned_pods):
   self.rpc('StopPodSandbox',{'podSandboxId':pid});self.rpc('RemovePodSandbox',{'podSandboxId':pid});del self.owned_pods[pid];self.save()
  self.guard_owned()
 def execute(self):
  self.identity()
  for name in ('crio','ocijail','conmon'):
   if self.run('sha256 -q /usr/local/bin/'+name).decode().strip()!=self.c[name+'_sha256']:raise ValueError('installed '+name+' differs')
  if self.run('jls -n jid name').strip():raise ValueError('guest has existing jails')
  # No existing work may be borrowed. The initial probe is installed only after identity.
  self.run('umask 077; mkdir '+quote(self.remote))
  self.upload(self.remote+'/probe',Path(self.c['probe']).read_bytes());self.run('chmod 500 '+quote(self.remote+'/probe'))
  if self.run('sha256 -q '+quote(self.remote+'/probe')).decode().strip()!=self.c['probe_sha256']:raise ValueError('transferred probe mismatch')
  self.guard_owned()
  original=self.run('cat /usr/local/etc/crio/crio.conf').decode()
  if hashlib.sha256(original.encode()).hexdigest()!=self.c['config_sha256']:raise ValueError('base configuration changed')
  (self.work/'crio.conf.original').write_text(original);self.current_config_sha=self.c['config_sha256']
  original_metadata=self.run("stat -f '%u:%g:%Lp' /usr/local/etc/crio/crio.conf").strip()
  self.report['original_config_metadata']=original_metadata.decode();self.save()
  parsed=tomllib.loads(original)
  if parsed['crio'].get('storage_driver')!='vfs' or parsed['crio'].get('root')!=self.c['graphroot']:raise ValueError('only audited vfs configuration supported')
  if parsed['crio']['image'].get('pause_image')!=self.c['images']['pause']['reference']:raise ValueError('native pause reference changed')
  default=parsed['crio']['runtime']['default_runtime']
  enabled=config_with_handler(original,self.c['handler']);drift=config_with_handler(original,self.c['handler'],True)
  for kind,image in self.c['images'].items():
   result=self.rpc('ImageStatus',{'image':{'image':image['id']},'verbose':True})
   if image_id(result['image']['id'])!=image['id']:raise ValueError('pinned cached image is absent')
   info=json.loads(result['info']['info'])['imageSpec']
   if info['os']!=('linux' if kind=='linux' else 'freebsd') or info['architecture']!=self.c['architecture']:raise ValueError('cached OCI platform differs')
  if self.rpc('ImageStatus',{'image':{'image':'0'*64}}).get('image'):raise ValueError('missing-image fixture ID unexpectedly exists')
  self.restart(enabled)
  for kind,handler in [('linux',self.c['handler']),('native',default),('linux',default)]:
   image=self.c['images'][kind]
   result=self.rpc('PullImage',{'image':{'image':image['reference'],'runtimeHandler':handler}})
   if image_id(result['imageRef'])!=image['id']:raise ValueError('pull selected wrong image')
   pid=self.pod(kind+'-'+handler,handler);cid=self.create(pid,'exec-'+kind,image['id']);self.start(cid)
  dedicated=next(p for p,v in self.owned_pods.items() if v['handler']==self.c['handler'])
  native=self.c['images']['native'];linux=self.c['images']['linux']
  status=self.rpc('ImageStatus',{'image':{'image':native['id'],'runtimeHandler':self.c['handler']},'verbose':True})
  if status.get('image'):raise ValueError('dedicated handler accepted cached native image')
  self.create(dedicated,'reject-native',native['id'],'does not satisfy required linux/')
  self.rpc('PullImage',{'image':{'image':native['reference'],'runtimeHandler':self.c['handler']}},'does not satisfy required linux/')
  self.sandbox_metadata();self.report['phases'].append('pull-cache-create-exec-default-controls');self.save()
  self.cleanup()
  self.mixed_qualification(default)
  cases={}
  for name in ('persisted-success','missing-id','missing-image','wrong-image','missing-receipt','config-drift'):
   pid=self.pod(name,self.c['handler']);cid=self.create(pid,name,linux['id']);cases[name]=(pid,cid)
  edits={}
  for name in ('missing-id','missing-image','wrong-image'):
   cid=cases[name][1];path=self.c['graphroot']+'/vfs-containers/'+cid+'/userdata/config.json'
   raw=self.run('cat '+quote(path))
   if json.loads(raw)['annotations'].get('io.kubernetes.cri-o.ContainerID')!=cid:raise ValueError('persisted container identity mismatch')
   self.prepared_specs[path]=hashlib.sha256(raw).hexdigest()
   edits[path]=mutate_owned_spec(raw,name,native['id'])
  pid=cases['missing-receipt'][0];path=self.c['graphroot']+'/vfs-containers/'+pid+'/userdata/config.json'
  raw=self.run('cat '+quote(path));self.prepared_specs[path]=hashlib.sha256(raw).hexdigest();spec=json.loads(raw)
  if spec['annotations'].get('io.kubernetes.cri-o.ContainerID')!=pid or spec['annotations'].get('io.kubernetes.cri-o.ContainerType')!='sandbox':raise ValueError('persisted sandbox identity mismatch')
  receipt=spec['annotations'].pop('io.5bsd.crio.image-policy-receipt',None)
  if not receipt or not re.fullmatch('v1:[0-9a-f]{64}',receipt):raise ValueError('persisted private receipt missing before mutation')
  edits[path]=json.dumps(spec,sort_keys=True).encode()
  self.restart(enabled,edits);self.sandbox_metadata()
  self.start(cases['persisted-success'][1])
  for name,reason in [('missing-id','needs persisted image ID'),('missing-image','image not known'),('wrong-image','does not satisfy required linux/'),('missing-receipt','has no persisted receipt')]:
   self.start(cases[name][1],reason)
  self.report['phases'].append('restart-receipt-image-rejections');self.save()
  self.restart(drift)
  self.start(cases['config-drift'][1],'has no persisted receipt')
  self.report['phases'].append('config-drift-rejection');self.save()
  originals={path:(self.work/proof['local']).read_bytes() for path,proof in self.backups.items()}
  self.restart(enabled,originals);self.cleanup();self.restart(original)
  if self.run('sha256 -q /usr/local/etc/crio/crio.conf').decode().strip()!=self.c['config_sha256']:raise ValueError('configuration restoration failed')
  if self.run("stat -f '%u:%g:%Lp' /usr/local/etc/crio/crio.conf").strip()!=original_metadata:raise ValueError('configuration metadata restoration failed')
  for name in ('crio','ocijail','conmon'):
   if self.run('sha256 -q /usr/local/bin/'+name).decode().strip()!=self.c[name+'_sha256']:raise ValueError('binary changed during test')
  if self.run('jls -n jid name').strip():raise ValueError('owned jail cleanup incomplete')
  for image in self.c['images'].values():
   result=self.rpc('ImageStatus',{'image':{'image':image['id']},'verbose':True})
   if image_id(result['image']['id'])!=image['id']:raise ValueError('pinned cached image missing after cleanup')
  self.report['phases'].append('owned-cleanup-original-config-restored')
  self.report['result']='SCENARIOS_COMPLETED_AWAITING_INPUT_CHECK';self.save()

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--config',type=Path,required=True);p.add_argument('--work',type=Path,required=True);p.add_argument('--tools',type=Path,required=True);p.add_argument('--execute',action='store_true');a=p.parse_args()
 config_raw=a.config.read_bytes();c=validate_configuration(json.loads(config_raw));w=a.work.resolve()
 if w.exists() or not w.is_relative_to('/usr/obj') or not re.fullmatch('[A-Za-z0-9_-]+',w.name):p.error('new safe work directory under /usr/obj required')
 import sys
 sys.path.insert(0,str(a.tools.resolve()));from crio_build_provenance import verify_crio_build
 build=verify_crio_build(c['build_item'],Path(c['ports'])/'sysutils/cri-o')
 if build['stage_binary_sha256']!=c['crio_sha256']:raise ValueError('expected installed binary differs from verified package')
 receipt_raw=Path(c['probe_receipt']).read_bytes();receipt=json.loads(receipt_raw)
 if hashlib.sha256(receipt_raw).hexdigest()!=c['probe_receipt_sha256'] or receipt.get('result')!='BUILT_NOT_RUN' or receipt.get('builder_sha256')!=sha(Path(__file__).with_name('build-cri-policy-probe.py')) or receipt.get('architecture')!=c['architecture'] or receipt.get('source_sha256')!=sha(Path(__file__).with_name('cri-policy-probe.go')) or receipt.get('crio_build_report_sha256')!=build['build_report_sha256'] or receipt.get('binary_sha256')!=c['probe_sha256'] or sha(c['probe'])!=c['probe_sha256'] or receipt.get('candidate_record_sha256')!=build['candidate_record_sha256']:raise ValueError('native probe provenance mismatch')
 import importlib.util
 spec=importlib.util.spec_from_file_location('probe_builder',Path(__file__).with_name('build-cri-policy-probe.py'));builder=importlib.util.module_from_spec(spec);spec.loader.exec_module(builder)
 if builder.verify_elf(c['probe'],c['architecture'])!=receipt.get('elf'):raise ValueError('probe ELF receipt mismatch')
 pinned={str(x):sha(x) for x in [a.config,Path(__file__),Path(__file__).with_name('build-cri-policy-probe.py'),Path(c['key']),Path(c['known_hosts']),Path(c['probe']),Path(c['probe_receipt']),Path(__file__).with_name('cri-policy-probe.go'),Path(c['build_item']['build_report']),Path(c['build_item']['candidate_record']),a.tools/'crio_build_provenance.py',a.tools/'crio_full_source_gate.py']}
 pinned.update(verify_mixed(c))
 if sha(a.config)!=hashlib.sha256(config_raw).hexdigest():raise ValueError('configuration changed during preparation')
 os.umask(0o077);w.mkdir();(w/'input-pins.json').write_text(json.dumps(pinned,indent=2)+'\n')
 lab=Lab(c,w);lab.report.update(build=build,result='PREPARED_NOT_RUN');lab.save()
 if not a.execute:return 0
 try:
  lab.report['result']='RUNNING';lab.save();lab.execute()
  if any(sha(path)!=expected for path,expected in pinned.items()):raise ValueError('input identity changed during qualification')
  lab.report['raw_evidence_sha256']={p.name:sha(p) for p in w.iterdir() if p.is_file() and p.name!='result.json'}
  lab.report['result']='QUALIFIED_OWNED_HANDLER_SCENARIOS';lab.save()
 except Exception as error:
  lab.report.update(result='INCONCLUSIVE_INSPECT_BEFORE_RECOVERY',error=type(error).__name__+': '+str(error));lab.save();return 1
 return 0
if __name__=='__main__':raise SystemExit(main())
