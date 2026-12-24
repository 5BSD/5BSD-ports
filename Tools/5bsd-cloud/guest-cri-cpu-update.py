from pathlib import Path
import argparse,hashlib,json,os,subprocess,time,uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
parser=argparse.ArgumentParser(description='Disposable standalone guest: initial CPU placement, updates and atomic rejection')
parser.add_argument('--runtime',type=Path,required=True)
parser.add_argument('--runtime-sha256',required=True)
parser.add_argument('--crio-sha256',required=True)
parser.add_argument('--abi',choices=('both','freebsd','linux'),default='both',help='select an ABI for focused regression work; default tests both')
parser.add_argument('--check-stopped-history',action='store_true',help='also require the last applied resources after stop and daemon restart')
parser.add_argument('--history-only',action='store_true',help='focus on CPU update/restart/stop persistence; implies --check-stopped-history and skips rejection cases')
parser.add_argument('--concurrent-only',action='store_true',help='overlap four CPU updates, then compare live/stopped/recovered placement; no deterministic server interleaving claim')
args=parser.parse_args()
if args.concurrent_only:args.history_only=True
if args.history_only:args.check_stopped_history=True
root=Path(__file__).resolve().parent
assert not (root/'result.json').exists(), 'use a fresh evidence directory'
assert Path('/tests/5bsd-cloud-disposable').is_file()
assert subprocess.check_output(['hostname'],text=True).strip()=='5bsd-crio-softupdates'
assert subprocess.check_output(['sysctl','-n','hw.ncpu'],text=True).strip()=='2'
assert subprocess.run(['pgrep','-x','kubelet'],capture_output=True).returncode==1
assert subprocess.run(['pgrep','-x','critest'],capture_output=True).returncode==1, 'upstream suite is active'
candidate=args.runtime.resolve()
assert candidate.is_relative_to('/tmp')
assert hashlib.sha256(candidate.read_bytes()).hexdigest()==args.runtime_sha256
assert hashlib.sha256(Path('/usr/local/bin/crio').read_bytes()).hexdigest()==args.crio_sha256
config=Path('/usr/local/etc/crio/crio.conf');original=config.read_bytes()
assert b'ocijail-cpu-update' not in original
state_root=Path('/var/run/ocijail-cpu-update-test');assert not state_root.exists()
record={'result':'RUNNING','operations':[],'cases':[],'scope':'CRI-O resource RPC with isolated candidate handler; no Kubernetes resize claim'}
owned_pods=[];owned_containers=[];owned_pod_uids=set();changed=False
# Functional semantics, not a two-second latency test; preserve the budget in evidence.
cri=['/usr/local/bin/crictl','--runtime-endpoint','unix:///var/run/crio/crio.sock','--timeout','60s']
record['cri_rpc_timeout']='60s'
record['abi_selection']=args.abi
record['check_stopped_history']=args.check_stopped_history
record['test_selection']='concurrent-only' if args.concurrent_only else ('history-only' if args.history_only else 'full-resource-batch')
record['skipped_case_groups']=['create-rejections','update-rejections','intermediate-cpu-masks'] if args.history_only else []

def save(): (root/'result.json').write_text(json.dumps(record,indent=2)+'\n')
def run(args,ok=True):
 started=time.monotonic()
 try:p=subprocess.run(args,text=True,capture_output=True,timeout=180)
 except subprocess.TimeoutExpired as error:
  def decoded(value):return value.decode(errors='replace') if isinstance(value,bytes) else (value or '')
  record['operations'].append(dict(args=args,timeout=True,elapsed_seconds=time.monotonic()-started,
                                   stdout=decoded(error.stdout),stderr=decoded(error.stderr)))
  save();raise
 record['operations'].append(dict(args=args,exit=p.returncode,elapsed_seconds=time.monotonic()-started,stdout=p.stdout,stderr=p.stderr));save()
 if ok and p.returncode:raise RuntimeError(str(args)+': '+p.stderr)
 return p

