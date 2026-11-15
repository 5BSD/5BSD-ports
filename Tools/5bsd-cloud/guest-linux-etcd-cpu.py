#!/usr/bin/env python3
"""Explicit disposable two-vCPU lab profile: give etcd a larger CPU request."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import stat
import subprocess
import tempfile

OLD = '    resources:\n      requests:\n        cpu: 100m\n        memory: 100Mi\n'
NEW = OLD.replace('cpu: 100m', 'cpu: 500m')


def transform(text):
    for required in ['apiVersion: v1\n', 'kind: Pod\n', '  name: etcd\n', '    - etcd\n']:
        if required not in text:
            raise ValueError('not the expected kubeadm etcd static Pod manifest')
    if text.count('    resources:\n') != 1 or text.count(OLD) != 1:
        raise ValueError('expected one default etcd resource request; custom or already changed manifest requires review')
    return text.replace(OLD, NEW, 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--expected-before-sha256', help='required with --apply; bind to the inspected plan')
    args = parser.parse_args()
    if args.apply and not args.expected_before_sha256:
        parser.error('--apply requires --expected-before-sha256 from the inspected plan')
    work = args.work.resolve()
    if work.exists() or work.parent != Path('/var/tmp') or not work.name.startswith('5bsd-etcd-cpu-'):
        parser.error('new /var/tmp/5bsd-etcd-cpu-* evidence directory required')
    if platform.system() != 'Linux' or os.geteuid() != 0:
        raise RuntimeError('requires root in the disposable Linux guest')
    if not Path('/etc/5bsd-cloud-disposable').is_file() or platform.node() != 'linux-matching-cp' or os.cpu_count() != 2:
        raise RuntimeError('requires the marked two-vCPU Linux control plane')
    for proc in Path('/proc').glob('[0-9]*'):
        try:
            if (proc/'comm').read_text().strip() == 'e2e.test':
                raise RuntimeError('an upstream E2E process is active')
        except (FileNotFoundError, ProcessLookupError):
            pass
    source = Path('/etc/kubernetes/manifests/etcd.yaml')
    if source.is_symlink() or not source.is_file():
        raise RuntimeError('manifest must be a regular file')
    metadata = source.stat()
    before = source.read_bytes()
    if args.expected_before_sha256 and hashlib.sha256(before).hexdigest() != args.expected_before_sha256:
        raise RuntimeError('manifest no longer matches the inspected plan')
    after = transform(before.decode()).encode()
    os.umask(0o077)
    work.mkdir(mode=0o700)
    (work/'etcd.before.yaml').write_bytes(before)
    (work/'etcd.after.yaml').write_bytes(after)
    report = {'result': 'PLANNED_NOT_APPLIED', 'scope': 'Disposable Linux lab CPU request only; no binaries, data, limits, probes or assertion deadlines changed',
              'cpu_before': '100m', 'cpu_after': '500m',
              'before_sha256': hashlib.sha256(before).hexdigest(),
              'after_sha256': hashlib.sha256(after).hexdigest()}
    (work/'result.json').write_text(json.dumps(report, indent=2)+'\n')
    if args.apply:
        descriptor, name = tempfile.mkstemp(prefix='.5bsd-etcd-cpu-', dir=source.parent)
        try:
            with os.fdopen(descriptor, 'wb') as output:
                output.write(after)
                output.flush()
                os.fchmod(output.fileno(), stat.S_IMODE(metadata.st_mode))
                os.fchown(output.fileno(), metadata.st_uid, metadata.st_gid)
                os.fsync(output.fileno())
            if source.is_symlink() or source.read_bytes() != before or source.stat().st_ino != metadata.st_ino:
                raise RuntimeError('manifest changed since planning')
            os.replace(name, source)
            directory = os.open(source.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            if os.path.exists(name):
                os.unlink(name)
        if source.read_bytes() != after:
            raise RuntimeError('manifest readback mismatch')
        report['result'] = 'APPLIED_REQUIRES_STABILITY_CHECK'
        (work/'result.json').write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
