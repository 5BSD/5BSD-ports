#!/usr/bin/env python3.12
"""Deploy verified CNI package binaries to a marked lab worker with rollback.
No package registration, PF configuration, host installation or reboot.
"""
import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import shlex
import subprocess
import tarfile
from cni_package import CNI_NAMES, verified_cni_package

p = argparse.ArgumentParser(description=__doc__)
for name in ('work', 'ports', 'control-plane', 'worker', 'build-report'):
    p.add_argument('--'+name, type=Path, required=True)
p.add_argument('--label', required=True)
p.add_argument('--ssh-port', type=int, default=22241, help='worker SSH port forwarded to loopback')
p.add_argument('--ssh-key', type=Path, help='SSH identity; defaults to <control-plane>/id_ed25519')
p.add_argument('--prepare-only', action='store_true')
p.add_argument('--rollback-report', type=Path, help='passing failure-test report for this exact prepared apply script')
a = p.parse_args()
if not a.prepare_only and a.rollback_report is None:
    p.error('deployment requires --rollback-report from test-cni-update-rollback.py')
paths = [a.work, a.ports, a.control_plane, a.worker, a.build_report]
if a.work.exists() or not all(x.resolve().is_relative_to('/usr/obj') for x in paths):
    p.error('new work and inputs under /usr/obj required')
if not re.fullmatch('[a-z0-9-]{1,32}', a.label):
    p.error('short simple label required')
if not 1024 <= a.ssh_port <= 65535:
    p.error('--ssh-port must be an unprivileged TCP port')
w = a.work.resolve()
w.mkdir(mode=0o700)
names = CNI_NAMES
root = '/usr/local/libexec/'
stage = root+'.cni-stage-'+a.label
backup = root+'.cni-before-'+a.label
failed = root+'.cni-failed-'+a.label
identity = a.ssh_key or (a.control_plane/'id_ed25519')
if not identity.is_file() or not (a.worker/'known_hosts').is_file():
    p.error('SSH identity and pinned worker known_hosts file are required')
ssh = ['ssh', '-F', '/dev/null', '-o', 'IdentitiesOnly=yes',
       '-o', 'ForwardAgent=no', '-o', 'ClearAllForwardings=yes',
       '-o', 'GlobalKnownHostsFile=/dev/null',
       '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=30',
       '-o', 'ServerAliveInterval=30', '-o', 'ServerAliveCountMax=3',
       '-o', 'StrictHostKeyChecking=yes', '-o', 'UserKnownHostsFile='+str(a.worker/'known_hosts'),
       '-i', str(identity), '-p', str(a.ssh_port), 'root@127.0.0.1']
