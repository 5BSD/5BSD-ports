#!/usr/bin/env python3.12
"""Configure a disposable Linux worker's bridge CNI and one peer route."""
import argparse
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import yaml


def cni_document(network):
    node=ipaddress.IPv4Network(network,strict=True)
    return json.dumps({'cniVersion':'0.4.0','name':'native-linux-worker','plugins':[
        {'type':'bridge','bridge':'cni-native','isGateway':True,'ipMasq':False,'hairpinMode':True,
         'ipam':{'type':'host-local','ranges':[[{'subnet':str(node),'gateway':str(node.network_address+1)}]],
                 'routes':[{'dst':'0.0.0.0/0'}]}},
        {'type':'portmap','capabilities':{'portMappings':True},'snat':True}]})+'\n'


def plan(node_cidr, peer_cidr, worker_ip, peer_ip, cluster_cidr, version):
    node=ipaddress.IPv4Network(node_cidr,strict=True); peer=ipaddress.IPv4Network(peer_cidr,strict=True) if peer_cidr else None
    cluster=ipaddress.IPv4Network(cluster_cidr,strict=True)
    worker=ipaddress.IPv4Address(worker_ip); via=ipaddress.IPv4Address(peer_ip)
    underlay=ipaddress.IPv4Network(str(worker)+'/24',strict=False)
    if (node.prefixlen != 24 or not node.subnet_of(cluster) or
            (peer is not None and (peer.prefixlen != 24 or not peer.subnet_of(cluster) or node.overlaps(peer))) or cluster.overlaps(underlay) or
            via not in underlay or via in (underlay.network_address,underlay.broadcast_address,worker) or
            worker in (underlay.network_address,underlay.broadcast_address) or
            not cluster.subnet_of(ipaddress.IPv4Network('10.0.0.0/8')) or
            not underlay.subnet_of(ipaddress.IPv4Network('172.16.0.0/12')) or
            not re.fullmatch(r'[A-Za-z0-9.+:~\-]+',version)):
        raise ValueError('invalid, overlapping, or non-lab network inputs')
    route=('network:\n  version: 2\n  ethernets:\n    cluster0:\n      routes:\n'
           f'        - to: {peer}\n          via: {via}\n') if peer else None
    q=shlex.quote
    script='''set -eu
 test -f /etc/5bsd-cloud-disposable
 test "$(hostname)" = linux-native-worker
 ip -4 -o address show dev cluster0 | grep -F -- '''+q(str(worker)+'/24')+'''
 systemctl is-active --quiet containerd
 containers=$(ctr -n k8s.io containers list -q)
 test -z "$containers"
 test -d /etc/cni/net.d
 test ! -L /etc/cni/net.d
 test -z "$(find /etc/cni/net.d -mindepth 1 -maxdepth 1 -print -quit)"
 test -z "$(ip -o link show cni-native 2>/dev/null || true)"
'''
    if peer:
        script+='test ! -e /etc/netplan/90-native-peer-pods.yaml\n test ! -L /etc/netplan/90-native-peer-pods.yaml\n test -z "$(ip route show exact '+str(peer)+')"\n'
    script+='DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends '+q('containernetworking-plugins='+version)+'\n'
    script+='''for tool in bridge host-local loopback portmap; do test -x /usr/lib/cni/$tool; done
 mkdir -p /opt/cni/bin
 for tool in /usr/lib/cni/*; do name=${tool##*/}; test ! -e /opt/cni/bin/$name || cmp "$tool" /opt/cni/bin/$name; done
 cp -a /usr/lib/cni/. /opt/cni/bin/
'''
    if peer:
        script+='printf %s '+q(route)+' > /etc/netplan/90-native-peer-pods.yaml\n'
        script+='''chmod 600 /etc/netplan/90-native-peer-pods.yaml
 netplan generate
 networkctl reload
'''
        script+='ip route add '+str(peer)+' via '+str(via)+' dev cluster0\n'
    script+='printf %s '+q(cni_document(node))+' > /etc/cni/net.d/.10-native.conflist.new\n'
    script+='''chmod 644 /etc/cni/net.d/.10-native.conflist.new
 mv /etc/cni/net.d/.10-native.conflist.new /etc/cni/net.d/10-native.conflist
 test "$(sha256sum /etc/cni/net.d/10-native.conflist | awk '{print $1}')" = '''+hashlib.sha256(cni_document(node).encode()).hexdigest()+'''
 dpkg-query -W containernetworking-plugins
 sha256sum /opt/cni/bin/bridge /opt/cni/bin/host-local /opt/cni/bin/portmap /opt/cni/bin/loopback
'''
    return script


