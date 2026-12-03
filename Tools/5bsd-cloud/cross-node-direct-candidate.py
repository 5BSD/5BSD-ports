#!/usr/bin/env python3
"""Disposable cross-node direct network qualification; see accompanying protocol."""
import argparse, importlib.util, ipaddress, json, os, re, subprocess, time, urllib.error, urllib.request, uuid
from pathlib import Path
import cross_node_remote as remote
spec=importlib.util.spec_from_file_location('podbase',Path(__file__).with_name('linux-bound-pod-smoke.py'))
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)

def require(v,msg):
 if not v:raise RuntimeError(msg)

def command(argv,data=None,timeout=150):
 r=subprocess.run(argv,input=data,text=True,capture_output=True,timeout=timeout)
 if r.returncode:raise RuntimeError('command failed (%s): %s' %(r.returncode,r.stderr[-2000:]))
 return r.stdout.strip()

def verify_node(node,expected):
 md=node.get('metadata',{});sp=node.get('spec',{});st=node.get('status',{})
 require(md.get('name')==expected['node'] and md.get('uid')==expected['node_uid'],'node identity mismatch')
 require((md.get('labels') or {}).get('kubernetes.io/os')==expected['node_os'],'node OS label mismatch')
 require(sp.get('unschedulable') is True and sp.get('podCIDR')==expected['pod_cidr'],'node cordon or CIDR mismatch')
 require(any(c.get('type')=='Ready' and c.get('status')=='True' for c in st.get('conditions',[])),'node not Ready')

def verify_runtime_class(obj,host):
 require(host['runtime_class'] is not None,'default runtime handler mapping is not independently established')
 metadata=obj.get('metadata') or {}
 require(metadata.get('name')==host['runtime_class'] and obj.get('handler')==host['runtime_handler'] and bool(metadata.get('uid')) and bool(metadata.get('resourceVersion')),'RuntimeClass handler or identity mismatch')
 return {'name':metadata['name'],'uid':metadata['uid'],'resourceVersion':metadata['resourceVersion'],'handler':obj['handler']}

def validate_host_receipt(r,host,uid=None,ip=None):
 require(r.get('node')==host['node'] and r.get('disposable') is True,'host identity or disposable marker missing')
 require(r.get('runtime_endpoint')==host['runtime_endpoint'] and r.get('pod_cidr')==host['pod_cidr'],'host runtime or CIDR mismatch')
 if uid is None:
  require(host['image'] in r.get('image_digests',[]),'image digest absent from runtime')
  require(r.get('route_verified') is True,'peer route prerequisite missing')
 else:
  require(r.get('pod_uid')==uid and r.get('pod_ip')==ip,'cleanup receipt identity mismatch')
  require(r.get('sandboxes')==[] and r.get('lease_exists') is False,'sandbox or IP lease remains')

def recover_create(get,name,namespace,token,deadline,clock=time.monotonic,sleep=time.sleep):
 while True:
  try:
   x=get();md=x.get('metadata') or {}
   require(md.get('name')==name and md.get('namespace')==namespace and (md.get('labels') or {}).get('5bsd-cross-smoke')==token and bool(md.get('uid')),'foreign create recovery object')
   return md['uid']
  except urllib.error.HTTPError as e:
   if e.code!=404:raise
  except (OSError,TimeoutError):pass
  if clock()>=deadline:raise RuntimeError('indeterminate create: %s/%s token %s'%(namespace,name,token))
  sleep(5)

def observation_scope():
 return {'tcp_destination_source':'MEASURED','udp_destination_source':'NOT_MEASURED','nat_source_preservation':'NOT_MEASURED'}

def case_result(src,dst,nonce,peer,lines):
 return {'source':src,'destination':dst,'tcp_token':nonce,'tcp_receiver_log':peer,'tcp_destination_source':'PASS','udp_connectivity':'PASS','udp_destination_source':'NOT_MEASURED','udp':lines}

def verify_udp(lines,src,dst,tag,phase):
 require(len(lines)==2 and lines[0].get('result')=='PASS' and lines[0].get('observed')=='reply' and lines[0].get('source')==[src,41013] and lines[0].get('peer')==[dst,18888] and lines[0].get('tag')==tag and lines[0].get('expected_tag')==tag and lines[0].get('phase')==phase and lines[1].get('result')=='PASS' and lines[1].get('probes')==1 and lines[1].get('failures')==0,'UDP observation mismatch')

def verify_tcp_log(log,nonce,source):
 matches=[line for line in log.splitlines() if 'request path=/'+nonce+' ' in line]
 require(len(matches)==1 and re.search(r' peer='+re.escape(source)+r':\d+$',matches[0]) is not None,'TCP receiver peer or nonce mismatch')
 return matches[0]

