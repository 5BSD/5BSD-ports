#!/usr/bin/env python3.12
"""Verify host UDP/TCP service DNS on a marked disposable worker."""
import argparse, ipaddress, json, re, shlex, subprocess
from pathlib import Path
def answer_matches(output, name, expected_address):
 """Require the queried owner and address in drill's answer section."""
 owner = name.rstrip('.').lower() + '.'
 in_answer = False
 for line in output.splitlines():
  if line.startswith(';; '):
   if line.strip() == ';; ANSWER SECTION:':
    in_answer = True
   elif in_answer:
    break
   continue
  if not in_answer:
   continue
  fields = line.split()
  if len(fields) != 5 or fields[0].lower() != owner:
   continue
  if not fields[1].isdigit() or fields[2].upper() != 'IN' or fields[3].upper() != 'A':
   continue
  try:
   if ipaddress.IPv4Address(fields[4]) == ipaddress.IPv4Address(expected_address):
    return True
  except ValueError:
   continue
 return False


def main():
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
 try:
  ipaddress.ip_address(a.server);ipaddress.IPv4Address(a.expected_address)
 except ValueError:
  p.error('server must be an IP address and expected address must be IPv4')
 if not re.fullmatch(r'[a-zA-Z0-9.-]+',a.name):p.error('DNS name required')
 ssh=['ssh','-o','BatchMode=yes','-o','ConnectTimeout=10','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(a.worker/'known_hosts'),'-i',str(a.key),'-p',str(a.ssh_port),'root@127.0.0.1']
 r={'scope':'Worker-host UDP/TCP A queries require the exact requested owner in the answer section; CNAME-only answers are not accepted. SSH endpoint trust depends on supplied known_hosts and inherited SSH configuration; no independent guest/forward ownership verification.','server':a.server,'name':a.name,'expected_address':a.expected_address,'cases':[]}
 for proto in ('udp','tcp'):
  c={'protocol':proto}
  cmd=['timeout','15','drill']+(['-t'] if proto=='tcp' else [])+['@'+a.server,a.name,'A']
  try:
   z=subprocess.run(ssh+['test -f /tests/5bsd-cloud-disposable && '+shlex.join(cmd)],capture_output=True,text=True,timeout=45)
   c.update(exit=z.returncode,stdout=z.stdout,stderr=z.stderr)
   answer=answer_matches(z.stdout, a.name, a.expected_address)
   c['result']='PASS' if z.returncode==0 and re.search(r'^;; ->>HEADER<<-.*\brcode: NOERROR\b', z.stdout, re.M) and answer else 'FAIL'
  except subprocess.TimeoutExpired:c.update(result='FAIL',error='SSH observation timeout; drill has a 15 second remote timeout once started')
  r['cases'].append(c)
 r['result']='PASS' if all(c['result']=='PASS' for c in r['cases']) else 'FAIL'
 a.output.write_text(json.dumps(r,indent=2)+'\n')
 print(json.dumps(r,indent=2));raise SystemExit(r['result']!='PASS')

if __name__ == '__main__':
 main()
