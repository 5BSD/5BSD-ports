#!/usr/bin/env python3
"""Apply explicit slow-TCG lab leadership timing after a completed test run."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

FLAGS = ('--leader-elect-lease-duration=60s',
         '--leader-elect-renew-deadline=40s',
         '--leader-elect-retry-period=5s')


def transform(text):
    marker = '    - --leader-elect=true\n'
    if text.count(marker) != 1:
        raise ValueError('expected one enabled leader-election command')
    if any(flag.split('=')[0] in text for flag in FLAGS):
        raise ValueError('existing leadership timing requires explicit review')
    return text.replace(marker, marker + ''.join('    - '+f+'\n' for f in FLAGS))


def validate_terminating(namespace, pods):
    if not namespace['metadata'].get('deletionTimestamp') or namespace['status'].get('phase') != 'Terminating':
        raise ValueError('test namespace is not being deleted')
    if pods['items']:
        raise ValueError('test pods still present')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--completed-run', type=Path, required=True)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--allow-terminating-cleanup', action='store_true',
                        help='repair controller while deleted test namespaces have no pods; does not qualify cleanup')
    a = parser.parse_args()
    assert os.geteuid() == 0 and os.uname().sysname == 'Linux'
    assert Path('/etc/5bsd-cloud-disposable').is_file()
    assert subprocess.check_output(['hostname'], text=True).strip() == 'linux-matching-cp'
    assert os.cpu_count() == 2
    probe = subprocess.run(['pgrep', '-x', 'e2e.test'], capture_output=True)
    assert probe.returncode == 1, 'test process active or process lookup failed'
    run = a.completed_run.resolve()
    assert run.is_relative_to('/var/tmp') and run.name == 'result.json'
    proof = json.loads(run.read_text())
    assert proof['result'] in ('PASS', 'FAIL'), 'test run is not terminal'
    assert proof.get('taint_restored') is True
    # FAIL can be recorded before finally finishes; reject its live runner too.
    for proc in Path('/proc').iterdir():
        if not proc.name.isdigit(): continue
        try: arguments = (proc/'cmdline').read_bytes().split(b'\0')
        except FileNotFoundError: continue
        assert os.fsencode(str(run.parent)) not in arguments, 'test runner still active'
    kube = ['kubectl', '--kubeconfig=/etc/kubernetes/admin.conf', '--request-timeout=20s']
    namespaces = json.loads(subprocess.check_output(kube+['get','namespaces','-o','json'], timeout=30))
    prefixes = tuple(proof['expected_pods_by_namespace_prefix'])
    assert prefixes and all(prefixes), 'missing test namespace scope'
    pending = [n for n in namespaces['items'] if n['metadata']['name'].startswith(prefixes)]
    remaining = [n['metadata']['name'] for n in pending]
    if remaining:
        assert a.allow_terminating_cleanup, 'test namespaces still present: '+repr(remaining)
        for namespace in pending:
            pods = json.loads(subprocess.check_output(kube+['get','pods','-n',namespace['metadata']['name'],'-o','json'], timeout=30))
            validate_terminating(namespace, pods)

    node = json.loads(subprocess.check_output(kube+['get','node','5bsd-pf-worker','-o','json'], timeout=30))
    assert {'key':'5bsd.io/os','value':'freebsd','effect':'NoSchedule'} in node['spec'].get('taints',[])
    work = a.work.resolve()
    assert work.is_relative_to('/var/tmp') and not work.exists()
    manifests = Path('/etc/kubernetes/manifests')
    changes = []
    for component in ('kube-controller-manager', 'kube-scheduler'):
        path = manifests/(component+'.yaml')
        assert path.is_file() and not path.is_symlink()
        raw = path.read_bytes()
        new = transform(raw.decode()).encode()
        changes.append((path, raw, new, path.stat().st_mode & 0o777))
    os.umask(0o077)
    work.mkdir(mode=0o700)
    report = {'result': 'PLANNED', 'scope': 'Disposable two-vCPU TCG lab only; standard upstream flags, longer leadership failover; no workload acceptance or production recommendation',
              'completed_run': str(run), 'completed_run_sha256': sha(run.read_bytes()),
              'live_cleanup': {'remaining_test_namespaces': remaining, 'taint_present': True,
                               'terminating_without_pods': bool(remaining),
                               'scope': 'Pending namespaces require later cleanup verification; no finalizers changed'},
              'original_remaining_namespaces': proof.get('remaining_test_namespaces'), 'flags': list(FLAGS), 'applied': [], 'manifests': {}}
    def save():
        (work/'result.json').write_text(json.dumps(report, indent=2)+'\n')
    for path, raw, new, mode in changes:
        (work/(path.name+'.before')).write_bytes(raw)
        (work/(path.name+'.after')).write_bytes(new)
        report['manifests'][path.name] = {'before_sha256': sha(raw), 'after_sha256': sha(new), 'mode': oct(mode)}
    save()
    if a.apply:
        try:
            for path, raw, new, mode in changes:
                assert path.read_bytes() == raw, 'manifest changed after preparation'
                # Temporary file outside kubelet's watched manifest directory.
                fd, temporary = tempfile.mkstemp(prefix='.5bsd-leader-', dir=manifests.parent)
                try:
                    with os.fdopen(fd, 'wb') as stream:
                        stream.write(new)
                        stream.flush()
                        os.fsync(stream.fileno())
                        os.fchmod(stream.fileno(), mode)
                    os.replace(temporary, path)
                finally:
                    if os.path.exists(temporary): os.unlink(temporary)
                report['applied'].append(path.name)
                save()
            report['result'] = 'APPLIED_REQUIRES_STABILITY_CHECK'
        except Exception as error:
            report.update(result='FAILED_INSPECT_BEFORE_RETRY', error=repr(error))
            save()
            raise
    save()
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