def cleanup_owned(api,hostcheck,owned,timeout,clock=time.monotonic,sleep=time.sleep):
 results={}
 for pod in reversed(owned):
  deadline=clock()+timeout
  name,uid,ip,host=pod['name'],pod['uid'],pod.get('ip'),pod['host']
  try:
   api('DELETE',name,{'apiVersion':'v1','kind':'DeleteOptions','preconditions':{'uid':uid},'gracePeriodSeconds':0})
   while True:
    try:
     obj=api('GET',name,None);require(obj['metadata']['uid']==uid,'pod name reused')
    except urllib.error.HTTPError as e:
     if e.code==404:break
     raise
    if clock()>=deadline:raise RuntimeError('API cleanup timed out')
    sleep(5)
   require(bool(ip),'owned pod IP unavailable; lease cleanup unverified')
   while True:
    receipt=hostcheck(host,uid,ip)
    try:validate_host_receipt(receipt,host,uid,ip);break
    except RuntimeError:
     if clock()>=deadline:raise
     sleep(5)
   results[name]={'result':'PASS','receipt':receipt}
  except Exception as e:results[name]={'result':'FAIL','error':str(e),'uid':uid,'ip':ip}
 return results

def parse_config(path):
 c=json.loads(Path(path).read_text());require(set(c)=={'namespace','hosts','timeout','cleanup_timeout'},'unexpected config keys')
 require(re.fullmatch(r'[a-z0-9](?:[-a-z0-9]*[a-z0-9])?',c['namespace']) is not None,'invalid namespace')
 require(len(c['hosts'])==2,'exactly two hosts required')
 for h in c['hosts']:
  require(set(h)=={'node','node_uid','pod_cidr','runtime_endpoint','image','udp_sha256','http_sha256','runtime_class','runtime_handler','node_os','image_os','inventory'},'unexpected host fields')
  require(re.fullmatch(r'[a-z0-9](?:[-a-z0-9.]*[a-z0-9])?',h['node']) is not None and bool(h['node_uid']),'invalid node identity')
  require(re.fullmatch(r'[^\s@]+@sha256:[0-9a-f]{64}',h['image']) is not None,'image must be digest-qualified')
  require(all(re.fullmatch(r'[0-9a-f]{64}',h[x]) for x in ('udp_sha256','http_sha256')),'binary hashes required')
  require(h['node_os'] in ('linux','freebsd') and h['image_os'] in ('linux','freebsd') and isinstance(h['runtime_handler'],str),'node/image OS and runtime handler required')
  require(h['runtime_class'] is None or re.fullmatch(r'[a-z0-9](?:[-a-z0-9.]*[a-z0-9])?',h['runtime_class']),'invalid runtime class')
  require(isinstance(h['inventory'],list) and h['inventory'] and all(isinstance(x,str) for x in h['inventory']) and Path(h['inventory'][0]).is_absolute(),'absolute inventory command required')
  require(h['runtime_endpoint'].startswith('unix:///'),'local Unix runtime endpoint required')
  require(ipaddress.IPv4Network(h['pod_cidr'],strict=True).is_private,'private PodCIDR required')
 require(c['hosts'][0]['node']!=c['hosts'][1]['node'] and not ipaddress.ip_network(c['hosts'][0]['pod_cidr']).overlaps(ipaddress.ip_network(c['hosts'][1]['pod_cidr'])),'nodes/CIDRs must differ')
 require(all(isinstance(c[x],int) and 1<=c[x]<=3600 for x in ('timeout','cleanup_timeout')),'invalid timeout')
 return c

