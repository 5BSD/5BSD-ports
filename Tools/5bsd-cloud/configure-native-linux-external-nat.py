#!/usr/bin/env python3.12
"""Install one cluster-excluding external NAT rule on the disposable Linux lab worker."""
import argparse
import hashlib
import importlib.util
import json
import os
import re
from pathlib import Path
import shlex
import subprocess

spec=importlib.util.spec_from_file_location('native_nat',Path(__file__).with_name('native-linux-external-nat.py'))
mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)


def main():
 p=argparse.ArgumentParser(description=__doc__)
 p.add_argument('--worker',type=Path,required=True);p.add_argument('--cni-result',type=Path,required=True)
 p.add_argument('--work',type=Path,required=True);p.add_argument('--ssh-port',type=int,default=25442)
 p.add_argument('--cluster-cidr',help='optional assertion; must match API-verified CNI receipt')
 a=p.parse_args();worker,receipt,work=(x.resolve() for x in (a.worker,a.cni_result,a.work))
 if any(not x.is_relative_to('/usr/obj') for x in (worker,receipt,work)) or work.exists() or not work.parent.is_dir() or not 1024<=a.ssh_port<=65535:
  p.error('new work and lab paths under /usr/obj required')
 hosts=worker/'known_hosts';key=worker/'id_ed25519'
 for f in (hosts,key,receipt):
  if f.is_symlink() or not f.is_file():p.error('pinned SSH and CNI receipt required')
 data=receipt.read_bytes();r=json.loads(data);node=r.get('node_cidr');hostbytes=hosts.read_bytes();hosthash=hashlib.sha256(hostbytes).hexdigest()
 if (r.get('result')!='CONFIGURED_NOT_TRAFFIC_QUALIFIED' or r.get('worker_ip')!='172.30.56.2' or
     r.get('worker_hostkey_sha256')!=hosthash or
     not re.fullmatch(r'[0-9a-f]{64}',r.get('cni_config_sha256',''))):p.error('matching Linux CNI receipt required')
 cluster=r.get('cluster_cidr')
 if not cluster or (a.cluster_cidr is not None and a.cluster_cidr!=cluster):p.error('cluster CIDR must match API-verified CNI receipt')
 shell,unit=mod.render(node,cluster)
 pre='''set -eu
 test -f /etc/5bsd-cloud-disposable
 test "$(hostname)" = linux-native-worker
 ip -4 -o address show dev cluster0 | grep -F -- '172.30.56.2/24'
 test -f /etc/cni/net.d/10-native.conflist
 test "$(sha256sum /etc/cni/net.d/10-native.conflist | awk '{print $1}')" = '''+shlex.quote(r['cni_config_sha256'])+'''
 test ! -e /usr/local/sbin/5bsd-native-egress
 test ! -L /usr/local/sbin/5bsd-native-egress
 test ! -e /etc/systemd/system/5bsd-native-egress.service
 test ! -L /etc/systemd/system/5bsd-native-egress.service
 command -v iptables >/dev/null
'''
 apply='set -eu\ntest "$(sha256sum /etc/cni/net.d/10-native.conflist | awk \'{print $1}\')" = '+shlex.quote(r['cni_config_sha256'])+'\numask 077\nset -C\nprintf %s '+shlex.quote(shell)+' > /usr/local/sbin/5bsd-native-egress\nchmod 700 /usr/local/sbin/5bsd-native-egress\nprintf %s '+shlex.quote(unit)+' > /etc/systemd/system/5bsd-native-egress.service\nchmod 644 /etc/systemd/system/5bsd-native-egress.service\nsystemd-analyze verify /etc/systemd/system/5bsd-native-egress.service\nsystemctl daemon-reload\nsystemctl enable --now 5bsd-native-egress.service\nsystemctl is-enabled --quiet 5bsd-native-egress.service\nsystemctl is-active --quiet 5bsd-native-egress.service\n/usr/local/sbin/5bsd-native-egress start\niptables -t nat -S POSTROUTING\n'
 os.umask(0o077);work.mkdir(mode=0o700)
 (work/'known_hosts').write_bytes(hostbytes)
 out={'result':'RUNNING','stage':'preflight','cni_result_sha256':hashlib.sha256(data).hexdigest(),
      'worker_hostkey_sha256':hosthash,'node_cidr':node,'cluster_cidr':cluster,
      'scope':'disposable Linux external NAT rule and service; no packet, coexistence or reboot qualification'}
 def save():(work/'result.json').write_text(json.dumps(out,indent=2)+'\n')
 def remote(script):
  return subprocess.run(['ssh','-F','/dev/null','-T','-o','BatchMode=yes','-o','IdentitiesOnly=yes',
   '-o','ForwardAgent=no','-o','ClearAllForwardings=yes','-o','GlobalKnownHostsFile=/dev/null',
   '-o','StrictHostKeyChecking=yes','-o','ConnectTimeout=120',
   '-o','UserKnownHostsFile='+str(work/'known_hosts'),'-i',str(key),'-p',str(a.ssh_port),'tester@127.0.0.1','sudo sh -s'],
   input=script.encode(),stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True,timeout=600)
 save()
 try:
  remote(pre);out['stage']='apply';save();(work/'apply.sh').write_text(apply)
  z=remote(apply);(work/'apply.log').write_bytes(z.stdout+z.stderr)
  out.update(result='NAT_CONFIGURED_NOT_TRAFFIC_QUALIFIED',stage='done')
 except (OSError,ValueError,subprocess.SubprocessError) as e:
  if isinstance(e,subprocess.CalledProcessError):(work/'failure.log').write_bytes((e.stdout or b'')+(e.stderr or b''))
  out.update(result='FAILED_INSPECT_BEFORE_RETRY',error_type=type(e).__name__)
 save();print(json.dumps(out,indent=2));return int(out['result']!='NAT_CONFIGURED_NOT_TRAFFIC_QUALIFIED')
if __name__=='__main__':raise SystemExit(main())
