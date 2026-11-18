#!/usr/bin/env python3.12
"""Check Kubernetes privilege-escalation policy in native and Linux init/exec paths."""
import argparse,json,re,shlex,subprocess,time
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
for name in ['work','control-plane','worker','images']:p.add_argument('--'+name,type=Path,required=True)
p.add_argument('--prefix',required=True)
p.add_argument('--resume-from',type=Path)
a=p.parse_args(); work=a.work.resolve()
if work.exists() or not all(x.resolve().is_relative_to('/usr/obj') for x in [work,a.control_plane,a.worker,a.images]) or not re.fullmatch('[a-z][a-z0-9-]{0,30}',a.prefix):p.error('new /usr/obj evidence directory and short prefix required')
previous={c['name']:c for c in json.loads(a.resume_from.read_text())['cases']} if a.resume_from else {}
work.mkdir(); images=json.loads(a.images.read_text()); report={'scope':'Kubernetes allowPrivilegeEscalation true/false, native/Linux init and kubectl exec setuid controls; not full security conformance','cases':[]}
base=['ssh','-o','BatchMode=yes','-o','ConnectTimeout=30','-o','StrictHostKeyChecking=yes','-i',str(a.control_plane/'id_ed25519')]
cp=base+['-o','UserKnownHostsFile='+str(a.control_plane/'known_hosts'),'-p','22240','tester@127.0.0.1']; worker=base+['-o','UserKnownHostsFile='+str(a.worker/'known_hosts'),'-p','22241','root@127.0.0.1']
k=['sudo','kubectl','--kubeconfig=/etc/kubernetes/admin.conf','--request-timeout=25s','-n','cloud-test']; counter=0
def save():(work/'result.json').write_text(json.dumps(report,indent=2)+'\n')
def run(ssh,args,data=None):
 global counter
 counter+=1; r=subprocess.run(ssh+[shlex.join(args)],input=data,capture_output=True,text=True,timeout=90)
 (work/(str(counter)+'.stderr')).write_text(r.stderr)
 if r.returncode:raise RuntimeError(r.stderr[-1800:])
 return r.stdout
