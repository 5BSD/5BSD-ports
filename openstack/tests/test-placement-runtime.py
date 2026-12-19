#!/usr/bin/env python3
"""Exercise staged Placement via loopback; noauth2 is for this test only."""
import argparse
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

if not __debug__:
    raise SystemExit('this test requires Python assertions enabled')

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('staged_site', type=Path, help='staged Placement site-packages')
parser.add_argument('--sqlite-site', type=Path, help='staged Python SQLite binding')
args = parser.parse_args()
site = args.staged_site.resolve(strict=True)
if not (site / 'placement' / 'wsgi' / 'api.py').is_file():
    parser.error('staged site does not contain placement.wsgi.api')

with tempfile.TemporaryDirectory(prefix='placement-runtime-') as directory:
    base = Path(directory)
    runtime = base / 'runtime'
    runtime.mkdir(mode=0o700)
    (base / 'placement.conf').write_text(
        '[DEFAULT]\nuse_stderr = true\n[api]\nauth_strategy = noauth2\n'
        '[placement_database]\nconnection = sqlite:///' + str(base / 'placement.sqlite') +
        '\nsync_on_startup = true\n'
    )
    pythonpath = [str(site)]
    if args.sqlite_site:
        pythonpath.append(str(args.sqlite_site.resolve(strict=True)))
    if os.environ.get('PYTHONPATH'):
        pythonpath.append(os.environ['PYTHONPATH'])
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(pythonpath),
               OS_PLACEMENT_CONFIG_DIR=str(base), XDG_RUNTIME_DIR=str(runtime))
    listener = socket.socket()
    listener.bind(('127.0.0.1', 0))
    listener.listen(32)
    url = 'http://127.0.0.1:%d' % listener.getsockname()[1]
    log_path = base / 'gunicorn.log'
    success = False
    with log_path.open('w') as log:
        process = subprocess.Popen(
            [sys.executable, '-m', 'gunicorn', '--bind', 'fd://%d' % listener.fileno(),
             '--workers', '1', '--timeout', '60', 'placement.wsgi.api:application'],
            env=env, pass_fds=[listener.fileno()], stdout=log, stderr=log,
            start_new_session=True,
        )
        try:
            deadline = time.monotonic() + 90
            while True:
                try:
                    with urlopen(url + '/', timeout=3) as response:
                        assert response.status == 200
                        json.load(response)
                    break
                except (HTTPError, URLError, OSError):
                    if process.poll() is not None or time.monotonic() >= deadline:
                        raise
                    time.sleep(0.3)
            try:
                urlopen(url + '/resource_providers', timeout=10)
                raise AssertionError('missing noauth2 test token was accepted')
            except HTTPError as exc:
                assert exc.code == 401, exc.code
            headers = {'X-Auth-Token': 'admin:integration-test',
                       'Content-Type': 'application/json', 'Accept': 'application/json'}
            with urlopen(Request(url + '/resource_providers', headers=headers), timeout=10) as response:
                assert response.status == 200 and json.load(response)['resource_providers'] == []
            data = json.dumps({'name': '5bsd-placement-smoke'}).encode()
            with urlopen(Request(url + '/resource_providers', data=data, headers=headers,
                                 method='POST'), timeout=10) as response:
                assert response.status == 201
                provider = response.headers['Location'].rstrip('/').rsplit('/', 1)[-1]
            target = url + '/resource_providers/' + provider
            with urlopen(Request(target, headers=headers), timeout=10) as response:
                assert response.status == 200 and json.load(response)['name'] == '5bsd-placement-smoke'
            with urlopen(Request(target, headers=headers, method='DELETE'), timeout=10) as response:
                assert response.status == 204
            with urlopen(Request(url + '/resource_providers', headers=headers), timeout=10) as response:
                assert json.load(response)['resource_providers'] == []
            success = True
            print('PASS: staged Placement migrated SQLite and created/read/deleted a provider (noauth2)')
        finally:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
            listener.close()
            log.flush()
            if not success:
                sys.stderr.write('\n--- isolated Gunicorn log ---\n')
                sys.stderr.write(log_path.read_text(errors='replace'))
