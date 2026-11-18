#!/usr/bin/env python3.12
"""Qualify selected portable CRI tests on a marked Linux lab host."""
import argparse, hashlib, json, re, shlex, subprocess
from pathlib import Path
from lab_evidence import read_evidence_archive
p=argparse.ArgumentParser(description=__doc__)
for name in ('work','control-plane','binary','build-report'):
    p.add_argument('--'+name,type=Path,required=True)
p.add_argument('--label',required=True)
p.add_argument('--test-image',required=True)
p.add_argument('--suite',choices=('security','host-network-port-forward'),default='security')
p.add_argument('--image-storage-budget-bytes',type=int,default=1073741824)
p.add_argument('--suite-timeout-seconds',type=int,default=540,help='overall suite budget, 60..3600 seconds; upstream RPC/assertion deadlines unchanged')
a=p.parse_args();w=a.work.resolve();cp=a.control_plane.resolve();binary=a.binary.resolve()
if not 60<=a.suite_timeout_seconds<=3600:p.error('suite timeout must be 60..3600 seconds')
if w.exists() or not all(x.resolve().is_relative_to('/usr/obj') for x in (w,cp,binary,a.build_report)):
    p.error('new work and inputs under /usr/obj required')
if not re.fullmatch('[a-z][a-z0-9-]{0,30}',a.label) or not re.fullmatch(r'[a-zA-Z0-9./:_-]+@sha256:[0-9a-f]{64}',a.test_image):
    p.error('short label and digest-pinned utility image required')
expected={'[k8s.io] Security Context bucket runtime should '+s for s in (
    'return error if RunAsGroup is set without RunAsUser','support RunAsGroup','support RunAsUser',
    'support RunAsUserName','support SupplementalGroups','support that ReadOnlyRootfs is false','support that ReadOnlyRootfs is true')}
if a.suite=='host-network-port-forward':
    expected={'[k8s.io] Streaming runtime should support streaming interfaces runtime should support portforward in host network'}
if not 1<=a.image_storage_budget_bytes<=32*1024**3:p.error('storage budget must be 1..32 GiB')
image_key='hostNetWebServerTestImage' if a.suite=='host-network-port-forward' else 'defaultTestContainerImage'
focus='('+'|'.join(re.escape(n)+'$' for n in sorted(expected))+')'
digest=hashlib.sha256(binary.read_bytes()).hexdigest()
build=json.loads(a.build_report.read_text())
assert build['result'].startswith('COMPILED') and build['platforms']['linux']['exit']==0
assert build['platforms']['linux']['sha256']==digest
w.mkdir(mode=0o700);guest='/tmp/5bsd-cri-linux-security-'+a.label
ssh=['ssh','-o','BatchMode=yes','-o','ConnectTimeout=45','-o','StrictHostKeyChecking=yes',
     '-o','UserKnownHostsFile='+str(cp/'known_hosts'),'-i',str(cp/'id_ed25519'),'-p','22240','tester@127.0.0.1']
