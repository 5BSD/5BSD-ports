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

def successful_job_pod(pods, job_uid, expected_namespace, expected_node):
    """Bind retrieved logs to the successful Pod controlled by the created Job."""
    if not isinstance(job_uid, str) or not job_uid:
        raise RuntimeError('created Job UID missing')
    if (pods.get('apiVersion') != 'v1' or pods.get('kind') != 'PodList' or
            pods.get('metadata', {}).get('continue')):
        raise RuntimeError('incomplete or invalid Job Pod list')
    items = pods.get('items', [])
    if len(items) != 1:
        raise RuntimeError('expected exactly one fresh Job Pod')
    pod = items[0]
    metadata = pod.get('metadata', {})
    owners = metadata.get('ownerReferences', [])
    if (metadata.get('namespace') != expected_namespace or
            not metadata.get('uid') or not metadata.get('name') or
            metadata.get('deletionTimestamp')):
        raise RuntimeError('fresh Job Pod identity or namespace missing')
    controllers = [owner for owner in owners if owner.get('controller') is True]
    if not (len(controllers) == 1 and controllers[0].get('apiVersion') == 'batch/v1' and
            controllers[0].get('kind') == 'Job' and controllers[0].get('uid') == job_uid):
        raise RuntimeError('fresh Job Pod is not controlled by created Job UID')
    if not expected_node or pod.get('spec', {}).get('nodeName') != expected_node:
        raise RuntimeError('fresh Job Pod did not run on expected Linux node')
    if pod.get('status', {}).get('phase') != 'Succeeded':
        raise RuntimeError('fresh Job Pod did not succeed')
    return pod

def linux_node_ready(node, expected_name):
    """Use the kubelet's reported OS as well as the scheduling label."""
    meta, status = node.get('metadata', {}), node.get('status', {})
    conditions = [c for c in status.get('conditions', []) if c.get('type') == 'Ready']
    return (node.get('apiVersion') == 'v1' and node.get('kind') == 'Node' and
            meta.get('name') == expected_name and bool(meta.get('uid')) and
            not meta.get('deletionTimestamp') and
            meta.get('labels', {}).get('kubernetes.io/os') == 'linux' and
            status.get('nodeInfo', {}).get('operatingSystem') == 'linux' and
            len(conditions) == 1 and conditions[0].get('status') == 'True')


def controlled_by(metadata, kind, uid):
    controllers = [r for r in metadata.get('ownerReferences', [])
                   if r.get('controller') is True]
    return (bool(uid) and len(controllers) == 1 and
            controllers[0].get('apiVersion') == 'apps/v1' and
            controllers[0].get('kind') == kind and controllers[0].get('uid') == uid)


