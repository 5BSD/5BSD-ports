#!/usr/bin/env python3.12
"""Exercise cloud-init and QEMU role configuration with external commands mocked."""
import argparse, hashlib, json, runpy, socket, subprocess, sys
from pathlib import Path
from unittest.mock import patch
p=argparse.ArgumentParser(description=__doc__);p.add_argument('--work',type=Path,required=True);a=p.parse_args();w=a.work.resolve()
if w.exists() or not w.is_relative_to('/usr/obj'):p.error('new work under /usr/obj required')
w.mkdir();tools=Path(__file__).parent;image=w/'fake-image';image.write_bytes(b'configuration-test-only');digest=hashlib.sha256(image.read_bytes()).hexdigest();results=[]
def fake_run(cmd,**kwargs):
 if cmd[0]=='ssh-keygen':Path(cmd[-1]+'.pub').write_text('ssh-ed25519 TEST-ONLY\n')
 elif cmd[0]=='makefs':Path(cmd[-2]).touch()
 elif cmd[0]=='qemu-img':Path(cmd[-2]).touch()
 else:raise AssertionError(cmd)
 return subprocess.CompletedProcess(cmd,0)
def invoke(script,args):
 with patch.object(sys,'argv',[str(script),*map(str,args)]):
  try:runpy.run_path(str(script),run_name='__main__')
  except SystemExit as e:return e.code
 return 0
for role in ['control-plane','worker']:
 out=w/role;args=['--work',out,'--image',image,'--sha256',digest]
 if role=='worker':args+=['--role','worker']
 with patch('subprocess.run',side_effect=fake_run):assert invoke(tools/'prepare-linux-control-plane.py',args)==0
 config=json.loads((out/'seed/user-data').read_text().split('\n',1)[1]);network=json.loads((out/'seed/network-config').read_text());worker=role=='worker'
 assert network['ethernets']['cluster0']['addresses']==[('172.30.56.2' if worker else '172.30.55.1')+'/24']
 assert config['hostname']==('linux-native-worker' if worker else 'linux-control-plane')
 files={item['path']:item for item in config['write_files']}
 startup=files['/usr/local/sbin/configure-5bsd-tcg-containerd']
 assert startup['permissions']=='0700' and 'TimeoutStartSec=300' in startup['content']
 assert '/usr/local/sbin/configure-5bsd-tcg-containerd' in files['/usr/local/sbin/bootstrap-control-plane']['content']
 inputs=json.loads((out/'inputs.json').read_text())
 assert inputs['containerd_startup_sha256']==hashlib.sha256(startup['content'].encode()).hexdigest()
 assert 'bootstrap-control-plane '+role+' '+('172.30.56.2' if worker else '172.30.55.1')+' 10.244.0.0/16 >' in config['runcmd'][0][2]
 assert 'WORKER_BOOTSTRAP_EXIT' in config['runcmd'][0][2] if worker else 'CONTROL_PLANE_BOOTSTRAP_EXIT' in config['runcmd'][0][2]
 with patch('shutil.which',return_value='/mock/qemu'),patch('subprocess.call',return_value=0) as call:
  assert invoke(tools/'run-linux-control-plane.py',['--work',out])==0
  cmd=call.call_args.args[0];assert cmd[cmd.index('-smp')+1]=='2';assert cmd[cmd.index('-m')+1]==('2048' if worker else '3072')
  assert ('socket,id=cluster,connect=127.0.0.1:22444' if worker else 'socket,id=cluster,listen=127.0.0.1:22443') in cmd
  assert ('virtio-net-pci,netdev=cluster,mac=52:54:00:55:03:02' if worker else 'virtio-net-pci,netdev=cluster,mac=52:54:00:55:00:02') in cmd
  results.append(role+' preparation and launch')
