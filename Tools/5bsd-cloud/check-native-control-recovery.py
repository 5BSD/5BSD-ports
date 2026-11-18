#!/usr/bin/env python3.12
"""Exercise native rc service recovery in the owned two-VM Kubernetes lab."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import ssl
import subprocess
import time
import urllib.error
import urllib.request
import yaml

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--lab', type=Path, required=True)
p.add_argument('--work', type=Path, required=True)
a = p.parse_args()
b, w = a.lab.resolve(), a.work.resolve()
if w.exists() or not all(x.is_relative_to('/usr/obj') for x in (b, w)):
    p.error('existing lab and new work directory under /usr/obj required')
os.umask(0o077)
w.mkdir()
(w / 'runner.py').write_bytes(Path(__file__).read_bytes())
namespace = 'native-linux-proof-r1'
namespace_uid = '8b38d527-15a3-4885-bed1-4a2a550631c3'
services = ['kube_controller_manager', 'kube_scheduler', 'kube_apiserver', 'etcd36']
result = {'result': 'RUNNING', 'scope': 'Sequential packaged native service stop/start, persistent object identity and fresh Linux workload reconciliation; not reboot, HA or full conformance', 'steps': [], 'ssh_connect_timeout_seconds': 120, 'remote_timeout_seconds': 300, 'runner_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}

def save():
    (w / 'result.json').write_text(json.dumps(result, indent=2) + '\n')

opts = ['-o', 'BatchMode=yes', '-o', 'ConnectTimeout=120', '-o', 'StrictHostKeyChecking=yes', '-o', 'UserKnownHostsFile=' + str(b / 'native-control-plane-vm-r1/known_hosts'), '-i', str(b / 'linux-control-plane/id_ed25519')]
ssh = ['ssh', *opts, '-p', '22242', 'root@127.0.0.1']

def remote(label, script, timeout=300):
    (w / (label + '.sh')).write_text(script)
    with (w / (label + '.stdout')).open('w') as out, (w / (label + '.stderr')).open('w') as err:
        z = subprocess.run(ssh + ['sh -s'], input=script, text=True, stdout=out, stderr=err, timeout=timeout)
    if z.returncode:
        raise RuntimeError(label + ' exited ' + str(z.returncode))
    return (w / (label + '.stdout')).read_text()

config = yaml.safe_load((b / 'native-cluster-pki-r1/kubeconfig/super-admin.conf').read_text())
user = config['users'][0]['user']
ca = base64.b64decode(config['clusters'][0]['cluster']['certificate-authority-data']).decode()
cert, key = w / 'client.crt', w / 'client.key'
cert.write_bytes(base64.b64decode(user['client-certificate-data']))
key.write_bytes(base64.b64decode(user['client-key-data']))
context = ssl.create_default_context(cadata=ca)
context.load_cert_chain(cert, key)
cert.unlink()
key.unlink()

def api(method, path, body=None, raw=False):
    req = urllib.request.Request('https://127.0.0.1:26443' + path, data=None if body is None else json.dumps(body).encode(), method=method, headers={'Content-Type': 'application/json'})
    started = time.monotonic()
    observation = {'method': method, 'path': path}
    try:
        with urllib.request.urlopen(req, context=context, timeout=15) as response:
            value = response.read().decode() if raw else json.load(response)
            observation['status'] = response.status
            return value
    except urllib.error.HTTPError as e:
        observation['status'] = e.code
        observation['error'] = type(e).__name__ + ': ' + str(e)
        try:
            # Only this fixed health endpoint is safe to retain as a response body.
            if method == 'GET' and path == '/readyz?verbose':
                observation['readiness_body'] = e.read(16384).decode(errors='replace')
        except Exception as read_error:
            observation['readiness_body_error'] = type(read_error).__name__ + ': ' + str(read_error)
        finally:
            e.close()
        raise
    except Exception as e:
        observation['error'] = type(e).__name__ + ': ' + str(e)
        raise
    finally:
        observation['elapsed_seconds'] = round(time.monotonic() - started, 3)
        # Record operation identity and timing, never credentials or request bodies.
        # In particular, a timed-out POST must not be retried blindly.
        with (w / 'api-requests.jsonl').open('a') as evidence:
            evidence.write(json.dumps(observation) + '\n')

def wait_ready(label):
    observations = []
    deadline = time.monotonic() + 240
    while time.monotonic() < deadline:
        try:
            body = api('GET', '/readyz?verbose', raw=True)
            (w / (label + '-readyz.txt')).write_text(body)
            return observations
        except Exception as e:
            observations.append(str(e))
            time.sleep(3)
    raise RuntimeError(label + ': API readiness deadline: ' + observations[-1])

def job_complete(status):
    """A successful Pod count cannot override terminal Job failure."""
    conditions = {c['type'] for c in status.get('conditions', []) if c.get('status') == 'True'}
    if conditions & {'Failed', 'FailureTarget'} or status.get('failed', 0):
        raise RuntimeError('fresh workload Job failed: ' + json.dumps(status))
    return 'Complete' in conditions and status.get('succeeded') == 1

snapshot_count = 0

def snapshot():
    global snapshot_count
    snapshot_count += 1
    ns = api('GET', '/api/v1/namespaces/' + namespace)
    if ns['metadata']['uid'] != namespace_uid:
        raise RuntimeError('owned namespace UID changed')
    node = api('GET', '/api/v1/nodes/linux-native-worker')
    dep = api('GET', '/apis/apps/v1/namespaces/' + namespace + '/deployments/native-web')
    pods = api('GET', '/api/v1/namespaces/' + namespace + '/pods?labelSelector=app%3Dnative-web')
    evidence = {'node': node, 'deployment': dep, 'pods': pods}
    (w / ('snapshot-%03d.json' % snapshot_count)).write_text(json.dumps(evidence, indent=2) + '\n')
    ready = any(c['type'] == 'Ready' and c['status'] == 'True' for c in node['status']['conditions'])
    ready = ready and dep.get('status', {}).get('availableReplicas') == 2 and len(pods['items']) == 2
    for pod in pods['items']:
        ready = ready and any(c['type'] == 'Ready' and c['status'] == 'True' for c in pod['status'].get('conditions', []))
    identities = {'namespace_uid': ns['metadata']['uid'], 'node_uid': node['metadata']['uid'], 'deployment_uid': dep['metadata']['uid'], 'pod_uids': sorted(x['metadata']['uid'] for x in pods['items']), 'containers': sorted((x['metadata']['uid'], c['name'], c.get('containerID'), c.get('restartCount')) for x in pods['items'] for c in x['status'].get('containerStatuses', []))}
    return ready, identities

def wait_cluster(label, baseline=None):
    deadline = time.monotonic() + 240
    attempts = []
    while time.monotonic() < deadline:
        ready, identities = snapshot()
        if baseline is not None and identities != baseline:
            raise RuntimeError(label + ': node/workload/container identity or restart count changed')
        attempts.append({'snapshot': snapshot_count, 'ready': ready})
        (w / (label + '-cluster-readiness.json')).write_text(json.dumps(attempts, indent=2) + '\n')
        if ready:
            return identities
        time.sleep(5)
    raise RuntimeError(label + ': node/workload recovery deadline')

save()
tunnel = None
try:
    assert json.loads((b / 'native-linux-workloads-r2/result.json').read_text())['result'] == 'PASS'
    audit = json.loads((b / 'native-control-service-packages-r1/package-audit.json').read_text())
    build = json.loads((b / 'native-control-service-packages-r1/result.json').read_text())
    assert audit['result'] == build['result'] == 'PASS'
    guard = 'set -eu\ntest -f /tests/5bsd-cloud-disposable\ntest "$(hostname)" = 5bsd-native-control-plane\n'
    preflight = guard + 'command -v pwait >/dev/null\nsleep 2 &\nprobe_pid=$!\nprobe_exit=$(pwait -v "$probe_pid")\ncase "$probe_exit" in\n  "$probe_pid: exited with status 0.") ;;\n  *) echo "missing expected pwait exit notification: $probe_exit" >&2; exit 1 ;;\nesac\nwait "$probe_pid"\n'
    for origin, row in build['ports'].items():
        for name, digest in row['binaries_after'].items():
            preflight += 'test "$(sha256 -q /usr/local/bin/' + name + ')" = ' + digest + '\n'
        for name, digest in audit['ports'][origin]['services_sha256'].items():
            preflight += 'test "$(sha256 -q /usr/local/etc/rc.d/' + name + ')" = ' + digest + '\n'
    for name in services:
        preflight += '/usr/sbin/service ' + name + ' status\n'
    remote('preflight', preflight)
    with (w / 'tunnel.stderr').open('w') as err:
        tunnel = subprocess.Popen(['ssh', '-N', '-o', 'ExitOnForwardFailure=yes', *opts, '-p', '22242', '-L', '127.0.0.1:26443:127.0.0.1:6443', 'root@127.0.0.1'], stdout=subprocess.DEVNULL, stderr=err)
        time.sleep(2)
        assert tunnel.poll() is None
        result['initial_ready_attempts'] = wait_ready('initial')
        baseline = wait_cluster('initial')
        result['baseline'] = baseline
        save()
        for name in services:
            row = {'service': name, 'result': 'RUNNING', 'phase': 'stop'}
            result['steps'].append(row)
            save()
            script = guard + 'name=' + name + '\nsupervisor=$(cat /var/run/${name}.supervisor.pid)\nchild=$(cat /var/run/${name}.pid)\n/usr/sbin/service "$name" stop\nsleep 12\nif kill -0 "$supervisor" 2>/dev/null; then echo supervisor-still-running >&2; exit 1; fi\nif kill -0 "$child" 2>/dev/null; then echo child-still-running >&2; exit 1; fi\nif /usr/sbin/service "$name" status; then echo service-still-running >&2; exit 1; fi\nprintf "STOPPED %s %s\\n" "$supervisor" "$child"\n'
            stopped = remote(name + '-stop', script)
            line = next(x for x in stopped.splitlines() if x.startswith('STOPPED '))
            old_supervisor, old_child = line.split()[1:]
            row['old_supervisor'], row['old_child'] = old_supervisor, old_child
            row['stop_without_respawn'] = True
            row['phase'] = 'start'
            save()
            script = guard + 'name=' + name + '\n/usr/sbin/service "$name" start\nsleep 3\n/usr/sbin/service "$name" status\nsupervisor=$(cat /var/run/${name}.supervisor.pid)\nchild=$(cat /var/run/${name}.pid)\ntest "$supervisor" != ' + old_supervisor + '\ntest "$child" != ' + old_child + '\nprintf "STARTED %s %s\\n" "$supervisor" "$child"\n'
            started = remote(name + '-start', script)
            row['new_processes'] = next(x for x in started.splitlines() if x.startswith('STARTED ')).split()[1:]
            row['phase'] = 'API readiness'
            save()
            row['ready_attempts'] = wait_ready(name)
            row['phase'] = 'cluster recovery'
            save()
            wait_cluster(name + '-after-start', baseline)
            row['phase'] = 'fresh workload'
            save()
            job = json.loads((b / 'native-linux-workloads-r2/submitted-job.json').read_text())
            job_name = 'recovery-' + name.replace('_', '-') + '-' + hashlib.sha256(str(w).encode()).hexdigest()[:8]
            job['metadata']['name'] = job_name
            job_path = '/apis/batch/v1/namespaces/' + namespace + '/jobs'
            created = api('POST', job_path, job)
            row['job_uid'] = created['metadata']['uid']
            save()
            deadline = time.monotonic() + 330
            while time.monotonic() < deadline:
                current = api('GET', job_path + '/' + job_name)
                assert current['metadata']['uid'] == row['job_uid']
                (w / (name + '-job.json')).write_text(json.dumps(current, indent=2) + '\n')
                status = current.get('status', {})
                if job_complete(status):
                    break
                time.sleep(5)
            else:
                raise RuntimeError(name + ': fresh workload deadline')
            pods = api('GET', '/api/v1/namespaces/' + namespace + '/pods?labelSelector=job-name%3D' + job_name)
            assert len(pods['items']) == 1
            log = api('GET', '/api/v1/namespaces/' + namespace + '/pods/' + pods['items'][0]['metadata']['name'] + '/log', raw=True)
            (w / (name + '-job.log')).write_text(log)
            assert 'DNS_SERVICE_CONFIGMAP_EMPTYDIR_PROJECTED_TOKEN_PASS' in log
            wait_cluster(name + '-after-job', baseline)
            row['result'] = 'PASS'
            row['phase'] = 'complete'
            save()
        result['result'] = 'PASS'
except Exception as e:
    if result['steps'] and result['steps'][-1]['result'] == 'RUNNING':
        result['steps'][-1]['result'] = 'FAIL'
    result.update(result='FAIL', error=type(e).__name__ + ': ' + str(e), recovery_note='Inspect guest process state before retrying any interrupted service action; no blind automatic restart was attempted.')
finally:
    if tunnel is not None:
        tunnel.terminate()
        try:
            tunnel.wait(timeout=15)
        except subprocess.TimeoutExpired:
            tunnel.kill()
            tunnel.wait()
    save()
print(json.dumps(result, indent=2))
raise SystemExit(result['result'] != 'PASS')
