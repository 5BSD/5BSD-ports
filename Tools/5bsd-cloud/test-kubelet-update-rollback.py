#!/usr/bin/env python3.12
"""Exercise the prepared guest transaction with isolated files and service failures."""
import argparse
import json
import os
import re
from pathlib import Path
import subprocess
import tempfile

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--script', type=Path, required=True)
p.add_argument('--output', type=Path, required=True)
a = p.parse_args()
if a.output.exists():
    p.error('new output required')
source = a.script.read_text()
results = []
for case in ('success', 'stop', 'install', 'start', 'missing-stage', 'missing-marker'):
    with tempfile.TemporaryDirectory(prefix='kubelet-update-') as directory:
        root = Path(directory)
        for name in ('usr/local/bin', 'root', 'tmp', 'tests', 'bin'):
            (root/name).mkdir(parents=True, exist_ok=True)
        current = root/'usr/local/bin/kubelet'
        current.write_text('old')
        (root/'running').touch()
        if case != 'missing-stage':
            (root/'tmp/kubelet-staged').write_text('new')
        if case != 'missing-marker':
            (root/'tests/5bsd-cloud-disposable').touch()
        service = root/'bin/service'
        service.write_text('''#!/bin/sh
set -eu
test "$1" = kubelet
if [ "$2" = "$TEST_CASE" ] && [ ! -e "$TEST_ROOT/injected" ]; then
 touch "$TEST_ROOT/injected"
 exit 1
fi
case "$2" in
 onestatus) test -e "$TEST_ROOT/running" ;;
 stop) rm -f "$TEST_ROOT/running" ;;
 start) touch "$TEST_ROOT/running" ;;
 *) exit 70 ;;
esac
''')
        service.chmod(0o755)
        install = root/'bin/install'
        install.write_text('''#!/bin/sh
if [ "$TEST_CASE" = install ]; then exit 1; fi
exec /usr/bin/install "$@"
''')
        install.chmod(0o755)
        script = re.sub(r'/usr/local/bin/|/root/|/tmp/|/tests/',
                        lambda match: str(root)+match.group(0), source)
        env = dict(os.environ, PATH=str(root/'bin')+':/bin:/usr/bin:/sbin:/usr/sbin',
                   TEST_ROOT=str(root), TEST_CASE=case)
        proc = subprocess.run(['/bin/sh', '-s'], input=script, text=True,
                              capture_output=True, env=env, timeout=20)
        assert (proc.returncode == 0) == (case == 'success'), (case, proc.stderr)
        assert current.read_text() == ('new' if case == 'success' else 'old'), case
        assert (root/'running').exists(), case
        terminal = list((root/'root').glob('*.result'))
        if case not in ('missing-stage', 'missing-marker'):
            assert len(terminal) == 1
            assert terminal[0].read_text().strip() == ('STARTED' if case == 'success' else 'ROLLED_BACK')
        else:
            assert not terminal
        results.append({'case': case, 'result': 'PASS'})
a.output.write_text(json.dumps({'result': 'PASS', 'cases': results}, indent=2)+'\n')
print(a.output.read_text())
