#!/usr/bin/env python3.12
"""Observe API/controller/lease stability before lab tests; not acceptance evidence."""
import argparse
import datetime
import json
import shlex
import subprocess
import tempfile
import time
from pathlib import Path


def assess(sample, previous=None):
    """Reject stale leadership, unready controllers and changes between samples."""
    if sample['api_ready'].strip() != 'ok':
        raise ValueError('API is not ready')
    pod, lease = sample['pod'], sample['lease']
    if pod['status'].get('phase') != 'Running' or not any(
        c['type'] == 'Ready' and c['status'] == 'True'
        for c in pod['status'].get('conditions', [])
    ):
        raise ValueError('controller pod is not Ready')
    containers = pod['status'].get('containerStatuses', [])
    if not containers or not all(c.get('ready') for c in containers):
        raise ValueError('controller containers are not ready')
    spec = lease['spec']
    if not spec.get('holderIdentity'):
        raise ValueError('controller lease has no holder')
    renewed = datetime.datetime.fromisoformat(spec['renewTime'].replace('Z', '+00:00')).timestamp()
    age = sample['guest_time'] - renewed
    if not 0 <= age < spec['leaseDurationSeconds']:
        raise ValueError('controller lease is stale or in the future')
    current = {
        'pod_uid': pod['metadata']['uid'],
        'restarts': {c['name']: c['restartCount'] for c in containers},
        'holder': spec['holderIdentity'],
        'renewed': renewed,
        'lease_age_seconds': age,
    }
    if previous is not None:
        for key in ('pod_uid', 'restarts', 'holder'):
            if current[key] != previous[key]:
                raise ValueError('controller changed between samples: '+key)
        if renewed <= previous['renewed']:
            raise ValueError('controller lease renewal did not advance')
    return current


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--work', type=Path, required=True)
    p.add_argument('--control-plane', type=Path, required=True)
    p.add_argument('--ssh-port', type=int, default=22245)
    a = p.parse_args()
    w, cp = a.work.resolve(), a.control_plane.resolve()
    if w.exists() or not all(x.is_relative_to('/usr/obj') for x in (w, cp)):
        p.error('new work and control-plane directories under /usr/obj required')
    if not 1 <= a.ssh_port <= 65535:
        p.error('valid SSH port required')
    w.mkdir(mode=0o700)
    (w/'runner.py').write_bytes(Path(__file__).read_bytes())
    # UNIX socket paths are limited independently of evidence-directory paths.
    control = tempfile.TemporaryDirectory(prefix='5bsd-cp-', dir='/tmp')
    ssh = ['ssh', '-o', 'ControlMaster=auto', '-o', 'ControlPersist=60', '-o', 'ControlPath='+str(Path(control.name)/'cp.sock'), '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=45', '-o', 'StrictHostKeyChecking=yes', '-o', 'UserKnownHostsFile='+str(cp/'known_hosts'), '-i', str(cp/'id_ed25519'), '-p', str(a.ssh_port), 'tester@127.0.0.1']
    guest = '''import json,subprocess,time
from pathlib import Path
assert Path('/etc/5bsd-cloud-disposable').is_file()
assert subprocess.check_output(['hostname'],text=True).strip()=='linux-matching-cp'
k=['sudo','kubectl','--kubeconfig=/etc/kubernetes/admin.conf','--request-timeout=20s']
def run(args):
 return subprocess.check_output(k+args,text=True,timeout=30)
r={'api_ready':run(['get','--raw=/readyz']),
   'pod':json.loads(run(['-n','kube-system','get','pod','kube-controller-manager-linux-matching-cp','-o','json'])),
   'lease':json.loads(run(['-n','kube-system','get','lease','kube-controller-manager','-o','json'])),
   'scheduler_pod':json.loads(run(['-n','kube-system','get','pod','kube-scheduler-linux-matching-cp','-o','json'])),
   'scheduler_lease':json.loads(run(['-n','kube-system','get','lease','kube-scheduler','-o','json']))}
r['guest_time']=time.time()
r['pressure']={name:Path('/proc/pressure/'+name).read_text() for name in ('cpu','memory','io')}
print(json.dumps(r))
'''
    result = {'result': 'RUNNING', 'scope': 'Three bounded read-only observations of API readiness and advancing controller-manager and scheduler leadership; not sustained availability or workload acceptance', 'samples': []}
    def save():
        (w/'result.json').write_text(json.dumps(result, indent=2)+'\n')
    previous = None
    previous_scheduler = None
    save()
    try:
        for index in range(3):
            start = time.monotonic()
            z = subprocess.run(ssh+[shlex.join(['python3', '-'])], input=guest, capture_output=True, text=True, timeout=150)
            (w/('sample-'+str(index)+'.stdout')).write_text(z.stdout)
            (w/('sample-'+str(index)+'.stderr')).write_text(z.stderr)
            if z.returncode:
                raise RuntimeError('health collection failed: '+str(z.returncode))
            sample = json.loads(z.stdout)
            current = assess(sample, previous)
            scheduler = assess(dict(sample, pod=sample['scheduler_pod'], lease=sample['scheduler_lease']), previous_scheduler)
            result['samples'].append({'index': index, 'elapsed_seconds': time.monotonic()-start, 'controller': current, 'scheduler': scheduler, 'pressure': sample['pressure']})
            previous = current
            previous_scheduler = scheduler
            save()
            if index < 2:
                time.sleep(5)
        result['result'] = 'PASS'
    except Exception as e:
        result.update(result='FAIL', error=repr(e))
    finally:
        save()
        try:
            subprocess.run(ssh[:-1]+['-O', 'exit', ssh[-1]], capture_output=True, timeout=15)
        finally:
            control.cleanup()
    print(json.dumps(result, indent=2))
    return result['result'] != 'PASS'


if __name__ == '__main__':
    raise SystemExit(main())
