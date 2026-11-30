#!/usr/bin/env python3.12
"""Align an empty disposable matching worker with an API-observed IPv4 /24."""
import argparse, ipaddress, json, os, subprocess
from pathlib import Path

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--pod-cidr',required=True)
a=p.parse_args();network=ipaddress.IPv4Network(a.pod_cidr)
if network.prefixlen!=24 or not network.subnet_of(ipaddress.IPv4Network('10.246.0.0/16')) or network.overlaps(ipaddress.IPv4Network('10.246.0.0/24')):
 p.error('non-control-plane /24 in the matching lab cluster required')
os.environ['PATH']='/sbin:/bin:/usr/sbin:/usr/bin:/usr/local/sbin:/usr/local/bin'
def run(*cmd):return subprocess.check_output(cmd,text=True).strip()
if not Path('/tests/5bsd-cloud-disposable').is_file() or run('sysctl','-n','kern.mac_capability_isolation.enforce')!='1':raise SystemExit('marked enforcing guest required')
cri=['crictl','--runtime-endpoint','unix:///var/run/crio/crio.sock','--timeout','120s']
if run(*cri,'pods','-q') or run(*cri,'ps','-a','-q') or run('jls','-h','jid')!='jid':raise SystemExit('empty runtime/jails required')
path=Path('/usr/local/etc/cni/net.d/10-matching.conflist');before=path.read_bytes();config=json.loads(before)
if config['name']!='matching-lab' or config['plugins'][0]['bridge']!='cni-match':raise SystemExit('unexpected CNI network')
ipam=config['plugins'][0]['ipam'];old=ipaddress.IPv4Network(ipam['ranges'][0][0]['subnet'])
if len(ipam['ranges'])!=1 or len(ipam['ranges'][0])!=1 or old==network:raise SystemExit('unexpected ranges or already aligned')
bridge=run('ifconfig','cni-match')
if 'member:' in bridge or 'inet '+str(old.network_address+1)+' ' not in bridge:raise SystemExit('bridge not empty or old address missing')
lease=Path('/var/run/cni/networks/matching-lab')
for item in lease.iterdir():
 try:ipaddress.ip_address(item.name)
 except ValueError:continue
 raise SystemExit('allocated IP lease remains')
w=Path('/root/5bsd-podcidr-alignment');os.umask(0o077);w.mkdir(mode=0o700)
(w/'conflist.before').write_bytes(before);(w/'rc.conf.before').write_bytes(Path('/etc/rc.conf').read_bytes());(w/'bridge.before').write_text(bridge+'\n')
ipam['ranges']=[[{'subnet':str(network),'gateway':str(network.network_address+1)}]]
candidate=path.with_name('.10-matching.conflist.align');candidate.write_text(json.dumps(config)+'\n');candidate.chmod(0o644)
subprocess.run(['ifconfig','cni-match','inet',str(old.network_address+1),'-alias'],check=True)
subprocess.run(['ifconfig','cni-match','inet',str(network.network_address+1)+'/24','up'],check=True)
candidate.replace(path)
subprocess.run(['route','add','-net','10.246.0.0/24','172.30.57.1'],check=True)
subprocess.run(['sysrc','static_routes+=5bsd_cp_pods','route_5bsd_cp_pods=-net 10.246.0.0/24 172.30.57.1'],check=True)
r={'result':'ALIGNED_NOT_TRAFFIC_TESTED','old_pod_cidr':str(old),'pod_cidr':str(network),'bridge':run('ifconfig','cni-match'),'route':run('route','-n','get','10.246.0.1')}
(w/'result.json').write_text(json.dumps(r,indent=2)+'\n');print(json.dumps(r,indent=2))
