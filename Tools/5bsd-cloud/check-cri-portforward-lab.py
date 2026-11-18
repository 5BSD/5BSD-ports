#!/usr/bin/env python3.12
"""Exercise upstream crictl SPDY forwarding into native/Linux disposable sandboxes."""
import argparse, hashlib, json, re, shlex, subprocess, uuid
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
for name in ('work','control-plane','worker','images'):p.add_argument('--'+name,type=Path,required=True)
p.add_argument('--crio-sha256',required=True)
a=p.parse_args();w=a.work.resolve()
if w.exists() or not all(x.resolve().is_relative_to('/usr/obj') for x in (w,a.control_plane,a.worker,a.images)):p.error('new work and inputs under /usr/obj required')
if not re.fullmatch('[0-9a-f]{64}',a.crio_sha256):p.error('exact CRI-O binary identity required')
images=json.loads(a.images.read_text())
for abi in ('freebsd','linux'):
 if not re.fullmatch('sha256:[0-9a-f]{64}',images[abi]['manifest']):p.error('digest-pinned probe images required')
w.mkdir(mode=0o700)
(w/'runner.py').write_bytes(Path(__file__).read_bytes())
if len(str(w/'ssh.sock').encode())>100:p.error('evidence path too long for SSH control socket')
remote='/tmp/cri-portforward-'+uuid.uuid4().hex
ssh=['ssh','-o','ControlMaster=auto','-o','ControlPersist=600','-o','ControlPath='+str(w/'ssh.sock'),'-o','BatchMode=yes','-o','ConnectTimeout=45','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(a.worker/'known_hosts'),'-i',str(a.control_plane/'id_ed25519'),'-p','22241','root@127.0.0.1']
cri=['timeout','-k','5','90','crictl','--runtime-endpoint','unix:///var/run/crio/crio.sock']
r={'result':'RUNNING','scope':'direct upstream crictl SPDY TCP forwarding, image identity and cleanup; not API-server transport or full CRI conformance','runner_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'cases':[],'ssh_connection_reuse':True}
sid=cid=None;stopped=False;sequence=0

def save():(w/'result.json').write_text(json.dumps(r,indent=2)+'\n')
def run(args,label,data=None):
 global sequence
 sequence+=1;stem=f'{sequence:02d}-{label}'
 z=subprocess.run(ssh+[shlex.join(args)],input=data,capture_output=True,text=True,timeout=330)
 (w/(stem+'.stdout')).write_text(z.stdout);(w/(stem+'.stderr')).write_text(z.stderr)
 if z.returncode:raise RuntimeError(label+' exit '+str(z.returncode)+'; inspect '+stem)
 return z.stdout

def put(name,value):
 data=json.dumps(value)+'\n';(w/name).write_text(data)
 run(['sh','-c','cat > '+shlex.quote(remote+'/'+name)],'write-'+name,data)
 return remote+'/'+name

def inventory():
 return {'sandboxes':sorted(x['id'] for x in (json.loads(run(cri+['pods','-o','json'],'sandboxes')).get('items',[]) or [])),
         'containers':sorted(x['id'] for x in (json.loads(run(cri+['ps','-a','-o','json'],'containers')).get('containers',[]) or [])),
         'mounts':sorted(run(['mount','-p'],'mounts').splitlines()),
         'jails':sorted(run(['jls','-n','name'],'jails').splitlines())}

def helpers():
 lines=run(['ps','-axo','pid,ppid,jid,stat,args'],'forwarding-processes').splitlines()[1:]
 return [line for line in lines if len(line.split(None,4))==5 and line.split(None,4)[4].split()[0] in ('pf', 'crio-freebsd-port-forward')]

save()
try:
 run(['test','-f','/tests/5bsd-cloud-disposable'],'marker')
 actual=run(['sha256','-q','/usr/local/bin/crio'],'crio-hash').strip()
 if actual!=a.crio_sha256:raise RuntimeError('runtime identity mismatch')
 r['binary_hashes']=run(['sha256','-r','/usr/local/bin/crio','/usr/local/bin/crictl','/usr/local/bin/conmon','/usr/local/bin/ocijail'],'binary-identities')
 image_inventory=json.loads(run(cri+['images','-o','json'],'cached-images'))
 r['cached_image_ids']={}
 for kind,abi in [('native','freebsd'),('linux','linux')]:
  expected='172.30.55.1:5000/5bsd/'+kind+'-nnp@'+images[abi]['manifest']
  matches=[x for x in (image_inventory.get('images') or []) if expected in (x.get('repoDigests') or [])]
  if len(matches)!=1:raise RuntimeError('required digest-pinned image not uniquely cached: '+expected)
  r['cached_image_ids'][expected]=matches[0]['id']
 save()
 run(['mkdir','-m','700',remote],'mkdir')
 run(['service','kubelet','onestatus'],'kubelet-before');stopped=True
 run(['service','kubelet','stop'],'kubelet-stop')
 baseline=inventory();r['baseline']=baseline
 if helpers():raise RuntimeError('pre-existing forwarding helpers')
 save()
 for kind,abi in [('native','freebsd'),('linux','linux')]:
  name='cri-pf-'+kind;image='172.30.55.1:5000/5bsd/'+kind+'-nnp@'+images[abi]['manifest']
  case={'abi':abi,'image':image};r['cases'].append(case);save()
  # Exact local digest was verified before kubelet stop; registry pull is a separate test.
  pod=put(kind+'-pod.json',{'metadata':{'name':name,'namespace':'cri-lab','uid':str(uuid.uuid4()),'attempt':0},'hostname':name,'log_directory':remote})
  sid=run(cri+['runp',pod],'runp-'+kind).strip()
  if not re.fullmatch('[0-9a-f]{64}',sid):raise RuntimeError('invalid sandbox ID')
  case['sandbox']=sid;save()
  ctr=put(kind+'-container.json',{'metadata':{'name':'server','attempt':0},'image':{'image':image},'command':['/probe','serve'],'log_path':kind+'.log','linux':{'security_context':{'run_as_user':{'value':1000},'run_as_group':{'value':1000}}}})
  cid=run(cri+['create',sid,ctr,pod],'create-'+kind).strip()
  if not re.fullmatch('[0-9a-f]{64}',cid):raise RuntimeError('invalid container ID')
  case['container']=cid;save();run(cri+['start',cid],'start-'+kind)
  before=json.loads(run(cri+['inspect',cid],'inspect-before-'+kind));case['pid_before']=before['info']['pid']
  forward_log=remote+'/'+kind+'-forward.log'
  script='''set -eu
crictl --runtime-endpoint unix:///var/run/crio/crio.sock port-forward --transport spdy SANDBOX 0:8080 > LOG 2>&1 &
pf=$!
cleanup() { code=$?; trap - EXIT HUP INT TERM; kill "$pf" 2>/dev/null || true; wait "$pf" 2>/dev/null || true; exit "$code"; }
trap cleanup EXIT
trap 'exit 130' HUP INT TERM
port=
n=0
while [ "$n" -lt 60 ]; do
 port=$(sed -n 's/^Forwarding from 127.0.0.1:\\([0-9]*\\) -> 8080$/\\1/p' LOG | head -1)
 [ -z "$port" ] || break
 kill -0 "$pf"
 n=$((n + 1)); sleep 2
done
[ -n "$port" ]
printf 'PORT=%s\\n' "$port"
for i in 1 2 3; do
 timeout -k 5 30 fetch -qo - "http://127.0.0.1:$port/direct-cri-$i"
done
kill "$pf"
wait "$pf" 2>/dev/null || true
trap - EXIT HUP INT TERM
sockstat -46l -p "$port" > SOCKETS
cat SOCKETS
'''.replace('SANDBOX',shlex.quote(sid)).replace('LOG',shlex.quote(forward_log)).replace('SOCKETS',shlex.quote(remote+'/'+kind+'-sockets.txt'))
  output=run(['timeout','-k','10','220','sh','-s'],'forward-'+kind,script)
  case['responses']=[json.loads(line) for line in output.splitlines() if line.startswith('{')]
  case['port']=int(output.splitlines()[0].split('=')[1])
  sockets=run(['cat',remote+'/'+kind+'-sockets.txt'],'sockets-'+kind).splitlines()
  case['listener_closed']=len(sockets)==1
  case['helpers_remaining']=helpers()
  after=json.loads(run(cri+['inspect',cid],'inspect-after-'+kind));case['pid_after']=after['info']['pid']
  case['checks']={'responses':len(case['responses'])==3 and all(x.get('os')==abi and x.get('uid')==1000 and x.get('hostname')==name for x in case['responses']),
                  'same_live_container':case['pid_before']==case['pid_after'] and after['status']['state']=='CONTAINER_RUNNING',
                  'listener_closed':case['listener_closed'],'helpers_reaped':not case['helpers_remaining']}
  run(['cat',forward_log],'forward-log-'+kind)
  run(cri+['stop',cid],'stop-'+kind);run(cri+['rm',cid],'rm-'+kind);cid=None
  run(cri+['stopp',sid],'stopp-'+kind);run(cri+['rmp',sid],'rmp-'+kind);sid=None
  case['cleanup_matches']=inventory()==baseline
  case['result']='PASS' if all(case['checks'].values()) and case['cleanup_matches'] else 'FAIL';save()
  if case['result']!='PASS':raise RuntimeError(kind+' forwarding or cleanup failed')
 r['result']='PASS'
except Exception as e:
 r.update(result='FAIL',error=str(e))
 if 'forward_log' in locals():
  try:run(['cat',forward_log],'failed-forward-log')
  except Exception as log_error:r['forward_log_error']=str(log_error)
finally:
 if sid:
  try:
   run(cri+['stopp',sid],'failure-stopp');run(cri+['rmp',sid],'failure-rmp')
  except Exception as e:r['cleanup_error']=str(e)
 if stopped:
  try:
   run(['service','kubelet','start'],'kubelet-start')
   run(['timeout','-k','5','65','sh','-c','while ! service kubelet onestatus; do sleep 2; done'],'kubelet-restored')
   r['kubelet_service_restored']=True
  except Exception as e:r.update(result='FAIL',restoration_error=str(e))
 try:
  closed=subprocess.run(ssh[:-1]+['-O','exit',ssh[-1]],capture_output=True,text=True,timeout=15)
  r['ssh_master_close_exit']=closed.returncode
 except subprocess.TimeoutExpired:r['ssh_master_close_error']='local control-master close observation timed out'
 save()
print(json.dumps({k:v for k,v in r.items() if k!='baseline'},indent=2));raise SystemExit(r['result']!='PASS')
