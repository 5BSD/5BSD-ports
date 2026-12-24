#!/usr/bin/env python3.12
"""Prove same-pod loopback sharing and cross-pod loopback isolation by ABI."""
import argparse,hashlib,json,re,shlex,subprocess,time,uuid
from pathlib import Path
from lab_evidence import storage_workers
p=argparse.ArgumentParser(description=__doc__)
for n in ['work','control-plane','worker','images','qualifying-result']:p.add_argument('--'+n,type=Path,required=True)
p.add_argument('--ssh-port',type=int,default=22248)
a=p.parse_args();w=a.work.resolve()
if w.exists() or not all(x.resolve().is_relative_to('/usr/obj') for x in [w,a.control_plane,a.worker,a.images,a.qualifying_result]) or not 1024<=a.ssh_port<=65535:p.error('new work and lab paths under /usr/obj, unprivileged SSH port required')
qualification=json.loads(a.qualifying_result.read_text())
if qualification.get('result')!='PASS' or len(qualification.get('cases',[]))!=65 or any(c['state']!='passed' for c in qualification['cases']):p.error('completed 65-case qualification required; do not overlap tests')
proof=json.loads(a.images.read_text());assert proof['result']=='PASS'
for abi in ['freebsd','linux']:
 meta=proof['images'][abi];assert meta['os']==abi and re.fullmatch(r'127\.0\.0\.1:5000/5bsd/[a-z-]+@sha256:[a-f0-9]{64}',meta['reference'])
 for kind,digest in [('manifest',meta['manifest_digest']),('config',meta['config_digest'])]:assert 'sha256:'+hashlib.sha256(a.images.with_name(abi+'-'+kind+'.json').read_bytes()).hexdigest()==digest
