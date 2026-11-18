#!/usr/bin/env python3.12
"""Check Linux proc visibility and compatibility mount cleanup in a marked worker."""
import argparse, hashlib, json, re, shlex, subprocess, uuid
from pathlib import Path
p = argparse.ArgumentParser(description=__doc__)
for name in ('work', 'control-plane', 'worker'):
    p.add_argument('--' + name, type=Path, required=True)
p.add_argument('--image', required=True)
p.add_argument('--crio-sha256', required=True)
a = p.parse_args()
w = a.work.resolve()
if w.exists() or not all(x.resolve().is_relative_to('/usr/obj') for x in (w, a.control_plane, a.worker)):
    p.error('new evidence and lab paths under /usr/obj required')
if not re.fullmatch(r'[a-zA-Z0-9./:_-]+@sha256:[0-9a-f]{64}', a.image) or not re.fullmatch('[0-9a-f]{64}', a.crio_sha256):
    p.error('digest-pinned image and exact runtime hash required')
w.mkdir(mode=0o700)
remote = '/tmp/linux-proc-' + uuid.uuid4().hex
ssh = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=45', '-o', 'StrictHostKeyChecking=yes',
       '-o', 'UserKnownHostsFile=' + str(a.worker / 'known_hosts'), '-i', str(a.control_plane / 'id_ed25519'), '-p', '22241', 'root@127.0.0.1']
cri = ['timeout', '-k', '5', '90', 'crictl', '--runtime-endpoint', 'unix:///var/run/crio/crio.sock']
r = {'result': 'RUNNING', 'scope': 'Linux proc self visibility, two outside PID exclusions, mounts and cleanup; not full jail isolation or enforced capability plane', 'image': a.image, 'runner_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
sid = cid = None
stopped = False
sequence = 0

def save():
    (w / 'result.json').write_text(json.dumps(r, indent=2) + '\n')

def run(args, label, data=None):
    global sequence
    sequence += 1
    z = subprocess.run(ssh + [shlex.join(args)], input=data, capture_output=True, text=True, timeout=150)
    stem = f'{sequence:02d}-{label}'
    (w / (stem + '.stdout')).write_text(z.stdout)
    (w / (stem + '.stderr')).write_text(z.stderr)
    if z.returncode:
        raise RuntimeError(f'{label} exit {z.returncode}; inspect {stem}')
    return z.stdout

def put(name, config):
    payload = json.dumps(config) + '\n'
    (w / name).write_text(payload)
    run(['sh', '-c', 'cat > ' + shlex.quote(remote + '/' + name)], 'write-' + name, payload)
    return remote + '/' + name

save()
try:
    run(['test', '-f', '/tests/5bsd-cloud-disposable'], 'marker')
    digest = run(['sha256', '-q', '/usr/local/bin/crio'], 'runtime-hash').strip()
    if digest != a.crio_sha256:
        raise RuntimeError('runtime identity mismatch')
    r['crio_sha256'] = digest
    running = json.loads(run(cri + ['ps', '-o', 'json'], 'existing-containers'))['containers']
    if not running:
        raise RuntimeError('requires an existing sibling workload for the negative visibility control')
    sibling = json.loads(run(cri + ['inspect', running[0]['id']], 'sibling'))['info']['pid']
    outside = [1, int(sibling)]
    r['outside_pids'] = outside
    run(['kill', '-0'] + list(map(str, outside)), 'outside-controls-before')
    run(['mkdir', '-m', '700', remote], 'mkdir')
    run(['service', 'kubelet', 'onestatus'], 'kubelet-before')
    stopped = True
    run(['service', 'kubelet', 'stop'], 'kubelet-stop')
    baseline = {k: set(run(cmd, k + '-before').splitlines()) for k, cmd in [('mounts', ['mount', '-p']), ('jails', ['jls', '-n', 'name'])]}
    pod = put('pod.json', {'metadata': {'name': 'linux-proc-check', 'namespace': 'cri-lab', 'uid': str(uuid.uuid4()), 'attempt': 0}, 'log_directory': remote})
    sid = run(cri + ['runp', pod], 'run-sandbox').strip()
    if not re.fullmatch('[0-9a-f]{64}', sid):
        raise RuntimeError('invalid sandbox ID')
    r['sandbox'] = sid; save()
    container = put('container.json', {'metadata': {'name': 'linux-proc-check', 'attempt': 0}, 'image': {'image': a.image}, 'command': ['sh', '-c', 'while :; do sleep 5; done'], 'log_path': 'container.log'})
    cid = run(cri + ['create', sid, container, pod], 'create-container').strip()
    if not re.fullmatch('[0-9a-f]{64}', cid):
        raise RuntimeError('invalid container ID')
    r['container'] = cid; save()
    run(cri + ['start', cid], 'start')
    info = json.loads(run(cri + ['inspect', cid], 'inspect'))
    root = info['info']['runtimeSpec']['root']['path']
    mounts = run(['mount', '-p'], 'active-mounts')
    for dst, kind in [('/proc', 'linprocfs'), ('/sys', 'linsysfs')]:
        rows = [x.split() for x in mounts.splitlines() if len(x.split()) >= 4 and x.split()[1] == root + dst]
        if len(rows) != 1 or rows[0][2] != kind:
            raise RuntimeError('missing actual compatibility mount: ' + dst)
        if dst == '/sys' and 'ro' not in rows[0][3].split(','):
            raise RuntimeError('sys mount is not readonly')
    command = 'test -r /proc/self/stat && test -r /proc/$$/stat && '
    command += ' && '.join('test ! -e /proc/' + str(pid) + '/stat' for pid in outside)
    command += ' && echo linux-proc-visibility-ok'
    output = run(cri + ['exec', cid, 'sh', '-c', command], 'proc-visibility')
    if 'linux-proc-visibility-ok' not in output:
        raise RuntimeError('missing positive visibility marker')
    run(['kill', '-0'] + list(map(str, outside)), 'outside-controls-after')
    r['visibility'] = 'PASS'
    run(cri + ['stop', '--timeout', '10', cid], 'stop')
    run(cri + ['rm', cid], 'remove'); cid = None
    run(cri + ['stopp', sid], 'stop-sandbox')
    run(cri + ['rmp', sid], 'remove-sandbox'); sid = None
    for kind, cmd in [('mounts', ['mount', '-p']), ('jails', ['jls', '-n', 'name'])]:
        after = set(run(cmd, kind + '-after').splitlines())
        r[kind + '_added'] = sorted(after - baseline[kind])
        r[kind + '_removed'] = sorted(baseline[kind] - after)
        if after != baseline[kind]:
            raise RuntimeError(kind + ' inventory changed')
    r['result'] = 'PASS'
except Exception as e:
    r.update(result='FAIL', error=str(e))
finally:
    if sid:
        try:
            run(cri + ['stopp', sid], 'failure-stop-sandbox')
            run(cri + ['rmp', sid], 'failure-remove-sandbox')
        except Exception as e:
            r['cleanup_error'] = str(e)
    if stopped:
        try:
            run(['service', 'kubelet', 'start'], 'kubelet-start')
            run(['timeout', '-k', '5', '65', 'sh', '-c', 'while ! service kubelet onestatus; do sleep 2; done'], 'kubelet-restored')
            r['kubelet_service_restored'] = True
        except Exception as e:
            r.update(result='FAIL', restoration_error=str(e))
    save()
print(json.dumps(r, indent=2))
raise SystemExit(r['result'] != 'PASS')
