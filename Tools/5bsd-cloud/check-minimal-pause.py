#!/usr/bin/env python3.12
"""Select a minimal pause image in the disposable worker and check sandbox lifecycle."""
import argparse,ipaddress,json,re,shlex,subprocess,time,tomllib,uuid
from pathlib import Path
from lab_evidence import storage_workers, owned_sandbox_ids
p=argparse.ArgumentParser(description=__doc__)
for name in ['work','control-plane','worker','image']:p.add_argument('--'+name,type=Path,required=True)
p.add_argument('--ssh-port',type=int,default=22241)
p.add_argument('--registry',default='172.30.55.1:5000')
p.add_argument('--network-name',default='cloud-test')
p.add_argument('--gateway',default='10.244.1.1')
p.add_argument('--standalone-worker',action='store_true')
a=p.parse_args();work=a.work.resolve()
if not 1024<=a.ssh_port<=65535:p.error('invalid SSH port')
if not re.fullmatch(r'[a-zA-Z0-9.-]+:[0-9]{1,5}',a.registry):p.error('registry must be host:port')
if not 1<=int(a.registry.rsplit(':',1)[1])<=65535:p.error('invalid registry port')
if not re.fullmatch(r'[a-zA-Z0-9_-]+',a.network_name):p.error('invalid CNI network name')
try:ipaddress.IPv4Address(a.gateway)
except ValueError:p.error('invalid IPv4 gateway')
if work.exists() or not all(x.resolve().is_relative_to('/usr/obj') for x in [work,a.control_plane,a.worker,a.image]):p.error('new /usr/obj work directory and lab paths required')
if not re.fullmatch('[a-z0-9-]+',work.name):p.error('simple work directory name required')
meta=json.loads(a.image.read_text());digest=meta['manifest']
if not re.fullmatch('sha256:[a-f0-9]{64}',digest):p.error('invalid image digest')
image=a.registry+'/5bsd/pause@'+digest;work.mkdir();report={'result':'RUNNING','scope':'three sequential CRI sandboxes with minimal pause; network setup and cleanup, not Kubernetes workloads or throughput qualification','image':image,'cases':[]}
ssh=['ssh','-o','BatchMode=yes','-o','ConnectTimeout=120','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(a.worker/'known_hosts'),'-i',str(a.control_plane/'id_ed25519'),'-p',str(a.ssh_port),'root@127.0.0.1']
config='/usr/local/etc/crio/crio.conf';backup='/root/crio.conf.before-'+work.name;guest='/tmp/'+work.name;changed=False;sid=None;kubelet_stopped=False
requested={};owned_ids=set();pending_uid=None;preflight_idle=False
cri=['crictl','--runtime-endpoint','unix:///var/run/crio/crio.sock','--timeout','120s']
def save():(work/'result.json').write_text(json.dumps(report,indent=2)+'\n')
def shell(cmd,label,data=None):
 try:r=subprocess.run(ssh+[cmd],input=data,capture_output=True,text=True,timeout=180)
 except subprocess.TimeoutExpired as error:
  def decoded(value):return value.decode(errors='replace') if isinstance(value,bytes) else (value or '')
  (work/(label+'.stdout')).write_text(decoded(error.stdout))
  (work/(label+'.stderr')).write_text(decoded(error.stderr))
  report.setdefault('command_timeouts',[]).append({'label':label,'seconds':180})
  save();raise
 (work/(label+'.stdout')).write_text(r.stdout);(work/(label+'.stderr')).write_text(r.stderr)
 if r.returncode:raise RuntimeError(label+': '+r.stderr[-1500:])
 return r.stdout
def run(args,label):return shell(shlex.join(args),label)
def assert_idle(label):
 observation={
  'pods':run(cri+['pods','-q'],label+'-pods'),
  'containers':run(cri+['ps','-a','-q'],label+'-containers'),
  'jails':run(['jls','-n','jid','name'],label+'-jails'),
  'storage_workers':storage_workers(run(['ps','-axo','pid=','-o','ppid=','-o','args='],label+'-processes')),
 }
 report[label]=observation;save()
 if any(observation[key].strip() for key in ('pods','containers','jails')) or observation['storage_workers']:
  raise RuntimeError(label+': runtime is not idle; inspect evidence before retry')

def reload():
 return shell('pid=$(cat /var/run/crio.pid); test "$(ps -p "$pid" -o comm=)" = crio && kill -HUP "$pid"','reload')
try:
 run(['test','-f','/tests/5bsd-cloud-disposable'],'marker')
 # Direct CRI sandboxes have no API Pod and are eligible for kubelet GC.
 # Stop the supervised kubelet, retaining CRI-O and all existing workloads.
 shell('sh -c '+shlex.quote('set +e; pgrep -x critest >/dev/null; probe_status=$?; test "$probe_status" = 1'),'no-active-critest')
 if a.standalone_worker:
  shell('sh -c '+shlex.quote('set +e; pgrep -x kubelet >/dev/null; probe_status=$?; test "$probe_status" = 1'),'kubelet-absent')
  report['kubelet_isolation']='required absent; no service mutation'
 else:
  run(['service','kubelet','status'],'kubelet-before')
  kubelet_stopped=True
  run(['service','kubelet','stop'],'kubelet-stop')
  shell('! pgrep -x kubelet && ! test -s /var/run/kubelet.supervisor.pid','kubelet-stopped')
  report['kubelet_isolation']='stopped during direct CRI sandbox checks'
 save()
 if run(cri+['pods','-q'],'pods-before').strip() or run(cri+['ps','-a','-q'],'containers-before').strip():raise RuntimeError('idle CRI runtime required')
 if run(['jls','-n','jid','name'],'jails-before').strip():raise RuntimeError('guest jail inventory must be empty')
 if storage_workers(run(['ps','-axo','pid=','-o','ppid=','-o','args='],'processes-before')):raise RuntimeError('pending storage archive worker')
 preflight_idle=True
 before=run(['cat',config],'config-before');old=tomllib.loads(before)
 if old['crio']['root']!='/var/db/containers/storage':raise RuntimeError('unexpected fixture storage')
 report['previous_image']=old['crio']['image']['pause_image'];save()
 after,count=re.subn(r'(?m)^pause_image\s*=.*$', 'pause_image = "'+image+'"',before)
 if count!=1 or tomllib.loads(after)['crio']['image']['pause_image']!=image:raise RuntimeError('ambiguous pause configuration')
 shell('test ! -e '+shlex.quote(backup)+' && cp -p '+shlex.quote(config)+' '+shlex.quote(backup)+' && mkdir '+shlex.quote(guest),'backup')
 shell('cat > '+shlex.quote(guest+'/crio.conf'),'candidate',after)
 run(cri+['pull',image],'pull')
 changed=True
 shell('install -m 0600 '+shlex.quote(guest+'/crio.conf')+' '+shlex.quote(config+'.new')+' && mv '+shlex.quote(config+'.new')+' '+shlex.quote(config),'select');reload()
 for attempt in range(15):
  current=tomllib.loads(run(['crio','status','config'],'config-active'))
  if current['crio']['image']['pause_image']==image:break
  time.sleep(1)
 else:raise RuntimeError('pause reload not observed')
 for i in range(3):
  name='minimal-pause-'+str(i);uid=str(uuid.uuid4());pod={'metadata':{'name':name,'namespace':'pause-test','uid':uid,'attempt':0},'log_directory':guest+'/'+name,'linux':{'security_context':{'namespace_options':{'network':0,'pid':1,'ipc':0}}}}
  shell('cat > '+shlex.quote(guest+'/pod.json'),name+'-config',json.dumps(pod))
  requested[uid]=pod['metadata'];pending_uid=uid
  report['requested_sandboxes']=requested;save()
  start=time.monotonic();sid=run(cri+['runp',guest+'/pod.json'],name+'-run').strip();elapsed=time.monotonic()-start
  if not re.fullmatch('[a-f0-9]{64}',sid):raise RuntimeError('invalid sandbox ID')
  owned_ids.add(sid);pending_uid=None
  info=json.loads(run(cri+['inspectp',sid],name+'-inspect'));status=info['status'];spec=info['info']['runtimeSpec'];root=spec['root']['path'];ip=str(ipaddress.ip_address(status['network']['ip']))
  case={'id':sid,'uid':uid,'create_seconds':elapsed,'ip':ip,'checks':{'ready':status['state']=='SANDBOX_READY','selected-image':info['info']['image']==image}};report['cases'].append(case);save()
  lease='/var/run/cni/networks/'+a.network_name+'/'+ip
  case['checks']['ip-lease-owner']=run(['cat',lease],name+'-lease').splitlines()[0]==sid
  network=run(['ifconfig','-j',sid,'eth0'],name+'-network');case['checks']['interface-address']=ip in network
  route=run(['route','-j',sid,'-n','get','default'],name+'-route');case['checks']['default-route']=a.gateway in route
  case['checks']['native-pause-version']='v1.36.1-5bsd.1' in run(['jexec',sid,'/pause','-v'],name+'-version')
  run(cri+['stopp',sid],name+'-stop');run(cri+['rmp',sid],name+'-remove')
  mounts=run(['mount','-p'],name+'-mounts');jails=run(['jls','-n','name'],name+'-jails')
  case['checks']['mounts-reclaimed']=root not in mounts and sid not in mounts
  case['checks']['jail-reclaimed']=sid not in jails
  run(['test','!','-e',lease],name+'-lease-absent');case['checks']['lease-reclaimed']=True
  run(['test','!','-e','/var/run/ocijail/'+sid+'/state.json'],name+'-state-absent');case['checks']['oci-state-reclaimed']=True
  owned_ids.discard(sid);sid=None;case['result']='PASS' if all(case['checks'].values()) else 'FAIL';save()
  if case['result']!='PASS':raise RuntimeError(name+' checks failed')
 assert_idle('cleanup-after')
 report['cleanup_verified']=True
 report['result']='PASS';report['selected_image_retained']=True
except Exception as e:
 report.update(result='FAIL',error=str(e))
 if requested:
  try:
   pods=json.loads(run(cri+['pods','-o','json'],'failure-discover'))['items']
   owned_ids.update(owned_sandbox_ids(pods,requested))
   if pending_uid and any(pod.get('metadata',{}).get('uid')==pending_uid for pod in pods):pending_uid=None
  except Exception as cleanup:report['cleanup_discovery_error']=str(cleanup)
 for identifier in sorted(owned_ids):
  try:
   run(cri+['stopp',identifier],'failure-stop-'+identifier)
   run(cri+['rmp',identifier],'failure-remove-'+identifier)
  except Exception as cleanup:report.setdefault('cleanup_errors',[]).append(str(cleanup))
 if preflight_idle:
  try:
   assert_idle('cleanup-after-failure')
   report['cleanup_verified']=not (pending_uid or report.get('cleanup_discovery_error') or report.get('cleanup_errors'))
  except Exception as cleanup:report['cleanup_error']=str(cleanup);report['cleanup_verified']=False
 if pending_uid:report['unresolved_creation_uid']=pending_uid
 if changed:
  try:
   run(['cp','-p',backup,config],'restore');reload()
   for attempt in range(15):
    report['restored_active_image']=tomllib.loads(run(['crio','status','config'],'restored-active'))['crio']['image']['pause_image']
    if report['restored_active_image']==report['previous_image']:break
    time.sleep(1)
   else:raise RuntimeError('previous pause image reload not observed')
   report['configuration_restored']=True
  except Exception as rollback:report['rollback_error']=str(rollback)
finally:
 if a.standalone_worker:
  try:shell('sh -c '+shlex.quote('set +e; pgrep -x kubelet >/dev/null; probe_status=$?; test "$probe_status" = 1'),'kubelet-still-absent')
  except Exception as error:report.update(result='FAIL',kubelet_absence_error=str(error))
 if kubelet_stopped:
  try:
   run(['service','kubelet','start'],'kubelet-restart')
   run(['service','kubelet','status'],'kubelet-restored')
   report['kubelet_restarted']=True
  except Exception as restart:
   report.update(result='FAIL',kubelet_restart_error=str(restart))
save();print(json.dumps(report,indent=2));raise SystemExit(report['result']!='PASS')
