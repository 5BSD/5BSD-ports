#!/usr/bin/env python3
"""Owned TCP/UDP ClusterIP test on one cordoned disposable Linux node."""
import argparse, importlib.util, ipaddress, json, os, re, subprocess, time, urllib.error, urllib.request, urllib.parse, uuid
from pathlib import Path

s=importlib.util.spec_from_file_location('pod_smoke_base',Path(__file__).with_name('linux-bound-pod-smoke.py'))
m=importlib.util.module_from_spec(s);s.loader.exec_module(m)

def require(value, message):
 if not value: raise RuntimeError(message)

def parse_args(argv=None):
 p=argparse.ArgumentParser(description=__doc__)
 for field in ('node','pod-cidr','crictl','runtime-endpoint','image','lease-dir','binary-sha256'):p.add_argument('--'+field,required=True)
 for field,default in [('timeout',240),('cleanup-timeout',180),('cri-timeout',120)]:p.add_argument('--'+field,type=int,default=default)
 a=p.parse_args(argv)
 if not re.fullmatch(r'[a-z0-9](?:[-a-z0-9.]*[a-z0-9])?',a.node):p.error('invalid node')
 try:a.pod_cidr=ipaddress.IPv4Network(a.pod_cidr,strict=True)
 except ValueError as e:p.error(str(e))
 if not a.pod_cidr.is_private:p.error('private PodCIDR required')
 if not re.fullmatch(r'[^\s@]+@sha256:[0-9a-f]{64}',a.image) or not re.fullmatch(r'[0-9a-f]{64}',a.binary_sha256):p.error('digest-qualified image and SHA256 required')
 if not Path(a.crictl).is_absolute() or not Path(a.lease_dir).is_absolute():p.error('absolute crictl and lease paths required')
 if not a.runtime_endpoint.startswith('unix:///') or '..' in Path(a.runtime_endpoint[7:]).parts:p.error('local absolute unix runtime endpoint required')
 if any(not 1<=n<=3600 for n in (a.timeout,a.cleanup_timeout,a.cri_timeout)):p.error('invalid timeout')
 return a

def verify_udp(lines,source,target,tag,phase):
 require(len(lines)==2 and lines[0].get('result')=='PASS' and lines[0].get('observed')=='reply'
         and lines[0].get('source')==[source,41013] and lines[0].get('peer')==[target,18888]
         and lines[0].get('tag')==tag and lines[0].get('expected_tag')==tag and lines[0].get('phase')==phase
         and lines[1].get('event')=='summary' and lines[1].get('probes')==1 and lines[1].get('failures')==0
         and lines[1].get('result')=='PASS','UDP observation mismatch')

def delete_options(uid):
 require(isinstance(uid,str) and bool(uid), 'pod UID required for deletion')
 return {'apiVersion':'v1','kind':'DeleteOptions','preconditions':{'uid':uid},'gracePeriodSeconds':0}

def wait_owned_slices_absent(fetch, service_uid, deadline, clock=time.monotonic, sleep=time.sleep):
 while True:
  leftovers=fetch()
  owned=[item for item in leftovers if any(o.get('uid')==service_uid for o in item.get('metadata',{}).get('ownerReferences',[]))]
  if not owned:return
  if clock()>=deadline:raise RuntimeError('owned EndpointSlice cleanup timeout')
  sleep(5)

def verified_endpoints(slices,service_uid,pod_uid,pod_ip):
 ports=set(); addresses=set()
 for item in slices:
  owners=item.get('metadata',{}).get('ownerReferences',[])
  if not any(o.get('uid')==service_uid and o.get('kind')=='Service' for o in owners):continue
  for p in item.get('ports',[]):
   if p.get('port')==18888 and p.get('protocol') in ('TCP','UDP'):ports.add(p['protocol'])
  for endpoint in item.get('endpoints',[]):
   if endpoint.get('conditions',{}).get('ready') is True:
    if endpoint.get('targetRef',{}).get('uid')!=pod_uid:return False
    addresses.update(endpoint.get('addresses',[]))
 return ports=={'TCP','UDP'} and addresses=={pod_ip}

