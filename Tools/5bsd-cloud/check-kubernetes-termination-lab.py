#!/usr/bin/env python3.12
"""Verify default Kubernetes termination-message capture for native/Linux workloads."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shlex
import subprocess
import time
import uuid

p = argparse.ArgumentParser(description=__doc__)
for name in ['work', 'control-plane', 'worker']:
    p.add_argument('--'+name, type=Path, required=True)
for name in ['native-image', 'linux-image']:
    p.add_argument('--'+name, required=True)
a = p.parse_args()
work = a.work.resolve()
if work.exists() or not all(x.resolve().is_relative_to('/usr/obj') for x in [work, a.control_plane, a.worker]):
    p.error('use a new work directory and lab paths under /usr/obj')
for image in [a.native_image, a.linux_image]:
    if not re.fullmatch(r'[a-zA-Z0-9./:_-]+@sha256:[0-9a-f]{64}', image):
        p.error('immutable image references required')
work.mkdir(mode=0o700)
(work/'runner.py').write_bytes(Path(__file__).read_bytes())
run_id = uuid.uuid4().hex[:10]
prefix = 'term-'+run_id
record = dict(result='RUNNING', scope='default termination messages, exit status, non-root and read-only root; not full conformance',
              run_id=run_id, cases=[], cleanup=[])
owned = {}
sequence = 0
kubectl = ['sudo', 'timeout', '-k', '5', '90', 'kubectl',
           '--kubeconfig=/etc/kubernetes/admin.conf', '--request-timeout=60s', '-n', 'cloud-test']

def save():
    (work/'result.json').write_text(json.dumps(record, indent=2)+'\n')

def run(target, argv, data=None, check=True):
    global sequence
    sequence += 1
    root, port, user = (a.control_plane, '22240', 'tester') if target=='cp' else (a.worker, '22241', 'root')
    ssh = ['ssh', '-o', 'ControlMaster=auto', '-o', 'ControlPersist=600',
           '-o', 'ControlPath='+str(work/(target+'.sock')), '-o', 'BatchMode=yes',
           '-o', 'ConnectTimeout=45', '-o', 'StrictHostKeyChecking=yes',
           '-o', 'UserKnownHostsFile='+str(root/'known_hosts'),
           '-i', str(a.control_plane/'id_ed25519'), '-p', port, user+'@127.0.0.1']
    try:
        result = subprocess.run(ssh+[shlex.join(argv)], input=data, text=True,
                                capture_output=True, timeout=150)
    except subprocess.TimeoutExpired as error:
        def decoded(value):
            return value.decode(errors='replace') if isinstance(value, bytes) else value or ''
        result = subprocess.CompletedProcess(ssh, 124, decoded(error.stdout),
            decoded(error.stderr)+'\nOBSERVATION_TIMEOUT: SSH command exceeded 150 seconds\n')
    (work/f'{sequence:03d}.stdout').write_text(result.stdout)
    (work/f'{sequence:03d}.stderr').write_text(result.stderr)
    if check and result.returncode:
        raise RuntimeError(f'command {sequence} exit {result.returncode}: '+result.stderr[-1000:])
    return result

def api(argv, data=None):
    # Retry only idempotent reads, retaining every failed observation. Creates
    # and UID-conditioned deletes are reconciled by cleanup, never replayed.
    transient = ('TLS handshake timeout', 'context deadline exceeded', 'i/o timeout',
                 'connection refused', 'connection reset by peer', 'unexpected EOF',
                 'OBSERVATION_TIMEOUT:')
    attempts = 3 if argv[0] in ('get', 'version') else 1
    for attempt in range(attempts):
        result = run('cp', kubectl+argv, data, check=False)
        if result.returncode==0:
            return result.stdout
        if attempt+1==attempts or not any(x in result.stderr for x in transient):
            raise RuntimeError(f'command {sequence} exit {result.returncode}: '+result.stderr[-1000:])
        record.setdefault('api_read_retries', []).append(dict(sequence=sequence,
            argv=argv, exit=result.returncode, error=result.stderr[-1000:], time=time.time()))
        save()
        time.sleep(2)

def nodes():
    items = json.loads(api(['get', 'nodes', '-o', 'json']))['items']
    states = {x['metadata']['name']: {c['type']:c['status'] for c in x['status']['conditions']} for x in items}
    if len(states)<2 or any(x.get('Ready')!='True' or x.get('DiskPressure')!='False' for x in states.values()):
        raise RuntimeError('nodes are not Ready/free of DiskPressure')
    return states

def delete_owned(name):
    text = api(['get', 'pod', name, '--ignore-not-found', '-o', 'json'])
    if not text.strip():
        owned.pop(name)
        record['cleanup'].append(dict(name=name, absent=True))
        save()
        return
    current = json.loads(text)
    metadata = current['metadata']
    expected = owned[name]
    if metadata.get('labels', {}).get('5bsd.io/lab-run')!=run_id or \
            current['spec']['containers'][0]['image']!=expected['image'] or \
            expected.get('uid') and metadata['uid']!=expected['uid']:
        raise RuntimeError('refusing cleanup after ownership/identity change: '+name)
    # A UID precondition prevents deleting a replacement between GET and DELETE.
    options = dict(apiVersion='v1', kind='DeleteOptions', preconditions=dict(uid=metadata['uid']))
    api(['delete', '--raw', '/api/v1/namespaces/cloud-test/pods/'+name, '-f', '-'], json.dumps(options))
    deadline = time.monotonic()+120
    while api(['get', 'pod', name, '--ignore-not-found', '-o', 'name']).strip():
        if time.monotonic()>deadline:
            raise RuntimeError('owned pod deletion not observed: '+name)
        time.sleep(2)
    owned.pop(name)
    record['cleanup'].append(dict(name=name, uid=metadata['uid'], deleted=True))
    save()

save()
try:
    run('cp', ['test', '-f', '/etc/5bsd-cloud-disposable'])
    run('worker', ['test', '-f', '/tests/5bsd-cloud-disposable'])
    record['nodes_before'] = nodes()
    record['versions'] = json.loads(api(['version', '-o', 'json']))
    record['runtime_hashes'] = run('worker', ['sha256', '-r', '/usr/local/bin/crio',
        '/usr/local/bin/kubelet', '/usr/local/bin/ocijail', '/usr/local/bin/conmon']).stdout
    save()
    for kind, image in [('native', a.native_image), ('linux', a.linux_image)]:
        for readonly in [False, True]:
            for uid in [0, 1000]:
                for code in [0, 43]:
                    name = f'{prefix}-{kind}-{int(readonly)}-{uid}-{code}'
                    message = name+' termination message'
                    container = dict(name='writer', image=image, imagePullPolicy='IfNotPresent',
                        command=['/bin/sh', '-c', 'set -eu; printf "%s" "$1" > /dev/termination-log; exit "$2"',
                                 'sh', message, str(code)],
                        securityContext=dict(runAsUser=uid, runAsGroup=uid, runAsNonRoot=uid!=0,
                                             readOnlyRootFilesystem=readonly, allowPrivilegeEscalation=False),
                        resources=dict(requests=dict(cpu='10m', memory='8Mi'), limits=dict(memory='64Mi')))
                    pod = dict(apiVersion='v1', kind='Pod', metadata=dict(name=name, namespace='cloud-test',
                        labels={'5bsd.io/lab-run':run_id}), spec=dict(
                        nodeSelector={'kubernetes.io/os':'freebsd'},
                        tolerations=[dict(key='5bsd.io/os', operator='Equal', value='freebsd', effect='NoSchedule')],
                        restartPolicy='Never', containers=[container]))
                    (work/(name+'-manifest.json')).write_text(json.dumps(pod, indent=2)+'\n')
                    owned[name] = dict(image=image)
                    created = json.loads(api(['create', '-f', '-', '-o', 'json'], json.dumps(pod)))
                    owned[name]['uid'] = created['metadata']['uid']
                    case = dict(name=name, uid=created['metadata']['uid'], kind=kind, image=image,
                                readonly_root=readonly, run_as_uid=uid, expected_exit=code, expected_message=message)
                    record['cases'].append(case)
                    save()
                    deadline = time.monotonic()+360
                    while True:
                        current = json.loads(api(['get', 'pod', name, '-o', 'json']))
                        if current['metadata']['uid']!=case['uid']:
                            raise RuntimeError('pod identity changed')
                        statuses = current.get('status', {}).get('containerStatuses', [])
                        if statuses and 'terminated' in statuses[0].get('state', {}):
                            case['observed_phase'] = current['status'].get('phase')
                            save()
                            if current['status'].get('phase') in ('Succeeded', 'Failed'):
                                break
                        if time.monotonic()>deadline:
                            raise RuntimeError('termination not observed before deadline: '+name)
                        time.sleep(2)
                    (work/(name+'-terminal.json')).write_text(json.dumps(current, indent=2)+'\n')
                    actual = statuses[0]
                    terminated = actual['state']['terminated']
                    defaulted = current['spec']['containers'][0]
                    if defaulted['terminationMessagePath']!='/dev/termination-log' or defaulted['terminationMessagePolicy']!='File':
                        raise RuntimeError('unexpected termination-message defaults')
                    if current['spec']['nodeName']!='5bsd-worker' or actual['imageID']!=image or actual['restartCount']!=0:
                        raise RuntimeError('unexpected node, image or restart')
                    if terminated.get('exitCode')!=code or terminated.get('message')!=message or \
                            terminated.get('reason')!=('Completed' if code==0 else 'Error'):
                        raise RuntimeError('termination status/message mismatch: '+json.dumps(terminated))
                    if current['status']['phase']!=('Succeeded' if code==0 else 'Failed'):
                        raise RuntimeError('pod phase differs from process exit')
                    case.update(result='PASS', container_id=actual['containerID'], termination=terminated,
                                terminal_sha256=hashlib.sha256((work/(name+'-terminal.json')).read_bytes()).hexdigest())
                    save()
                    delete_owned(name)
    record['result'] = 'PASS'
except Exception as error:
    record.update(result='FAIL', error=str(error))
finally:
    for name in list(owned):
        try:
            delete_owned(name)
        except Exception as error:
            record['result'] = 'FAIL'
            record['cleanup'].append(dict(name=name, error=str(error)))
    if record['cases']:
        try:
            record['nodes_after'] = nodes()
            remaining = json.loads(api(['get', 'pods', '-l', '5bsd.io/lab-run='+run_id, '-o', 'json']))['items']
            if remaining:
                raise RuntimeError('owned API pods remain')
            # API deletion precedes periodic container/sandbox garbage collection.
            # Observe up to three nominal one-minute GC cycles; never force-remove.
            deadline = time.monotonic()+180
            record['cri_cleanup_observations'] = []
            while True:
                cri = json.loads(run('worker', ['crictl', '--runtime-endpoint', 'unix:///var/run/crio/crio.sock',
                    'pods', '--name', prefix, '-o', 'json']).stdout)
                record['cri_cleanup_observations'].append(dict(time=time.time(), items=cri.get('items', [])))
                (work/'cri-after.json').write_text(json.dumps(cri, indent=2)+'\n')
                save()
                if not cri.get('items'):
                    break
                if time.monotonic()>deadline:
                    raise RuntimeError('owned CRI sandboxes remain after GC observation deadline')
                time.sleep(5)
            record['owned_api_and_cri_pods_absent'] = True
        except Exception as error:
            record.update(result='FAIL', cleanup_error=str(error))
    for target, port, user in [('cp','22240','tester'), ('worker','22241','root')]:
        try:
            subprocess.run(['ssh', '-o', 'ControlPath='+str(work/(target+'.sock')), '-p', port,
                            '-O', 'exit', user+'@127.0.0.1'], capture_output=True, timeout=15)
        except subprocess.TimeoutExpired:
            record.setdefault('ssh_close_timeouts', []).append(target)
    save()
print(json.dumps(record, indent=2))
raise SystemExit(record['result']!='PASS')
