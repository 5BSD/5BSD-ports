#!/usr/bin/env python3.12
"""Capture raw CRI partial records and client reconstruction in a marked worker."""
import argparse, hashlib, json, re, shlex, subprocess, uuid
from pathlib import Path
p = argparse.ArgumentParser(description=__doc__)
for name in ('work', 'control-plane', 'worker'):
    p.add_argument('--' + name, type=Path, required=True)
p.add_argument('--image', required=True)
p.add_argument('--crio-sha256', required=True)
p.add_argument('--conmon-sha256', required=True)
a = p.parse_args()
w = a.work.resolve()
if w.exists() or not all(x.resolve().is_relative_to('/usr/obj') for x in (w, a.control_plane, a.worker)):
    p.error('new evidence and lab paths under /usr/obj required')
if not re.fullmatch(r'[a-zA-Z0-9./:_-]+@sha256:[0-9a-f]{64}', a.image) or not re.fullmatch('[0-9a-f]{64}', a.crio_sha256):
    p.error('digest-pinned image and exact runtime hash required')
if not re.fullmatch('[0-9a-f]{64}', a.conmon_sha256):
    p.error('exact conmon SHA256 required')
w.mkdir(mode=0o700)
remote = '/tmp/cri-log-records-' + uuid.uuid4().hex
ssh = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=45', '-o', 'StrictHostKeyChecking=yes',
       '-o', 'UserKnownHostsFile=' + str(a.worker / 'known_hosts'), '-i', str(a.control_plane / 'id_ed25519'), '-p', '22241', 'root@127.0.0.1']
cri = ['timeout', '-k', '5', '90', 'crictl', '--runtime-endpoint', 'unix:///var/run/crio/crio.sock']
r = {'result': 'RUNNING', 'scope': 'raw log records and CRI client reconstruction; not upstream suite qualification', 'image': a.image, 'runner_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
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
    r['conmon_sha256'] = run(['sha256', '-q', '/usr/local/bin/conmon'], 'conmon-hash').strip()
    if r['conmon_sha256'] != a.conmon_sha256:
        raise RuntimeError('conmon identity mismatch')
    run(['mkdir', '-m', '700', remote], 'mkdir')
    run(['service', 'kubelet', 'onestatus'], 'kubelet-before')
    stopped = True
    run(['service', 'kubelet', 'stop'], 'kubelet-stop')
    baseline = {k: set(run(cmd, k + '-before').splitlines()) for k, cmd in [('mounts', ['mount', '-p']), ('jails', ['jls', '-n', 'name'])]}
    pod = put('pod.json', {'metadata': {'name': 'cri-log-record-check', 'namespace': 'cri-lab', 'uid': str(uuid.uuid4()), 'attempt': 0}, 'log_directory': remote})
    sid = run(cri + ['runp', pod], 'run-sandbox').strip()
    if not re.fullmatch('[0-9a-f]{64}', sid):
        raise RuntimeError('invalid sandbox ID')
    r['sandbox'] = sid; save()
    r['cases'] = []
    for name, command, readonly, expected, expected_exit in [
        ('fragmented', ['sh', '-c', 'printf alpha >&2; sleep 1; printf beta >&2; sleep 1; printf "\\n" >&2'], False, 'alphabeta\n', 0),
        ('readonly', ['touch', 'test.go'], True, 'touch: test.go: Read-only file system\n', 1),
        ('writable', ['touch', 'test.go'], False, '', 0),
    ]:
        container = put(name + '.json', {'metadata': {'name': 'log-' + name, 'attempt': 0}, 'image': {'image': a.image}, 'command': command, 'log_path': name + '.log', 'linux': {'security_context': {'readonly_rootfs': readonly}}})
        cid = run(cri + ['create', sid, container, pod], name + '-create').strip()
        if not re.fullmatch('[0-9a-f]{64}', cid):
            raise RuntimeError('invalid container ID')
        r['container'] = cid; save()
        run(cri + ['start', cid], name + '-start')
        import time
        deadline = time.monotonic() + 120
        while True:
            status = json.loads(run(cri + ['inspect', cid], name + '-inspect'))['status']
            if status['state'] == 'CONTAINER_EXITED': break
            if time.monotonic() >= deadline: raise RuntimeError('container exit deadline')
            time.sleep(2)
        raw = run(['cat', remote + '/' + name + '.log'], name + '-raw-log')
        client = run(cri + ['logs', cid], name + '-client-log')
        # crictl preserves stderr separately; join only after keeping original files.
        client_stderr = (w / (f'{sequence:02d}-' + name + '-client-log.stderr')).read_text()
        records = []
        assembled = {'stdout': '', 'stderr': ''}
        for line in raw.splitlines():
            stamp, stream, tag, payload = line.split(' ', 3)
            if stream not in assembled or tag not in ('P', 'F'):
                raise RuntimeError('unexpected CRI record')
            records.append({'timestamp': stamp, 'stream': stream, 'tag': tag, 'payload': payload})
            assembled[stream] += payload + ('\n' if tag == 'F' else '')
        case = {'name': name, 'records': records, 'assembled': assembled, 'exit_code': status['exitCode'], 'expected_exit': expected_exit, 'client_stdout': client, 'client_stderr': client_stderr, 'expected_stderr': expected}
        case['passed'] = assembled['stderr'] == expected and not assembled['stdout'] and status['exitCode'] == expected_exit and client + client_stderr == expected
        if name == 'fragmented': case['passed'] = case['passed'] and any(x['tag'] == 'P' for x in records)
        r['cases'].append(case); save()
        run(cri + ['rm', cid], name + '-remove'); cid = None
    run(cri + ['stopp', sid], 'stop-sandbox')
    run(cri + ['rmp', sid], 'remove-sandbox'); sid = None
    for kind, cmd in [('mounts', ['mount', '-p']), ('jails', ['jls', '-n', 'name'])]:
        after = set(run(cmd, kind + '-after').splitlines())
        r[kind + '_added'] = sorted(after - baseline[kind])
        r[kind + '_removed'] = sorted(baseline[kind] - after)
        if after != baseline[kind]:
            raise RuntimeError(kind + ' inventory changed')
    r['result'] = 'PASS' if len(r['cases']) == 3 and all(x['passed'] for x in r['cases']) else 'FAIL'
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
