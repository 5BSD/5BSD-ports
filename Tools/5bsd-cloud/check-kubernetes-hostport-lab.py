#!/usr/bin/env python3.12
"""Check IPv4 TCP Kubernetes hostPort for native/Linux nginx on a marked worker."""
import argparse,hashlib,json,re,shlex,subprocess,time,uuid
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
for n in ('work','control-plane','worker'):p.add_argument('--'+n,type=Path,required=True)
for n in ('native-image','linux-image','native-client','linux-client'):p.add_argument('--'+n,required=True)
a=p.parse_args();w=a.work.resolve();cp=a.control_plane;worker=a.worker
if w.exists() or not all(x.resolve().is_relative_to('/usr/obj') for x in (w,cp,worker)):p.error('new work and lab paths under /usr/obj required')
for image in (a.native_image,a.linux_image):
 if not re.fullmatch(r'[a-zA-Z0-9./:_-]+@sha256:[0-9a-f]{64}',image):p.error('immutable image references required')
for name in (a.native_client,a.linux_client):
 if not re.fullmatch('[a-z0-9-]+',name):p.error('simple client pod names required')
w.mkdir(mode=0o700);(w/'runner.py').write_bytes(Path(__file__).read_bytes());runid=uuid.uuid4().hex[:12]
r={'result':'RUNNING','scope':'IPv4 TCP Kubernetes hostPort on native/Linux nginx; worker loopback, Linux node, native/Linux pod clients; not UDP/IPv6/NetworkPolicy','run_id':runid,'cases':[]};created=[];sequence=0
k=['sudo','timeout','-k','5','90','kubectl','--kubeconfig=/etc/kubernetes/admin.conf','--request-timeout=60s','-n','cloud-test']
def save():(w/'result.json').write_text(json.dumps(r,indent=2)+'\n')
def run(target,args,data=None,check=True):
 global sequence
 sequence+=1;d,port,user=(cp,'22240','tester') if target=='cp' else (worker,'22241','root')
 ssh=['ssh','-o','ControlMaster=auto','-o','ControlPersist=600','-o','ControlPath='+str(w/(target+'.sock')),'-o','BatchMode=yes','-o','ConnectTimeout=45','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(d/'known_hosts'),'-i',str(cp/'id_ed25519'),'-p',port,user+'@127.0.0.1']
 z=subprocess.run(ssh+[shlex.join(args)],input=data,text=True,capture_output=True,timeout=150)
 (w/f'{sequence:03d}.stdout').write_text(z.stdout);(w/f'{sequence:03d}.stderr').write_text(z.stderr)
 if check and z.returncode:raise RuntimeError(f'command {sequence} exit {z.returncode}: '+z.stderr[-1000:])
 return z

def api(args,data=None):return run('cp',k+args,data).stdout
def rules():return run('worker',['pfctl','-a','cni-rdr/*','-sr']).stdout

def ready():
 nodes=json.loads(api(['get','nodes','-o','json']))['items'];states={n['metadata']['name']:{c['type']:c['status'] for c in n['status']['conditions']} for n in nodes}
 if len(states)<2 or any(c.get('Ready')!='True' or c.get('DiskPressure')!='False' for c in states.values()):raise RuntimeError('nodes not Ready/free of disk pressure')
 return states
save()
try:
 run('cp',['test','-f','/etc/5bsd-cloud-disposable']);run('worker',['test','-f','/tests/5bsd-cloud-disposable'])
 r['nodes_before']=ready();r['versions']=json.loads(api(['version','-o','json']))
 r['worker_pod_route']=json.loads(run('cp',['ip','-json','route','get','10.244.1.1']).stdout)
 if len(r['worker_pod_route'])!=1 or r['worker_pod_route'][0].get('gateway')!='172.30.55.2' or r['worker_pod_route'][0].get('dev')!='cluster0':raise RuntimeError('Linux lab route to worker pod subnet is missing or incorrect; configure cross-node routing before testing hostPort')
 save()
 r['runtime_hashes']=run('worker',['sha256','-r','/usr/local/bin/crio','/usr/local/bin/kubelet','/usr/local/bin/ocijail','/usr/local/bin/conmon','/usr/local/libexec/cni/portmap']).stdout
 r['cni_hashes']=run('worker',['sha256','-r']+['/usr/local/libexec/cni/'+name for name in ('bridge','firewall','host-local','loopback','portmap','static','tuning')]).stdout
 baseline=rules();(w/'pf-before.txt').write_text(baseline)
 if any(re.search(r'port\s+(?:=\s+)?'+str(port)+r'\b',baseline) for port in (18080,18081)):raise RuntimeError('chosen host port already in PF rules')
 sockets=run('worker',['sockstat','-46l','-p','18080,18081']).stdout
 if len(sockets.splitlines())!=1:raise RuntimeError('chosen host port already bound')
 for kind,image,port,marker in [('native',a.native_image,18080,'5BSD native nginx fixture'),('linux',a.linux_image,18081,'Welcome to nginx!')]:
  name='hostport-'+kind+'-'+runid
  pod={'apiVersion':'v1','kind':'Pod','metadata':{'name':name,'namespace':'cloud-test','labels':{'5bsd.io/lab-run':runid}},'spec':{'nodeSelector':{'kubernetes.io/os':'freebsd'},'tolerations':[{'key':'5bsd.io/os','operator':'Equal','value':'freebsd','effect':'NoSchedule'}],'restartPolicy':'Never','containers':[{'name':'nginx','image':image,'ports':[{'containerPort':80,'hostPort':port,'protocol':'TCP'}],'resources':{'requests':{'cpu':'10m','memory':'8Mi'},'limits':{'memory':'128Mi'}}}]}}
  (w/(kind+'-pod.json')).write_text(json.dumps(pod,indent=2)+'\n')
  obj=json.loads(api(['create','-f','-','-o','json'],json.dumps(pod)));created.append(obj)
  case={'name':name,'image':image,'host_port':port,'uid':obj['metadata']['uid'],'requests':[]};r['cases'].append(case);save()
  deadline=time.monotonic()+360
  while True:
   current=json.loads(api(['get','pod',name,'-o','json']));status=current.get('status',{});cs=status.get('containerStatuses',[])
   if current['metadata']['uid']!=case['uid']:raise RuntimeError('pod identity changed')
   if cs and cs[0].get('ready') and 'running' in cs[0].get('state',{}):break
   if status.get('phase')=='Failed' or time.monotonic()>deadline:raise RuntimeError('pod did not become ready')
   time.sleep(3)
  if current['spec']['nodeName']!='5bsd-worker' or cs[0]['imageID']!=image:raise RuntimeError('node or image identity differs')
  case['container_id']=cs[0]['containerID'];case['pod_ip']=status['podIP'];(w/(kind+'-ready.json')).write_text(json.dumps(current,indent=2)+'\n')
  active=rules();(w/(kind+'-pf-active.txt')).write_text(active)
  if not re.search(r'port\s+(?:=\s+)?'+str(port)+r'\b',active) or 'rdr-to '+case['pod_ip']+' port 80' not in active:raise RuntimeError('expected PF hostPort mapping missing')
  direct=run('cp',['curl','--fail','--silent','--show-error','--max-time','20','http://'+case['pod_ip']+'/']).stdout
  if marker not in direct:raise RuntimeError('unexpected direct server content')
  for source in ('worker-loopback','linux-control-plane',a.native_client,a.linux_client):
   url='http://'+('127.0.0.1' if source=='worker-loopback' else '172.30.55.2')+':'+str(port)+'/'
   if source=='worker-loopback':reply=run('worker',['timeout','-k','5','30','fetch','-qo','-',url]).stdout
   elif source=='linux-control-plane':reply=run('cp',['curl','--fail','--silent','--show-error','--max-time','20',url]).stdout
   else:reply=api(['exec',source,'--','/probe','get',url])
   if reply!=direct:raise RuntimeError('hostPort body differs from direct pod: '+source)
   case['requests'].append({'source':source,'body_sha256':hashlib.sha256(reply.encode()).hexdigest()});save()
  after=json.loads(api(['get','pod',name,'-o','json']));last=after['status']['containerStatuses'][0]
  if after['metadata']['uid']!=case['uid'] or last['containerID']!=case['container_id'] or last['restartCount']!=0 or not last['ready']:raise RuntimeError('nginx restarted or changed')
  case['result']='PASS';save()
 r['result']='PASS'
except Exception as error:r.update(result='FAIL',error=str(error))
finally:
 r['cleanup']=[]
 for obj in created:
  name=obj['metadata']['name']
  try:
   current=json.loads(api(['get','pod',name,'-o','json']))
   if current['metadata']['uid']!=obj['metadata']['uid']:raise RuntimeError('refusing deletion after identity change')
   api(['delete','pod',name,'--wait=true','--timeout=60s']);r['cleanup'].append({'name':name,'deleted':True})
  except Exception as error:r.update(result='FAIL');r['cleanup'].append({'name':name,'error':str(error)})
 if created:
  try:
   deadline=time.monotonic()+90
   while True:
    final=rules()
    if sorted(final.splitlines())==sorted(baseline.splitlines()):break
    if time.monotonic()>deadline:raise RuntimeError('PF rules not restored')
    time.sleep(2)
   (w/'pf-after.txt').write_text(final);r['pf_rules_restored']=True;r['nodes_after']=ready()
   r['cni_hashes_after']=run('worker',['sha256','-r']+['/usr/local/libexec/cni/'+name for name in ('bridge','firewall','host-local','loopback','portmap','static','tuning')]).stdout
   if sorted(r['cni_hashes'].splitlines())!=sorted(r['cni_hashes_after'].splitlines()):raise RuntimeError('CNI binaries changed during hostPort test')
  except Exception as error:r.update(result='FAIL',cleanup_error=str(error))
 for target,port,user,d in [('cp','22240','tester',cp),('worker','22241','root',worker)]:
  try:subprocess.run(['ssh','-o','ControlPath='+str(w/(target+'.sock')),'-p',port,'-O','exit',user+'@127.0.0.1'],capture_output=True,timeout=15)
  except subprocess.TimeoutExpired:r.setdefault('ssh_close_timeouts',[]).append(target)
 save()
print(json.dumps(r,indent=2));raise SystemExit(r['result']!='PASS')
