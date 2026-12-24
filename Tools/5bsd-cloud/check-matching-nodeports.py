#!/usr/bin/env python3.12
"""Exercise IPv4 TCP NodePort policy transitions to native and Linux pods."""
import argparse,json,shlex,subprocess,time,uuid,traceback
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
for name in ('control-plane','work'):p.add_argument('--'+name,type=Path,required=True)
p.add_argument('--cp-port',type=int,default=22245)
p.add_argument('--namespace',default='pf-worker-test')
p.add_argument('--worker',type=Path,required=True)
p.add_argument('--worker-port',type=int,default=22247)
p.add_argument('--worker-key',type=Path,required=True)
p.add_argument('--worker-address',default='172.30.57.4')
p.add_argument('--source-address',default='172.30.57.1')
a=p.parse_args();w=a.work.resolve();cp=a.control_plane.resolve()
if w.exists() or not all(x.is_relative_to('/usr/obj') for x in (w,cp,a.worker.resolve(),a.worker_key.resolve())):p.error('new lab work directory required')
w.mkdir();(w/'runner.py').write_bytes(Path(__file__).read_bytes());created=[];r={'result':'RUNNING','scope':'IPv4 TCP NodePort to ready local native/Linux endpoints, policy transitions and Local source-IP preservation; no remote-endpoint or IPv6 claim','cases':[]}
ssh=['ssh','-o','ControlMaster=auto','-o','ControlPersist=60','-o','ControlPath='+str(w/'cp.sock'),'-o','BatchMode=yes','-o','ConnectTimeout=45','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(cp/'known_hosts'),'-i',str(cp/'id_ed25519'),'-p',str(a.cp_port),'tester@127.0.0.1']
worker_ssh=['ssh','-o','ControlMaster=auto','-o','ControlPersist=60','-o','ControlPath='+str(w/'worker.sock'),'-o','BatchMode=yes','-o','ConnectTimeout=45','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(a.worker/'known_hosts'),'-i',str(a.worker_key),'-p',str(a.worker_port),'root@127.0.0.1']
def pf_rules():
 z=subprocess.run(worker_ssh+['test -f /tests/5bsd-cloud-disposable && pfctl -a '+shlex.quote('cni-rdr/*')+' -sr'],capture_output=True,text=True,timeout=180)
 with (w/'pf-commands.jsonl').open('a') as f:f.write(json.dumps({'exit':z.returncode,'stdout':z.stdout,'stderr':z.stderr})+'\n')
 if z.returncode:raise RuntimeError('PF readback exit '+str(z.returncode)+': '+z.stderr[-2000:])
 return z.stdout
k=['sudo','kubectl','--kubeconfig=/etc/kubernetes/admin.conf','--request-timeout=20s','-n',a.namespace]
def save():(w/'result.json').write_text(json.dumps(r,indent=2)+'\n')
def run(args,data=None):
 z=subprocess.run(ssh+[shlex.join(args)],input=data,text=True,capture_output=True,timeout=180)
 with (w/'commands.jsonl').open('a') as f:f.write(json.dumps({'args':args,'input':data,'exit':z.returncode,'stdout':z.stdout,'stderr':z.stderr})+'\n')
 if z.returncode:raise RuntimeError(z.stderr[-2000:])
 return z.stdout
try:
 run(['test','-f','/etc/5bsd-cloud-disposable'])
 for pod,osname in [('native-probe','freebsd'),('linux-probe','linux')]:
  info=json.loads(run(k+['get','pod',pod,'-o','json']))
  assert info['spec']['nodeName']=='5bsd-pf-worker'
  assert any(c['type']=='Ready' and c['status']=='True' for c in info['status']['conditions'])
  name=pod+'-nodeport-qualification'
  obj={'apiVersion':'v1','kind':'Service','metadata':{'name':name},'spec':{'type':'NodePort','externalTrafficPolicy':'Cluster','selector':{'app':pod},'ports':[{'name':'http','port':80,'targetPort':8080,'protocol':'TCP'}]}}
  svc=json.loads(run(k+['create','-f','-','-o','json'],json.dumps(obj)));created.append(svc);save()
  port=svc['spec']['ports'][0]['nodePort']
  for index,policy in enumerate(('Cluster','Local','Cluster','Local')):
   if index:run(k+['patch','service',name,'--type=merge','-p',json.dumps({'spec':{'externalTrafficPolicy':policy}})])
   # Await control-plane EndpointSlice readiness; traffic itself remains bounded.
   deadline=time.monotonic()+60
   while True:
    slices=json.loads(run(k+['get','endpointslices','-l','kubernetes.io/service-name='+name,'-o','json']))
    eps=[e for s in slices['items'] for e in s['endpoints']]
    if eps and all(e.get('conditions',{}).get('ready') and e.get('nodeName')=='5bsd-pf-worker' for e in eps):break
    if time.monotonic()>deadline:raise RuntimeError('local ready EndpointSlice did not converge')
    time.sleep(2)
   # Qualify the policy actually installed in PF before issuing one request.
   expected_source='any' if policy=='Cluster' else '<local_sources>'
   expected='match in inet proto tcp from '+expected_source+' to '+a.worker_address+' port = '+str(port)+(' tag kube-np-inet-tcp-'+str(port) if policy=='Cluster' else '')+' rdr-to '+info['status']['podIP']+' port 8080'
   deadline=time.monotonic()+60
   while True:
    current=pf_rules()
    if expected in current and (policy!='Cluster' or 'match out inet proto tcp all tagged kube-np-inet-tcp-'+str(port)+' nat-to '+a.worker_address in current):break
    if time.monotonic()>deadline:raise RuntimeError('PF policy did not converge: '+expected)
    time.sleep(2)
   (w/(pod+'-'+str(index)+'-rules.txt')).write_text(current)
   marker='nodeport-'+uuid.uuid4().hex
   response=json.loads(run(['curl','--interface',a.source_address,'--fail','--silent','--show-error','--max-time','10','http://'+a.worker_address+':'+str(port)+'/'+marker]))
   assert response['os']==osname and response['uid']==1000,response
   case={'pod':pod,'policy':policy,'iteration':index,'node_port':port,'response':response,'result':'PASS'}
   logs=run(k+['logs',pod,'--tail=200'])
   matching=[line for line in logs.splitlines() if 'path=/'+marker+' ' in line]
   assert len(matching)==1,'missing or duplicate request log'
   case['request_log']=matching[0]
   if policy=='Local':assert 'peer='+a.source_address+':' in matching[0],'Local policy changed source IP'
   r['cases'].append(case);save()
 r['result']='PASS'
except Exception as e:r.update(result='FAIL',error=repr(e),traceback=traceback.format_exc())
finally:
 r['cleanup']=[]
 for svc in reversed(created):
  try:
   name=svc['metadata']['name'];now=json.loads(run(k+['get','service',name,'-o','json']))
   assert now['metadata']['uid']==svc['metadata']['uid']
   options={'apiVersion':'v1','kind':'DeleteOptions','preconditions':{'uid':svc['metadata']['uid']}}
   run(k+['delete','--raw=/api/v1/namespaces/'+a.namespace+'/services/'+name,'-f','-'],json.dumps(options))
   if run(k+['get','service',name,'--ignore-not-found','-o','json']).strip():raise RuntimeError('service remains after UID-guarded deletion')
   r['cleanup'].append({'name':name,'result':'DELETED'})
  except Exception as e:r.update(result='FAIL');r['cleanup'].append({'name':svc['metadata']['name'],'error':str(e)})
 for connection in (ssh,worker_ssh):
  subprocess.run(connection[:-1]+['-O','exit',connection[-1]],capture_output=True,timeout=15)
 save()
print(json.dumps(r,indent=2));raise SystemExit(r['result']!='PASS')
