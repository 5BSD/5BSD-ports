#!/usr/bin/env python3
"""Disposable, cordoned-node DNS qualification; temporarily adds a kube-dns endpoint."""
import argparse,copy,importlib.util,ipaddress,json,os,re,subprocess,time,urllib.request,urllib.error,urllib.parse,uuid
from pathlib import Path
s=importlib.util.spec_from_file_location('podbase',Path(__file__).with_name('linux-bound-pod-smoke.py'));m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
def require(condition, message):
 if not condition: raise RuntimeError(message)

def parse_args(argv=None):
 p=argparse.ArgumentParser(description=__doc__)
 for name in ('node','pod-cidr','crictl','runtime-endpoint','lease-dir','core-image','probe-image','service-uid','service-ip','expected-answer','query-name','deployment','dns-namespace','client-namespace','dns-service'):
  p.add_argument('--'+name,required=True)
 for name,default in (('timeout',240),('cleanup-timeout',180),('cri-timeout',120)):
  p.add_argument('--'+name,type=int,default=default)
 a=p.parse_args(argv)
 for name in ('node','deployment','dns_namespace','client_namespace','dns_service'):
  if not re.fullmatch(r'[a-z0-9](?:[-a-z0-9.]*[a-z0-9])?',getattr(a,name)):p.error('invalid Kubernetes name')
 if not re.fullmatch(r'[0-9a-f-]{36}',a.service_uid):p.error('invalid Service UID')
 for name in ('core_image','probe_image'):
  if not re.fullmatch(r'[^\s@]+@sha256:[0-9a-f]{64}',getattr(a,name)):p.error('digest-qualified images required')
 try:
  a.pod_cidr=ipaddress.IPv4Network(a.pod_cidr,strict=True)
  for name in ('service_ip','expected_answer'):ipaddress.IPv4Address(getattr(a,name))
 except ValueError as e:p.error(str(e))
 if not a.pod_cidr.is_private:p.error('private PodCIDR required')
 if not re.fullmatch(r'[a-z0-9](?:[-a-z0-9.]*[a-z0-9])?',a.query_name):p.error('invalid query name')
 if not Path(a.crictl).is_absolute() or not Path(a.lease_dir).is_absolute():p.error('absolute paths required')
 if not a.runtime_endpoint.startswith('unix:///') or '..' in Path(a.runtime_endpoint[7:]).parts:p.error('absolute local runtime endpoint required')
 if any(not 1<=n<=3600 for n in (a.timeout,a.cleanup_timeout,a.cri_timeout)):p.error('invalid timeout')
 return a

def endpoint_records(slices):
 return [((e.get('targetRef') or {}).get('uid'),ip,(e.get('conditions') or {}).get('ready')) for x in slices for e in (x.get('endpoints') or []) for ip in (e.get('addresses') or [None])]

def validate_slice_owners(slices,service_uid):
 for item in slices:
  if item.get('endpoints'):
   require(any(o.get('kind')=='Service' and o.get('uid')==service_uid for o in (item.get('metadata',{}).get('ownerReferences') or [])),'unexpected EndpointSlice owner')
 return slices

def recover_created_pod(fetch, name, namespace, token, deadline, clock=time.monotonic, sleep=time.sleep):
 """Find a possibly accepted POST; an expired search remains indeterminate."""
 last_error=None
 while True:
  try:
   pod=fetch()
   metadata=pod.get('metadata') or {}
   require(metadata.get('name')==name and metadata.get('namespace')==namespace and
           (metadata.get('labels') or {}).get('5bsd-dns-smoke')==token and
           bool(metadata.get('uid')), 'create recovery found unowned object')
   return metadata['uid']
  except urllib.error.HTTPError as e:
   if e.code!=404:last_error=str(e)
  except (OSError,TimeoutError) as e:last_error=str(e)
  if clock()>=deadline:
   raise RuntimeError('create outcome indeterminate; search for owned pod '+namespace+'/'+name+' token '+token+'; last error '+str(last_error))
  sleep(5)

def require_exclusive(records, uid, ip):
 require(all(u==uid and address==ip for u,address,ready in records),
         'concurrent or unidentifiable shared DNS endpoint')
 return records

def delete_options(uid):
 require(bool(uid),'pod UID required for deletion')
 return {'apiVersion':'v1','kind':'DeleteOptions','preconditions':{'uid':uid},'gracePeriodSeconds':0}

def wait_endpoints(fetch,predicate,deadline,clock=time.monotonic,sleep=time.sleep):
 while True:
  records=endpoint_records(fetch())
  if predicate(records):return records
  if clock()>=deadline:raise RuntimeError('DNS endpoint wait timed out')
  sleep(5)

def answer_service(query_name,expected,service):
 labels=query_name.split('.')
 require(len(labels)>=4 and labels[2]=='svc' and all(labels),'query must be a fully qualified Service name')
 require(service.get('metadata',{}).get('name')==labels[0] and service.get('metadata',{}).get('namespace')==labels[1], 'answer Service identity mismatch')
 require(service.get('metadata',{}).get('uid'), 'answer Service UID missing')
 require(service.get('spec',{}).get('clusterIP')==expected,'answer Service ClusterIP mismatch')
 return labels[0],labels[1]

