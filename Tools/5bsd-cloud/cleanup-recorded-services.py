#!/usr/bin/env python3.12
"""Delete only lab Service UIDs recorded in successful fixture creations."""
import argparse
import json
import re
import shlex
import subprocess
import uuid
from pathlib import Path


def recorded_services(lines):
    services = {}
    for line in lines:
        event = json.loads(line)
        if event.get('exit') != 0 or 'create' not in event.get('args', []):
            continue
        obj = json.loads(event['stdout'])
        if obj.get('kind') != 'Service':
            continue
        meta = obj['metadata']
        name, uid = meta['name'], meta['uid']
        if meta['namespace'] != 'pf-worker-test' or not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', name):
            raise ValueError('unexpected fixture namespace or service name')
        if str(uuid.UUID(uid)) != uid:
            raise ValueError('invalid service UID')
        if name in services and services[name] != uid:
            raise ValueError('multiple UIDs recorded for service '+name)
        services[name] = uid
    if not services:
        raise ValueError('no successfully created Services recorded')
    return services


def delete_options(uid):
    return {'apiVersion': 'v1', 'kind': 'DeleteOptions', 'preconditions': {'uid': uid}}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--work', type=Path, required=True)
    p.add_argument('--evidence', type=Path, required=True)
    p.add_argument('--control-plane', type=Path, required=True)
    p.add_argument('--ssh-port', type=int, default=22245)
    p.add_argument('--expected-count', type=int, required=True)
    a = p.parse_args()
    w, evidence, cp = (x.resolve() for x in (a.work, a.evidence, a.control_plane))
    if w.exists() or not all(x.is_relative_to('/usr/obj') for x in (w, evidence, cp)) or not 1 <= a.ssh_port <= 65535:
        p.error('new work directory, lab paths under /usr/obj and valid port required')
    services = recorded_services(evidence.read_text().splitlines())
    if len(services) != a.expected_count:
        p.error('recorded Service count differs from expected count')
    w.mkdir(mode=0o700)
    (w/'runner.py').write_bytes(Path(__file__).read_bytes())
    ssh = ['ssh', '-o', 'ControlMaster=auto', '-o', 'ControlPersist=60', '-o', 'ControlPath='+str(w/'cp.sock'), '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=45', '-o', 'StrictHostKeyChecking=yes', '-o', 'UserKnownHostsFile='+str(cp/'known_hosts'), '-i', str(cp/'id_ed25519'), '-p', str(a.ssh_port), 'tester@127.0.0.1']
    k = ['sudo', 'kubectl', '--kubeconfig=/etc/kubernetes/admin.conf', '--request-timeout=20s']
    def run(args, data=None):
        r = subprocess.run(ssh+[shlex.join(args)], input=data, capture_output=True, text=True, timeout=180)
        with (w/'commands.jsonl').open('a') as f:
            f.write(json.dumps({'args': args, 'input': data, 'exit': r.returncode, 'stdout': r.stdout, 'stderr': r.stderr})+'\n')
        if r.returncode:
            raise RuntimeError('remote operation failed; inspect commands.jsonl')
        return r.stdout
    results = []
    try:
        run(['test', '-f', '/etc/5bsd-cloud-disposable'])
        if run(['hostname']).strip() != 'linux-matching-cp':
            raise ValueError('unexpected control-plane hostname')
        for name, uid in services.items():
            item = {'name': name, 'uid': uid}
            try:
                get = k+['-n', 'pf-worker-test', 'get', 'service', name, '--ignore-not-found', '-o', 'json']
                raw = run(get)
                if not raw.strip():
                    item['result'] = 'ALREADY_ABSENT'
                else:
                    if json.loads(raw)['metadata']['uid'] != uid:
                        raise ValueError('service UID changed; refusing deletion')
                    # The API enforces this UID atomically, including a replacement
                    # that races with the preceding GET.
                    run(k+['delete', '--raw=/api/v1/namespaces/pf-worker-test/services/'+name, '-f', '-'], json.dumps(delete_options(uid)))
                    if run(get).strip():
                        raise ValueError('service still present after delete')
                    item['result'] = 'DELETED'
            except Exception as e:
                item.update(result='FAIL', error=repr(e))
            results.append(item)
            (w/'result.json').write_text(json.dumps(results, indent=2)+'\n')
    finally:
        subprocess.run(ssh[:-1]+['-O', 'exit', ssh[-1]], capture_output=True, timeout=15)
    print(json.dumps(results, indent=2))
    return int(any(x['result'] == 'FAIL' for x in results))


if __name__ == '__main__':
    raise SystemExit(main())
