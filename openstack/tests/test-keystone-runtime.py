#!/usr/bin/env python3
"""Exercise staged Keystone with temporary SQLite and credentials."""
import argparse
import json
import os
from pathlib import Path
import secrets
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
parser.add_argument('staged_site', type=Path, help='staged Keystone site-packages')
parser.add_argument('--sqlite-site', type=Path, help='staged Python SQLite binding')
args = parser.parse_args()
site = args.staged_site.resolve(strict=True)
if not (site / 'keystone' / 'wsgi' / 'api.py').is_file():
    parser.error('staged site does not contain keystone.wsgi.api')
pythonpath = [str(site)]
if args.sqlite_site:
    pythonpath.append(str(args.sqlite_site.resolve(strict=True)))
if os.environ.get('PYTHONPATH'):
    pythonpath.append(os.environ['PYTHONPATH'])

with tempfile.TemporaryDirectory(prefix='keystone-runtime-') as directory:
    base = Path(directory)
    for name in ('fernet', 'credential', 'runtime'):
        (base / name).mkdir(mode=0o700)
    config = base / 'keystone.conf'
    config.write_text(
        '[DEFAULT]\nuse_stderr = true\n[database]\nconnection = sqlite:///'
        + str(base / 'keystone.sqlite')
        + '\n[fernet_tokens]\nkey_repository = ' + str(base / 'fernet')
        + '\n[fernet_receipts]\nkey_repository = ' + str(base / 'fernet')
        + '\n[credential]\nkey_repository = ' + str(base / 'credential')
        + '\n[token]\nprovider = fernet\n[cache]\nenabled = false\n'
    )
    listener = socket.socket()
    listener.bind(('127.0.0.1', 0))
    listener.listen(32)
    url = 'http://127.0.0.1:%d' % listener.getsockname()[1]
    password = secrets.token_urlsafe(24)
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(pythonpath),
               OS_KEYSTONE_CONFIG_DIR=str(base), XDG_RUNTIME_DIR=str(base / 'runtime'),
               OS_BOOTSTRAP_PASSWORD=password)
    command = [sys.executable, '-c', 'from keystone.cmd.manage import main; main()',
               '--config-file', str(config)]
    with (base / 'manage.log').open('w') as log:
        for operation in ('db_sync', 'fernet_setup', 'credential_setup'):
            subprocess.run(command + [operation], env=env, stdout=log, stderr=log,
                           timeout=120, check=True)
        subprocess.run(command + ['bootstrap', '--bootstrap-admin-url', url + '/v3/',
                                   '--bootstrap-internal-url', url + '/v3/',
                                   '--bootstrap-public-url', url + '/v3/',
                                   '--bootstrap-region-id', 'RegionOne'],
                       env=env, stdout=log, stderr=log, timeout=120, check=True)
    env.pop('OS_BOOTSTRAP_PASSWORD')
    success = False
    with (base / 'gunicorn.log').open('w') as log:
        process = subprocess.Popen(
            [sys.executable, '-m', 'gunicorn', '--bind', 'fd://%d' % listener.fileno(),
             '--workers', '1', '--timeout', '60', 'keystone.wsgi.api:application'],
            env=env, pass_fds=[listener.fileno()], stdout=log, stderr=log,
            start_new_session=True,
        )
        try:
            deadline = time.monotonic() + 90
            while True:
                try:
                    with urlopen(url + '/v3/', timeout=3) as response:
                        assert response.status == 200
                        json.load(response)
                    break
                except (HTTPError, URLError, OSError):
                    if process.poll() is not None or time.monotonic() >= deadline:
                        raise
                    time.sleep(0.3)

            def request_token(value):
                body = {'auth': {'identity': {'methods': ['password'], 'password': {
                    'user': {'name': 'admin', 'domain': {'id': 'default'},
                             'password': value}}}}}
                request = Request(url + '/v3/auth/tokens', data=json.dumps(body).encode(),
                                  headers={'Content-Type': 'application/json'}, method='POST')
                return urlopen(request, timeout=15)

            try:
                request_token(password + 'invalid')
                raise AssertionError('wrong Keystone password was accepted')
            except HTTPError as exc:
                assert exc.code == 401, exc.code
            with request_token(password) as response:
                assert response.status == 201
                token = response.headers['X-Subject-Token']
                assert token and json.load(response)['token']['user']['name'] == 'admin'
            request = Request(url + '/v3/auth/tokens',
                              headers={'X-Auth-Token': token, 'X-Subject-Token': token})
            with urlopen(request, timeout=15) as response:
                assert response.status == 200
                assert json.load(response)['token']['user']['name'] == 'admin'
            success = True
            print('PASS: staged Keystone bootstrapped and issued/validated a token; '
                  'bad password rejected')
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
                sys.stderr.write((base / 'gunicorn.log').read_text(errors='replace'))
