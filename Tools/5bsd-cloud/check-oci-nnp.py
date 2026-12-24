#!/usr/bin/env python3.12
"""Check OCI noNewPrivileges enforcement using a guest-only setuid probe."""
import argparse,hashlib,json,re,shlex,subprocess,tarfile
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
for key in ['work','control-plane','worker','runtime','probe']:p.add_argument('--'+key,type=Path,required=True)
p.add_argument('--abi',choices=['freebsd','linux'],default='freebsd')
p.add_argument('--check-exec',action='store_true')
a=p.parse_args(); work=a.work.resolve()
if not work.is_relative_to('/usr/obj') or work.exists() or not re.fullmatch('[a-z0-9-]+',work.name):p.error('new named /usr/obj evidence directory required')
work.mkdir(); fixture=work/'fixture';fixture.mkdir(); guest='/tmp/'+work.name
ssh=['ssh','-o','BatchMode=yes','-o','ConnectTimeout=30','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(a.worker/'known_hosts'),'-i',str(a.control_plane/'id_ed25519'),'-p','22241','root@127.0.0.1']
report={'scope':'direct OCI create/start, kernel flag and setuid behavior; not Kubernetes qualification','abi':a.abi,'exec_test':a.check_exec,'hashes':{}}
for name,src in [('ocijail',a.runtime),('plain',a.probe),('suid',a.probe)]:
 data=src.read_bytes(); (fixture/name).write_bytes(data); (fixture/name).chmod(0o755); report['hashes'][name]=hashlib.sha256(data).hexdigest()
for name,helper,nnp in [('plain-default','plain',None),('plain-enabled','plain',True),('suid-disabled','suid',False),('suid-enabled','suid',True),('invalid','plain','true')]:
 d=fixture/name;d.mkdir(); process={'args':[guest+'/'+helper],'cwd':'/','env':[],'user':{'uid':1000,'gid':1000}}
 if nnp is not None:process['noNewPrivileges']=nnp
 (d/'config.json').write_text(json.dumps({'ociVersion':'1.0.2','root':{'path':'/'},'process':process}))
 (d/'process.json').write_text(json.dumps(process))
holder=fixture/'holder';holder.mkdir()
(holder/'config.json').write_text(json.dumps({'ociVersion':'1.0.2','root':{'path':'/'},'process':{'args':['/rescue/sleep','120'],'cwd':'/','env':[],'user':{'uid':1000,'gid':1000}}}))
script='''#!/bin/sh
set -eu
[ -f /tests/5bsd-cloud-disposable ]
cd GUEST
mkdir state results
oci() { ./ocijail --root GUEST/state "$@"; }
cleanup() {
 chmod 755 suid
 for name in plain-default plain-enabled suid-disabled suid-enabled invalid holder; do
  if [ -f "state/nnp-$name/state.json" ]; then oci delete --force "nnp-$name" || return 1; fi
 done
}
trap cleanup EXIT
trap 'exit 125' HUP INT TERM
chown 0:0 suid
chmod 4755 suid
sha256 -r ocijail plain suid > results/hashes
for name in plain-default plain-enabled suid-disabled suid-enabled; do
 oci create -b "$name" "nnp-$name" > "results/$name.out" 2> "results/$name.err"
 oci start "nnp-$name"
 n=0
 while [ "$n" -lt 20 ]; do
  oci state "nnp-$name" > "results/$name.state"
  if grep -q '"status": *"stopped"' "results/$name.state"; then break; fi
  sleep 1; n=$((n+1))
 done
 [ "$n" -lt 20 ]
 oci delete "nnp-$name"
 if jls -j "nnp-$name" jid >/dev/null 2>&1; then exit 1; fi
 [ ! -e "state/nnp-$name/state.json" ]
done
if oci create -b invalid nnp-invalid > results/invalid.out 2> results/invalid.err; then
 echo accepted > results/invalid.accepted
 oci delete --force nnp-invalid
fi
if [ EXEC_TEST = 1 ]; then
 oci create -b holder nnp-holder > results/holder.out 2> results/holder.err
 oci start nnp-holder
 for name in plain-default plain-enabled suid-disabled suid-enabled; do
  oci exec --process "$name/process.json" nnp-holder > "results/exec-$name.out" 2> "results/exec-$name.err"
 done
 oci delete --force nnp-holder
 if jls -j nnp-holder jid >/dev/null 2>&1; then exit 1; fi
 [ ! -e state/nnp-holder/state.json ]
fi
echo NNP_TEST_FINISHED
'''.replace('GUEST',shlex.quote(guest)).replace('EXEC_TEST','1' if a.check_exec else '0')
(fixture/'run.sh').write_text(script)
with tarfile.open(work/'fixture.tar.gz','w:gz') as t:
 for f in fixture.iterdir():t.add(f,arcname=f.name)
try:
 with (work/'fixture.tar.gz').open('rb') as inp:
  r=subprocess.run(ssh+['test -f /tests/5bsd-cloud-disposable && mkdir '+shlex.quote(guest)+' && tar -xzf - -C '+shlex.quote(guest)],stdin=inp,capture_output=True,timeout=120)
 r.check_returncode()
 r=subprocess.run(ssh+['sh '+shlex.quote(guest+'/run.sh')],capture_output=True,text=True,timeout=180)
 (work/'run.log').write_text(r.stdout+r.stderr)
 with (work/'results.tar.gz').open('wb') as out:
  fetched=subprocess.run(ssh+['tar -czf - -C '+shlex.quote(guest)+' results'],stdout=out,stderr=subprocess.PIPE,timeout=60)
 fetched.check_returncode()
 with tarfile.open(work/'results.tar.gz') as t:
  def read(name):return t.extractfile('results/'+name).read().decode()
  observed={line.split()[1]:line.split()[0] for line in read('hashes').splitlines()}
  report['observed']={name:read(name+'.out').strip() for name in ['plain-default','plain-enabled','suid-disabled','suid-enabled']}
  expected={'plain-default':'uid=1000 euid=1000 nnp=2','plain-enabled':'uid=1000 euid=1000 nnp=1','suid-disabled':'uid=1000 euid=0 nnp=2','suid-enabled':'uid=1000 euid=1000 nnp=1'}
  report['checks']={name:report['observed'][name]==value for name,value in expected.items()}
  report['checks']['invalid-boolean-rejected']='results/invalid.accepted' not in t.getnames() and 'process.noNewPrivileges must be a boolean' in read('invalid.err')
  report['checks']['binary-hashes']=observed==report['hashes']
  if a.check_exec:
   report['exec_observed']={name:read('exec-'+name+'.out').strip() for name in expected}
   report['checks'].update({'exec-'+name:report['exec_observed'][name]==value for name,value in expected.items()})
 report['checks']['script-and-cleanup']=r.returncode==0 and 'NNP_TEST_FINISHED' in r.stdout
 report['result']='PASS' if all(report['checks'].values()) else 'FAIL'
except Exception as e:report.update(result='FAIL_TEST_OPERATION',error=str(e))
(work/'result.json').write_text(json.dumps(report,indent=2)+'\n'); print(json.dumps(report,indent=2)); raise SystemExit(report['result']!='PASS')
