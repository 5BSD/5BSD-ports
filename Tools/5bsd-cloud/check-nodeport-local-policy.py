#!/usr/bin/env python3.12
"""Check PF external Local-policy rules with a real remote-node registry endpoint."""
import argparse,json,shlex,subprocess,time,re
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
for n in ['work','control-plane','worker']:p.add_argument('--'+n,type=Path,required=True)
p.add_argument('--remote-address',choices=['172.30.55.1','10.244.0.1'],default='172.30.55.1')
a=p.parse_args();remote=a.remote_address;w=a.work.resolve();cp=a.control_plane.resolve();worker=a.worker.resolve()
if w.exists() or not all(x.is_relative_to('/usr/obj') for x in [w,cp,worker]):p.error('new work and lab paths under /usr/obj required')
w.mkdir();created=[];r={'scope':'IPv4 TCP external Local packet-drop and remote Cluster-path checks; not source-IP preservation, IPv6 or conformance','remote_address':remote,'outside_source':'172.30.55.1','result':'RUNNING'}
def save():(w/'result.json').write_text(json.dumps(r,indent=2)+'\n')
def run(target,args,data=None,check=True,raw=False):
 d,port,user=(cp,'22240','tester') if target=='cp' else (worker,'22241','root')
 ssh=['ssh','-o','BatchMode=yes','-o','ConnectTimeout=10','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(d/'known_hosts'),'-i',str(cp/'id_ed25519'),'-p',port,user+'@127.0.0.1']
 z=subprocess.run(ssh+[shlex.join(args)],input=data,capture_output=True,text=True,timeout=60)
 if check and z.returncode:raise RuntimeError(z.stderr[-2000:])
 return z if raw else z.stdout
k=['sudo','timeout','-k','5','40','kubectl','--kubeconfig=/etc/kubernetes/admin.conf','--request-timeout=20s','-n','cloud-test']
def rules():return run('worker',['pfctl','-a','cni-rdr/*','-sr'])
save()
try:
 run('cp',['test','-f','/etc/5bsd-cloud-disposable']);run('worker',['test','-f','/tests/5bsd-cloud-disposable'])
 nodes=json.loads(run('cp',k+['get','nodes','-o','json']));(w/'nodes.json').write_text(json.dumps(nodes,indent=2)+'\n')
 node=next(x for x in nodes['items'] if x['metadata']['name']=='linux-control-plane')
 assert any(x['address']=='172.30.55.1' and x['type']=='InternalIP' for x in node['status']['addresses'])
 addresses=json.loads(run('cp',['ip','-j','address','show']));(w/'linux-addresses.json').write_text(json.dumps(addresses,indent=2)+'\n')
 assert any(x.get('local')==remote for interface in addresses for x in interface.get('addr_info',[]))
 assert json.loads(run('cp',['curl','--fail','--silent','--show-error','--max-time','10','http://'+remote+':5000/v2/']))=={}
 name='nodeport-remote-local'
 svc={'apiVersion':'v1','kind':'Service','metadata':{'name':name},'spec':{'type':'NodePort','externalTrafficPolicy':'Local','ports':[{'name':'registry','port':80,'targetPort':5000,'protocol':'TCP'}]}}
 svc=json.loads(run('cp',k+['create','-f','-','-o','json'],json.dumps(svc)));created.append(('service',svc))
 ep={'apiVersion':'discovery.k8s.io/v1','kind':'EndpointSlice','metadata':{'name':name,'labels':{'kubernetes.io/service-name':name,'endpointslice.kubernetes.io/managed-by':'5bsd-lab'}},'addressType':'IPv4','ports':[{'name':'registry','port':5000,'protocol':'TCP'}],'endpoints':[{'addresses':[remote],'nodeName':'linux-control-plane','conditions':{'ready':True}}]}
 ep=json.loads(run('cp',k+['create','-f','-','-o','json'],json.dumps(ep)));created.append(('endpointslice',ep))
 (w/'objects.json').write_text(json.dumps([x for _,x in created],indent=2)+'\n')
 nodeport=svc['spec']['ports'][0]['nodePort'];r['node_port']=nodeport
 deadline=time.monotonic()+90
 while True:
  text=rules()
  if 'to '+svc['spec']['clusterIP']+' port = 80 rdr-to '+remote+' port 5000' in text:break
  if time.monotonic()>deadline:raise RuntimeError('remote endpoint ClusterIP control rule did not converge')
  time.sleep(2)
 (w/'rules.txt').write_text(text)
 bad=[line.strip() for line in text.splitlines() if re.search(r'match in inet proto tcp from any to 172\.30\.55\.2 port = '+str(nodeport)+r' rdr-to '+re.escape(remote)+r' port 5000',line)]
 r['cluster_ip_remote_control']=True;r['unrestricted_remote_nodeport_rules']=bad
 r['result']='FAIL' if bad else 'RUNNING'
 if bad:r['error']='External Local policy emits an unrestricted incoming NodePort redirect to a remote-node endpoint'
 else:
  drop='block drop in quick inet proto tcp from ! <local_sources> to 172.30.55.2 port = '+str(nodeport)
  assert drop in text,'missing external no-local-endpoint drop'
  anchor=None
  for line in text.splitlines():
   m=re.match(r'anchor "([^"]+)" all',line)
   if m:anchor=m.group(1)
   if drop in line:break
  assert anchor and re.fullmatch('kube-svc-v4-[A-Z2-7]+',anchor)
  def drop_packets(label):
   verbose=run('worker',['pfctl','-a','cni-rdr/'+anchor,'-vvsr'])
   (w/(label+'.txt')).write_text(verbose)
   lines=verbose.splitlines()
   for index,line in enumerate(lines):
    if drop in re.sub(r'<local_sources:\d+>', '<local_sources>', line):
     match=re.search(r'Packets:\s*(\d+)', '\n'.join(lines[index+1:index+5]))
     assert match,'missing PF packet counter'
     return int(match.group(1))
   raise RuntimeError('drop rule missing from verbose output')
  before=drop_packets('drop-counters-before')
  outside=run('cp',['curl','--interface','172.30.55.1','--fail','--silent','--show-error','--max-time','4','http://172.30.55.2:'+str(nodeport)+'/v2/'],check=False,raw=True)
  after=drop_packets('drop-counters-after')
  r['outside_local_drop']={'curl_exit':outside.returncode,'stderr':outside.stderr,'packets_before':before,'packets_after':after}
  assert outside.returncode==28 and not outside.stdout and after>before,'outside connection not proven dropped by PF'
  assert json.loads(run('cp',['curl','--fail','--silent','--show-error','--max-time','10','http://'+remote+':5000/v2/']))=={}
  save()

  r['pod_shortcuts']=[]
  for pod in ['native-probe-recovery-r2','linux-probe-recovery-r2']:
   reply=json.loads(run('cp',k+['exec',pod,'--','/probe','get','http://172.30.55.2:'+str(nodeport)+'/v2/']))
   assert reply=={},reply
   r['pod_shortcuts'].append({'pod':pod,'remote_registry_reached':True})
  r['transitions']=[]
  for phase,patch,expected in [
   ('external-cluster',{'externalTrafficPolicy':'Cluster'},'match in inet proto tcp from any to 172.30.55.2 port = '+str(nodeport)+' rdr-to '+remote+' port 5000'),
   ('external-local',{'externalTrafficPolicy':'Local'},drop),
   ('internal-local',{'internalTrafficPolicy':'Local'},'block drop in quick inet proto tcp from any to '+svc['spec']['clusterIP']+' port = 80'),
   ('internal-cluster',{'internalTrafficPolicy':'Cluster'},'to '+svc['spec']['clusterIP']+' port = 80 rdr-to '+remote+' port 5000')]:
   run('cp',k+['patch','service',name,'--type=merge','-p',json.dumps({'spec':patch})])
   deadline=time.monotonic()+60
   while True:
    current=rules()
    if expected in current:break
    if time.monotonic()>deadline:raise RuntimeError(phase+' did not converge')
    time.sleep(2)
   (w/(phase+'-rules.txt')).write_text(current)
   r['transitions'].append({'phase':phase,'result':'PASS'})
   save()
   if phase=='external-cluster':
    cluster_response=run('cp',['curl','--interface','172.30.55.1','--fail','--silent','--show-error','--max-time','10','http://172.30.55.2:'+str(nodeport)+'/v2/'],check=False,raw=True)
    r['outside_cluster_remote']={'curl_exit':cluster_response.returncode,'stdout':cluster_response.stdout,'stderr':cluster_response.stderr}
    save()
    assert cluster_response.returncode==0 and json.loads(cluster_response.stdout)=={},'outside Cluster NodePort did not reach the remote registry'


  r['result']='PASS'
except Exception as e:r.update(result='FAIL',error=str(e))
finally:
 r['cleanup']=[]
 for kind,obj in reversed(created):
  try:
   name=obj['metadata']['name'];now=json.loads(run('cp',k+['get',kind,name,'-o','json']))
   assert now['metadata']['uid']==obj['metadata']['uid']
   run('cp',k+['delete',kind,name,'--wait=true','--timeout=30s']);r['cleanup'].append({'kind':kind,'name':name,'deleted':True})
  except Exception as e:r.update(result='FAIL');r['cleanup'].append({'kind':kind,'error':str(e)})
 save()
print(json.dumps(r,indent=2));raise SystemExit(r['result']!='PASS')