# Explicit identities and shared VDE network for the matching-base lab.
out=w/'shared-control'
with patch('subprocess.run',side_effect=fake_run):
 assert invoke(tools/'prepare-linux-control-plane.py',['--work',out,'--image',image,'--sha256',digest,'--hostname','linux-matching-cp','--node-ip','172.30.57.1','--mac-prefix','52:54:00:55:04','--pod-cidr','10.246.0.0/16'])==0
config=json.loads((out/'seed/user-data').read_text().split('\n',1)[1])
network=json.loads((out/'seed/network-config').read_text())
assert config['hostname']=='linux-matching-cp'
assert 'control-plane 172.30.57.1 10.246.0.0/16 >' in config['runcmd'][0][2]
assert network['ethernets']['cluster0']['addresses']==['172.30.57.1/24']
assert network['ethernets']['cluster0']['match']['macaddress']=='52:54:00:55:04:02'
switch=w/'switch';switch.mkdir(mode=0o700)
with socket.socket(socket.AF_UNIX) as ctl:
 ctl.bind(str(switch/'ctl'))
 with patch('shutil.which',return_value='/mock/qemu'),patch('subprocess.call',return_value=0) as call:
  assert invoke(tools/'run-linux-control-plane.py',['--work',out,'--switch',switch,'--ssh-port','22245'])==0
  cmd=call.call_args.args[0]
  assert 'vde,id=cluster,sock='+str(switch) in cmd
  assert 'virtio-net-pci,netdev=cluster,mac=52:54:00:55:04:02' in cmd
  assert 'user,id=nat,hostfwd=tcp:127.0.0.1:22245-:22' in cmd
  assert not any(value.startswith('socket,id=cluster') for value in cmd)
  results.append('explicit identity and private VDE launch')
 with patch('subprocess.call') as call:
  assert invoke(tools/'run-linux-control-plane.py',['--work',out,'--switch',switch,'--worker-link-port','22445'])==2
  call.assert_not_called();results.append('conflicting network options rejected')
 switch.chmod(0o755)
 with patch('subprocess.call') as call:
  assert invoke(tools/'run-linux-control-plane.py',['--work',out,'--switch',switch])==2
  call.assert_not_called();results.append('nonprivate switch rejected')
for index, extra in enumerate([['--node-ip','127.0.0.1'], ['--node-ip','10.0.2.15'], ['--node-ip','172.30.57.0'], ['--pod-cidr','172.30.55.0/24'], ['--hostname','bad/name'], ['--mac-prefix','53:54:00:55:04']]):
 target=w/('invalid-identity-'+str(index))
 with patch('subprocess.run') as run:
  assert invoke(tools/'prepare-linux-control-plane.py',['--work',target,'--image',image,'--sha256',digest,*extra])==2
  run.assert_not_called();assert not target.exists()
results.append('six invalid identities rejected before mutation')
# Old prepared guests without inputs.json retain their original defaults.
out=w/'control-plane';(out/'inputs.json').unlink()
with patch('shutil.which',return_value='/mock/qemu'),patch('subprocess.call',return_value=0) as call:
 assert invoke(tools/'run-linux-control-plane.py',['--work',out])==0
 assert 'socket,id=cluster,listen=127.0.0.1:22443' in call.call_args.args[0];results.append('legacy control-plane defaults')
with patch('subprocess.call') as call:
 (out/'inputs.json').write_text('{"role":"invalid"}')
 assert invoke(tools/'run-linux-control-plane.py',['--work',out])==2;call.assert_not_called();results.append('invalid role rejected')
with patch('subprocess.run') as run:
 assert invoke(tools/'prepare-linux-control-plane.py',['--work',w/'bad-hash','--image',image,'--sha256','0'*64])==2;run.assert_not_called();assert not (w/'bad-hash').exists();results.append('bad image hash rejected before mutation')
(w/'result.json').write_text(json.dumps({'result':'PASS','checks':results,'scope':'Mocked configuration/guard tests, not VM boot or Kubernetes join'},indent=2)+'\n');print(json.dumps(results))
