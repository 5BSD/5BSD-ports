#!/usr/bin/env python3.12
"""Verify host UDP/TCP service DNS on a marked disposable worker."""
import argparse, ipaddress, json, re, shlex, subprocess
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--worker',type=Path,required=True)
p.add_argument('--key',type=Path,required=True)
p.add_argument('--ssh-port',type=int,required=True)
p.add_argument('--server',required=True)
p.add_argument('--name',required=True)
p.add_argument('--expected-address',required=True)
p.add_argument('--output',type=Path,required=True)
a=p.parse_args()
for path in (a.worker,a.key,a.output):
 if not path.resolve().is_relative_to('/usr/obj'):p.error('lab paths under /usr/obj required')
if a.output.exists() or not 1 <= a.ssh_port <= 65535:p.error('new output and valid port required')
ipaddress.ip_address(a.server);ipaddress.ip_address(a.expected_address)
if not re.fullmatch(r'[a-zA-Z0-9.-]+',a.name):p.error('DNS name required')
ssh=['ssh','-o','BatchMode=yes','-o','ConnectTimeout=10','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(a.worker/'known_hosts'),'-i',str(a.key),'-p',str(a.ssh_port),'root@127.0.0.1']
r={'scope':'worker-host DNS through configured service address; UDP and TCP A queries only','server':a.server,'name':a.name,'expected_address':a.expected_address,'cases':[]}
for proto in ('udp','tcp'):
 c={'protocol':proto}
 cmd=['timeout','15','drill']+(['-t'] if proto=='tcp' else [])+['@'+a.server,a.name,'A']
 try:
  z=subprocess.run(ssh+['test -f /tests/5bsd-cloud-disposable && '+shlex.join(cmd)],capture_output=True,text=True,timeout=45)
  c.update(exit=z.returncode,stdout=z.stdout,stderr=z.stderr)
  answer=re.search(r'^'+re.escape(a.name)+r'\.\s+\d+\s+IN\s+A\s+'+re.escape(a.expected_address)+r'\s*$',z.stdout,re.M)
  c['result']='PASS' if z.returncode==0 and 'rcode: NOERROR' in z.stdout and answer else 'FAIL'
 except subprocess.TimeoutExpired:c.update(result='FAIL',error='SSH observation timeout; remote timeout remains bounded at 15 seconds')
 r['cases'].append(c)
r['result']='PASS' if all(c['result']=='PASS' for c in r['cases']) else 'FAIL'
a.output.write_text(json.dumps(r,indent=2)+'\n')
print(json.dumps(r,indent=2));raise SystemExit(r['result']!='PASS')