def run_command(command,cri_timeout):
 return subprocess.run(command,text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True,timeout=max(150,cri_timeout+30)).stdout.strip()

def main(argv=None):
 a=parse_args(argv)
 require(os.geteuid()==0 and Path('/etc/5bsd-cloud-disposable').is_file(),'root and disposable marker required')
 require(Path(a.crictl).is_file() and os.access(a.crictl,os.X_OK),'executable crictl required')
 require(Path(a.lease_dir).is_dir() and not Path(a.lease_dir).is_symlink(),'non-symlink lease directory required')
 k=['kubectl','--kubeconfig=/etc/kubernetes/admin.conf','--request-timeout=90s'];cri=[a.crictl,'--runtime-endpoint',a.runtime_endpoint,'--timeout',str(a.cri_timeout)+'s']
 def run(command):return run_command(command,a.cri_timeout)
 require(run(['hostname'])==a.node,'local hostname differs from requested node')
 node=json.loads(run(k+['get','node',a.node,'-o','json']));require(node['spec'].get('unschedulable') is True and node['spec']['podCIDR']==str(a.pod_cidr),'cordoned node and matching PodCIDR required')
 service=json.loads(run(k+['-n',a.dns_namespace,'get','service',a.dns_service,'-o','json']));require(service['spec']['selector']=={'k8s-app':'kube-dns'},'unexpected DNS selector')
 dnsip=service['spec']['clusterIP'];service_uid=service['metadata']['uid'];require(service_uid==a.service_uid and dnsip==a.service_ip,'DNS Service identity mismatch')
 expected=a.expected_answer
 labels=a.query_name.split('.')
 require(len(labels)>=4 and labels[2]=='svc' and all(labels),'query must be a fully qualified Service name')
 answer=json.loads(run(k+['-n',labels[1],'get','service',labels[0],'-o','json']))
 answer_service(a.query_name,expected,answer)
 answer_uid=answer['metadata']['uid']
 dep=json.loads(run(k+['-n',a.dns_namespace,'get','deployment',a.deployment,'-o','json']));spec=copy.deepcopy(dep['spec']['template']['spec'])
 images=json.loads(run(cri+['images','-o','json']))['images'];core=a.core_image;probe=a.probe_image
 require(all(any(x in (im.get('repoDigests') or []) for im in images) for x in (core,probe)),'both digest-qualified images must be cached')
 require(len(spec['containers'])==1 and spec['containers'][0]['name']=='coredns' and spec.get('serviceAccountName')=='coredns','unexpected CoreDNS deployment')
 require(not spec.get('hostNetwork',False),'host-network CoreDNS not supported')
 spec['nodeName']=a.node;spec['containers'][0]['image']=core;spec['containers'][0]['imagePullPolicy']='Never'
 proxy=subprocess.Popen(k[:2]+['proxy','--address=127.0.0.1','--port=0'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL);owned=[];report={'result':'FAILED','owned':[],'cleanup':{}}
 try:
  base=m.proxy_address(proxy)
  def req(method,p,data=None):
   q=urllib.request.Request(base+p,data=None if data is None else json.dumps(data).encode(),method=method,headers={'Content-Type':'application/json'})
   with urllib.request.urlopen(q,timeout=90) as r:return json.load(r)
  def endpoints():
   slices=req('GET','/apis/discovery.k8s.io/v1/namespaces/'+a.dns_namespace+'/endpointslices?labelSelector='+urllib.parse.quote('kubernetes.io/service-name='+a.dns_service))['items']
   return validate_slice_owners(slices,service_uid)
  require(not endpoint_records(endpoints()), 'preexisting DNS endpoint')
  token=uuid.uuid4().hex[:12]
  for kind in ('dns','client'):
   name='5bsd-dns-'+token+'-'+kind;ns=a.dns_namespace if kind=='dns' else a.client_namespace;path='/api/v1/namespaces/'+ns+'/pods'
   if kind=='dns':p={'apiVersion':'v1','kind':'Pod','metadata':{'name':name,'namespace':ns,'labels':{'k8s-app':'kube-dns','5bsd-dns-smoke':token}},'spec':spec}
   else:p={'apiVersion':'v1','kind':'Pod','metadata':{'name':name,'namespace':ns,'labels':{'5bsd-dns-smoke':token}},'spec':{'nodeName':a.node,'dnsPolicy':'ClusterFirst','restartPolicy':'Never','containers':[{'name':'probe','image':probe,'imagePullPolicy':'Never','command':['/udp-probe','serve','--port','18888','--tag','A']}]}}
   try:v=req('POST',path,p);uid=v['metadata']['uid'];owned.append((kind,ns,name,uid))
   except Exception as create_error:
    try:
     uid=recover_created_pod(lambda:req('GET',path+'/'+name),name,ns,token,time.monotonic()+a.cleanup_timeout)
     owned.append((kind,ns,name,uid))
     report.setdefault('recovered_creates',[]).append({'namespace':ns,'name':name,'uid':uid})
    except Exception as recovery_error:
     report.setdefault('unresolved_creates',[]).append({'namespace':ns,'name':name,'token':token,'error':str(recovery_error)})
    raise RuntimeError('pod create failed: '+str(create_error)) from create_error
   deadline=time.monotonic()+a.timeout
   while True:
    v=req('GET',path+'/'+name)
    if v['metadata']['uid']!=uid:raise RuntimeError('UID changed')
    status=v.get('status',{});cs=status.get('containerStatuses',[])
    if status.get('phase')=='Running' and status.get('podIP') and cs and all(x.get('ready') for x in cs):break
    if time.monotonic()>deadline:raise RuntimeError(kind+' pod timeout')
    time.sleep(5)
   ip=status['podIP'];require(ipaddress.IPv4Address(ip) in a.pod_cidr,'pod IP outside PodCIDR')
   report['owned'].append({'kind':kind,'namespace':ns,'name':name,'uid':uid,'ip':ip})
  dns=report['owned'][0];client=report['owned'][1];deadline=time.monotonic()+a.cleanup_timeout
  ready=wait_endpoints(endpoints,lambda records: [(u,ip) for u,ip,r in require_exclusive(records,dns['uid'],dns['ip']) if r is True]==[(dns['uid'],dns['ip'])],deadline)
  report['temporary_endpoint']=ready;report['kube_dns_cluster_ip']=dnsip
  # Verify the answer; this alone does not prove the resolver path.
  resolv=run(k+['-n',a.client_namespace,'exec',client['name'],'--','/probe','lookup',a.query_name])
  values=json.loads(resolv)
  after_query=require_exclusive(endpoint_records(endpoints()),dns['uid'],dns['ip'])
  require([(u,ip) for u,ip,r in after_query if r is True]==[(dns['uid'],dns['ip'])],'owned DNS endpoint lost readiness during query')
  if values!=[expected]:raise RuntimeError('DNS answer differs from Kubernetes Service ClusterIP')
  answer_after=json.loads(run(k+['-n',labels[1],'get','service',labels[0],'-o','json']))
  answer_service(a.query_name,expected,answer_after)
  require(answer_after['metadata']['uid']==answer_uid,'answer Service replaced during query')
  report['query']={'name':a.query_name,'answers':values,'expected_cluster_ip':expected,'service_uid':answer_uid}
  report['result']='PASS'
 except Exception as e:report['error']=str(e);report['stderr']=getattr(e,'stderr',None)
 finally:
  for kind,ns,name,uid in reversed(owned):
   try:
    path='/api/v1/namespaces/'+ns+'/pods';current=req('GET',path+'/'+name)
    if current['metadata']['uid']!=uid:raise RuntimeError('UID changed before cleanup')
    ip=current.get('status',{}).get('podIP')
    req('DELETE',path+'/'+name,delete_options(uid));deadline=time.monotonic()+a.cleanup_timeout
    while True:
     try:v=req('GET',path+'/'+name)
     except urllib.error.HTTPError as e:
      if e.code==404:break
      raise
     if v['metadata']['uid']!=uid:raise RuntimeError('name reused')
     if time.monotonic()>deadline:raise RuntimeError('pod cleanup timed out')
     time.sleep(5)
    if not ip:raise RuntimeError('no pod IP; lease cleanup not verified')
    result={};m.wait_sandbox_cleanup(lambda:json.loads(run(cri+['pods','-o','json']))['items'],lambda:Path(a.lease_dir,ip).exists(),uid,result,timeout=a.cleanup_timeout);report['cleanup'][name]=result
   except Exception as e:report['cleanup'][name]={'error':str(e)};report['result']='FAIL'
  if owned:
   try:
    deadline=time.monotonic()+a.cleanup_timeout;dnsuid=next((u for kind,ns,name,u in owned if kind=='dns'),None);dnsip_owned=next((x['ip'] for x in report['owned'] if x['kind']=='dns'),None)
    if dnsuid:wait_endpoints(endpoints,lambda records: not any(u==dnsuid or (dnsip_owned is not None and ip==dnsip_owned) for u,ip,r in records),deadline)
    after=req('GET','/api/v1/namespaces/'+a.dns_namespace+'/services/'+a.dns_service)
    if after['metadata']['uid']!=service_uid or after['spec']['clusterIP']!=dnsip:raise RuntimeError('kube-dns service identity changed')
    report['dns_endpoint_cleanup']='PASS'
   except Exception as e:report['dns_endpoint_cleanup']='FAIL: '+str(e);report['result']='FAIL'
  proxy.terminate()
  try:proxy.wait(timeout=10)
  except subprocess.TimeoutExpired:proxy.kill();proxy.wait()
  proxy.stdout.close();print(json.dumps(report,indent=2),flush=True)
 if report['result']!='PASS' or report.get('unresolved_creates') or len(report['cleanup'])!=2 or report.get('dns_endpoint_cleanup')!='PASS':raise SystemExit(1)

if __name__ == "__main__":main()