r={'result':'RUNNING','suite_timeout_seconds':a.suite_timeout_seconds,'process_timeout_seconds':a.suite_timeout_seconds+60,'ssh_observation_timeout_seconds':a.suite_timeout_seconds+360,'evidence_reader_sha256':hashlib.sha256(Path(__file__).with_name('lab_evidence.py').read_bytes()).hexdigest(),'scope':'selected shared upstream specs on Linux/containerd; not full conformance', 'suite':a.suite, 'image_storage_budget_bytes':a.image_storage_budget_bytes,
   'binary_sha256':digest,'build_report_sha256':hashlib.sha256(a.build_report.read_bytes()).hexdigest(),
   'runner_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'guest':guest,'test_image':a.test_image}
def save(): (w/'result.json').write_text(json.dumps(r,indent=2)+'\n')
def remote(command,**kw): return subprocess.run(ssh+['sudo -n sh -c '+shlex.quote(command)],**kw)
def fetch(name):
    z=remote('cat '+shlex.quote(guest+'/'+name),capture_output=True,timeout=90)
    assert z.returncode==0,'retrieval failed: '+name
    (w/name).write_bytes(z.stdout)
def names(path):
    return [s for suite in json.loads(path.read_text()) for s in suite['SpecReports'] if s.get('LeafNodeType')=='It' and s['State']!='skipped']
def full(s): return ' '.join(s.get('ContainerHierarchyTexts',[])+[s['LeafNodeText']])
save()
try:
    stage='set -eu; test -f /etc/5bsd-cloud-disposable; mkdir -m 700 '+shlex.quote(guest)+'; umask 077; set -C; cat > '+guest+'/critest; test "$(sha256sum '+guest+'/critest | cut -d " " -f 1)" = '+digest+'; chmod 500 '+guest+'/critest'
    with binary.open('rb') as source:
        z=remote(stage,stdin=source,capture_output=True,timeout=180)
    (w/'stage.stderr').write_bytes(z.stderr);assert z.returncode==0,'staging failed'
    common=shlex.join([guest+'/critest','--ginkgo.no-color','--ginkgo.fail-on-empty','--ginkgo.focus='+focus])
    z=remote(common+' --ginkgo.dry-run --ginkgo.json-report='+guest+'/selection.json --runtime-endpoint=unix:///nonexistent-5bsd-cri.sock --image-endpoint=unix:///nonexistent-5bsd-cri.sock',capture_output=True,timeout=120)
    (w/'selection.log').write_bytes(z.stdout+z.stderr);assert z.returncode==0,'dry run failed'
    fetch('selection.json');selected=names(w/'selection.json')
    assert len(selected)==len(expected) and {full(s) for s in selected}==expected,'unexpected selection; no runtime tests started'
    script='''set -eu
test -f /etc/5bsd-cloud-disposable
systemctl is-active containerd kubelet
restore() {
 code=$?
 trap - EXIT HUP INT TERM
 set +e
 systemctl start kubelet > GUEST/restore.log 2>&1
 systemctl is-active kubelet >> GUEST/restore.log 2>&1
 restored=$?
 echo "$restored" > GUEST/restore.exit
 if [ "$restored" != 0 ]; then code=1; fi
 exit "$code"
}
trap restore EXIT
trap 'exit 130' HUP INT TERM
systemctl stop kubelet
ctr -n k8s.io containers list -q > GUEST/containers-before.txt
ctr -n k8s.io tasks list > GUEST/tasks-before.txt
cat /proc/mounts > GUEST/mounts-before.txt
sha256sum GUEST/critest > GUEST/binary.txt
printf %s IMAGE > GUEST/images.yaml
set +e
timeout -k 10 PROCESS_BUDGET COMMAND --ginkgo.timeout=SUITE_BUDGETs --ginkgo.json-report=GUEST/report.json --test-images-file=GUEST/images.yaml --runtime-endpoint=unix:///run/containerd/containerd.sock --image-endpoint=unix:///run/containerd/containerd.sock > GUEST/run.log 2>&1
code=$?
set -e
echo "$code" > GUEST/test.exit
ctr -n k8s.io containers list -q > GUEST/containers-after.txt
ctr -n k8s.io tasks list > GUEST/tasks-after.txt
cat /proc/mounts > GUEST/mounts-after.txt
exit "$code"
'''.replace('GUEST',guest).replace('IMAGE',shlex.quote(image_key+': '+a.test_image+'\n')).replace('COMMAND',common).replace('PROCESS_BUDGET',str(a.suite_timeout_seconds+60)).replace('SUITE_BUDGET',str(a.suite_timeout_seconds))
    preflight = 'df -Pk /var/lib/containerd > '+guest+'/disk-before.txt\nset -- $(tail -1 '+guest+'/disk-before.txt)\ntest "$(( $4 * 1024 - '+str(a.image_storage_budget_bytes)+' ))" -ge "$(( ($2 * 1024 + 4) / 5 ))"\n'
    if a.suite=='host-network-port-forward':
        preflight += "ss -H -ltn '( sport = :12002 or sport = :12003 )' > "+guest+"/ports-before.txt\ntest ! -s "+guest+"/ports-before.txt\n"
        script = script.rsplit('exit "$code"',1)[0]+"ss -H -ltn '( sport = :12002 or sport = :12003 )' > "+guest+"/ports-after.txt\nexit \"$code\"\n"
    script = script.replace('restore() {',preflight+'restore() {',1)
    (w/'run.sh').write_text(script)
    with (w/'ssh.stdout').open('w') as out,(w/'ssh.stderr').open('w') as err:
        z=remote(script,text=True,stdout=out,stderr=err,timeout=a.suite_timeout_seconds+360)
    r['ssh_exit']=z.returncode
    evidence_files=('report.json','run.log','test.exit','restore.log','restore.exit','binary.txt','containers-before.txt','containers-after.txt','tasks-before.txt','tasks-after.txt','mounts-before.txt','mounts-after.txt','disk-before.txt')
    if a.suite=='host-network-port-forward':
        evidence_files+=('ports-before.txt','ports-after.txt')
    archive_path=w/'guest-evidence.tar'
    with archive_path.open('xb') as output:
        transfer=remote(shlex.join(['tar','-cf','-','-C',guest,'--',*evidence_files]),stdout=output,stderr=subprocess.PIPE,timeout=180)
    (w/'evidence-transfer.stderr').write_bytes(transfer.stderr)
    assert transfer.returncode==0,'evidence transfer failed; raw archive and guest files retained'
    evidence=read_evidence_archive(archive_path,evidence_files)
    r['evidence_archive_sha256']=hashlib.sha256(archive_path.read_bytes()).hexdigest()
    for name,data in evidence.items():(w/name).write_bytes(data)
    if a.suite=='host-network-port-forward':
        r['ports_restored']=(w/'ports-before.txt').read_bytes()==(w/'ports-after.txt').read_bytes()
        assert r['ports_restored'],'host-network forwarding port leak'
    cases=names(w/'report.json');r['cases']=[{'name':full(s),'state':s['State']} for s in cases]
    r['kubelet_restored']=(w/'restore.exit').read_text().strip()=='0'
    for kind in ('containers','tasks','mounts'):
        r[kind+'_preserved']=set((w/(kind+'-before.txt')).read_text().splitlines())==set((w/(kind+'-after.txt')).read_text().splitlines())
    zclean=remote('test "$(sha256sum '+guest+'/critest | cut -d " " -f 1)" = '+digest+' && rm '+guest+'/critest',capture_output=True,timeout=90)
    r['staged_binary_removed']=zclean.returncode==0
    assert len(cases)==len(expected) and {full(s) for s in cases}==expected and all(s['State']=='passed' for s in cases),'selected assertions failed'
    assert r['kubelet_restored'] and r['staged_binary_removed'] and all(r[k+'_preserved'] for k in ('containers','tasks','mounts')),'cleanup or baseline mismatch'
    assert z.returncode==0 and (w/'test.exit').read_text().strip()=='0'
    r['result']='PASS'
except Exception as e:
    r.update(result='FAIL',error=str(e))
    if isinstance(e,subprocess.TimeoutExpired):r['failure_kind']='OBSERVATION_TIMEOUT; inspect remote process before retry'
finally: save()
print(json.dumps(r,indent=2));raise SystemExit(r['result']!='PASS')