def overlapping_updates(cid):
 # Each worker owns its subprocess; only the main thread writes evidence.
 barrier=Barrier(4)
 def invoke(cpus):
  command=cri+['update','--cpuset-cpus',cpus,cid]
  started=time.monotonic()
  result={'args':command,'cpus':cpus,'started_monotonic':started}
  try:
   barrier.wait(timeout=30)
   result['started_monotonic']=time.monotonic()
   response=subprocess.run(command,text=True,capture_output=True,timeout=180)
   result.update(exit=response.returncode,stdout=response.stdout,stderr=response.stderr)
  except subprocess.TimeoutExpired as error:
   def decoded(value):return value.decode(errors='replace') if isinstance(value,bytes) else (value or '')
   result.update(timeout=True,stdout=decoded(error.stdout),stderr=decoded(error.stderr))
  except Exception as error:result['error']=repr(error)
  result['finished_monotonic']=time.monotonic()
  return result
 with ThreadPoolExecutor(max_workers=4) as workers:
  results=list(workers.map(invoke,['0','1','0','1']))
 # Preserve every outcome before checking failures; executor has joined all workers.
 record['operations'].extend(results);save()
 assert all(item.get('exit')==0 for item in results), 'overlapping update RPC failed; inspect all recorded outcomes'
 assert max(item['started_monotonic'] for item in results)<min(item['finished_monotonic'] for item in results), 'client calls did not overlap; concurrency coverage inconclusive'
 return results

def cr(*args,**kw):return run(cri+list(args),**kw)
def restart():
 run(['service','crio','onestop']);run(['service','crio','onestart'])
 deadline=time.monotonic()+180
 while cr('info',ok=False).returncode:
  if time.monotonic()>deadline:raise RuntimeError('CRI API readiness deadline')
  time.sleep(2)
def mask(cid):
 state=json.loads((state_root/cid/'state.json').read_text())
 out=run(['cpuset','-g','-j',str(state['jid'])]).stdout
 return out.splitlines()[0].split('mask:',1)[1].strip()
def inspect(cid):return json.loads(cr('inspect',cid).stdout)
def state_entries():return sorted(p.name for p in state_root.iterdir()) if state_root.exists() else []
def resources(cid):return inspect(cid)['status']['resources']
def reported_cpus(cid):return resources(cid)['linux']['cpusetCpus']
def image_inventory():
 data=json.loads(run(cri+['images','-o','json']).stdout)
 for entry in data['images']:
  for key in ('repoTags','repoDigests'):
   if key in entry:entry[key]=sorted(entry[key])
 data['images']=sorted(data['images'],key=lambda item:item['id'])
 return data

def cleanup():
 errors=[]
 # A deadline can hide an ID even after the server recorded the object. Find
 # only this run's unique pod UIDs, then their containers, before cleanup.
 try:
  pods=json.loads(cr('pods','-o','json').stdout)['items']
  for pod in pods:
   if pod.get('metadata',{}).get('uid') in owned_pod_uids and pod['id'] not in owned_pods:
    owned_pods.append(pod['id'])
  containers=json.loads(cr('ps','-a','-o','json').stdout)['containers']
  for container in containers:
   if container.get('podSandboxId') in owned_pods and container['id'] not in owned_containers:
    owned_containers.append(container['id'])
 except Exception as e:errors.append('discover owned objects: '+repr(e))
 for cid in reversed(owned_containers.copy()):
  try:cr('stop',cid);cr('rm',cid);owned_containers.remove(cid)
  except Exception as e:errors.append(str(e))
 for sid in reversed(owned_pods.copy()):
  try:cr('stopp',sid);cr('rmp',sid);owned_pods.remove(sid)
  except Exception as e:errors.append(str(e))
 return errors

