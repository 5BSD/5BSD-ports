#!/usr/bin/env python3.12
"""Exercise endpoint removal/restoration for one disposable lab Service."""
import argparse,json,shlex,subprocess,time
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--control-plane',type=Path,required=True)
p.add_argument('--worker',type=Path,required=True)
p.add_argument('--output',type=Path,required=True)
a=p.parse_args();cp=a.control_plane.resolve();w=a.worker.resolve();out=a.output.resolve()
if not all(d.is_relative_to('/usr/obj') for d in [cp,w,out]) or out.exists():p.error('use lab paths and a new output')
def run(target,args):
 d,port,user=(cp,'22240','tester') if target=='cp' else (w,'22241','root')
 r=subprocess.run(['ssh','-o','BatchMode=yes','-o','ConnectTimeout=10','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(d/'known_hosts'),'-i',str(cp/'id_ed25519'),'-p',port,user+'@127.0.0.1',shlex.join(args)],capture_output=True,text=True,timeout=40)
 if r.returncode:raise RuntimeError(r.stderr[-2000:])
 return r.stdout
k=['sudo','kubectl','--kubeconfig=/etc/kubernetes/admin.conf','--request-timeout=20s','-n','cloud-test']
record={'scope':'PF rules follow ready endpoint removal/restoration; established states are not flushed','cases':[]};selector=None
try:
 service=json.loads(run('cp',k+['get','service','native-service','-o','json']))
 selector=service['spec']['selector'];ip=service['spec']['clusterIP']
 def rules():return run('worker',['pfctl','-a','cni-rdr/*','-sr'])
 before=rules();assert 'to '+ip+' port' in before
 record['before']=before
 anchors=[block.split(chr(34),1)[0] for block in before.split('anchor '+chr(34))[1:] if 'to '+ip+' port' in block]
 assert len(anchors)==1,anchors
 anchor='cni-rdr/'+anchors[0]
 for name,selected,present in [('remove-endpoints',{'app':'no-such-reconcile-probe'},False),('restore-endpoints',selector,True)]:
  run('cp',k+['patch','service','native-service','--type=json','-p',json.dumps([{'op':'replace','path':'/spec/selector','value':selected}])])
  deadline=time.monotonic()+60
  while True:
   current=rules()
   if ('to '+ip+' port' in current)==present:
    # Empty endpoints must remove reflection rules as well as redirects.
    if present or not run('worker',['pfctl','-a',anchor,'-sr']).strip():break
   if time.monotonic()>deadline:raise RuntimeError(name+' did not converge')
   time.sleep(2)
  record['cases'].append({'name':name,'result':'PASS','rules':current})
 record['result']='PASS'
except Exception as e:record.update(result='FAIL',error=str(e))
finally:
 if selector is not None:
  try:run('cp',k+['patch','service','native-service','--type=json','-p',json.dumps([{'op':'replace','path':'/spec/selector','value':selector}])])
  except Exception as e:record.update(result='FAIL',restore_error=str(e))
 out.write_text(json.dumps(record,indent=2)+'\n')
print(json.dumps({'result':record['result'],'cases':[{'name':c['name'],'result':c['result']} for c in record['cases']],'error':record.get('error'),'restore_error':record.get('restore_error')},indent=2))
raise SystemExit(record['result']!='PASS')