def api(args,data=None):return run(cp,k+args,data)
try:
 run(worker,['test','-f','/tests/5bsd-cloud-disposable'])
 report['installed_runtime_sha256']=run(worker,['sha256','-q','/usr/local/bin/ocijail']).strip()
 report['installed_crio_sha256']=run(worker,['sha256','-q','/usr/local/bin/crio']).strip()
 report['installed_kubelet_sha256']=run(worker,['sha256','-q','/usr/local/bin/kubelet']).strip();save()
 for kind,abi in [('native','freebsd'),('linux','linux')]:
  for allow in [True,False]:
   name=a.prefix+'-'+kind+('-allowed' if allow else '-blocked')
   sec={'runAsUser':1000,'runAsGroup':1000,'runAsNonRoot':True,'allowPrivilegeEscalation':allow}
   def container(role,command):return {'name':role,'image':'172.30.55.1:5000/5bsd/'+kind+'-nnp@'+images[abi]['manifest'],'command':command,'terminationMessagePath':'/tmp/termination-log','securityContext':sec,'resources':{'requests':{'cpu':'10m','memory':'8Mi'},'limits':{'memory':'64Mi'}}}
   pod={'apiVersion':'v1','kind':'Pod','metadata':{'name':name,'namespace':'cloud-test'},'spec':{'nodeSelector':{'kubernetes.io/os':'freebsd'},'tolerations':[{'key':'5bsd.io/os','operator':'Equal','value':'freebsd','effect':'NoSchedule'}],'restartPolicy':'Never','initContainers':[container('initialize',['/nnp-suid'])],'containers':[container('server',['/probe','serve'])]}}
   case={'name':name,'abi':abi,'allow':allow,'manifest':pod};report['cases'].append(case);save(); prior=previous.get(name)
   if prior:
    if prior['manifest']!=pod:raise RuntimeError('resume manifest mismatch')
    found=api(['get','pod',name,'--ignore-not-found','-o','json'])
    if found:
     created=json.loads(found)
     if prior.get('uid') and created['metadata']['uid']!=prior['uid']:raise RuntimeError('recorded pod replaced')
    elif prior.get('uid'):raise RuntimeError('recorded pod disappeared')
    else:created=json.loads(api(['create','-f','-','-o','json'],json.dumps(pod)))
   else:created=json.loads(api(['create','-f','-','-o','json'],json.dumps(pod)))
   case['uid']=created['metadata']['uid']; save()
 for case in report['cases']:
  name=case['name']; deadline=time.monotonic()+480
  while True:
   pod=json.loads(api(['get','pod',name,'-o','json']));case['pod']=pod;save()
   if pod['metadata']['uid']!=case['uid']:raise RuntimeError('pod replaced')
   status=pod.get('status',{});init=status.get('initContainerStatuses',[]);apps=status.get('containerStatuses',[])
   if init and 'terminated' in init[0]['state'] and apps and 'running' in apps[0]['state']:break
   if status.get('phase')=='Failed' or time.monotonic()>deadline:raise RuntimeError(name+' failed or startup deadline')
   time.sleep(5)
  flag=2 if case['allow'] else 1; euid=0 if case['allow'] else 1000
  expected=f'uid=1000 euid={euid} nnp={flag}'
  case['init_log']=api(['logs',name,'-c','initialize','--limit-bytes=4096']).strip()
  case['exec_plain']=api(['exec',name,'-c','server','--','/nnp']).strip()
  case['exec_suid']=api(['exec',name,'-c','server','--','/nnp-suid']).strip()
  case['server_response']=json.loads(api(['exec',name,'-c','server','--','/probe','get','http://127.0.0.1:8080/']))
  checks={'init-exit-zero':init[0]['state']['terminated']['exitCode']==0,'init-privileges':case['init_log']==expected,'exec-plain':case['exec_plain']==f'uid=1000 euid=1000 nnp={flag}','exec-setuid':case['exec_suid']==expected,'server-abi-uid':case['server_response']['os']==case['abi'] and case['server_response']['uid']==1000}
  for role,cs in [('initialize',init[0]),('server',apps[0])]:
   cid=cs['containerID'].removeprefix('cri-o://')
   if not re.fullmatch('[a-f0-9]{64}',cid):raise RuntimeError('invalid runtime container ID')
   info=json.loads(run(worker,['crictl','--runtime-endpoint','unix:///var/run/crio/crio.sock','inspect',cid])); (work/(name+'-'+role+'-inspect.json')).write_text(json.dumps(info,indent=2)+'\n')
   checks[role+'-oci-no-new-privileges']=info['info']['runtimeSpec']['process'].get('noNewPrivileges',False)==(not case['allow'])
   if role=='server':
    root=info['info']['runtimeSpec']['root']['path']
    case['helper_permissions']=run(worker,['stat','-f','%u %g %p',root+'/nnp-suid']).strip()
    case['tmp_permissions']=run(worker,['stat','-f','%u %g %p',root+'/tmp']).strip()
    checks['extracted-setuid-mode']=case['helper_permissions']=='0 0 104755'
    checks['extracted-sticky-tmp']=case['tmp_permissions']=='0 0 41777'
  final=json.loads(api(['get','pod',name,'-o','json']));case['pod_after']=final;server=final['status']['containerStatuses'][0]
  checks['server-survived']=final['metadata']['uid']==case['uid'] and server['containerID']==apps[0]['containerID'] and server['restartCount']==0 and 'running' in server['state']
  case['checks']=checks;case['result']='PASS' if all(checks.values()) else 'FAIL';save()
 report['result']='PASS' if all(c.get('result')=='PASS' for c in report['cases']) else 'FAIL'
except Exception as e:report.update(result='FAIL',error=str(e))
save(); print(json.dumps({**{k:v for k,v in report.items() if k!='cases'},'cases':[{k:v for k,v in c.items() if k not in ['manifest','pod','pod_after']} for c in report['cases']]},indent=2));raise SystemExit(report['result']!='PASS')
