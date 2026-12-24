#!/usr/bin/env python3.12
"""Qualify IPv4 TCP NodePort to local native/Linux backends in marked QEMU guests."""
import argparse,json,shlex,subprocess,time,re
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
for n in ['work','control-plane','worker']:p.add_argument('--'+n,type=Path,required=True)
p.add_argument('--native-pod',required=True);p.add_argument('--linux-pod',required=True)
a=p.parse_args();w=a.work.resolve();cp=a.control_plane.resolve();worker=a.worker.resolve()
if w.exists() or not all(x.is_relative_to('/usr/obj') for x in [w,cp,worker]):p.error('new work and lab paths under /usr/obj required')
w.mkdir();r={'scope':'IPv4 TCP NodePort with local native/Linux backends, Cluster and Local policy reachability; not source-IP preservation, remote endpoints, UDP, IPv6 or conformance','result':'RUNNING','cases':[]};created=[]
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
 services=[]
 for abi,podname,osname in [('native',a.native_pod,'freebsd'),('linux',a.linux_pod,'linux')]:
  pod=json.loads(run('cp',k+['get','pod',podname,'-o','json']))
  assert pod['spec']['nodeName']=='5bsd-worker'
  assert any(c['type']=='Ready' and c['status']=='True' for c in pod['status']['conditions'])
  for policy in ['Cluster','Local']:
   name='nodeport-'+abi+'-'+policy.lower()
   svc={'apiVersion':'v1','kind':'Service','metadata':{'name':name,'namespace':'cloud-test'},'spec':{'type':'NodePort','externalTrafficPolicy':policy,'selector':pod['metadata']['labels'],'ports':[{'name':'http','port':80,'targetPort':8080,'protocol':'TCP'}]}}
   # create fails on a collision; never adopt or delete an unrelated existing Service.
   obj=json.loads(run('cp',k+['create','-f','-','-o','json'],json.dumps(svc)))
   created.append(obj);services.append((obj,podname,osname));save()
 (w/'services-created.json').write_text(json.dumps(created,indent=2)+'\n')
 deadline=time.monotonic()+90
 while True:
  current=rules()
  if all('port = '+str(s['spec']['ports'][0]['nodePort'])+' ' in current or 'port '+str(s['spec']['ports'][0]['nodePort'])+' ' in current for s in created):break
  if time.monotonic()>deadline:raise RuntimeError('NodePort PF rules did not converge')
  time.sleep(2)
 (w/'rules-before.txt').write_text(current)
 for svc,expected,osname in services:
  port=svc['spec']['ports'][0]['nodePort'];url='http://172.30.55.2:'+str(port)+'/'
  for source in ['linux-control-plane',a.native_pod,a.linux_pod]:
   case={'service':svc['metadata']['name'],'node_port':port,'source':source}
   try:
    args=['curl','--fail','--silent','--show-error','--max-time','10',url] if source=='linux-control-plane' else k+['exec',source,'--','/probe','get',url]
    reply=json.loads(run('cp',args));assert reply['hostname']==expected and reply['os']==osname and reply['uid']==1000,reply
    case.update(result='PASS',response=reply)
   except Exception as e:case.update(result='FAIL',error=str(e))
   r['cases'].append(case);save()
 r['result']='PASS' if all(c['result']=='PASS' for c in r['cases']) else 'FAIL'
except Exception as e:r.update(result='FAIL',error=str(e))
finally:
 r['cleanup']=[]
 for svc in created:
  name=svc['metadata']['name']
  try:
   now=json.loads(run('cp',k+['get','service',name,'-o','json']))
   assert now['metadata']['uid']==svc['metadata']['uid'],'Service identity changed'
   run('cp',k+['delete','service',name,'--wait=true','--timeout=30s'])
   r['cleanup'].append({'service':name,'deleted':True})
  except Exception as e:r.update(result='FAIL');r['cleanup'].append({'service':name,'error':str(e)})
 if created:
  try:
   deadline=time.monotonic()+60
   while True:
    current=rules()
    if all('to '+s['spec']['clusterIP']+' port' not in current and 'port = '+str(s['spec']['ports'][0]['nodePort'])+' ' not in current and 'port '+str(s['spec']['ports'][0]['nodePort'])+' ' not in current for s in created):break
    if time.monotonic()>deadline:raise RuntimeError('deleted NodePort PF rules remain')
    time.sleep(2)
   (w/'rules-after.txt').write_text(current);r['deleted_service_rules_absent']=True
   anchors=set();anchor=None
   ips={obj['spec']['clusterIP'] for obj in created}
   for line in (w/'rules-before.txt').read_text().splitlines():
    match=re.match(r'anchor "([^"]+)" all',line)
    if match:anchor=match.group(1)
    if anchor and any('to '+ip+' port' in line for ip in ips):anchors.add(anchor)
   assert len(anchors)==len(created),'missing captured Service anchors'
   r['deleted_service_tables_absent']=[]
   for anchor in sorted(anchors):
    reply=run('worker',['pfctl','-a','cni-rdr/'+anchor,'-s','Tables'],check=False,raw=True)
    if reply.returncode:
     assert not reply.stdout.strip() and reply.stderr.strip()=='pfctl: Anchor does not exist'
     listed=run('worker',['pfctl','-a','cni-rdr','-s','Anchors'])
     assert anchor not in [line.strip().removeprefix('cni-rdr/') for line in listed.splitlines()]
    else:assert not reply.stdout.strip(),reply.stdout
    r['deleted_service_tables_absent'].append(anchor)

  except Exception as e:r.update(result='FAIL',cleanup_rules_error=str(e))
 save()
print(json.dumps(r,indent=2));raise SystemExit(r['result']!='PASS')