w.mkdir(mode=0o700);remote='/tmp/5bsd-peer-'+uuid.uuid4().hex
ssh=['ssh','-i',str(a.control_plane/'id_ed25519'),'-p',str(a.ssh_port),'-o','BatchMode=yes','-o','ConnectTimeout=120','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(a.worker/'known_hosts'),'root@127.0.0.1']
cri=['timeout','-k','5','135','crictl','--timeout','120s','--runtime-endpoint','unix:///var/run/crio/crio.sock']
r={'result':'RUNNING','scope':'Six direct-CRI loopback sharing/isolation cases; not NetworkPolicy or Kubernetes conformance','images':proof['images'],'cases':[],'remote':remote};seq=0;planned={};baseline=None;network_before=None;owned_sids=set()

def save():(w/'result.json').write_text(json.dumps(r,indent=2)+'\n')
def run(args,label,data=None,allow_failure=False):
 global seq
 seq+=1;stem=f'{seq:03d}-'+label
 (w/(stem+'.command.json')).write_text(json.dumps(args)+'\n')
 z=subprocess.run(ssh+[shlex.join(args)],input=data,capture_output=True,text=True,timeout=180)
 (w/(stem+'.stdout')).write_text(z.stdout);(w/(stem+'.stderr')).write_text(z.stderr)
 if z.returncode and not allow_failure:raise RuntimeError(stem+' failed with '+str(z.returncode))
 return z

def shell(s,label):return run(['sh','-c',s],label)
def put(name,obj):
 payload=json.dumps(obj)+'\n';(w/name).write_text(payload);run(['sh','-c','cat > '+shlex.quote(remote+'/'+name)],'write-'+name,payload);return remote+'/'+name

def sandbox(name):
 uid=str(uuid.uuid4());planned[uid]=name
 config={'metadata':{'name':name,'namespace':'cri-peer-test','uid':uid,'attempt':0},'log_directory':remote+'/'+name,'linux':{'security_context':{'namespace_options':{'network':0,'pid':1,'ipc':0}}}}
 path=put(name+'-pod.json',config);sid=run(cri+['runp',path],name+'-runp').stdout.strip();assert re.fullmatch('[a-f0-9]{64}',sid)
 owned_sids.add(sid);run(cri+['inspectp',sid],name+'-sandbox');return sid,path

def container(name,abi,sid,pod,command,message):
 config={'metadata':{'name':name,'attempt':0},'image':{'image':proof['images'][abi]['reference']},'command':command,'envs':[{'key':'PROBE_MESSAGE','value':message}],'log_path':name+'.log','linux':{'security_context':{'run_as_user':{'value':1000},'run_as_group':{'value':1000},'readonly_rootfs':True}}}
 path=put(name+'.json',config);cid=run(cri+['create',sid,path,pod],name+'-create').stdout.strip();assert re.fullmatch('[a-f0-9]{64}',cid)
 run(cri+['start',cid],name+'-start');return cid

def clean_owned():
 pods=json.loads(run(cri+['pods','-o','json'],'cleanup-pods').stdout).get('items',[])
 for pod in pods:
  meta=pod.get('metadata',{})
  if meta.get('uid') not in planned:continue
  assert meta['namespace']=='cri-peer-test' and meta['name']==planned[meta['uid']]
  sid=pod['id'];assert re.fullmatch('[a-f0-9]{64}',sid);owned_sids.add(sid)
  containers=run(cri+['ps','-a','--pod',sid,'-q'],'cleanup-containers').stdout.split()
  for cid in containers:
   assert re.fullmatch('[a-f0-9]{64}',cid)
   run(cri+['stop',cid],'cleanup-stop');run(cri+['rm',cid],'cleanup-remove')
  run(cri+['stopp',sid],'cleanup-stopp');run(cri+['rmp',sid],'cleanup-rmp')

save()
try:
 shell('test -f /tests/5bsd-cloud-disposable && ! pgrep -x kubelet && ! pgrep -x critest','idle-worker')
 assert not run(cri+['pods','-q'],'pods-before').stdout.strip()
 assert not run(cri+['ps','-a','-q'],'containers-before').stdout.strip()
 assert not run(['jls','-n','name'],'jails-before').stdout.strip()
 assert not storage_workers(run(['ps','-axo','pid=','-o','ppid=','-o','args='],'processes-before').stdout)
 run(['sha256','/usr/local/bin/crio','/usr/local/bin/conmon','/usr/local/bin/ocijail'],'runtime-hashes')
 run(['sysctl','kern.bootfile','kern.module_path','kern.mac_capability_isolation.enforce'],'kernel')
 shell('test "$(sysctl -n kern.mac_capability_isolation.enforce)" = 1','enforcement')
 baseline=set(run(['mount','-p'],'mounts-before').stdout.splitlines())
 cni=['sha256','-r']+['/usr/local/libexec/cni/'+n for n in ['bridge','firewall','host-local','loopback','portmap','static','tuning']]
 network_before=(run(cni,'cni-before').stdout,run(['pfctl','-a','cni-rdr/*','-sr'],'pf-before').stdout)
 shell('set -- $(df -Pk /var/db/containers/storage | tail -1); test "$(( $4 * 1024 - 536870912 ))" -ge "$(( ($2 * 1024 + 4) / 5 ))"','storage-reserve')
 run(['mkdir','-m','700',remote],'evidence-directory')
 for abi in ['freebsd','linux']:
  meta=proof['images'][abi];run(cri+['pull',meta['reference']],abi+'-pull')
  image=json.loads(run(cri+['inspecti',meta['reference']],abi+'-inspect-image').stdout)
  assert image['status']['id'].removeprefix('sha256:')==meta['config_digest'].removeprefix('sha256:')
 cases=[('freebsd','freebsd',False),('linux','linux',False),('freebsd','linux',False),('linux','freebsd',False),('freebsd','freebsd',True),('freebsd','linux',True)]
 for index,(server_abi,client_abi,separate) in enumerate(cases):
  name='peer-'+str(index);token=str(uuid.uuid4());sid,pod=sandbox(name)
  server=container(name+'-server',server_abi,sid,pod,['/probe','serve'],token)
  deadline=time.monotonic()+120
  while True:
   z=run(cri+['exec','--sync',server,'/probe','get','http://127.0.0.1:8080/'],name+'-readiness',allow_failure=True)
   if z.returncode==0:
    answer=json.loads(z.stdout);assert answer['message']==token and answer['os']==server_abi;break
   if time.monotonic()>=deadline:raise RuntimeError('server readiness deadline')
   time.sleep(2)
  csid,cpod=sandbox(name+'-isolated') if separate else (sid,pod)
  client=container(name+'-client',client_abi,csid,cpod,['/probe','get','http://127.0.0.1:8080/'],token)
  deadline=time.monotonic()+120
  while True:
   status=json.loads(run(cri+['inspect',client],name+'-client-status').stdout)['status']
   if status['state']=='CONTAINER_EXITED':break
   if time.monotonic()>=deadline:raise RuntimeError('client completion deadline')
   time.sleep(2)
  logs=run(cri+['logs',client],name+'-client-logs')
  if separate:
   assert status['exitCode']!=0 and 'connection refused' in logs.stdout+logs.stderr,'cross-pod localhost isolation not demonstrated'
  else:
   assert status['exitCode']==0
   answer=json.loads(logs.stdout);assert answer['message']==token and answer['os']==server_abi and answer['uid']==1000 and answer['gid']==1000
  run(cri+['inspect',server],name+'-server-status');run(cri+['logs',server],name+'-server-logs')
  r['cases'].append({'server_os':server_abi,'client_os':client_abi,'separate_pods':separate,'server_id':server,'client_id':client,'server_sandbox':sid,'client_sandbox':csid,'token':token,'result':'PASS'})
  clean_owned();save()
 r['result']='PASS'
except Exception as e:r.update(result='FAIL',error=repr(e))
finally:
 if planned:
  try:clean_owned()
  except Exception as e:r.update(result='FAIL',cleanup_error=repr(e))
 if baseline is not None:
  try:
   assert set(run(['mount','-p'],'mounts-after').stdout.splitlines())==baseline,'mount inventory changed'
   assert not run(['jls','-n','name'],'jails-after').stdout.strip()
   assert not run(cri+['pods','-q'],'pods-after').stdout.strip()
   assert not run(cri+['ps','-a','-q'],'containers-after').stdout.strip()
   assert not storage_workers(run(['ps','-axo','pid=','-o','ppid=','-o','args='],'processes-after').stdout)
   if network_before is not None:
    assert run(cni,'cni-after').stdout==network_before[0],'CNI binaries changed'
    assert run(['pfctl','-a','cni-rdr/*','-sr'],'pf-after').stdout==network_before[1],'PF redirects changed'
    r['pf_redirects_restored']=True;r['cni_hashes_unchanged']=True
   for sid in sorted(owned_sids):
    z=run(['grep','-R','-F',sid,'/var/run/cni/networks'],'lease-cleanup',allow_failure=True)
    assert z.returncode==1,'sandbox CNI lease remains or lease query failed'
   r['cleanup_verified']=True
  except Exception as e:r.update(result='FAIL',cleanup_verification_error=repr(e))
 save()
print(json.dumps(r,indent=2));raise SystemExit(r['result']!='PASS')
