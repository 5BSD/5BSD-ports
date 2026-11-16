#!/usr/bin/env python3.12
"""Prepare or deploy a qualified kubelet7 payload to an identified disposable VM.

Admin credentials stay on the control plane. This does not qualify full topology
mapping or isolated negative-policy startup; see README.kubelet-deployment.
"""
import argparse
import datetime
import ast
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import time
import uuid


EXPECTED_UPDATER_SHA256 = '0fcdb19da0fce06f9ff2f285594689d4c23228af92c37d49839cfce1617d3860'
EXPECTED_TRANSACTION_SHA256 = '7ff9772b2771652eec76f669405b75b76aa3812a84d0c8b29c2414f8481c0a7b'

def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def sha(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def verify(report_path, ports):
    r = json.loads(report_path.read_text())
    require(r['result'] == r['package_payload'] == 'PASS', 'completed build receipt required')
    require(r['portrevision'] == r['expected_portrevision'] == 7, 'qualified candidate revision7 required')
    builder = Path(__file__).with_name('build-kubelet-package.py')
    require(sha(builder) == sha(report_path.parent/'builder.py') == r['builder_sha256'], 'builder provenance changed')
    spec = importlib.util.spec_from_file_location('kubelet_builder', builder)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    require(m.inputs(ports/'sysutils/kubelet') == r['port_inputs'], 'port source identity changed')
    for stage in ('checksum', 'patch', 'test-cadvisor', 'test-cm-policy', 'stage', 'check-plist', 'package'):
        require(r.get(stage) == 'PASS' and (report_path.parent/(stage+'.log')).is_file(), 'missing stage/log: '+stage)
    for label, package, tests in [('test-cadvisor', 'k8s.io/kubernetes/pkg/kubelet/cadvisor', m.CADVISOR_TESTS),
                                   ('test-cm-policy', 'k8s.io/kubernetes/pkg/kubelet/cm', m.POLICY_TESTS)]:
        m.verify_go_tests((report_path.parent/(label+'.log')).read_text(), package, tests)
    package, binary = Path(r['package_path']).resolve(), Path(r['binary_path']).resolve()
    require(package.is_relative_to('/usr/obj') and binary.is_relative_to('/usr/obj'), 'artifacts must be under /usr/obj')
    require(sha(package) == r['package_sha256'] and sha(binary) == r['binary_sha256'], 'artifact hash mismatch')
    payload = subprocess.check_output(['tar', '-xOf', str(package), '/usr/local/bin/kubelet'])
    require(hashlib.sha256(payload).hexdigest() == r['binary_sha256'], 'archive payload mismatch')
    manifest = json.loads(subprocess.check_output(['tar', '-xOf', str(package), '+COMPACT_MANIFEST']))
    require(manifest['name'] == 'kubelet' and manifest['origin'] == 'sysutils/kubelet' and manifest['prefix'] == '/usr/local', 'wrong package identity')
    require(manifest['version'].endswith('_7'), 'archive is not revision7')
    rc = subprocess.check_output(['tar', '-xOf', str(package), '/usr/local/etc/rc.d/kubelet'])
    # Only the verified binary is copied. No archive extraction/package scripts
    # run on the worker, and no package database claim is made.
    return {'report_sha256': sha(report_path), 'binary_path': str(binary), 'binary_sha256': r['binary_sha256'],
            'package_sha256': r['package_sha256'], 'version': manifest['version'], 'rc_sha256': hashlib.sha256(rc).hexdigest()}


def validate(c):
    for field in ('hostuuid', 'hostname', 'node', 'node_uid'):
        require(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.-]*', c[field]), 'invalid '+field)
    for field in ('current_binary_sha256', 'crio_binary_sha256', 'kubectl_sha256'):
        require(re.fullmatch(r'[0-9a-f]{64}', c[field]), 'invalid '+field)
    require(re.fullmatch(r'/[A-Za-z0-9_./-]+', c['kubectl_path']) and '..' not in c['kubectl_path'].split('/'), 'absolute pinned control-plane kubectl path required')
    require(c['current_binary_version'].startswith('Kubernetes ') and '\n' not in c['current_binary_version'], 'explicit installed binary version required')
    require(c['child_command'].startswith('/usr/local/bin/kubelet ') and '\n' not in c['child_command'], 'exact existing kubelet argv required')
    require('--config=/var/db/kubelet/config.yaml' in c['child_command'].split(), 'maintained kubelet config path required')
    for endpoint in ('worker', 'control_plane'):
        ep = c[endpoint]
        require(1024 <= ep['port'] <= 65535, 'lab forwarded SSH port required')
        for field in ('key', 'known_hosts'):
            require(Path(ep[field]).resolve().is_relative_to('/usr/obj'), 'strict lab SSH files required')
    require(c['node'] == c['hostname'], 'this worker workflow requires the actual hostname as node name')
    require(c['worker']['port'] != c['control_plane']['port'], 'distinct lab VMs required')
    require(c['control_plane']['user'] == 'tester', 'existing lab control-plane account required')
    require(re.fullmatch(r'[0-9a-f]{32}', c['control_plane']['machine_id']), 'control-plane machine identity required')
    require(c['topology_mode'] in ('unavailable', 'counts'), 'explicit topology expectation required')
    require(c['expected_counts']['machine_cpu_cores'] == 2, 'two-vCPU qualification only')
    require(set(c['expected_counts']) == {'machine_cpu_cores', 'machine_cpu_physical_cores', 'machine_cpu_sockets'}, 'exact count expectations required')
    require(all(type(v) is int and 0 <= v <= 2 for v in c['expected_counts'].values()), 'invalid expected counts')
    require((c['expected_counts']['machine_cpu_sockets'] == 0) == (c['topology_mode'] == 'unavailable'), 'socket expectation must distinguish unavailable topology')


def none_config(document):
    c = document['kubeletconfig']
    for name, accepted in {'cpuManagerPolicy': ('', 'none'), 'memoryManagerPolicy': ('', 'None'),
                           'topologyManagerPolicy': ('', 'none'), 'topologyManagerScope': ('', 'container')}.items():
        require(c.get(name, '') in accepted, 'unsupported active '+name)
    for name in ('cpuManagerPolicyOptions', 'topologyManagerPolicyOptions', 'reservedMemory', 'reservedSystemCPUs'):
        require(not c.get(name), 'unsupported active '+name)
    return c


def ready_node(node, c, require_ready=True):
    require(node['metadata']['uid'] == c['node_uid'] and node['metadata']['name'] == c['node'], 'node identity changed')
    require(node['status']['nodeInfo']['operatingSystem'] == 'freebsd', 'expected actual FreeBSD node')
    require(node['status']['nodeInfo']['machineID'] == c['hostname'], 'node machine identity differs from worker hostname')
    ready = any(x['type'] == 'Ready' and x['status'] == 'True' for x in node['status']['conditions'])
    if require_ready:
        require(ready, 'node not Ready')
    return ready


def lease_advanced(current, baseline):
    values = [datetime.datetime.fromisoformat(v.replace("Z", "+00:00")) for v in (current,baseline)]
    require(all(v.tzinfo is not None for v in values), "lease renewal timestamp lacks timezone")
    return values[0] > values[1]


def metric_counts(text, expected):
    found = {name: [] for name in expected}
    for line in text.splitlines():
        if line.startswith('#'):
            continue
        for name in expected:
            match = re.fullmatch(re.escape(name)+r'(?:\{[^\n]*\})?\s+([0-9.eE+-]+)(?:\s+[0-9]+)?', line)
            if match:
                found[name].append(float(match[1]))
    for name, value in expected.items():
        require(found[name] == [float(value)], 'missing/duplicate/unexpected metric '+name)
    return {name: values[0] for name, values in found.items()}


def worker_guard(c):
    q = shlex.quote
    return '\n'.join(['test -f /tests/5bsd-cloud-disposable',
                      'test "$(sysctl -n kern.hostuuid)" = '+q(c['hostuuid']),
                      'test "$(hostname)" = '+q(c['hostname']),
                      'test "$(sysctl -n hw.ncpu)" = 2',
                      'test "$(sysctl -n kern.mac_capability_isolation.enforce)" = 1'])


def updater_template(path):
    require(sha(path) == EXPECTED_UPDATER_SHA256, 'maintained updater changed; review integration before deployment')
    tree = ast.parse(path.read_text())
    assignments = [n for n in tree.body if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'apply_script' for t in n.targets)]
    require(len(assignments) == 1, 'maintained updater template changed')
    strings = [n.value for n in ast.walk(assignments[0].value) if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.startswith('#!/bin/sh\n')]
    require(len(strings) == 1, 'maintained updater shell template unavailable')
    return strings[0]


