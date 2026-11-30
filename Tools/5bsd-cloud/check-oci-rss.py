#!/usr/bin/env python3.12
"""Exercise experimental ocijail RSS rules in a disposable worker, without replacing its runtime."""
import argparse, hashlib, json, re, shlex, subprocess, tarfile
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
for key in ['work','control-plane','worker','runtime','native-probe','linux-probe']:
 p.add_argument('--'+key,type=Path,required=True)
p.add_argument('--nested',action='store_true',help='run container cases under an OCI parent jail')
a=p.parse_args(); work=a.work.resolve()
if not work.is_relative_to('/usr/obj') or not re.fullmatch('[a-z0-9-]+',work.name):p.error('use a named /usr/obj work directory')
fixture=work/'fixture';fixture.mkdir()
guest='/tmp/'+work.name
ssh=['ssh','-o','BatchMode=yes','-o','ConnectTimeout=30','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(a.worker/'known_hosts'),'-i',str(a.control_plane/'id_ed25519'),'-p','22241','root@127.0.0.1']
record={'scope':'experimental RSS annotation lifecycle, bounded allocations; not Kubernetes or OOM-reporting qualification','hashes':{},'nested':a.nested}
for name,src in [('ocijail',a.runtime),('probe-freebsd',a.native_probe),('probe-linux',a.linux_probe)]:
 data=src.read_bytes();record['hashes'][name]=hashlib.sha256(data).hexdigest();(fixture/name).write_bytes(data);(fixture/name).chmod(0o755)
if a.nested:
 d=fixture/'parent';d.mkdir()
 (d/'config.json').write_text(json.dumps({'ociVersion':'1.0.2','root':{'path':'/'},'process':{'args':['/rescue/sleep','300'],'env':[],'cwd':'/','user':{'uid':0,'gid':0}}}))
for abi in ['freebsd','linux']:
 for case in ['unlimited','control','over','missing','invalid']:
  name='rss-'+abi+'-'+case; d=fixture/name;d.mkdir()
  config={'ociVersion':'1.0.2','root':{'path':'/'},'process':{'args':[guest+'/probe-'+abi,'allocate','16777216' if case=='control' else '134217728','10'],'env':['PROBE_HOLD_MARKER=1'],'cwd':'/','user':{'uid':65534,'gid':65534}}}
  if case!='unlimited':config['annotations']={'io.5bsd.resources.rss.max':'0' if case=='invalid' else '67108864'}
  if a.nested:config.setdefault('annotations',{})['org.freebsd.parentJail']='rss-parent'
  if case=='missing':config['process']['args'][0]='/nonexistent-rss-probe'
  (d/'config.json').write_text(json.dumps(config))
script='''#!/bin/sh
set -eu
[ -f /tests/5bsd-cloud-disposable ]
cd GUEST
nested=NESTED
subject() { if [ "$nested" = 1 ]; then echo "rss-parent.$1"; else echo "$1"; fi; }
mkdir state results
oci() { ./ocijail --root GUEST/state "$@"; }
cleanup() {
 for id in rss-*; do
  if [ -f "state/$id/state.json" ]; then oci delete --force "$id" || return 1; fi
  if jls -j "$(subject "$id")" jid >/dev/null 2>&1; then jail -r "$(subject "$id")" || return 1; fi
 done
 if [ -f state/rss-parent/state.json ]; then oci delete --force rss-parent || return 1; fi
}
trap cleanup EXIT
trap 'exit 125' HUP INT TERM
sha256 -r ocijail probe-freebsd probe-linux > results/hashes
if [ "$nested" = 1 ]; then oci create -b parent rss-parent > results/parent.out 2> results/parent.err; fi
for abi in freebsd linux; do
 for case in unlimited control over missing invalid; do
  id="rss-$abi-$case"
  jailname=$(subject "$id")
  if [ "$case" = missing ] || [ "$case" = invalid ]; then
   if oci create -b "$id" "$id" > "results/$id.out" 2> "results/$id.err"; then exit 1; fi
   if [ "$case" = invalid ]; then grep -q 'RSS limit must be positive' "results/$id.err"; else grep -q 'nonexistent-rss-probe' "results/$id.err"; fi
   [ ! -f "state/$id/state.json" ]
  else
   oci create -b "$id" "$id" > "results/$id.out" 2> "results/$id.err"
   rctl "jail:$jailname" > "results/$id.rules"
   if [ "$case" = unlimited ]; then [ ! -s "results/$id.rules" ]; else grep -q "^jail:$jailname:memoryuse:sigkill=67108864" "results/$id.rules"; fi
   oci start "$id"
   n=0
   while [ "$n" -lt 35 ]; do
    oci state "$id" > "results/$id.state"
    if grep -q '"status": *"stopped"' "results/$id.state"; then break; fi
    sleep 1; n=$((n + 1))
   done
   [ "$n" -lt 35 ]
   if [ "$case" = over ]; then
    if grep -q 'allocation hold complete' "results/$id.out"; then exit 1; fi
   else
    grep -q 'allocation hold complete' "results/$id.out"
    grep -q '"uid":65534' "results/$id.out"
   fi
   oci delete "$id"
  fi
  rctl "jail:$jailname" > "results/$id.after-rules"
  [ ! -s "results/$id.after-rules" ]
  if jls -j "$jailname" jid >/dev/null 2>&1; then exit 1; fi
  if [ "$nested" = 1 ]; then
   oci state rss-parent > "results/$id.parent-state"
   grep -q '"status": *"created"' "results/$id.parent-state"
   rctl jail:rss-parent > "results/$id.parent-rules"
   [ ! -s "results/$id.parent-rules" ]
  fi
  echo "OCI_RSS_CASE_PASS $id"
 done
done
if [ "$nested" = 1 ]; then
 oci delete rss-parent
 if jls -j rss-parent jid >/dev/null 2>&1; then exit 1; fi
 rctl jail:rss-parent > results/parent.after-rules
 [ ! -s results/parent.after-rules ]
fi
echo OCI_RSS_COMPLETE
'''.replace('GUEST',shlex.quote(guest)).replace('NESTED','1' if a.nested else '0')
(fixture/'run.sh').write_text(script)
archive=work/'fixture.tar.gz'
with tarfile.open(archive,'w:gz') as t:
 for f in fixture.iterdir():t.add(f,arcname=f.name)
try:
 with archive.open('rb') as inp:
  r=subprocess.run(ssh+['test -f /tests/5bsd-cloud-disposable && mkdir '+shlex.quote(guest)+' && tar -xzf - -C '+shlex.quote(guest)],stdin=inp,capture_output=True,timeout=180)
 if r.returncode:raise RuntimeError(r.stderr.decode())
 r=subprocess.run(ssh+['sh '+shlex.quote(guest+'/run.sh')],capture_output=True,text=True,timeout=360)
 (work/'run.log').write_text(r.stdout+r.stderr)
 with (work/'results.tar.gz').open('wb') as out:
  fetched=subprocess.run(ssh+['tar -czf - -C '+shlex.quote(guest)+' results'],stdout=out,stderr=subprocess.PIPE,timeout=60)
 if fetched.returncode:raise RuntimeError(fetched.stderr.decode())
 with tarfile.open(work/'results.tar.gz') as t:
  hashes=t.extractfile('results/hashes').read().decode().splitlines()
  observed={line.split()[1]:line.split()[0] for line in hashes}
 if observed!=record['hashes']:raise RuntimeError('guest binary digest mismatch')
 record['exit']=r.returncode
 record['cases']=re.findall(r'OCI_RSS_CASE_PASS (rss-[a-z-]+)',r.stdout)
 record['result']='PASS' if r.returncode==0 and len(set(record['cases']))==10 and 'OCI_RSS_COMPLETE' in r.stdout else 'FAIL'
except Exception as e:record.update(result='FAIL',error=str(e))
(work/'result.json').write_text(json.dumps(record,indent=2)+'\n');print(json.dumps(record,indent=2))
raise SystemExit(record['result']!='PASS')
