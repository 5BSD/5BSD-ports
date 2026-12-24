#!/usr/bin/env python3.12
"""Configure bridge CNI on the isolated matching Linux control-plane lab only."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--work', type=Path, required=True)
p.add_argument('--control-plane', type=Path, required=True)
p.add_argument('--cni-package-version', required=True)
a = p.parse_args()
w, cp = a.work.resolve(), a.control_plane.resolve()
if w.exists() or not all(x.is_relative_to('/usr/obj') for x in (w, cp)):
    p.error('new work directory and lab inputs under /usr/obj required')
if not a.cni_package_version or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.+:~-' for c in a.cni_package_version):
    p.error('explicit apt package version required')
os.umask(0o077)
w.mkdir()
(w/'runner.py').write_bytes(Path(__file__).read_bytes())
ssh = ['ssh', '-T', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
       '-o', 'ConnectTimeout=120', '-o', 'ServerAliveInterval=30',
       '-o', 'ServerAliveCountMax=6', '-o', 'UserKnownHostsFile='+str(cp/'known_hosts'),
       '-i', str(cp/'id_ed25519'), '-p', '22245', 'tester@127.0.0.1']
config = {'cniVersion':'0.4.0', 'name':'matching-linux', 'plugins':[
    {'type':'bridge', 'bridge':'cni-match', 'isGateway':True, 'ipMasq':True,
     'hairpinMode':True, 'ipam':{'type':'host-local', 'ranges':[[
         {'subnet':'10.246.0.0/24', 'gateway':'10.246.0.1'}]],
         'routes':[{'dst':'0.0.0.0/0'}]}},
    {'type':'portmap', 'capabilities':{'portMappings':True}, 'snat':True}]}
route = 'network:\n  version: 2\n  ethernets:\n    cluster0:\n      routes:\n        - to: 10.246.3.0/24\n          via: 172.30.57.3\n'
script = '''set -eu
test -f /etc/5bsd-cloud-disposable
test "$(hostname)" = linux-matching-cp
ip -4 -o address show dev cluster0 | grep -F '172.30.57.1/24'
test "$(/usr/local/bin/kubectl --kubeconfig=/etc/kubernetes/admin.conf --request-timeout=90s get node linux-matching-cp -o jsonpath='{.spec.podCIDR}')" = 10.246.0.0/24
set -- /etc/cni/net.d/*
test "$1" = '/etc/cni/net.d/*'
test ! -e /etc/netplan/90-matching-worker-pods.yaml
'''
script += 'DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends '+shlex.quote('containernetworking-plugins='+a.cni_package_version)+'\n'
script += '''for tool in bridge host-local loopback portmap; do test -x /usr/lib/cni/$tool; done
mkdir -p /opt/cni/bin
for tool in /usr/lib/cni/*; do
    name=${tool##*/}
    test ! -e /opt/cni/bin/$name || cmp "$tool" /opt/cni/bin/$name
done
cp -a /usr/lib/cni/. /opt/cni/bin/
'''
script += 'printf %s '+shlex.quote(route)+' > /etc/netplan/90-matching-worker-pods.yaml\n'
script += '''chmod 600 /etc/netplan/90-matching-worker-pods.yaml
netplan generate
networkctl reload
ip route replace 10.246.3.0/24 via 172.30.57.3 dev cluster0
sysctl -w net.ipv4.ip_forward=1
'''
script += 'printf %s '+shlex.quote(json.dumps(config)+'\n')+' > /etc/cni/net.d/.10-matching.conflist.new\n'
script += '''chmod 644 /etc/cni/net.d/.10-matching.conflist.new
mv /etc/cni/net.d/.10-matching.conflist.new /etc/cni/net.d/10-matching.conflist
ip -json route get 10.246.3.1
dpkg-query -W containernetworking-plugins
sha256sum /opt/cni/bin/bridge /opt/cni/bin/host-local /opt/cni/bin/portmap /opt/cni/bin/loopback
/usr/local/bin/kubectl --kubeconfig=/etc/kubernetes/admin.conf --request-timeout=180s wait --for=condition=Ready node/linux-matching-cp --timeout=180s
'''
(w/'configure.sh').write_text(script)
r = {'result':'RUNNING', 'scope':'Isolated Linux lab bridge CNI and route only; not NetworkPolicy or cross-node traffic qualification',
     'cni_package_version':a.cni_package_version, 'script_sha256':hashlib.sha256(script.encode()).hexdigest()}
(w/'result.json').write_text(json.dumps(r,indent=2)+'\n')
with (w/'configure.log').open('wb') as f:
    child = subprocess.Popen(ssh+['sudo sh -s'], stdin=subprocess.PIPE, stdout=f, stderr=subprocess.STDOUT)
    r['ssh_pid']=child.pid
    (w/'result.json').write_text(json.dumps(r,indent=2)+'\n')
    child.communicate(script.encode())
r.update(result='NODE_READY_TRAFFIC_NOT_QUALIFIED' if child.returncode==0 else 'FAIL_INSPECT_BEFORE_RETRY', exit_code=child.returncode)
(w/'result.json').write_text(json.dumps(r,indent=2)+'\n')
print(json.dumps(r,indent=2))
raise SystemExit(child.returncode)