def main():
 ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--config',required=True)
 group=ap.add_mutually_exclusive_group(required=True);group.add_argument('--kubeconfig');group.add_argument('--remote-config');a=ap.parse_args()
 c=parse_config(a.config);remote_cfg=None
 if a.remote_config:
  remote_cfg=remote.load_config(a.remote_config);remote.validate_guest(remote_cfg)
  k=['@remote-kubectl']
 else:
  require(os.geteuid()==0 and Path('/etc/5bsd-cloud-disposable').is_file(),'root and disposable coordinator marker required')
  require(Path(a.kubeconfig).is_absolute() and Path(a.kubeconfig).is_file(),'absolute kubeconfig required')
  k=['kubectl','--kubeconfig='+a.kubeconfig,'--request-timeout=90s']
 def lab_command(argv,data=None,timeout=150):
  if remote_cfg and argv and argv[0]=='@remote-kubectl':return remote.kubectl(remote_cfg,argv[1:],data,timeout)
  return command(argv,data,timeout)
 ns=c['namespace'];hosts=c['hosts'];report={'result':'FAIL','scope':observation_scope(),'pods':[],'cases':[],'cleanup':{},'unresolved_creates':[]};owned=[]
 def hostcheck(h,uid=None,ip=None):
  request={'mode':'preflight' if uid is None else 'cleanup','node':h['node'],'runtime_endpoint':h['runtime_endpoint'],'pod_cidr':h['pod_cidr'],'peer_cidr':next(x['pod_cidr'] for x in hosts if x is not h),'image':h['image'],'runtime_class':h['runtime_class'],'runtime_class_evidence':h['class_evidence'],'runtime_handler':h['runtime_handler'],'image_os':h['image_os'],'pod_uid':uid,'pod_ip':ip}
  return json.loads(lab_command(h['inventory'],json.dumps(request),timeout=max(150,c['timeout'])))
 for h in hosts:
  if h['runtime_class'] is None:
   require(h['node_os'] in ('linux','freebsd') and h['runtime_handler']=='','unsupported default runtime')
   h['class_evidence']={'mode':'default-'+h['node_os']}
  else:h['class_evidence']=verify_runtime_class(json.loads(lab_command(k+['get','runtimeclass',h['runtime_class'],'-o','json'])),h)
  verify_node(json.loads(lab_command(k+['get','node',h['node'],'-o','json'])),h)
  preflight=hostcheck(h);validate_host_receipt(preflight,h)
  if h['runtime_class'] is None:
   require(isinstance(preflight.get('default_runtime'),dict),'default runtime configuration evidence missing')
   h['default_runtime_evidence']=preflight['default_runtime']
 if remote_cfg:proxy,local_tmp,local_socket,remote_socket=remote.proxy(remote_cfg)
 else:proxy=subprocess.Popen(k[:2]+['proxy','--address=127.0.0.1','--port=0'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
 try:
  if remote_cfg:
   remote.wait_ready(proxy,remote_socket)
   remote.verify_local_socket(local_socket)
   require(bool(remote.request(local_socket,'GET','/version',timeout=30).get('gitVersion')),'forwarded API check failed')
   for host in hosts:verify_node(remote.request(local_socket,'GET','/api/v1/nodes/'+host['node'],timeout=30),host)
   origin=None
  else:origin=base.proxy_address(proxy)
  path='/api/v1/namespaces/'+ns+'/pods'
  def req(method,name,data=None):
   require(proxy.poll() is None,'API proxy connection exited')
   resource=path+('/'+name if name else '')
   if remote_cfg:return remote.request(local_socket,method,resource,data)
   request=urllib.request.Request(origin+resource,data=None if data is None else json.dumps(data).encode(),method=method,headers={'Content-Type':'application/json'})
   with urllib.request.urlopen(request,timeout=90) as response:return json.load(response)
  token=uuid.uuid4().hex
  for i,h in enumerate(hosts):
   tag='AB'[i];name='5bsd-cross-'+token[:12]+'-'+tag.lower()
   pod={'apiVersion':'v1','kind':'Pod','metadata':{'namespace':ns,'name':name,'labels':{'5bsd-cross-smoke':token}},'spec':{'nodeName':h['node'],'restartPolicy':'Never','containers':[{'name':'udp','image':h['image'],'imagePullPolicy':'Never','command':['/udp-probe','serve','--port','18888','--tag',tag]},{'name':'http','image':h['image'],'imagePullPolicy':'Never','command':['/probe','serve']}]}}
   if h['runtime_class'] is not None:pod['spec']['runtimeClassName']=h['runtime_class']
   try:
    made=req('POST','',pod);uid=made['metadata']['uid']
   except Exception as e:
    try:
     uid=recover_create(lambda:req('GET',name),name,ns,token,time.monotonic()+c['cleanup_timeout']);owned.append({'name':name,'uid':uid,'host':h})
    except Exception as recovery:report['unresolved_creates'].append({'name':name,'namespace':ns,'token':token,'error':str(recovery)})
    raise RuntimeError('create request failed: '+str(e)) from e
   item={'name':name,'uid':uid,'host':h,'tag':tag};owned.append(item)
   deadline=time.monotonic()+c['timeout']
   while True:
    obj=req('GET',name);require(obj['metadata']['uid']==uid and obj['spec'].get('nodeName')==h['node'],'pod identity or placement changed')
    status=obj.get('status',{});statuses=status.get('containerStatuses') or []
    if status.get('phase')=='Running' and status.get('podIP') and len(statuses)==2 and all(x.get('ready') for x in statuses):break
    if time.monotonic()>=deadline:raise RuntimeError('pod startup timeout')
    time.sleep(5)
   ip=str(ipaddress.IPv4Address(status['podIP']));item['ip']=ip;require(ipaddress.ip_address(ip) in ipaddress.ip_network(h['pod_cidr']),'pod IP outside assigned CIDR')
   identity=lab_command(k+['-n',ns,'exec',name,'-c','udp','--','/udp-probe','identity']);require(identity==h['udp_sha256'],'UDP probe identity mismatch')
   if h['runtime_class'] is not None:require(verify_runtime_class(json.loads(lab_command(k+['get','runtimeclass',h['runtime_class'],'-o','json'])),h)==h['class_evidence'],'RuntimeClass changed during test')
   # Adapter must verify actual runtime handler and HTTP binary bytes for this UID.
   request={'mode':'inspect','node':h['node'],'runtime_endpoint':h['runtime_endpoint'],'pod_uid':uid,'pod_ip':ip,'runtime_class':h['runtime_class'],'runtime_class_evidence':h['class_evidence'],'runtime_handler':h['runtime_handler'],'image_os':h['image_os'],'image':h['image'],'http_sha256':h['http_sha256'],'udp_sha256':h['udp_sha256'],'default_runtime_evidence':h.get('default_runtime_evidence')}
   inspection=json.loads(lab_command(h['inventory'],json.dumps(request),timeout=max(150,c['timeout'])))
   require(inspection.get('node')==h['node'] and inspection.get('pod_uid')==uid and inspection.get('pod_ip')==ip and inspection.get('handler_selection_verified') is True and isinstance(inspection.get('handler_evidence'),str) and bool(inspection['handler_evidence']) and inspection.get('http_binary_sha256')==h['http_sha256'] and inspection.get('udp_binary_sha256')==h['udp_sha256'] and bool(inspection.get('sandbox_id')),'runtime inspection mismatch')
   report['pods'].append({'name':name,'uid':uid,'ip':ip,'node':h['node'],'sandbox_id':inspection['sandbox_id'],'udp_sha256':identity,'http_sha256':h['http_sha256'],'handler_evidence':inspection.get('handler_evidence','CRI sandbox handler and configured runtime')})
  for src,dst in ((owned[0],owned[1]),(owned[1],owned[0])):
   nonce=uuid.uuid4().hex
   response=json.loads(lab_command(k+['-n',ns,'exec',src['name'],'-c','http','--','/probe','get','http://'+dst['ip']+':8080/'+nonce]))
   require(response.get('hostname')==dst['name'],'TCP response hostname mismatch')
   logs=lab_command(k+['-n',ns,'logs',dst['name'],'-c','http','--tail=200']);peer=verify_tcp_log(logs,nonce,src['ip'])
   phase='direct-'+src['tag']+dst['tag'];data=json.dumps({'phase':phase,'expect':'reply','tag':dst['tag']})+'\n'
   out=lab_command(k+['-n',ns,'exec','-i',src['name'],'-c','udp','--','/udp-probe','client','--destination',dst['ip'],'--port','18888','--source-address',src['ip'],'--source-port','41013','--timeout','30'],data)
   lines=[json.loads(x) for x in out.splitlines()];verify_udp(lines,src['ip'],dst['ip'],dst['tag'],phase)
   report['cases'].append(case_result(src['name'],dst['name'],nonce,peer,lines))
  report['result']='PASS'
 except Exception as e:report['error']=str(e)
 finally:
  if owned:
   report['cleanup']=cleanup_owned(req,hostcheck,owned,c['cleanup_timeout'])
   if len(report['cleanup'])!=len(owned) or any(x['result']!='PASS' for x in report['cleanup'].values()):report['result']='FAIL'
  if remote_cfg:
   try:remote.close_proxy(proxy,local_tmp)
   except Exception as e:report['proxy_cleanup_error']=str(e);report['result']='FAIL'
  else:
   proxy.terminate()
   try:proxy.wait(timeout=10)
   except subprocess.TimeoutExpired:proxy.kill();proxy.wait()
   if proxy.stdout:proxy.stdout.close()
 print(json.dumps(report,indent=2))
 return 0 if report['result']=='PASS' and len(report['cases'])==2 and len(report['cleanup'])==2 and not report['unresolved_creates'] else 1
if __name__=='__main__':
 try:raise SystemExit(main())
 except Exception as e:
  print(json.dumps({'result':'FAIL','stage':'preflight','error':str(e)}));raise SystemExit(1)