def peer_route(node_cidr, worker_ip, peer_ip, hostname='worker-qualification-r3'):
    q=shlex.quote
    if not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',hostname):
        raise ValueError('peer hostname must be a DNS label')
    preflight=('set -eu; test -f /tests/5bsd-cloud-disposable; '
      'test "$(hostname)" = '+q(hostname)+'; '
      'ifconfig vtnet1 | grep -F -- '+q('inet '+peer_ip+' ')+'; '
      'test "$(sysctl -n net.inet.ip.forwarding)" = 1; '
      'test "$(sysctl -n net.pf.filter_local)" = 1; '
      'pfctl -s info | grep -q "Status: Enabled"; '
      'test ! -e /etc/rc.conf.d/routing; test ! -L /etc/rc.conf.d/routing')
    config='static_routes="native_linux_pods"\nroute_native_linux_pods="-net '+node_cidr+' '+worker_ip+'"\n'
    apply=('set -eu; route -n add -net '+q(node_cidr)+' '+q(worker_ip)+'; '
           'umask 077; set -C; printf %s '+q(config)+' > /etc/rc.conf.d/routing')
    return preflight,apply


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--work',type=Path,required=True);p.add_argument('--worker',type=Path,required=True)
    p.add_argument('--control-plane',type=Path,required=True);p.add_argument('--control-plane-key',type=Path,required=True)
    p.add_argument('--peer',type=Path);p.add_argument('--peer-key',type=Path)
    p.add_argument('--local-only',action='store_true',help='configure local Linux CNI only; no peer routes')
    p.add_argument('--worker-port',type=int,default=25442);p.add_argument('--control-plane-port',type=int,default=25441)
    p.add_argument('--peer-port',type=int,default=25443)
    p.add_argument('--peer-hostname',default='worker-qualification-r3')
    p.add_argument('--node-cidr',required=True);p.add_argument('--peer-cidr')
    p.add_argument('--worker-ip',default='172.30.56.2');p.add_argument('--peer-ip',default='172.30.56.3')
    p.add_argument('--cluster-cidr',default='10.245.0.0/16');p.add_argument('--version',required=True)
    a=p.parse_args();work,worker,cp,key=(x.resolve() for x in (a.work,a.worker,a.control_plane,a.control_plane_key))
    if a.local_only:
        if a.peer or a.peer_key or a.peer_cidr: p.error('local-only forbids peer identity and CIDR')
        peer=peerkey=None
    else:
        if not (a.peer and a.peer_key and a.peer_cidr): p.error('peer inputs required')
        peer,peerkey=a.peer.resolve(),a.peer_key.resolve()
    ports=(a.worker_port,a.control_plane_port) if a.local_only else (a.worker_port,a.control_plane_port,a.peer_port)
    paths=(work,worker,cp,key) if a.local_only else (work,worker,cp,key,peer,peerkey)
    if (any(not x.is_relative_to('/usr/obj') for x in paths) or work.exists() or
            not work.parent.is_dir() or not all(1024<=n<=65535 for n in ports) or
            len(set(ports))!=len(ports)): p.error('new work and distinct lab paths/ports required')
    script=plan(a.node_cidr,a.peer_cidr,a.worker_ip,a.peer_ip,a.cluster_cidr,a.version)
    if not a.local_only: peer_preflight,peer_apply=peer_route(a.node_cidr,a.worker_ip,a.peer_ip,a.peer_hostname)
    keys=(worker/'known_hosts',worker/'id_ed25519',cp/'known_hosts',key)
    if not a.local_only: keys+=(peer/'known_hosts',peerkey)
    for f in keys:
        if f.is_symlink() or not f.is_file(): p.error('real SSH keys and pinned host keys required')
    def ssh(root,port,user,identity,cmd,input=None):
        return subprocess.run(['ssh','-F','/dev/null','-o','IdentitiesOnly=yes','-o','ForwardAgent=no','-o','ClearAllForwardings=yes','-o','GlobalKnownHostsFile=/dev/null','-T','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes',
          '-o','ConnectTimeout=60','-o','ServerAliveInterval=30','-o','ServerAliveCountMax=10',
          '-o','UserKnownHostsFile='+str(root/'known_hosts'),'-p',str(port),'-i',str(identity),
          user+'@127.0.0.1',cmd],input=input,capture_output=True,check=True,timeout=1800)
    os.umask(0o077);work.mkdir(mode=0o700)
    result={'result':'RUNNING','stage':'api-node-assignment', 'node_cidr':a.node_cidr,'peer_cidr':a.peer_cidr,
            'worker_ip':a.worker_ip,'peer_ip':None if a.local_only else a.peer_ip,'scope':'disposable Linux worker bridge CNI; peer routes only when configured; no traffic, policy, or external egress proof'}
    result['local_only']=a.local_only
    result.update(package_version=a.version, script_sha256=hashlib.sha256(script.encode()).hexdigest())
    result['worker_hostkey_sha256']=hashlib.sha256((worker/'known_hosts').read_bytes()).hexdigest()
    result['cni_config_sha256']=hashlib.sha256(cni_document(a.node_cidr).encode()).hexdigest()
    def save(): (work/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    save()
    try:
        configmap=json.loads(ssh(cp,a.control_plane_port,'root',key,
            '/usr/local/bin/kubectl --kubeconfig=/usr/local/etc/kubernetes/admin.conf -n kube-system get configmap kubeadm-config -o json').stdout)
        cluster_config=yaml.safe_load(configmap['data']['ClusterConfiguration'])
        api_cluster=str(ipaddress.IPv4Network(cluster_config['networking']['podSubnet'],strict=True))
        if api_cluster!=str(ipaddress.IPv4Network(a.cluster_cidr,strict=True)):
            raise ValueError('API cluster pod CIDR mismatch')
        result['cluster_cidr']=api_cluster
        nodes=[('linux-native-worker',a.node_cidr,a.worker_ip,'linux')]
        if not a.local_only: nodes.append(('5bsd-native-worker',a.peer_cidr,a.peer_ip,'freebsd'))
        for name,expected,ip,osname in nodes:
            obj=json.loads(ssh(cp,a.control_plane_port,'root',key,'/usr/local/bin/kubectl --kubeconfig=/usr/local/etc/kubernetes/admin.conf get node '+name+' -o json').stdout)
            if (obj.get('metadata',{}).get('name')!=name or obj.get('spec',{}).get('podCIDR')!=expected or
                obj.get('status',{}).get('nodeInfo',{}).get('operatingSystem')!=osname or
                not any(x.get('type')=='InternalIP' and x.get('address')==ip for x in obj.get('status',{}).get('addresses',[]))):
                raise ValueError('API node identity, IP or assigned pod CIDR mismatch: '+name)
        if not a.local_only:
            result['stage']='peer-preflight';save()
            ssh(peer,a.peer_port,'root',peerkey,peer_preflight)
        result['stage']='configure-worker';save();(work/'configure.sh').write_text(script)
        run=ssh(worker,a.worker_port,'tester',worker/'id_ed25519','sudo sh -s',script.encode())
        (work/'configure.log').write_bytes(run.stdout+run.stderr)
        if not a.local_only:
            result['stage']='configure-peer-route';save();(work/'peer-route.sh').write_text(peer_apply)
            ssh(peer,a.peer_port,'root',peerkey,peer_apply)
        result.update(result='CONFIGURED_NOT_TRAFFIC_QUALIFIED',stage='done')
    except (OSError,ValueError,KeyError,TypeError,yaml.YAMLError,subprocess.SubprocessError) as e:
        if isinstance(e,subprocess.CalledProcessError): (work/'configure.log').write_bytes((e.stdout or b'')+(e.stderr or b''))
        result.update(result='FAIL_INSPECT_BEFORE_RETRY',error=type(e).__name__)
    save();print(json.dumps(result,indent=2));return int(result['result']!='CONFIGURED_NOT_TRAFFIC_QUALIFIED')
if __name__=='__main__':raise SystemExit(main())
