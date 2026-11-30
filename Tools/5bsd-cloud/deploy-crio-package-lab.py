#!/usr/bin/env python3.12
"""Replace CRI-O on an idle disposable worker using a verified fresh package."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
from crio_build_provenance import verify_crio_build, port_inputs

p=argparse.ArgumentParser(description=__doc__)
for name in ('build-report','ports','key','known-hosts','work'):
    p.add_argument('--'+name,type=Path,required=True)
p.add_argument('--ssh-port',type=int,required=True)
p.add_argument('--runtime-build-report',type=Path,help='also install the matching verified ocijail package on the idle guest')
p.add_argument('--candidate-record',type=Path,help='externally reviewed handler qualification record')
p.add_argument('--candidate-record-sha256',help='externally pinned review record SHA256')
a=p.parse_args();w=a.work.resolve()
if bool(a.candidate_record) != bool(a.candidate_record_sha256):
    p.error('candidate record and external digest required together')
if w.exists() or not w.is_relative_to('/usr/obj') or not 1024<=a.ssh_port<=65535:
    p.error('new work under /usr/obj and unprivileged SSH port required')
proof=json.loads(a.build_report.read_text())
item={'archive':proof['package_path'],'sha256':proof['package_sha256'],'build_report':str(a.build_report)}
if a.candidate_record is not None:
    item.update(candidate_record=str(a.candidate_record),candidate_record_sha256=a.candidate_record_sha256)
evidence=verify_crio_build(item,a.ports.resolve()/'sysutils/cri-o')
runtime=None
if a.runtime_build_report is not None:
    runtime_path=a.runtime_build_report.resolve()
    if not runtime_path.is_relative_to('/usr/obj'):p.error('runtime build report must be under /usr/obj')
    runtime=json.loads(runtime_path.read_text())
    if runtime.get('result')!='PASS':p.error('runtime qualification did not pass')
    if runtime.get('port_files_sha256')!=port_inputs(a.ports.resolve()/'sysutils/ocijail'):
        p.error('runtime build does not match current port inputs')
    archive=Path(runtime['package']).resolve()
    if not archive.is_relative_to('/usr/obj') or hashlib.sha256(archive.read_bytes()).hexdigest()!=runtime['package_sha256']:
        p.error('runtime archive hash mismatch')
    payload=subprocess.check_output(['tar','-xOf',str(archive),'/usr/local/bin/ocijail'])
    if hashlib.sha256(payload).hexdigest()!=runtime['binary_sha256']:p.error('runtime payload hash mismatch')
    runtime_manifest=json.loads(subprocess.check_output(['tar','-xOf',str(archive),'+COMPACT_MANIFEST']))
    crio_manifest=json.loads(subprocess.check_output(['tar','-xOf',proof['package_path'],'+COMPACT_MANIFEST']))
    if (runtime_manifest['name']!='ocijail' or runtime_manifest['origin']!='sysutils/ocijail'
            or crio_manifest['deps']['ocijail']['version']!=runtime_manifest['version']):
        p.error('CRI-O dependency does not match selected runtime package')
os.umask(0o077);w.mkdir();(w/'deployer.py').write_bytes(Path(__file__).read_bytes())
options=['-i',str(a.key),'-o','IdentitiesOnly=yes','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(a.known_hosts),'-o','ConnectTimeout=120']
ssh=['ssh','-T',*options,'-p',str(a.ssh_port),'root@127.0.0.1']
remote_dir='/tmp/'+w.name
if any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_' for c in w.name):p.error('unsafe work basename')
script=r'''#!/bin/sh
set -eu
test -f /tests/5bsd-cloud-disposable
test "$(sysctl -n kern.mac_capability_isolation.enforce)" = 1
for executable in kubelet critest; do
 set +e
 pgrep -x "$executable" >/dev/null
 status=$?
 set -e
 test "$status" = 1
done
pods=$(crictl --runtime-endpoint unix:///var/run/crio/crio.sock --timeout 120s pods -q)
test -z "$pods"
containers=$(crictl --runtime-endpoint unix:///var/run/crio/crio.sock --timeout 120s ps -a -q)
test -z "$containers"
jails=$(jls -n jid name)
test -z "$jails"
ps -axo pid= -o ppid= -o args= > __DIR__/processes-before.txt
awk 'NF < 3 {exit 2} $3 ~ /(^|\/)storage-(untar|applyLayer|tar)$/ {found=1} END {if(NR==0) exit 2; if(found) exit 1}' __DIR__/processes-before.txt
mount > __DIR__/mounts-before.txt
if grep -E '(/var/db/containers/storage/|/var/run/ocijail/)' __DIR__/mounts-before.txt; then exit 1; fi
test "$(sha256 -q __DIR__/crio.pkg)" = __PKG_SHA__
cp -p /usr/local/bin/crio __DIR__/crio.before
sha256 /usr/local/bin/crio
service crio onestop
set +e
pgrep -x crio >/dev/null
status=$?
set -e
test "$status" = 1
/tmp/5bsd-worker-packages-r1/pkg-static -o REPOS_DIR=/nonexistent add -f __DIR__/crio.pkg
test "$(sha256 -q /usr/local/bin/crio)" = __BIN_SHA__
service crio onestart
service crio onestatus
# rc startup returns before CRI-O creates its listening socket.
tries=0
while test ! -S /var/run/crio/crio.sock; do
 pgrep -x crio >/dev/null
 tries=$((tries + 1))
 test "$tries" -le 60
 sleep 2
done
crictl --runtime-endpoint unix:///var/run/crio/crio.sock --timeout 120s info
/tmp/5bsd-worker-packages-r1/pkg-static query '%dn %dv' cri-o
sysctl kern.mac_capability_isolation.enforce
echo FRESH_CRIO_PACKAGE_INSTALLED
'''.replace('__DIR__',remote_dir).replace('__PKG_SHA__',proof['package_sha256']).replace('__BIN_SHA__',proof['stage_binary_sha256'])
if runtime is not None:
    script=script.replace('cp -p /usr/local/bin/crio '+remote_dir+'/crio.before',
        'test "$(sha256 -q '+remote_dir+'/ocijail.pkg)" = '+runtime['package_sha256']+'\n'
        +'cp -p /usr/local/bin/ocijail '+remote_dir+'/ocijail.before\n'
        +'cp -p /usr/local/bin/crio '+remote_dir+'/crio.before')
    script=script.replace('add -f '+remote_dir+'/crio.pkg',
                          'add -f '+remote_dir+'/ocijail.pkg '+remote_dir+'/crio.pkg')
    script=script.replace('service crio onestart',
        'test "$(sha256 -q /usr/local/bin/ocijail)" = '+runtime['binary_sha256']+'\nservice crio onestart')
(w/'deploy.sh').write_text(script)
r={'result':'RUNNING','scope':'Idle disposable guest CRI-O replacement; not workload acceptance','build':evidence,'guest_directory':remote_dir}
if runtime is not None:r['runtime']={'report':str(a.runtime_build_report),'package_sha256':runtime['package_sha256'],'binary_sha256':runtime['binary_sha256']}
def save():(w/'result.json').write_text(json.dumps(r,indent=2)+'\n')
save()
try:
    subprocess.run([*ssh,'sh -c '+shlex.quote('set -eu; test -f /tests/5bsd-cloud-disposable; umask 077; mkdir '+remote_dir)],check=True,timeout=180)
    subprocess.run(['scp','-q',*options,'-P',str(a.ssh_port),proof['package_path'],'root@127.0.0.1:'+remote_dir+'/crio.pkg'],check=True,timeout=300)
    if runtime is not None:
        subprocess.run(['scp','-q',*options,'-P',str(a.ssh_port),runtime['package'],'root@127.0.0.1:'+remote_dir+'/ocijail.pkg'],check=True,timeout=300)
    with (w/'deploy.log').open('wb') as log:
        result=subprocess.run([*ssh,'sh -s'],input=script.encode(),stdout=log,stderr=subprocess.STDOUT,timeout=600)
    r['ssh_exit_code']=result.returncode
    output=(w/'deploy.log').read_text()
    if result.returncode or 'FRESH_CRIO_PACKAGE_INSTALLED' not in output:
        raise RuntimeError('deployment failed; inspect guest before retry')
    r['result']='FRESH_CRIO_PACKAGE_INSTALLED'
except Exception as error:r.update(result='FAIL_INSPECT_BEFORE_RETRY',error=type(error).__name__+': '+str(error))
finally:save()
print(json.dumps(r,indent=2));raise SystemExit(r['result']!='FRESH_CRIO_PACKAGE_INSTALLED')
