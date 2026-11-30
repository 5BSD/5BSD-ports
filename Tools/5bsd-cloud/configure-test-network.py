#!/usr/bin/env python3.12
from pathlib import Path
import subprocess,json,sys,shlex
import argparse
p=argparse.ArgumentParser(description='Configure isolated lab bridge CNI; no production policy support')
p.add_argument('--control-plane',type=Path,required=True)
p.add_argument('--worker',type=Path,required=True)
p.add_argument('--ports',type=Path,required=True)
p.add_argument('--worker-cni-only',action='store_true',help='append portmap to the existing marked worker bridge configuration, retaining a backup')
p.add_argument('--linux-route-only',action='store_true',help='persist and apply only the marked Linux VM route to worker pods; preserve CNI and PF')
a=p.parse_args()
if a.worker_cni_only and a.linux_route_only:p.error('choose one focused update mode')
cp=a.control_plane.resolve(); worker=a.worker.resolve()
if not all(path.is_relative_to('/usr/obj') for path in [cp,worker]): p.error('expected lab paths under /usr/obj')
key=cp/'id_ed25519'
def ssh(which,cmd,data=None):
 port,user,known=(22240,'tester',cp/'known_hosts') if which=='linux' else (22241,'root',worker/'known_hosts')
 return subprocess.run(['ssh','-o','BatchMode=yes','-o','ConnectTimeout=45','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(known),'-i',str(key),'-p',str(port),user+'@127.0.0.1',cmd],input=data,text=True,check=True,capture_output=True,timeout=600)
def configure_linux_route():
    ssh('linux','test -f /etc/5bsd-cloud-disposable')
    links=json.loads(ssh('linux','ip -json address show dev cluster0').stdout)
    if len(links)!=1 or not any(x.get('local')=='172.30.55.1' and x.get('prefixlen')==24 for x in links[0].get('addr_info',[])):
        raise RuntimeError('unexpected Linux lab cluster interface; no change applied')
    path='/etc/netplan/90-5bsd-worker-pods.yaml'
    content='network:\n  version: 2\n  ethernets:\n    cluster0:\n      routes:\n        - to: 10.244.1.0/24\n          via: 172.30.55.2\n'
    existing=ssh('linux','sudo sh -c '+shlex.quote('set -eu; if test -e '+path+'; then cat '+path+'; fi')).stdout
    if existing and existing!=content:
        raise RuntimeError('existing lab route overlay differs; refusing replacement')
    if not existing:
        script="set -eu; tmp=$(mktemp /etc/netplan/.5bsd-worker-pods.XXXXXX); trap 'rm -f \"$tmp\"' EXIT; cat > \"$tmp\"; chmod 600 \"$tmp\"; ln \"$tmp\" "+path
        ssh('linux','sudo sh -c '+shlex.quote(script),content)
    ssh('linux','sudo netplan generate')
    generated=ssh('linux','sudo cat /run/systemd/network/10-netplan-cluster0.network').stdout
    if 'Destination=10.244.1.0/24' not in generated or 'Gateway=172.30.55.2' not in generated:
        raise RuntimeError('generated networkd configuration lacks the expected route')
    ssh('linux','sudo networkctl reload && sudo ip route replace 10.244.1.0/24 via 172.30.55.2 dev cluster0')
    route=json.loads(ssh('linux','ip -json route get 10.244.1.1').stdout)
    if len(route)!=1 or route[0].get('gateway')!='172.30.55.2' or route[0].get('dev')!='cluster0':
        raise RuntimeError('active Linux lab route verification failed')
    print('Persistent Linux route verified: worker pods via 172.30.55.2 on cluster0; no CNI/PF configuration changes')

if a.linux_route_only:
    configure_linux_route()
    sys.exit(0)
ssh('worker','test -f /tests/5bsd-cloud-disposable')
config={'cniVersion':'0.4.0','name':'cloud-test','plugins':[{'type':'bridge','bridge':'cni-cloud','isGateway':True,'ipMasq':False,'hairpinMode':True,'ipam':{'type':'host-local','ranges':[[{'subnet':'10.244.1.0/24','gateway':'10.244.1.1'}]],'routes':[{'dst':'0.0.0.0/0'}]}}]}
config['plugins'].append({'type':'portmap','capabilities':{'portMappings':True},'snat':True})
if a.worker_cni_only:
    path='/usr/local/etc/cni/net.d/10-cloud-test.conflist'
    existing=json.loads(ssh('worker','cat '+path).stdout)
    bridge_only={**config,'plugins':config['plugins'][:1]}
    if existing!=bridge_only:
        raise RuntimeError('expected the original bridge-only lab configuration; no change applied')
    ssh('worker','test -x /usr/local/libexec/cni/portmap && test ! -e '+path+'.before-portmap && cp -p '+path+' '+path+'.before-portmap')
    ssh('worker','set -eu; umask 022; cat > '+path+'.portmap-new; mv '+path+'.portmap-new '+path,json.dumps(config)+'\n')
    if json.loads(ssh('worker','cat '+path).stdout)!=config:raise RuntimeError('CNI config verification failed')
    print('Worker bridge+portmap configured; backup retained; no service or PF root rules changed')
    sys.exit(0)
ssh('linux','test -f /etc/5bsd-cloud-disposable')
rc=(a.ports/'sysutils/kubelet/work/stage/usr/local/etc/rc.d/kubelet').read_text()
ssh('worker','mkdir -p /usr/local/etc/rc.d; cat > /usr/local/etc/rc.d/kubelet; chmod 755 /usr/local/etc/rc.d/kubelet',rc)
ssh('worker','cat > /etc/rc.conf','kubelet_enable="YES"\nkubelet_flags="--node-ip=172.30.55.2"\n')
ssh('worker','cat > /usr/local/etc/cni/net.d/10-cloud-test.conflist',json.dumps(config))
ssh('worker','route -n get 10.244.0.1 >/dev/null 2>&1; route add -net 10.244.0.0/24 172.30.55.1 || route change -net 10.244.0.0/24 172.30.55.1')
print('Worker kubeadm service and bridge CNI configured; networking not yet exercised')
print(ssh('linux','sudo apt-get install -y containernetworking-plugins').stdout[-1500:])
config['plugins'][0]['ipam']['ranges'][0][0]={'subnet':'10.244.0.0/24','gateway':'10.244.0.1'}
ssh('linux','sudo mkdir -p /etc/cni/net.d /opt/cni/bin; sudo cp -a /usr/lib/cni/. /opt/cni/bin/')
ssh('linux','sudo tee /etc/cni/net.d/10-cloud-test.conflist >/dev/null',json.dumps(config))
configure_linux_route()
print('Linux bridge CNI and cross-node routes configured')