def transaction(c, proof, remote, base):
    """Extend the maintained updater transaction; do not replace its algorithm."""
    require(hashlib.sha256(base.encode()).hexdigest() == EXPECTED_TRANSACTION_SHA256, 'transaction template drift; review transformations before deployment')
    q = shlex.quote
    prelude = r'''
umask 077
PATH=/sbin:/bin:/usr/sbin:/usr/bin:/usr/local/sbin:/usr/local/bin
export PATH
__GUARD__
d=__DIR__
expected=__ARGV__
test "$(sha256 -q "$d/new.binary")" = __NEW_SHA__
test "$(sha256 -q /usr/local/bin/kubelet)" = __OLD_SHA__
test "$(/usr/local/bin/kubelet --version)" = __OLD_VERSION__
test "$(sha256 -q /usr/local/etc/rc.d/kubelet)" = __RC_SHA__
test "$(sha256 -q /usr/local/bin/crio)" = __CRIO_SHA__
test ! -L /usr/local/bin/kubelet
test ! -e /usr/local/bin/kubelet.candidate
test ! -e /usr/local/bin/kubelet.rollback
owned_process() {
 child=$(cat /var/run/kubelet.pid) || return 1
 supervisor=$(cat /var/run/kubelet.supervisor.pid) || return 1
 case "$child:$supervisor" in *[!0-9:]*|:*|*:) return 1;; esac
 test "$(ps -p "$child" -o command=)" = "$expected" || return 1
 test "$(pgrep -x kubelet)" = "$child" || return 1
 test "$(ps -p "$supervisor" -o comm=)" = daemon || return 1
 test "$(ps -p "$child" -o ppid= | tr -d ' ')" = "$supervisor" || return 1
}
capture_supervisor() {
 supervisor=$(cat /var/run/kubelet.supervisor.pid) || return 1
 case "$supervisor" in ''|*[!0-9]*) return 1;; esac
 test "$(ps -p "$supervisor" -o comm=)" = daemon || return 1
 ps -p "$supervisor" -o lstart= -o command= > "$d/supervisor.owned" || return 1
}
check_supervisor() {
 supervisor=$(cat /var/run/kubelet.supervisor.pid) || return 1
 case "$supervisor" in ''|*[!0-9]*) return 1;; esac
 ps -p "$supervisor" -o lstart= -o command= > "$d/supervisor.now" || return 1
 cmp -s "$d/supervisor.owned" "$d/supervisor.now" || return 1
}
config_hashes() {
 for f in /etc/rc.conf /etc/rc.conf.local /etc/rc.conf.d/kubelet /usr/local/etc/rc.conf.d/kubelet /usr/local/etc/rc.d/kubelet /var/db/kubelet/config.yaml /var/db/kubelet/kubeadm-flags.env /usr/local/etc/kubernetes/kubelet.conf /usr/local/etc/kubernetes/bootstrap-kubelet.conf /usr/local/etc/crio/crio.conf /etc/pf.conf; do
  if test -f "$f"; then sha256 "$f" || return 1; else echo "ABSENT $f"; fi
 done
 for dir in /var/db/kubelet/pki /var/lib/kubelet/pki /usr/local/etc/kubernetes/pki; do
  if test -d "$dir"; then
   find "$dir" -type f > "$d/cert-files" || return 1
   while IFS= read -r f; do sha256 "$f" || return 1; done < "$d/cert-files" > "$d/cert-hashes.unsorted" || return 1
   sort "$d/cert-hashes.unsorted" || return 1
  else echo "ABSENT $dir"; fi
 done
}
preserve() {
 config_hashes > "$d/config.after" || return 1
 cmp -s "$d/config.before" "$d/config.after" || return 1
 test "$(sha256 -q /usr/local/bin/crio)" = __CRIO_SHA__ || return 1
 test "$(pgrep -x crio)" = "$crio_pid" || return 1
 ps -p "$crio_pid" -o lstart= -o command= > "$d/crio.after" || return 1
 cmp -s "$d/crio.before" "$d/crio.after" || return 1
 pfctl -sr > "$d/pf.after" || return 1
 cmp -s "$d/pf.before" "$d/pf.after" || return 1
}
owned_process
capture_supervisor
crio_pid=$(pgrep -x crio)
case "$crio_pid" in ''|*[!0-9]*) exit 1;; esac
config_hashes > "$d/config.before"
ps -p "$crio_pid" -o lstart= -o command= > "$d/crio.before"
pfctl -sr > "$d/pf.before"
mkdir /var/run/5bsd-kubelet-deploy.lock
trap 'rmdir /var/run/5bsd-kubelet-deploy.lock' EXIT
'''
    pending = r'''
n=0
until owned_process; do n=$((n+1)); test "$n" -lt 60; sleep 2; done
test "$(sha256 -q /usr/local/bin/kubelet)" = __NEW_SHA__
preserve
echo CANDIDATE_PROCESS_STARTED
n=0
while test ! -f "$d/approved"; do
 test ! -f "$d/rejected"
 n=$((n+1)); test "$n" -lt 300
 sleep 2
done
owned_process
preserve
test "$(sha256 -q /usr/local/bin/kubelet)" = __NEW_SHA__
'''
    require(base.count('trap - EXIT HUP INT TERM\necho STARTED') == 1, 'updater success boundary changed')
    require(base.count('rollback() {') == 1 and base.count('service kubelet stop\ninstall') == 1, 'updater lifecycle changed')
    script = base.replace('set -eu\n', 'set -eu\n'+prelude, 1)
    script = script.replace('BACKUP', q(remote+'/old.binary')).replace('TERMINAL', q(remote+'/status'))
    script = script.replace('/tmp/kubelet-staged', remote+'/new.binary')
    # Existing updater owns backup/stop/replace/start/rollback. Add guards and a
    # controller approval phase before its normal trap removal/success point.
    script = script.replace('rollback() {\n trap - EXIT HUP INT TERM', '''rollback() {
 trap - EXIT HUP INT TERM
 trap 'rmdir /var/run/5bsd-kubelet-deploy.lock 2>/dev/null || true' EXIT
 # Changed rc/runtime identity makes automatic service actions unsafe.
 if ! preserve; then echo ROLLBACK_PRESERVATION_FAILED > "$terminal"; exit 1; fi''')
    script = script.replace('service kubelet start\nservice kubelet onestatus', 'service kubelet start\ncapture_supervisor\nservice kubelet onestatus')
    script = script.replace('  if service kubelet onestatus; then', '  if service kubelet onestatus; then\n   check_supervisor || { echo ROLLBACK_SUPERVISOR_CHANGED > "$terminal"; exit 1; }')
    script = script.replace('service kubelet stop\ninstall', '''owned_process
service kubelet stop
set +e
pgrep -x kubelet >/dev/null
remaining=$?
set -e
test "$remaining" = 1
preserve
install''')
    script = script.replace(' cp -p "$backup" /usr/local/bin/kubelet.rollback', '''  set +e
  pgrep -x kubelet >/dev/null
  remaining=$?
  set -e
  test "$remaining" = 1 || { echo ROLLBACK_PROCESS_REMAINS > "$terminal"; exit 1; }
  test "$(sha256 -q "$backup")" = __OLD_SHA__ || exit 1
  cp -p "$backup" /usr/local/bin/kubelet.rollback''')
    script = script.replace(' if service kubelet onestatus || service kubelet start; then', ''' set +e
 pgrep -x kubelet >/dev/null
 remaining=$?
 set -e
 if test "$remaining" = 0; then owned_process || { echo ROLLBACK_UNOWNED_PROCESS > "$terminal"; exit 1; }; else test "$remaining" = 1 || exit 1; fi
 if service kubelet onestatus || service kubelet start; then''')
    script = script.replace('  echo ROLLED_BACK > "$terminal"', '''  n=0
  until owned_process; do n=$((n+1)); test "$n" -lt 60 || { echo ROLLBACK_PROCESS_UNCONFIRMED > "$terminal"; exit 1; }; sleep 2; done
  test "$(sha256 -q /usr/local/bin/kubelet)" = __OLD_SHA__ || exit 1
  preserve || exit 1
  echo ROLLED_BACK > "$terminal"
  echo ROLLBACK_PROCESS_RESTORED''')
    script = script.replace('trap - EXIT HUP INT TERM\necho STARTED', pending+'\ntrap - EXIT HUP INT TERM\nrmdir /var/run/5bsd-kubelet-deploy.lock\necho INSTALLED_READY_COUNTS_VERIFIED')
    for key, value in {'GUARD': worker_guard(c), 'DIR': q(remote), 'ARGV': q(c['child_command']),
                       'NEW_SHA': proof['binary_sha256'], 'OLD_SHA': c['current_binary_sha256'],
                       'OLD_VERSION': q(c['current_binary_version']), 'RC_SHA': proof['rc_sha256'],
                       'CRIO_SHA': c['crio_binary_sha256']}.items():
        script = script.replace('__'+key+'__', value)
    return script+'\ncat "$terminal"\n'


