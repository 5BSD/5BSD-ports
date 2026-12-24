#!/usr/bin/env python3.12
"""Refresh a short-lived kube-proxy credential in the marked disposable lab."""
import argparse,ipaddress,json,re,shlex,subprocess
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--control-plane',type=Path,required=True)
p.add_argument('--worker',type=Path,required=True)
p.add_argument('--cp-port',type=int,default=22240)
p.add_argument('--worker-port',type=int,default=22241)
p.add_argument('--worker-key',type=Path)
p.add_argument('--api-address',default='172.30.55.1')
p.add_argument('--node',default='5bsd-worker')
p.add_argument('--cp-control-path',type=Path,help='Reuse a caller-owned lab SSH connection')
p.add_argument('--worker-control-path',type=Path,help='Reuse a caller-owned lab SSH connection')
p.add_argument('--ssh-timeout',type=int,default=180,help='SSH operation observation limit; API request deadline remains 20s')
a=p.parse_args();cp=a.control_plane.resolve();worker=a.worker.resolve()
if not all(x.is_relative_to('/usr/obj') for x in (cp,worker)):p.error('lab paths under /usr/obj required')
if not 60<=a.ssh_timeout<=600:p.error('SSH observation timeout must be 60..600 seconds')
for path in (a.cp_control_path,a.worker_control_path):
 if path is not None and (not path.resolve().is_relative_to('/usr/obj') or len(str(path.resolve()).encode())>=104):p.error('short lab SSH control paths under /usr/obj required')
key=(a.worker_key or cp/'id_ed25519').resolve()
if not key.is_relative_to('/usr/obj') or not all(1<=v<=65535 for v in (a.cp_port,a.worker_port)):p.error('valid lab key and ports required')
address=ipaddress.ip_address(a.api_address)
if address.version!=4 or not address.is_private:p.error('private IPv4 lab API address required')
if not re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?',a.node):p.error('valid node name required')
expected='/usr/local/bin/kube-proxy --config=/usr/local/etc/kubernetes/kube-proxy.yaml --hostname-override='+a.node+' --v=2'
def run(target,args,data=None):
 d,port,user=(cp,str(a.cp_port),'tester') if target=='cp' else (worker,str(a.worker_port),'root')
 ssh=['ssh','-o','BatchMode=yes','-o','ConnectTimeout=45','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(d/'known_hosts'),'-i',str(cp/'id_ed25519' if target=='cp' else key),'-p',port,user+'@127.0.0.1']
 control=a.cp_control_path if target=='cp' else a.worker_control_path
 if control is not None:
  ssh[-1:-1]=['-o','ControlMaster=auto','-o','ControlPersist=300','-o','ControlPath='+str(control.resolve())]
 r=subprocess.run(ssh+[shlex.join(args)],input=data,capture_output=True,text=True,timeout=a.ssh_timeout)
 if r.returncode:raise RuntimeError('lab operation failed (credential output suppressed)')
 return r.stdout
run('cp',['test','-f','/etc/5bsd-cloud-disposable'])
run('worker',['test','-f','/tests/5bsd-cloud-disposable'])
path='/usr/local/etc/kubernetes/kube-proxy.kubeconfig'
tokenpath='/usr/local/etc/kubernetes/kube-proxy.token'
config=json.loads(run('worker',['cat',path]))
assert len(config['users'])==1 and config['users'][0]['name']=='proxy'
assert config['clusters'][0]['cluster']['server']=='https://'+str(address)+':6443'
guard='''set -eu
[ "$(sysctl -n kern.mac_capability_isolation.enforce)" = 1 ]
pid=$(cat /var/run/kube_proxy.pid)
case "$pid" in ''|*[!0-9]*) exit 64;; esac
[ "$(ps -p "$pid" -o command=)" = EXPECTED ]
'''.replace('EXPECTED',shlex.quote(expected))
run('worker',['sh','-c',guard])
token=run('cp',['sudo','timeout','-k','5','40','kubectl','--kubeconfig=/etc/kubernetes/admin.conf','--request-timeout=20s','-n','kube-system','create','token','kube-proxy','--duration=1h']).strip()
assert token and '\n' not in token
run('worker',['sh','-c','umask 077; cat > '+tokenpath+'.new && chmod 600 '+tokenpath+'.new && mv '+tokenpath+'.new '+tokenpath],token+'\n')
migrate=config['users'][0]['user']!={'tokenFile':tokenpath}
if migrate:
 config['users'][0]['user']={'tokenFile':tokenpath}
 run('worker',['sh','-c','umask 077; cat > '+path+'.new && chmod 600 '+path+'.new && mv '+path+'.new '+path],json.dumps(config))
 # Existing lab daemon has no rc service; validate its exact argv before stopping.
 run('worker',['sh','-c','''set -eu
pid=$(cat /var/run/kube_proxy.pid)
case "$pid" in ''|*[!0-9]*) exit 64;; esac
expected=EXPECTED
[ "$(ps -p "$pid" -o command=)" = "$expected" ]
kill -TERM "$pid"
for n in 1 2 3 4 5 6 7 8 9 10; do
    kill -0 "$pid" 2>/dev/null || break
    sleep 1
done
if kill -0 "$pid" 2>/dev/null; then exit 1; fi
PATH=/sbin:/bin:/usr/sbin:/usr/bin:/usr/local/bin
export PATH
daemon -f -H -o /var/log/kube_proxy.log -p /var/run/kube_proxy.pid /usr/local/bin/kube-proxy --config=/usr/local/etc/kubernetes/kube-proxy.yaml --hostname-override=NODE --v=2
'''.replace('EXPECTED',shlex.quote(expected)).replace('NODE',shlex.quote(a.node))])
print(json.dumps({'credential_refreshed':True,'token_file_migration':migrate,'scope':'one-hour lab credential; automatic renewal and production credential lifecycle remain unqualified; proxy binary and root PF configuration unchanged'}))