def main(argv=None):
 args=parse_args(argv)
 require(os.geteuid()==0 and Path('/etc/5bsd-cloud-disposable').is_file(), 'root and disposable marker required')
 cri=[args.crictl,'--runtime-endpoint',args.runtime_endpoint,'--timeout',str(args.cri_timeout)+'s']
 image=args.image
 binary=args.binary_sha256
 kubectl=['kubectl','--kubeconfig=/etc/kubernetes/admin.conf','--request-timeout=90s']
 def run(args,input=None):return subprocess.run(args,input=input,text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True,timeout=150).stdout.strip()
 require(run(['hostname'])==args.node, 'local hostname must match node')
 require(Path(args.crictl).is_file() and os.access(args.crictl,os.X_OK), 'executable crictl required')
 require(Path(args.lease_dir).is_dir() and not Path(args.lease_dir).is_symlink(), 'non-symlink lease directory required')
 node=json.loads(run(kubectl+['get','node',args.node,'-o','json']))
 require(node.get('metadata',{}).get('name')==args.node and node.get('spec',{}).get('unschedulable') is True and node.get('spec',{}).get('podCIDR')==str(args.pod_cidr), 'node must be cordoned and PodCIDR must match')
 images=json.loads(run(cri+['images','-o','json']))['images']; require(any(image in (x.get('repoDigests') or []) for x in images), 'image digest not cached')
 proxy=subprocess.Popen(kubectl[:2]+['proxy','--address=127.0.0.1','--port=0'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
 report={'result':'FAILED','pods':{},'cleanup':{}};owned=[];service=None
 try:
  base=m.proxy_address(proxy);path='/api/v1/namespaces/default/pods'
  def req(method,p,data=None):
   q=urllib.request.Request(base+p,data=None if data is None else json.dumps(data).encode(),method=method,headers={'Content-Type':'application/json'})
   with urllib.request.urlopen(q,timeout=90) as r:return json.load(r)
  token=uuid.uuid4().hex[:12]
  for tag in ('A','B'):
   name='5bsd-net-'+token+'-'+tag.lower();pod={'apiVersion':'v1','kind':'Pod','metadata':{'name':name,'namespace':'default','labels':{'5bsd-network-smoke':token,'5bsd-network-role':tag.lower()}},'spec':{'nodeName':args.node,'restartPolicy':'Never','containers':[{'name':'probe','image':image,'imagePullPolicy':'Never','command':['/udp-probe','serve','--port','18888','--tag',tag]}]}}
   try:
    made=req('POST',path,pod);uid=made['metadata']['uid'];owned.append((name,uid))
   except Exception:
    try:
     recovered=req('GET',path+'/'+name)
     if recovered.get('metadata',{}).get('labels',{}).get('5bsd-network-smoke')==token:owned.append((name,recovered['metadata']['uid']))
    except Exception as recovery:report.setdefault('recovery_errors',[]).append(str(recovery))
    raise
   deadline=time.monotonic()+args.timeout
   while True:
    v=req('GET',path+'/'+name);require(v['metadata']['uid']==uid,'pod UID changed')
    if v.get('status',{}).get('phase')=='Running' and v['status'].get('podIP') and all(c.get('ready') for c in v['status'].get('containerStatuses',[])) and v['status'].get('containerStatuses'):break
    if time.monotonic()>deadline:raise RuntimeError('pod startup timed out: '+name)
    time.sleep(5)
   ip=str(ipaddress.IPv4Address(v['status']['podIP']));require(ipaddress.IPv4Address(ip) in args.pod_cidr,'pod IP outside PodCIDR')
   identity=run(kubectl+['exec',name,'--','/udp-probe','identity']);require(identity==binary,'binary identity mismatch')
   ids=[x['id'] for x in json.loads(run(cri+['pods','-o','json']))['items'] if x.get('metadata',{}).get('uid')==uid];require(len(ids)==1,'expected one owned sandbox')
   report['pods'][tag]={'name':name,'uid':uid,'ip':ip,'sandbox':ids[0],'identity_sha256':identity}
  svcpath='/api/v1/namespaces/default/services';svcname='5bsd-svc-'+token
  endpoint_path='/apis/discovery.k8s.io/v1/namespaces/default/endpointslices?labelSelector='+urllib.parse.quote('kubernetes.io/service-name='+svcname,safe='')
  payload={'apiVersion':'v1','kind':'Service','metadata':{'name':svcname,'namespace':'default','labels':{'5bsd-network-smoke':token}},'spec':{'selector':{'5bsd-network-smoke':token,'5bsd-network-role':'a'},'ports':[{'name':'tcp','protocol':'TCP','port':18888,'targetPort':18888},{'name':'udp','protocol':'UDP','port':18888,'targetPort':18888}]}}
  try:
   service=req('POST',svcpath,payload)
  except Exception:
   try:
    recovered=req('GET',svcpath+'/'+svcname)
    if recovered.get('metadata',{}).get('labels',{}).get('5bsd-network-smoke')==token:service=recovered
   except Exception as recovery:report.setdefault('recovery_errors',[]).append(str(recovery))
   raise
  suid=service['metadata']['uid'];vip=str(ipaddress.IPv4Address(service['spec']['clusterIP']));report['service']={'name':svcname,'uid':suid,'clusterIP':vip}
  deadline=time.monotonic()+args.timeout
  while True:
   slices=req('GET',endpoint_path)['items']
   if verified_endpoints(slices,suid,report['pods']['A']['uid'],report['pods']['A']['ip']):break
   if time.monotonic()>deadline:raise RuntimeError('owned ready EndpointSlice not observed')
   time.sleep(5)
  report['endpoint_slices']=slices
  origin=report['pods']['B'];nonce=uuid.uuid4().hex
  tcp=run(kubectl+['exec',origin['name'],'--','/udp-probe','tcp-client','--destination',vip,'--port','18888','--timeout','30','--tag','A','--token',nonce]);require(tcp==nonce,'TCP response mismatch')
  udp=run(kubectl+['exec','-i',origin['name'],'--','/udp-probe','client','--destination',vip,'--port','18888','--source-address',origin['ip'],'--source-port','41013','--timeout','30'],json.dumps({'phase':'clusterip','expect':'reply','tag':'A'})+'\n')
  lines=[json.loads(x) for x in udp.splitlines()];verify_udp(lines,origin['ip'],vip,'A','clusterip')
  report['checks']={'tcp_token':nonce,'udp':lines}
  report['result']='PASS'
 except Exception as e: report['error']=str(e);report['stderr']=getattr(e,'stderr',None)
 finally:
  if service:
   try:
    req('DELETE',svcpath+'/'+svcname,delete_options(service['metadata']['uid']));deadline=time.monotonic()+args.cleanup_timeout
    while True:
     try:current=req('GET',svcpath+'/'+svcname)
     except urllib.error.HTTPError as exc:
      if exc.code==404:break
      raise
     if current['metadata']['uid']!=service['metadata']['uid']:raise RuntimeError('service name reused')
     if time.monotonic()>deadline:raise RuntimeError('service deletion timeout')
     time.sleep(5)
    wait_owned_slices_absent(lambda:req('GET',endpoint_path)['items'],service['metadata']['uid'],deadline)
    report['service_cleanup']='PASS'
   except Exception as exc:report['service_cleanup']='FAILED: '+str(exc);report['result']='FAIL'
  for name,uid in reversed(owned):
   try:
    req('DELETE',path+'/'+name,delete_options(uid)); deadline=time.monotonic()+args.cleanup_timeout
    while True:
     try:v=req('GET',path+'/'+name)
     except urllib.error.HTTPError as e:
      if e.code==404:break
      raise
     if v['metadata']['uid']!=uid:raise RuntimeError('name reused')
     if time.monotonic()>deadline:raise RuntimeError('API deletion timeout')
     time.sleep(5)
    pod=next((v for v in report['pods'].values() if v['uid']==uid),None)
    if not pod: raise RuntimeError('pod IP not recorded; cannot verify lease')
    r={};m.wait_sandbox_cleanup(lambda:json.loads(run(cri+['pods','-o','json']))['items'],lambda:Path(args.lease_dir,pod['ip']).exists(),uid,r,timeout=args.cleanup_timeout);report['cleanup'][name]=r
   except Exception as e:report['cleanup'][name]={'error':str(e)};report['result']='FAIL'
  proxy.terminate()
  try:proxy.wait(timeout=10)
  except subprocess.TimeoutExpired:proxy.kill();proxy.wait()
  proxy.stdout.close();print(json.dumps(report,indent=2),flush=True)
 return 0 if report['result']=='PASS' and report.get('service_cleanup')=='PASS' and len(report['cleanup'])==2 else 1

if __name__=="__main__":raise SystemExit(main())
