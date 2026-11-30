#!/usr/bin/env python3.12
"""Configure an empty disposable worker's bridge/host-local/portmap and PF."""
import argparse,hashlib,ipaddress,json,os,shlex,subprocess
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
for name in ('work','worker','key','pf-sample'):p.add_argument('--'+name,type=Path,required=True)
p.add_argument('--ssh-port',type=int,required=True);p.add_argument('--pod-cidr',required=True);a=p.parse_args()
w=a.work.resolve();network=ipaddress.IPv4Network(a.pod_cidr)
if w.exists() or not all(x.resolve().is_relative_to('/usr/obj') for x in (w,a.worker,a.key,a.pf_sample)) or not 1024<=a.ssh_port<=65535:p.error('new lab work and input paths under /usr/obj required')
if network.prefixlen!=24 or not network.is_private or network.overlaps(ipaddress.ip_network('10.0.2.0/24')) or network.overlaps(ipaddress.ip_network('172.30.57.0/24')):p.error('isolated private /24 pod subnet required')
config={'cniVersion':'0.4.0','name':'matching-lab','plugins':[{'type':'bridge','bridge':'cni-match','isGateway':True,'ipMasq':True,'hairpinMode':True,'ipam':{'type':'host-local','ranges':[[{'subnet':str(network),'gateway':str(network.network_address+1)}]],'routes':[{'dst':'0.0.0.0/0'}]}},{'type':'portmap','capabilities':{'portMappings':True},'snat':True}]}
pf=a.pf_sample.read_text();os.umask(0o077);w.mkdir();(w/'runner.py').write_bytes(Path(__file__).read_bytes());(w/'pf.conf').write_text(pf);(w/'10-matching.conflist').write_text(json.dumps(config,indent=2)+'\n')
script='''set -eu
PATH=/sbin:/bin:/usr/sbin:/usr/bin:/usr/local/sbin:/usr/local/bin
export PATH
test -f /tests/5bsd-cloud-disposable
test "$(sysctl -n kern.mac_capability_isolation.enforce)" = 1
# A Kubernetes worker needs the real additional local-delivery PF path.
# Reject older kernels before writing any network configuration.
local_filter=$(sysctl -n net.pf.filter_local)
test "$local_filter" = 0
test ! -e /etc/sysctl.conf.before-matching-cni
if test -e /etc/sysctl.conf; then
    status=0
    grep -Eq '^[[:space:]]*net[.]pf[.]filter_local[[:space:]]*=' /etc/sysctl.conf || status=$?
    test "$status" = 1
fi
pods=$(crictl --runtime-endpoint unix:///var/run/crio/crio.sock --timeout 120s pods -q)
test -z "$pods"
test "$(pfctl -s info | awk '/^Status:/ { print $2 }')" = Disabled
rules=$(pfctl -sr)
test -z "$rules"
test ! -e /etc/pf.conf
test ! -e /etc/rc.conf.before-matching-cni
set -- /usr/local/etc/cni/net.d/*
test "$1" = '/usr/local/etc/cni/net.d/*'
case " $(ifconfig -C) " in *' bridge '*) ;; *) exit 1;; esac
case " $(ifconfig -C) " in *' epair '*) ;; *) exit 1;; esac
'''
script+='printf %s '+shlex.quote(pf)+' > /tmp/matching-pf.conf\npfctl -nf /tmp/matching-pf.conf\n'
script+='''cp -p /etc/rc.conf /etc/rc.conf.before-matching-cni
install -m 600 /tmp/matching-pf.conf /etc/pf.conf
sysrc gateway_enable=YES pf_enable=YES
sysctl net.inet.ip.forwarding=1
if test -e /etc/sysctl.conf; then
    cp -p /etc/sysctl.conf /etc/sysctl.conf.before-matching-cni
fi
printf '\nnet.pf.filter_local=1\n' >> /etc/sysctl.conf
sysctl net.pf.filter_local=1
local_filter=$(sysctl -n net.pf.filter_local)
test "$local_filter" = 1
pfctl -f /etc/pf.conf
pfctl -e
'''
script+='printf %s '+shlex.quote(json.dumps(config)+'\n')+' > /usr/local/etc/cni/net.d/.10-matching.conflist.new\nchmod 644 /usr/local/etc/cni/net.d/.10-matching.conflist.new\nmv /usr/local/etc/cni/net.d/.10-matching.conflist.new /usr/local/etc/cni/net.d/10-matching.conflist\n'
script+='pfctl -sr\nsysctl net.inet.ip.forwarding net.pf.filter_local kern.mac_capability_isolation.enforce\n'
(w/'configure.sh').write_text(script)
cmd=['ssh','-T','-i',str(a.key),'-o','IdentitiesOnly=yes','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(a.worker/'known_hosts'),'-o','ConnectTimeout=120','-o','ServerAliveInterval=30','-o','ServerAliveCountMax=6','-p',str(a.ssh_port),'root@127.0.0.1','sh -s']
r={'result':'RUNNING','scope':'Fresh disposable worker configuration only; no traffic, workload, Kubernetes NetworkPolicy or cluster qualification','pod_cidr':str(network),'pf_sample_sha256':hashlib.sha256(pf.encode()).hexdigest(),'script_sha256':hashlib.sha256(script.encode()).hexdigest()}
def save():(w/'result.json').write_text(json.dumps(r,indent=2)+'\n')
save()
with (w/'configure.log').open('wb') as log:code=subprocess.run(cmd,input=script.encode(),stdout=log,stderr=subprocess.STDOUT).returncode
r.update(result='CONFIGURED_NOT_TRAFFIC_TESTED' if code==0 else 'FAILED_INSPECT_BEFORE_RETRY',exit_code=code);save();print(json.dumps(r));raise SystemExit(code)
