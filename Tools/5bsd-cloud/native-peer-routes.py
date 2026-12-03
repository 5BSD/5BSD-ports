#!/usr/bin/env python3.12
"""Configure verified disposable mixed-node routes following local CNI setup."""
import argparse, hashlib, ipaddress, json, os, shlex, subprocess
from pathlib import Path
import yaml

def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()

def route_scripts(local, peer, worker, peerip, cni_hash, hostname):
    q=shlex.quote
    for value in (local,peer):
        if ipaddress.IPv4Network(value,strict=True).prefixlen != 24: raise ValueError('expected /24')
    worker_addr=ipaddress.IPv4Address(worker); peer_addr=ipaddress.IPv4Address(peerip)
    underlay=ipaddress.IPv4Network(str(worker_addr)+'/24',strict=False)
    if peer_addr not in underlay or peer_addr in (worker_addr,underlay.network_address,underlay.broadcast_address):
        raise ValueError('peer must be a distinct underlay host')
    if len(cni_hash)!=64 or any(c not in '0123456789abcdef' for c in cni_hash): raise ValueError('bad CNI hash')
    route_check = """import ipaddress,json,subprocess,sys
net,gateway=sys.argv[1:]; ip=str(ipaddress.IPv4Network(net).network_address+1)
def routes(*args):
    return json.loads(subprocess.check_output(['ip','-j','-4','route',*args],text=True))
a=routes('show','exact',net);b=routes('get',ip)
sys.exit(0 if len(a)==1 and a[0].get('dst')==net and a[0].get('gateway')==gateway and a[0].get('dev')=='cluster0' and len(b)==1 and b[0].get('gateway')==gateway and b[0].get('dev')=='cluster0' else 1)
"""
    linux_config=('network:\n  version: 2\n  ethernets:\n    cluster0:\n      routes:\n'
                  f'        - to: {peer}\n          via: {peerip}\n')
    bsd_config=f'static_routes="native_linux_pods"\nroute_native_linux_pods="-net {local} {worker}"\n'
    linux=('set -eu\n test -f /etc/5bsd-cloud-disposable\n test "$(hostname)" = linux-native-worker\n'
      ' test "$(stat -c %u:%g:%a /etc/cni/net.d/10-native.conflist)" = 0:0:644\n'
      ' test ! -L /etc/cni/net.d/10-native.conflist\n test "$(sha256sum /etc/cni/net.d/10-native.conflist | cut -d " " -f1)" = '+q(cni_hash)+'\n'
      ' ip -4 -o address show dev cluster0 | grep -F -- '+q(worker+'/24')+'\n'
      ' path=/etc/netplan/90-native-peer-pods.yaml\n test ! -L "$path"\n'
      ' if test -e "$path"; then test "$(stat -c %u:%g:%a "$path")" = 0:0:600; '
      'test "$(cat "$path")" = '+q(linux_config.rstrip())+'; fi\n'
      ' existing=$(ip -4 route show exact '+q(peer)+')\n'
      ' if test -n "$existing"; then python3 -c '+q(route_check)+' '+q(peer)+' '+q(peerip)+'; fi\n'
      ' test "${1:-check}" = apply || exit 0\n'
      ' if test ! -e "$path"; then umask 077; set -C; printf %s '+q(linux_config)+' > "$path"; set +C; fi\n'
      ' if test -z "$existing"; then ip route add '+q(peer)+' via '+q(peerip)+' dev cluster0; fi\n'
      ' netplan generate\n networkctl reload\n'
      ' attempts=0; stable=0\n'
      ' while test "$stable" -lt 3; do\n'
      '  if python3 -c '+q(route_check)+' '+q(peer)+' '+q(peerip)+'; then stable=$((stable + 1)); else stable=0; fi\n'
      '  test "$stable" -ge 3 && break\n'
      '  attempts=$((attempts + 1)); test "$attempts" -lt 120 || { echo "route verification timed out; inspect persistent and live state" >&2; exit 1; }\n'
      '  sleep 1\n done\n')
    bsd=('set -eu\n test -f /tests/5bsd-cloud-disposable\n test "$(hostname)" = '+q(hostname)+'\n'
      ' ifconfig vtnet1 | grep -F -- '+q('inet '+peerip+' ')+'\n'
      ' test "$(sysctl -n net.inet.ip.forwarding)" = 1\n test "$(sysctl -n net.pf.filter_local)" = 1\n'
      ' pfctl -s info | grep -q "Status: Enabled"\n path=/etc/rc.conf.d/routing\n test ! -L "$path"\n'
      ' if test -e "$path"; then test "$(stat -f %u:%g:%Lp "$path")" = 0:0:600; '
      'test "$(cat "$path")" = '+q(bsd_config.rstrip())+'; fi\n'
      ' existing=$(netstat -rn -f inet -W | awk -v dest='+q(local)+' \'$1 == dest { print $2, $3, $6 }\')\n'
      ' mode=${1:-check}\n if test -n "$existing"; then\n'
      '  set -- $existing; test "$#" = 3; test "$1" = '+q(worker)+'; test "$3" = vtnet1\n'
      '  case "$2" in *U*G*|*G*U*) ;; *) exit 1;; esac\n fi\n'
      ' test "$mode" = apply || exit 0\n'
      ' if test ! -e "$path"; then umask 077; set -C; printf %s '+q(bsd_config)+' > "$path"; set +C; fi\n'
      ' if test -z "$existing"; then route -n add -net '+q(local)+' '+q(worker)+'; fi\n'
      ' actual=$(netstat -rn -f inet -W | awk -v dest='+q(local)+' \'$1 == dest { print $2, $3, $6 }\')\n'
      ' set -- $actual; test "$#" = 3; test "$1" = '+q(worker)+'; test "$3" = vtnet1\n'
      ' case "$2" in *U*G*|*G*U*) ;; *) exit 1;; esac\n')
    return linux,bsd

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('work','local-receipt','worker','control-plane','control-plane-key','peer','peer-key'):
        p.add_argument('--'+n,type=Path,required=True)
    p.add_argument('--worker-port',type=int,default=25442); p.add_argument('--control-plane-port',type=int,default=25441);p.add_argument('--peer-port',type=int,default=25443)
    p.add_argument('--peer-cidr',required=True);p.add_argument('--peer-ip',default='172.30.56.3');p.add_argument('--peer-hostname',default='worker-qualification-r3')
    a=p.parse_args()
    paths=[a.work,a.local_receipt,a.worker,a.control_plane,a.control_plane_key,a.peer,a.peer_key]
    if any(x.is_symlink() or not x.resolve().is_relative_to('/usr/obj') for x in paths) or a.work.exists(): p.error('real lab paths and new work required')
    ports=(a.worker_port,a.control_plane_port,a.peer_port)
    if len(set(ports))!=3 or not all(1024<=n<=65535 for n in ports): p.error('distinct lab ports required')
    r=json.loads(a.local_receipt.read_text())
    if r.get('result')!='CONFIGURED_NOT_TRAFFIC_QUALIFIED' or r.get('local_only') is not True: p.error('successful local-only receipt required')
    if sha(a.worker/'known_hosts')!=r.get('worker_hostkey_sha256'): p.error('worker host identity differs')
    local=r['node_cidr']; cluster=ipaddress.IPv4Network(r['cluster_cidr'],strict=True); peer=ipaddress.IPv4Network(a.peer_cidr,strict=True)
    if not peer.subnet_of(cluster) or peer.overlaps(ipaddress.IPv4Network(local)): p.error('invalid peer CIDR')
    worker=r['worker_ip']
    linux,bsd=route_scripts(local,str(peer),worker,a.peer_ip,r['cni_config_sha256'],a.peer_hostname)
    def ssh(root,port,user,key,cmd,data=None):
        return subprocess.run(['ssh','-F','/dev/null','-o','IdentitiesOnly=yes','-o','ForwardAgent=no','-o','ClearAllForwardings=yes','-o','GlobalKnownHostsFile=/dev/null','-T','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','ConnectTimeout=60','-o','UserKnownHostsFile='+str(root/'known_hosts'),'-p',str(port),'-i',str(key),user+'@127.0.0.1',cmd],input=data,capture_output=True,check=True,timeout=1800)
    os.umask(0o077);a.work.mkdir(mode=0o700)
    result={'result':'RUNNING','stage':'api-verification','local_receipt_sha256':sha(a.local_receipt),'scope':'disposable reciprocal routes; no packet or policy proof'}
    def save(): (a.work/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    save()
    try:
        cm=json.loads(ssh(a.control_plane,a.control_plane_port,'root',a.control_plane_key,'/usr/local/bin/kubectl --kubeconfig=/usr/local/etc/kubernetes/admin.conf -n kube-system get configmap kubeadm-config -o json').stdout)
        if yaml.safe_load(cm['data']['ClusterConfiguration'])['networking']['podSubnet']!=str(cluster): raise ValueError('cluster mismatch')
        for name,cidr,ip,osname in (('linux-native-worker',local,worker,'linux'),('5bsd-native-worker',str(peer),a.peer_ip,'freebsd')):
            obj=json.loads(ssh(a.control_plane,a.control_plane_port,'root',a.control_plane_key,'/usr/local/bin/kubectl --kubeconfig=/usr/local/etc/kubernetes/admin.conf get node '+name+' -o json').stdout)
            if (obj.get('metadata',{}).get('name')!=name or obj.get('spec',{}).get('podCIDR')!=cidr or obj.get('status',{}).get('nodeInfo',{}).get('operatingSystem')!=osname or not any(x.get('type')=='InternalIP' and x.get('address')==ip for x in obj.get('status',{}).get('addresses',[]))): raise ValueError('node identity mismatch')
        result['stage']='route-preflight';save()
        ssh(a.worker,a.worker_port,'tester',a.worker/'id_ed25519','sudo sh -s -- check',linux.encode())
        ssh(a.peer,a.peer_port,'root',a.peer_key,'sh -s -- check',bsd.encode())
        result['stage']='linux-route';save();ssh(a.worker,a.worker_port,'tester',a.worker/'id_ed25519','sudo sh -s -- apply',linux.encode())
        result['stage']='5bsd-route';save();ssh(a.peer,a.peer_port,'root',a.peer_key,'sh -s -- apply',bsd.encode())
        result.update(result='ROUTES_CONFIGURED_NOT_TRAFFIC_QUALIFIED',stage='done')
    except (ValueError,KeyError,OSError,subprocess.SubprocessError,yaml.YAMLError) as e:
        result.update(result='FAIL_INSPECT_BEFORE_RETRY',error=type(e).__name__)
    save(); print(json.dumps(result,indent=2)); return int(result['result']!='ROUTES_CONFIGURED_NOT_TRAFFIC_QUALIFIED')
if __name__=='__main__': raise SystemExit(main())
