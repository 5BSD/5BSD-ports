#!/usr/bin/env python3.12
"""Check native service command/guard contracts without starting a daemon."""
import argparse,json,os,shlex,subprocess
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__);p.add_argument('--ports',type=Path,required=True);p.add_argument('--work',type=Path,required=True);a=p.parse_args();w=a.work.resolve()
if w.exists() or not w.is_relative_to('/usr/obj'):p.error('new work under /usr/obj required')
w.mkdir();stub=w/'rc.subr';stub.write_text('''load_rc_config() { :; }
warn() { printf '%s\\n' "$*" >&2; }
run_rc_command() {
 eval "enabled=\\${${name}_enable}"
 eval "remaining_flags=\\${${name}_flags}"
 printf '%s\\n' "$enabled" "$command" "$procname" "$pidfile" "$command_args" "$remaining_flags" "$required_files"
 if [ "$1" = onestart ] && [ -n "$start_precmd" ]; then "$start_precmd"; fi
}
''')
r=[]
for name in ['kube_apiserver','kube_controller_manager','kube_scheduler','etcd36']:
 port='devel/etcd36' if name=='etcd36' else 'sysutils/kubernetes-control-plane';source=a.ports/port/'files'/(name+'.in');s=source.read_text().replace('. /etc/rc.subr','. '+shlex.quote(str(stub))).replace('%%PREFIX%%','/fixture');script=w/(name+'.sh');script.write_text(s);subprocess.run(['sh','-n',str(script)],check=True)
 env={k:v for k,v in os.environ.items() if not k.startswith(name+'_')}
 def run(verb,extra={}):return subprocess.run(['sh',str(script),verb],env={**env,**extra},capture_output=True,text=True)
 z=run('rcvar');assert z.returncode==0;lines=z.stdout.splitlines();assert lines[0]=='NO';assert lines[1:4]==['/usr/sbin/daemon','/usr/sbin/daemon','/var/run/'+name+'.supervisor.pid'];assert lines[5]==''
 args=shlex.split(lines[4]);assert args[args.index('-P')+1]==lines[3] and args[args.index('-p')+1]=='/var/run/'+name+'.pid';assert args[args.index('-R')+1]=='5'
 if name!='etcd36':
  assert run('onestart').returncode==1
  z=run('onestart',{name+'_flags':'--bind-address=127.0.0.1 --secure-port=16443'});assert z.returncode==0;args=shlex.split(z.stdout.splitlines()[4]);exe='/fixture/bin/'+name.replace('_','-');assert args[args.index(exe)+1:]==['--bind-address=127.0.0.1','--secure-port=16443'];r.append(name+': defaults, missing-config refusal, child flags, supervisor stop contract')
 else:
  assert lines[6]=='/fixture/etc/etcd/etcd.yaml';assert '--config-file=/fixture/etc/etcd/etcd.yaml' in args;r.append('etcd36: disabled default, required config, supervisor stop contract')
(w/'result.json').write_text(json.dumps({'result':'PASS','checks':r,'scope':'Shell syntax and mocked rc command/guard contracts; no service startup/stop or package qualification'},indent=2)+'\n');print(json.dumps(r))
