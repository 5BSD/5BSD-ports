#!/usr/bin/env python3.12
"""Failure-test a prepared CNI apply script in an isolated filesystem fixture.
Only absolute fixture paths and service/CRI commands are substituted.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--prepared', type=Path, required=True)
p.add_argument('--work', type=Path, required=True)
a = p.parse_args()
if a.work.exists() or not all(x.resolve().is_relative_to('/usr/obj') for x in (a.prepared, a.work)):
    p.error('prepared evidence and new work under /usr/obj required')
a.work.mkdir(mode=0o700)
proof = json.loads((a.prepared/'result.json').read_text())
if proof['result'] != 'PREPARED; no guest contact':
    p.error('successful prepare-only report required')
source = (a.prepared/'apply.sh').read_text()
r = {'result': 'RUNNING', 'scope': __doc__, 'apply_sha256': hashlib.sha256(source.encode()).hexdigest(), 'cases': []}
def save():
    (a.work/'result.json').write_text(json.dumps(r, indent=2)+'\n')
def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
save()
try:
    for case in ('success', 'success-kubelet-stopped', 'kubelet-stop', 'crio-stop', 'crio-start', 'kubelet-start', 'cri-ready', 'missing-stage', 'corrupt-stage'):
        with tempfile.TemporaryDirectory(prefix='cni-rollback-') as directory:
            root = Path(directory)
            plugins = root/'plugins'
            plugins.mkdir()
            current = plugins/'cni'
            current.mkdir()
            stage = plugins/Path(proof['stage']).name
            stage.mkdir()
            backup = plugins/Path(proof['backup']).name
            failed = plugins/Path(proof['failed_candidate']).name
            old = {}
            for name in proof['hashes']:
                path = current/name
                path.write_text('old '+name+'\n')
                old[name] = digest(path)
            with tarfile.open(a.prepared/'plugins.tar.gz') as tar:
                for entry in tar:
                    if entry.name not in proof['hashes'] or not entry.isfile():
                        raise RuntimeError('unexpected prepared payload entry')
                    (stage/entry.name).write_bytes(tar.extractfile(entry).read())
            if case == 'missing-stage':
                stage.rename(plugins/'withheld-stage')
            if case == 'corrupt-stage':
                (stage/'bridge').write_text('corrupt')
            marker = root/'marker'
            marker.touch()
            bin_dir = root/'bin'
            bin_dir.mkdir()
            commands = {
                'timeout': '''#!/bin/sh
if [ "$1" = --foreground ]; then shift; fi
if [ "$3" = 120 ] && [ "$CNI_TEST_CASE" = cri-ready ]; then exit 1; fi
shift 3
exec "$@"
''',
                'crictl': '#!/bin/sh\nexit 0\n',
                'service': '''#!/bin/sh
set -eu
case "$1" in kubelet|crio) ;; *) exit 70 ;; esac
if [ "$CNI_TEST_CASE" = "$1-$2" ] && [ ! -e "$CNI_TEST_ROOT/injected" ]; then
 touch "$CNI_TEST_ROOT/injected"
 exit 1
fi
case "$2" in
 stop) rm -f "$CNI_TEST_ROOT/$1.running" ;;
 start) touch "$CNI_TEST_ROOT/$1.running" ;;
 onestatus) test -e "$CNI_TEST_ROOT/$1.running" ;;
 *) exit 71 ;;
esac
'''}
            for name, text in commands.items():
                path = bin_dir/name
                path.write_text(text)
                path.chmod(0o755)
            for name in ('crio', 'kubelet'):
                if case != 'success-kubelet-stopped' or name != 'kubelet':
                    (root/(name+'.running')).touch()
            script = source.replace('/usr/local/libexec', str(plugins)).replace('/tests/5bsd-cloud-disposable', str(marker))
            env = dict(os.environ, PATH=str(bin_dir)+':/bin:/usr/bin:/sbin:/usr/sbin', CNI_TEST_ROOT=str(root), CNI_TEST_CASE=case)
            proc = subprocess.run(['/bin/sh', '-s'], input=script, text=True, capture_output=True, env=env, timeout=30)
            (a.work/(case+'.stdout')).write_text(proc.stdout)
            (a.work/(case+'.stderr')).write_text(proc.stderr)
            actual = {path.name: digest(path) for path in current.iterdir()}
            if case in ('success', 'success-kubelet-stopped'):
                assert proc.returncode == 0 and actual == proof['hashes'] and backup.is_dir()
                assert {path.name:digest(path) for path in backup.iterdir()} == old
            else:
                assert proc.returncode != 0 and actual == old and not backup.exists()
                if case in ('crio-start', 'kubelet-start', 'cri-ready', 'corrupt-stage'):
                    assert failed.is_dir(), 'failed candidate not retained'
            assert (root/'crio.running').exists()
            assert (root/'kubelet.running').exists() == (case != 'success-kubelet-stopped')
            r['cases'].append({'name': case, 'result': 'PASS', 'exit': proc.returncode})
            save()
    r['result'] = 'PASS'
except Exception as error:
    r.update(result='FAIL', error=str(error))
save()
print(json.dumps(r, indent=2))
raise SystemExit(r['result'] != 'PASS')