save()
assert not cr('ps','-a','-q').stdout.strip()
assert not cr('pods','-q').stdout.strip()
assert not run(['jls','-n','jid']).stdout.strip()
images=image_inventory()
image_refs={d for x in images['images'] for d in x.get('repoDigests',[])}
fixtures=[('freebsd','127.0.0.1:5000/5bsd/native-cri@sha256:7fde2e2eb5b20427bbc2a8d4f2893b48544ca872896216fbd246d0516d229605'),('linux','registry.k8s.io/e2e-test-images/busybox@sha256:f1fa97a4e1dab565da2790e6c76f8aecf87c44c9ac7ba53a9c65af96ec472c4a')]
fixtures=[item for item in fixtures if args.abi=='both' or item[0]==args.abi]
assert all(ref in image_refs for _,ref in fixtures)
(root/'crio.conf.before').write_bytes(original)
try:
 changed=True
 config.write_bytes(original+b'\n[crio.runtime.runtimes.ocijail-cpu-update]\nruntime_path = "'+str(candidate).encode()+b'"\nruntime_root = "/var/run/ocijail-cpu-update-test"\nruntime_type = "oci"\n')
 restart()
 for abi,image in fixtures:
  pod={'metadata':{'name':'cri-cpu-'+abi,'namespace':'cpu-update','uid':str(uuid.uuid4()),'attempt':0},'log_directory':str(root/abi),'linux':{'security_context':{'namespace_options':{'network':2}}}}
  (root/abi).mkdir();podfile=root/(abi+'-pod.json');podfile.write_text(json.dumps(pod))
  owned_pod_uids.add(pod['metadata']['uid'])
  sid=cr('runp','--runtime','ocijail-cpu-update',str(podfile)).stdout.strip();owned_pods.append(sid)
  container={'metadata':{'name':'cpu-probe','attempt':0},'image':{'image':image},'command':['/bin/sleep','600'],'log_path':'container.log','linux':{'resources':{'cpuset_cpus':'0'},'security_context':{'run_as_user':{'value':1000},'run_as_group':{'value':1000}}}}
  case={'abi':abi,'create_rejections':[],'updates':[]};record['cases'].append(case)
  create_rejections=[] if args.history_only else [('2','setting initial jail CPU affinity'),('1-0','reversed CPU range')]
  for bad_cpus,expected_error in create_rejections:
   invalid=json.loads(json.dumps(container))
   invalid['metadata']['name']='invalid-cpu-'+bad_cpus
   invalid['linux']['resources']['cpuset_cpus']=bad_cpus
   invalid_file=root/(abi+'-invalid-'+bad_cpus+'.json');invalid_file.write_text(json.dumps(invalid))
   before_jails=run(['jls','-n','jid','name']).stdout
   before_containers=cr('ps','-a','-q').stdout
   before_states=state_entries()
   response=cr('create',sid,str(invalid_file),str(podfile),ok=False)
   # Track an unexpectedly created object so the failure still cleans up.
   if response.returncode==0:owned_containers.append(response.stdout.strip())
   case['create_rejections'].append({'cpus':bad_cpus,'exit':response.returncode});save()
   assert response.returncode!=0, 'invalid initial affinity accepted'
   assert expected_error in response.stdout+response.stderr, 'unexpected create rejection: '+response.stderr
   assert run(['jls','-n','jid','name']).stdout==before_jails
   assert cr('ps','-a','-q').stdout==before_containers
   assert state_entries()==before_states
  cfile=root/(abi+'-container.json');cfile.write_text(json.dumps(container))
  cid=cr('create',sid,str(cfile),str(podfile)).stdout.strip();owned_containers.append(cid);cr('start',cid)
  assert mask(cid)=='0'
  assert reported_cpus(cid)=='0'
  case['container_id']=cid
  updates=[('1','1')] if args.history_only else [('0','0'),('0-1','0, 1'),('1','1')]
  for cpus,want in updates:
   cr('update','--cpuset-cpus',cpus,cid);assert mask(cid)==want
   assert reported_cpus(cid)==cpus
   observed=inspect(cid);case['updates'].append({'cpus':cpus,'inspect':observed});save()
  case['rejections']=[]
  update_rejections=[] if args.history_only else [
   (['--cpuset-cpus','2'],'updating jail CPU affinity'),
   (['--cpuset-cpus','0','--memory','67108864'],'unsupported resource update: memory'),
   (['--cpu-quota','1000'],'unsupported resource update: cpu.quota'),
   (['--oom-score-adj','123'],'OOM-score resource updates are unsupported on FreeBSD'),
   (['--cpuset-cpus','0','--oom-score-adj','123'],'OOM-score resource updates are unsupported on FreeBSD')]
  for update_args,expected_error in update_rejections:
   previous_mask=mask(cid);previous_resources=resources(cid)
   response=cr('update',*update_args,cid,ok=False)
   after_mask=mask(cid);after_resources=resources(cid)
   case['rejections'].append({'args':update_args,'exit':response.returncode,'before_mask':previous_mask,'after_mask':after_mask,'before_resources':previous_resources,'after_resources':after_resources})
   save()
   assert response.returncode!=0, 'unsupported update accepted: '+str(update_args)
   assert expected_error in response.stdout+response.stderr, 'unexpected update rejection: '+response.stderr
   assert after_mask==previous_mask, 'rejected update changed jail affinity'
   assert after_resources==previous_resources, 'rejected update changed CRI resource state'
  # Stop before daemon recovery in the concurrent case: a restart could hide
  # stale memory state by reloading the correctly persisted configuration.
  if args.concurrent_only:
   outcomes=overlapping_updates(cid)
   final_mask=mask(cid)
   assert final_mask in ('0','1'), 'unexpected final jail CPU placement'
   before_restart=resources(cid)
   case['concurrent_updates']={'outcomes':outcomes,'final_kernel_mask':final_mask,
                               'resources':before_restart,
                               'scope':'overlapping clients; server interleaving not controlled'}
   save()
   assert before_restart['linux']['cpusetCpus']==final_mask
  else:
   # Resource status must still describe the live jail after daemon recovery.
   before_restart=resources(cid)
   restart()
   after_restart=inspect(cid)
   case['daemon_restart']={'before_resources':before_restart,'after_inspect':after_restart,'mask':mask(cid)}
   save()
   assert after_restart['status']['state']=='CONTAINER_RUNNING'
   assert mask(cid)=='1'
   assert resources(cid)==before_restart, 'CRI resource status changed after daemon restart'
  if args.check_stopped_history:
   cr('stop',cid)
   stopped=inspect(cid)
   restart()
   recovered_stopped=inspect(cid)
   case['stopped_history']={'expected_resources':before_restart,
                            'after_stop':stopped,'after_restart':recovered_stopped}
   save()
   for observation in (stopped,recovered_stopped):
    assert observation['status']['state']=='CONTAINER_EXITED'
    assert observation['status']['resources']==before_restart, 'stopped container lost last applied resource status'
  case['result']='PASS'
  errors=cleanup();assert not errors,errors
 record['result']='PASS'
except Exception as e:
 record.update(result='FAIL',error=repr(e))
finally:
 errors=cleanup();record['cleanup_errors']=errors
 if changed and not errors:
  try:
   config.write_bytes(original)
   restart()
  except Exception as e:record['restore_error']=repr(e);record['result']='FAIL'
 observations={
  'config_restored':lambda:config.read_bytes()==original,
  'jails_after':lambda:run(['jls','-n','jid','name']).stdout,
  'containers_after':lambda:cr('ps','-a','-q').stdout,
  'pods_after':lambda:cr('pods','-q').stdout,
  'images_unchanged':lambda:image_inventory()==images,
 }
 for key,observe in observations.items():
  try:record[key]=observe()
  except Exception as e:
   record.setdefault('observation_errors',{})[key]=repr(e);record['result']='FAIL'
  save()
 if state_root.exists():
  try:state_root.rmdir()
  except OSError as e:record['state_cleanup_error']=str(e);record['result']='FAIL'
 if (errors or not record.get('config_restored') or not record.get('images_unchanged')
     or any(record.get(x,'observation missing').strip() for x in ['jails_after','containers_after','pods_after'])):
  record['result']='FAIL'
 save()
print(record['result'])
raise SystemExit(record['result']!='PASS')