r = {'runner_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), 'result': 'RUNNING', 'scope': __doc__, 'backup': backup, 'stage': stage, 'failed_candidate': failed, 'steps': []}
def sha(data):
    return hashlib.sha256(data).hexdigest()
def save():
    (w/'result.json').write_text(json.dumps(r, indent=2)+'\n')
def run(command, timeout=120):
    proc = subprocess.run(ssh+[command], capture_output=True, text=True, timeout=timeout)
    r['steps'].append({'command': command, 'exit': proc.returncode, 'stdout': proc.stdout, 'stderr': proc.stderr})
    save()
    if proc.returncode:
        raise RuntimeError('guest observation failed: '+proc.stderr[-1000:])
    return proc.stdout
try:
    payloads, evidence = verified_cni_package(a.build_report, a.ports/'net/containernetworking-plugins')
    payload = w/'plugins.tar.gz'
    sizes = {}
    with tarfile.open(payload, 'w:gz') as tar:
        for name in names:
            data = payloads[name]
            sizes[name] = len(data)
            info = tarfile.TarInfo(name)
            info.size, info.mode, info.uid, info.gid = len(data), 0o555, 0, 0
            tar.addfile(info, io.BytesIO(data))
    r.update(evidence, payload_sha256=sha(payload.read_bytes()))
    save()
    script = '''set -eu
[ -f /tests/5bsd-cloud-disposable ]
[ ! -e BACKUP ]
changed=0
kubelet_was_running=0
if service kubelet onestatus >/dev/null 2>&1; then kubelet_was_running=1; fi
rollback() {
 code=$?
 trap - EXIT HUP INT TERM
 if [ "$code" != 0 ]; then
  set +e
  if [ "$kubelet_was_running" = 1 ]; then timeout -k 5 60 service kubelet stop; fi
  timeout -k 5 60 service crio stop
  if [ "$changed" = 1 ]; then
   if [ -d /usr/local/libexec/cni ]; then
    [ ! -e FAILED ] && mv /usr/local/libexec/cni FAILED || exit "$code"
   fi
   mv BACKUP /usr/local/libexec/cni || exit "$code"
  fi
  timeout --foreground -k 5 60 service crio start
  if [ "$kubelet_was_running" = 1 ]; then timeout --foreground -k 5 60 service kubelet start; fi
  echo CNI_UPDATE_ABORTED_INSPECT_ROLLBACK
 fi
 exit "$code"
}
trap rollback EXIT
trap 'exit 130' HUP INT TERM
if [ "$kubelet_was_running" = 1 ]; then timeout -k 5 60 service kubelet stop; fi
timeout -k 5 60 service crio stop
mv /usr/local/libexec/cni BACKUP
changed=1
mv STAGE /usr/local/libexec/cni
HASH_CHECKS
timeout --foreground -k 5 60 service crio start
timeout -k 5 120 sh -c 'until timeout -k 2 10 crictl --runtime-endpoint unix:///var/run/crio/crio.sock info >/dev/null 2>&1; do sleep 2; done'
if [ "$kubelet_was_running" = 1 ]; then timeout --foreground -k 5 60 service kubelet start; fi
service crio onestatus
if [ "$kubelet_was_running" = 1 ]; then service kubelet onestatus; fi
echo CNI_APPLY_STARTED
'''
    checks = '\n'.join('test "$(sha256 -q '+root+'cni/'+n+')" = '+evidence['hashes'][n] for n in names)
    script = script.replace('BACKUP', backup).replace('FAILED', failed).replace('STAGE', stage).replace('HASH_CHECKS', checks)
    (w/'apply.sh').write_text(script)
    if a.prepare_only:
        r['result'] = 'PREPARED; no guest contact'
    else:
        if not a.rollback_report.resolve().is_relative_to('/usr/obj'):
            raise RuntimeError('rollback evidence must be under /usr/obj')
        rollback_proof = json.loads(a.rollback_report.read_text())
        expected_cases = {'success', 'success-kubelet-stopped', 'kubelet-stop', 'crio-stop', 'crio-start', 'kubelet-start', 'cri-ready', 'missing-stage', 'corrupt-stage'}
        if rollback_proof.get('result') != 'PASS' or rollback_proof.get('apply_sha256') != sha(script.encode()) or {c['name'] for c in rollback_proof.get('cases', []) if c['result'] == 'PASS'} != expected_cases:
            raise RuntimeError('rollback proof does not cover this exact apply script')
        r['rollback_report_sha256'] = sha(a.rollback_report.read_bytes())
        run('test -f /tests/5bsd-cloud-disposable && test -d '+root+'cni && test ! -L '+root+'cni && test ! -e '+stage+' && test ! -e '+backup+' && test ! -e '+failed+' && service crio onestatus')
        actual = run(shlex.join(['find', root+'cni', '-mindepth', '1', '-maxdepth', '1', '-type', 'f', '-exec', 'basename', '{}', ';'])).splitlines()
        entries = run('find '+root+'cni -mindepth 1 -maxdepth 1 -print').splitlines()
        if set(actual) != set(names) or len(entries) != len(names):
            raise RuntimeError('unexpected installed plugin entries; refusing directory replacement')
        fields = run('df -Pk '+root).splitlines()[1].split()
        total, available = int(fields[1])*1024, int(fields[3])*1024
        needed = sum(sizes.values())
        reserve = max(256*1024*1024, needed)
        r['disk_preflight'] = {'available': available, 'deployment': needed, 'reserve': reserve}
        if available-needed < reserve:
            raise RuntimeError('insufficient headroom; no guest binaries/services changed')
        r['old_hashes'] = run('sha256 -r '+' '.join(root+'cni/'+n for n in names))
        r['pf_before'] = run("pfctl -a 'cni-rdr/*' -sr")
        run('mkdir -m 0755 '+stage)
        with payload.open('rb') as data:
            proc = subprocess.run(ssh+['tar -xzf - -C '+stage], stdin=data, capture_output=True, timeout=180)
        if proc.returncode:
            raise RuntimeError('transfer failed; staged directory retained')
        for name in names:
            if run('sha256 -q '+stage+'/'+name).strip() != evidence['hashes'][name]:
                raise RuntimeError('guest stage hash mismatch')
            result = json.loads(run('env CNI_COMMAND=VERSION '+stage+'/'+name+' </dev/null'))
            if '0.4.0' not in result.get('supportedVersions', []):
                raise RuntimeError('staged plugin cannot support lab CNI config')
        with (w/'apply.stdout').open('w') as out, (w/'apply.stderr').open('w') as err:
            proc = subprocess.run(ssh+['sh -s'], input=script, stdout=out, stderr=err, text=True, timeout=420)
        if proc.returncode or 'CNI_APPLY_STARTED' not in (w/'apply.stdout').read_text():
            raise RuntimeError('apply failed; inspect retained directories and service state')
        r['installed_hashes'] = run('sha256 -r '+' '.join(root+'cni/'+n for n in names))
        installed = {Path(line.split()[1]).name: line.split()[0] for line in r['installed_hashes'].splitlines()}
        if installed != evidence['hashes']:
            raise RuntimeError('installed CNI hashes do not match package')
        r['pf_after'] = run("pfctl -a 'cni-rdr/*' -sr")
        if sorted(r['pf_before'].splitlines()) != sorted(r['pf_after'].splitlines()):
            raise RuntimeError('PF redirects changed; inspect service reconciliation')
        r['result'] = 'DEPLOYED; exact-artifact networking qualification required'
except Exception as error:
    r.update(result='FAIL', error=str(error))
    if isinstance(error, subprocess.TimeoutExpired):
        r['failure_kind'] = 'OBSERVATION_TIMEOUT; reconcile guest before retrying'
save()
print(json.dumps(r, indent=2))
raise SystemExit(r['result'] == 'FAIL')
