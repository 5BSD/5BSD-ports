#!/usr/bin/env python3.12
"""Capture CRI exec timeout process state before container cleanup in a marked worker."""
import argparse, hashlib, json, re, shlex, subprocess, uuid
from pathlib import Path
p = argparse.ArgumentParser(description=__doc__)
for name in ('work', 'control-plane', 'worker'):
    p.add_argument('--' + name, type=Path, required=True)
p.add_argument('--image', required=True)
p.add_argument('--crio-sha256', required=True)
p.add_argument('--conmon-sha256', required=True)
p.add_argument('--fork-child', action='store_true', help='time out a shell waiting for a forked sleep child')
p.add_argument('--attempts', type=int, default=1)
a = p.parse_args()
if not 1 <= a.attempts <= 20:
    p.error('attempts must be between 1 and 20')
w = a.work.resolve()
if w.exists() or not all(x.resolve().is_relative_to('/usr/obj') for x in (w, a.control_plane, a.worker)):
    p.error('new evidence and lab paths under /usr/obj required')
if not re.fullmatch(r'[a-zA-Z0-9./:_-]+@sha256:[0-9a-f]{64}', a.image) or not re.fullmatch('[0-9a-f]{64}', a.crio_sha256):
    p.error('digest-pinned image and exact runtime hash required')
if not re.fullmatch('[0-9a-f]{64}', a.conmon_sha256):
    p.error('exact conmon SHA256 required')
w.mkdir(mode=0o700)
remote = '/tmp/exec-timeout-' + uuid.uuid4().hex
ssh = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=45', '-o', 'StrictHostKeyChecking=yes',
       '-o', 'UserKnownHostsFile=' + str(a.worker / 'known_hosts'), '-i', str(a.control_plane / 'id_ed25519'), '-p', '22241', 'root@127.0.0.1']
cri = ['timeout', '-k', '5', '90', 'crictl', '--runtime-endpoint', 'unix:///var/run/crio/crio.sock']
r = {'result': 'RUNNING', 'scope': 'diagnostic native/Linux exec timeout, process state and cleanup; not full CRI qualification', 'image': a.image, 'fork_child': a.fork_child, 'runner_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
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
    pod = put('pod.json', {'metadata': {'name': 'exec-timeout-check', 'namespace': 'cri-lab', 'uid': str(uuid.uuid4()), 'attempt': 0}, 'log_directory': remote})
    sid = run(cri + ['runp', pod], 'run-sandbox').strip()
    if not re.fullmatch('[0-9a-f]{64}', sid):
        raise RuntimeError('invalid sandbox ID')
    r['sandbox'] = sid; save()
    container = put('container.json', {'metadata': {'name': 'exec-timeout-check', 'attempt': 0}, 'image': {'image': a.image}, 'command': ['top'], 'log_path': 'container.log'})
    cid = run(cri + ['create', sid, container, pod], 'create-container').strip()
    if not re.fullmatch('[0-9a-f]{64}', cid):
        raise RuntimeError('invalid container ID')
    r['container'] = cid; save()
    run(cri + ['start', cid], 'start')
    info = json.loads(run(cri + ['inspect', cid], 'inspect'))
    r['main_pid'] = info['info']['pid']
    r['jid'] = int(run(['ps', '-p', str(r['main_pid']), '-o', 'jid='], 'main-jid').strip())
    r['requested_attempts'] = a.attempts
    r['attempts'] = []
    for attempt in range(a.attempts):
        exec_args = ['sh', '-c', 'sleep 4321 & echo $! > /tmp/timeout-child.pid; wait'] if a.fork_child else ['sleep', '4321']
        command = shlex.join(cri + ['exec', '--sync', '--timeout', '1', cid] + exec_args)
        script = command + ' > ' + shlex.quote(remote + '/timeout.stdout') + ' 2> ' + shlex.quote(remote + '/timeout.stderr')
        script += '\ncode=$?\necho "TIMEOUT_EXIT=$code"\nps -axo pid,ppid,jid,stat,comm'
        immediate = run(['sh', '-c', script], 'timeout-and-immediate-processes')
        r['timeout_exit'] = int(immediate.splitlines()[0].split('=')[1])
        r['immediate_jail_processes'] = [line for line in immediate.splitlines()[2:] if len(line.split()) >= 5 and line.split()[2] == str(r['jid'])]
        run(['cat', remote + '/timeout.stdout'], 'timeout-stdout')
        timeout_error = run(['cat', remote + '/timeout.stderr'], 'timeout-stderr')
        r['timeout_message_observed'] = 'command timed out' in timeout_error
        r['pgrep_output'] = run(cri + ['exec', '--sync', cid, 'sh', '-c', 'pgrep sleep || true'], 'pgrep-after-timeout').strip()
        later = run(['ps', '-axo', 'pid,ppid,jid,stat,comm'], 'processes-after-pgrep')
        r['later_jail_processes'] = [line for line in later.splitlines()[1:] if len(line.split()) >= 5 and line.split()[2] == str(r['jid'])]
        if a.fork_child:
            r['forked_pid'] = int(run(cri + ['exec', '--sync', cid, 'cat', '/tmp/timeout-child.pid'], 'forked-child-pid').strip())
        r['only_main_process_remains'] = all(len(r[key]) == 1 and int(r[key][0].split()[0]) == r['main_pid'] and 'Z' not in r[key][0].split()[3] for key in ('immediate_jail_processes', 'later_jail_processes'))
        r['timeout_cleanup_passed'] = r['only_main_process_remains'] and r['timeout_message_observed'] and r['timeout_exit'] not in (0, 124, 137, 255) and not r['pgrep_output']
        r['attempts'].append({key: r[key] for key in ('timeout_exit', 'immediate_jail_processes', 'later_jail_processes', 'timeout_message_observed', 'pgrep_output', 'only_main_process_remains', 'timeout_cleanup_passed')})
        if a.fork_child:
            r['attempts'][-1]['forked_pid'] = r['forked_pid']
        save()
        if not r['timeout_cleanup_passed']:
            break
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
    r['result'] = 'PASS' if len(r['attempts']) == a.attempts and all(x['timeout_cleanup_passed'] for x in r['attempts']) else 'FAIL'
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