def deployment_workload_ready(dep, replicasets, pods, expected_namespace, node_name):
    """Require nonterminating Linux pods owned through this Deployment; revision is not inferred."""
    if (replicasets.get('apiVersion') != 'apps/v1' or
            replicasets.get('kind') != 'ReplicaSetList' or
            replicasets.get('metadata', {}).get('continue') or
            pods.get('apiVersion') != 'v1' or pods.get('kind') != 'PodList' or
            pods.get('metadata', {}).get('continue')):
        return False
    meta, status = dep.get('metadata', {}), dep.get('status', {})
    uid = meta.get('uid')
    generation = meta.get('generation')
    if (not uid or meta.get('namespace') != expected_namespace or
            generation is None or status.get('observedGeneration', 0) < generation or
            dep.get('spec', {}).get('replicas', 1) != 2 or
            status.get('availableReplicas') != 2 or
            status.get('updatedReplicas') != 2):
        return False
    owned_rs = {r.get('metadata', {}).get('uid') for r in replicasets.get('items', [])
                if r.get('metadata', {}).get('namespace') == expected_namespace and
                controlled_by(r.get('metadata', {}), 'Deployment', uid)}
    owned_rs.discard(None)
    owned_rs.discard('')
    items = pods.get('items', [])
    if not owned_rs or len(items) != 2:
        return False
    pod_uids = set()
    for pod in items:
        pm, spec, ps = pod.get('metadata', {}), pod.get('spec', {}), pod.get('status', {})
        puid = pm.get('uid')
        names = [c.get('name') for c in spec.get('containers', [])]
        cs = ps.get('containerStatuses', [])
        ready_conditions = [c for c in ps.get('conditions', []) if c.get('type') == 'Ready']
        if (pm.get('namespace') != expected_namespace or pm.get('deletionTimestamp') or not puid or puid in pod_uids or
                spec.get('nodeName') != node_name or
                not any(controlled_by(pm, 'ReplicaSet', rs) for rs in owned_rs) or
                ps.get('phase') != 'Running' or
                len(ready_conditions) != 1 or ready_conditions[0].get('status') != 'True' or
                not names or None in names or len(set(names)) != len(names) or
                len(cs) != len(names) or
                {c.get('name') for c in cs} != set(names) or
                any(c.get('ready') is not True or not c.get('containerID') or
                    c.get('restartCount') is None for c in cs)):
            return False
        pod_uids.add(puid)
    return True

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
    replicasets = api('GET', '/apis/apps/v1/namespaces/' + namespace + '/replicasets?labelSelector=app%3Dnative-web')
    evidence = {'node': node, 'deployment': dep, 'replicasets': replicasets, 'pods': pods}
    (w / ('snapshot-%03d.json' % snapshot_count)).write_text(json.dumps(evidence, indent=2) + '\n')
    ready = linux_node_ready(node, 'linux-native-worker')
    ready = ready and deployment_workload_ready(dep, replicasets, pods, namespace, 'linux-native-worker')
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
    if json.loads((b / 'native-linux-workloads-r2/result.json').read_text())['result'] != 'PASS':
        raise RuntimeError('baseline Linux workload did not pass')
    audit = json.loads((b / 'native-control-service-packages-r1/package-audit.json').read_text())
    build = json.loads((b / 'native-control-service-packages-r1/result.json').read_text())
    if audit['result'] != 'PASS' or build['result'] != 'PASS':
        raise RuntimeError('native control-plane package checks did not pass')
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
        if tunnel.poll() is not None:
            raise RuntimeError('API tunnel exited before readiness')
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
                if current['metadata']['uid'] != row['job_uid']:
                    raise RuntimeError('fresh workload Job identity changed')
                (w / (name + '-job.json')).write_text(json.dumps(current, indent=2) + '\n')
                status = current.get('status', {})
                if job_complete(status):
                    break
                time.sleep(5)
            else:
                raise RuntimeError(name + ': fresh workload deadline')
            pods = api('GET', '/api/v1/namespaces/' + namespace + '/pods?labelSelector=job-name%3D' + job_name)
            pod = successful_job_pod(pods, row['job_uid'], namespace, 'linux-native-worker')
            row['job_pod_uid'] = pod['metadata']['uid']
            save()
            log = api('GET', '/api/v1/namespaces/' + namespace + '/pods/' + pod['metadata']['name'] + '/log', raw=True)
            (w / (name + '-job.log')).write_text(log)
            observed_pod = api('GET', '/api/v1/namespaces/' + namespace + '/pods/' + pod['metadata']['name'])
            observed_pod = successful_job_pod({'apiVersion': 'v1', 'kind': 'PodList', 'items': [observed_pod]}, row['job_uid'], namespace, 'linux-native-worker')
            if observed_pod['metadata']['uid'] != row['job_pod_uid']:
                raise RuntimeError('fresh Job Pod changed while retrieving logs')
            if 'DNS_SERVICE_CONFIGMAP_EMPTYDIR_PROJECTED_TOKEN_PASS' not in log:
                raise RuntimeError('fresh workload success marker missing')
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