def ssh(c, endpoint):
    ep = c[endpoint]
    return ['ssh', '-T', '-i', ep['key'], '-o', 'IdentitiesOnly=yes', '-o', 'BatchMode=yes',
            '-o', 'StrictHostKeyChecking=yes', '-o', 'UserKnownHostsFile='+ep['known_hosts'],
            '-o', 'ConnectTimeout=30', '-p', str(ep['port']),
            ('root' if endpoint == 'worker' else 'tester')+'@127.0.0.1']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('ports', 'work', 'config', 'build-report'):
        parser.add_argument('--'+name, type=Path, required=True)
    parser.add_argument('--execute', action='store_true')
    a = parser.parse_args()
    require(not a.work.exists() and all(p.resolve().is_relative_to('/usr/obj') for p in (a.ports,a.work,a.config,a.build_report)), 'new lab work and inputs under /usr/obj required')
    c = json.loads(a.config.read_text()); validate(c)
    proof = verify(a.build_report, a.ports)
    updater = Path(__file__).with_name('update-kubelet-lab.py')
    updater_hash = sha(updater)
    remote = '/tmp/5bsd-kubelet-deploy-'+uuid.uuid4().hex
    shell = transaction(c, proof, remote, updater_template(updater))
    os.umask(0o077); a.work.mkdir(mode=0o700)
    (a.work/'deploy.sh').write_text(shell)
    (a.work/'deployer.py').write_bytes(Path(__file__).read_bytes())
    (a.work/'updater.py').write_bytes(updater.read_bytes())
    result = {'result':'PREPARED', 'proof':proof, 'updater_sha256':updater_hash, 'guest_directory':remote,
              'package_database_updated':False, 'full_topology_verified':False, 'negative_policy_live_verified':False,
              'scope':'exact payload/process; same-UID Ready observed plus fresh Lease; unchanged none config; machine counts only', 'commands':[]}
    def save(): (a.work/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    save()
    if not a.execute:
        print(json.dumps(result,indent=2)); return 0
    process = None
    def run(endpoint, command, label, data=None, timeout=60):
        argv=ssh(c,endpoint)+['sh -c '+shlex.quote(command)]
        result['commands'].append({'endpoint':endpoint,'command':command});save()
        r=subprocess.run(argv,input=data,capture_output=True,timeout=timeout)
        (a.work/(label+'.stdout')).write_bytes(r.stdout);(a.work/(label+'.stderr')).write_bytes(r.stderr)
        require(r.returncode==0,label+' failed')
        return r.stdout.decode()
    def api(args,label):
        cmd=['sudo','-n',c['kubectl_path'],'--kubeconfig=/etc/kubernetes/admin.conf','--request-timeout=30s',*args]
        return run('control_plane',shlex.join(cmd),label)
    def snapshot(label, require_ready=True):
        node=json.loads(api(['get','node',c['node'],'-o','json'],label+'-node'));is_ready=ready_node(node,c,require_ready)
        lease=json.loads(api(['get','lease',c['node'],'-n','kube-node-lease','-o','json'],label+'-lease'))
        require(lease['spec']['holderIdentity']==c['node'],'lease holder differs')
        require(any(o.get('uid')==c['node_uid'] and o.get('kind')=='Node' for o in lease['metadata'].get('ownerReferences',[])), 'lease owner differs')
        return lease['spec']['renewTime'],is_ready
    try:
        result['result']='RUNNING';save()
        guard='test -f /etc/5bsd-cloud-disposable && test "$(cat /etc/machine-id)" = '+shlex.quote(c['control_plane']['machine_id'])+' && test "$(sha256sum '+shlex.quote(c['kubectl_path'])+' | cut -d " " -f1)" = '+shlex.quote(c['kubectl_sha256'])
        run('control_plane',guard,'cp-identity')
        snapshot('before')
        path='/api/v1/nodes/'+c['node']+'/proxy/'
        before_config=none_config(json.loads(api(['get','--raw',path+'configz'],'config-before')))
        require(sha(updater)==updater_hash and verify(a.build_report,a.ports)==proof,'qualification inputs changed')
        run('worker','set -eu\n'+worker_guard(c)+'\numask 077\nmkdir '+shlex.quote(remote),'prepare')
        with Path(proof['binary_path']).open('rb') as stream:
            argv=ssh(c,'worker')+['sh -c '+shlex.quote('umask 077; cat > '+shlex.quote(remote+'/new.binary'))]
            subprocess.run(argv,stdin=stream,check=True,timeout=300)
        log=(a.work/'transaction.log').open('wb')
        script=(a.work/'deploy.sh').open('rb')
        process=subprocess.Popen(ssh(c,'worker')+['sh -s'],stdin=script,stdout=log,stderr=subprocess.STDOUT)
        deadline=time.monotonic()+180
        while 'CANDIDATE_PROCESS_STARTED' not in (a.work/'transaction.log').read_text().splitlines():
            require(process.poll() is None,'transaction ended before candidate start')
            require(time.monotonic()<deadline,'candidate start observation deadline')
            time.sleep(2)
        baseline,_=snapshot('after-start',require_ready=False)
        deadline=time.monotonic()+240;attempt=0
        while True:
            require(process.poll() is None,'candidate transaction ended during API checks')
            attempt+=1
            renewed,is_ready=snapshot('ready-'+str(attempt),require_ready=False)
            if is_ready and lease_advanced(renewed,baseline):
                break
            require(time.monotonic()<deadline,'fresh lease renewal deadline')
            time.sleep(3)
        after_config=none_config(json.loads(api(['get','--raw',path+'configz'],'config-after')))
        require(after_config==before_config,'kubelet config changed')
        result['machine_counts']=metric_counts(api(['get','--raw',path+'metrics/cadvisor'],'machine-metrics'),c['expected_counts'])
        run('worker','set -eu\n'+worker_guard(c)+'\ntest ! -e '+shlex.quote(remote+'/rejected')+'\nprintf approved > '+shlex.quote(remote+'/approved'),'approve')
        require(process.wait(timeout=180)==0,'transaction commit failed')
        script.close();log.close()
        require('INSTALLED_READY_COUNTS_VERIFIED' in (a.work/'transaction.log').read_text().splitlines(),'missing commit evidence')
        result.update(result='INSTALLED_READY_COUNTS_VERIFIED',fresh_lease_verified=True,none_config_unchanged=True)
    except Exception as error:
        result.update(result='FAIL_INSPECT_BEFORE_RETRY',error=type(error).__name__+': '+str(error),rollback='unconfirmed; inspect guest terminal and transaction.log')
        save()  # Persist failure before potentially lengthy rollback observation.
        if process is not None and process.poll() is None:
            try:
                run('worker','test -d '+shlex.quote(remote)+' && printf rejected > '+shlex.quote(remote+'/rejected'),'reject')
            except Exception as reject_error:
                result['reject_error']=str(reject_error)
            try:
                process.wait(timeout=720)
            except subprocess.TimeoutExpired:
                result['transaction_observation']='still unconfirmed; do not restart or kill based on observation timeout'
        if (a.work/'transaction.log').exists() and 'ROLLBACK_PROCESS_RESTORED' in (a.work/'transaction.log').read_text().splitlines():
            result['rollback']='old binary/process restored; NodeReady after rollback not verified'
    save();print(json.dumps(result,indent=2))
    return int(result['result']!='INSTALLED_READY_COUNTS_VERIFIED')


if __name__=='__main__':
    raise SystemExit(main())
