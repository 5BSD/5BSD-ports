#!/usr/bin/env python3.12
"""Exercise unsupported sandbox profile rejection in a marked disposable worker."""
import argparse, json, re, shlex, subprocess, uuid
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__)
for name in ('work', 'control-plane', 'worker'):
    p.add_argument('--' + name, type=Path, required=True)
p.add_argument('--prefix', required=True)
p.add_argument('--crio-sha256', required=True)
a = p.parse_args()
w = a.work.resolve()
if w.exists() or not all(x.resolve().is_relative_to('/usr/obj') for x in (w, a.control_plane, a.worker)):
    p.error('new evidence directory and lab paths under /usr/obj required')
if not re.fullmatch('[a-z][a-z0-9-]{0,30}', a.prefix) or not re.fullmatch('[0-9a-f]{64}', a.crio_sha256):
    p.error('short fixture prefix and exact CRI-O SHA256 required')
w.mkdir(mode=0o700)
ssh = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=45', '-o', 'StrictHostKeyChecking=yes',
       '-o', 'UserKnownHostsFile=' + str(a.worker / 'known_hosts'), '-i', str(a.control_plane / 'id_ed25519'),
       '-p', '22241', 'root@127.0.0.1']
cri = ['timeout', '-k', '5', '45', 'crictl', '--runtime-endpoint', 'unix:///var/run/crio/crio.sock']
remote = '/tmp/5bsd-cri-profiles-' + a.prefix
report = {'result': 'RUNNING', 'scope': 'direct CRI RunPodSandbox rejection of seccomp/AppArmor RuntimeDefault/Localhost, privileged and unprivileged; no CreateContainer or enforcement qualification', 'cases': []}

def save():
    (w / 'result.json').write_text(json.dumps(report, indent=2) + '\n')

def run(args, data=None, check=True):
    z = subprocess.run(ssh + [shlex.join(args)], input=data, capture_output=True, text=True, timeout=120)
    if check and z.returncode:
        raise RuntimeError(z.stderr[-2000:])
    return z

def pods():
    return json.loads(run(cri + ['pods', '-o', 'json']).stdout).get('items', [])

save()
try:
    run(['test', '-f', '/tests/5bsd-cloud-disposable'])
    digest = run(['sha256', '-q', '/usr/local/bin/crio']).stdout.strip()
    report['installed_crio_sha256'] = digest
    if digest != a.crio_sha256:
        raise RuntimeError('installed CRI-O identity mismatch')
    before = pods()
    if any(x.get('metadata', {}).get('name', '').startswith(a.prefix + '-') for x in before):
        raise RuntimeError('fixture prefix already present; inspect before resuming')
    run(['mkdir', '-m', '700', remote])
    for field, label in (('seccomp', 'seccomp'), ('apparmor', 'AppArmor')):
        for kind, value in (('default', 0), ('localhost', 2)):
            for privileged in (False, True):
                name = a.prefix + '-' + field + '-' + kind + ('-priv' if privileged else '-plain')
                uid = str(uuid.uuid4())
                profile = {'profile_type': value}
                if value == 2:
                    profile['localhost_ref'] = 'test-profile'
                config = {'metadata': {'name': name, 'namespace': 'cloud-test', 'uid': uid, 'attempt': 0},
                          'log_directory': remote, 'linux': {'security_context': {field: profile, 'privileged': privileged}}}
                case = {'name': name, 'uid': uid, 'config': config, 'result': 'RUNNING'}
                report['cases'].append(case)
                save()
                path = remote + '/' + name + '.json'
                payload = json.dumps(config) + '\n'
                (w / (name + '.json')).write_text(payload)
                run(['sh', '-c', 'umask 077; cat > ' + shlex.quote(path)], payload)
                z = run(cri + ['runp', path], check=False)
                (w / (name + '.stdout')).write_text(z.stdout)
                (w / (name + '.stderr')).write_text(z.stderr)
                case['exit_code'] = z.returncode
                if z.returncode in (124, 137, 255):
                    case.update(result='INCONCLUSIVE', failure_kind='COMMAND_OR_TRANSPORT_FAILURE')
                    raise RuntimeError('bounded CRI observation failed; inspect logs before retrying: ' + name)
                expected = label + ' profile is not supported by the FreeBSD runtime'
                case['expected_error'] = expected
                if z.returncode == 0:
                    sid = z.stdout.strip()
                    case['unexpected_sandbox_id'] = sid
                    if re.fullmatch('[0-9a-f]{64}', sid):
                        run(cri + ['stopp', sid])
                        run(cri + ['rmp', sid])
                        case['unexpected_sandbox_removed'] = True
                    raise RuntimeError('unsupported profile unexpectedly accepted: ' + name)
                if expected not in z.stderr:
                    raise RuntimeError('request did not reach expected profile rejection: ' + name)
                case['result'] = 'PASS'
                save()
    after = pods()
    (w / 'pods-after.json').write_text(json.dumps(after, indent=2) + '\n')
    owned = {c['uid'] for c in report['cases']}
    if any(x.get('metadata', {}).get('uid') in owned for x in after):
        raise RuntimeError('rejected request left a CRI sandbox record')
    report['no_owned_sandbox_records'] = True
    run(['rm', '-f'] + [remote + '/' + c['name'] + '.json' for c in report['cases']])
    run(['rmdir', remote])
    report['result'] = 'PASS'
except Exception as e:
    report.update(result='FAIL', error=str(e))
    if isinstance(e, subprocess.TimeoutExpired):
        report['failure_kind'] = 'OBSERVATION_TIMEOUT; remote operation state must be inspected before retrying'
finally:
    save()
print(json.dumps({'result': report['result'], 'error': report.get('error'), 'cases': len(report['cases']), 'scope': report['scope']}, indent=2))
raise SystemExit(report['result'] != 'PASS')
