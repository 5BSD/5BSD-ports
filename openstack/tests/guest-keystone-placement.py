#!/usr/bin/env python3
"""Guest runtime test of the packaged Keystone and Placement services.

Run as root in a disposable guest after the py312-keystone,
py312-openstack-placement and their dependency packages are installed.
It follows each package's pkg-message: configuration from the packaged
samples, schema and key setup with the packaged management commands run as
the service accounts, and the services started through their packaged rc.d
scripts (gunicorn under daemon(8)) on SQLite.  It then checks that:

  * Keystone refuses a wrong password, issues a token for the right one
    and validates it;
  * Placement (keystonemiddleware auth_token against that Keystone)
    refuses a request without a token and a member-only token, and lets an
    admin token list, create, read and delete a resource provider;
  * both services stop through rc.d.

Waits are on events only: readiness is the "Listening at:" line in the
gunicorn log, watched with kqueue; a daemon(8) supervisor that exits
releases the flock on its pidfile, which ends the wait as a failure.
HTTP calls block without a timeout: the listener belongs to the server, so
a server that dies closes the connection and the call fails.
"""
import fcntl
import json
import os
import re
import secrets
import select
import shutil
import subprocess
import sys
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

if not __debug__:
    raise SystemExit('this test requires Python assertions enabled')

PREFIX = '/usr/local'
KEYSTONE = 'http://127.0.0.1:5000/v3'
PLACEMENT = 'http://127.0.0.1:8778'


def run(*argv, **kw):
    print('+', ' '.join(argv), flush=True)
    subprocess.run(argv, check=True, **kw)


def as_user(user, command, env=None):
    run('su', '-m', user, '-c', command, env=env)


def wait_ready(service):
    """Return when gunicorn logs that it listens; fail if daemon(8) exits."""
    pidfile = '/var/run/%s/%s.pid' % (service, service)
    log = '/var/log/%s/gunicorn.log' % service
    logdir = os.path.dirname(log)
    pattern = re.compile(r'Listening at: http://')
    gone_r, gone_w = os.pipe()

    def watch_supervisor():
        # daemon(8) holds an exclusive flock on its pidfile while it runs.
        with open(pidfile) as f:
            fcntl.flock(f, fcntl.LOCK_SH)
        os.write(gone_w, b'x')

    threading.Thread(target=watch_supervisor, daemon=True).start()
    kq = select.kqueue()
    dirfd = os.open(logdir, os.O_RDONLY)
    changes = [
        select.kevent(gone_r, select.KQ_FILTER_READ, select.KQ_EV_ADD),
        select.kevent(dirfd, select.KQ_FILTER_VNODE,
                      select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                      select.KQ_NOTE_WRITE),
    ]
    logf = None
    seen = ''
    try:
        while True:
            if logf is None and os.path.exists(log):
                logf = open(log, errors='replace')
                changes.append(select.kevent(
                    logf.fileno(), select.KQ_FILTER_VNODE,
                    select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                    select.KQ_NOTE_WRITE | select.KQ_NOTE_EXTEND))
            if logf is not None:
                seen += logf.read()
                if pattern.search(seen):
                    print('%s: %s' % (service, pattern.search(seen).group(0)),
                          flush=True)
                    return
            events = kq.control(changes, 4, None)
            changes = []
            if any(e.ident == gone_r for e in events):
                if logf is not None:
                    seen += logf.read()
                raise AssertionError('%s exited before listening:\n%s'
                                     % (service, seen))
    finally:
        kq.close()
        os.close(dirfd)
        if logf is not None:
            logf.close()


def call(method, url, token=None, body=None, expect=None):
    headers = {'Accept': 'application/json'}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers['Content-Type'] = 'application/json'
    if token:
        headers['X-Auth-Token'] = token
    if url.startswith(PLACEMENT):
        headers['OpenStack-API-Version'] = 'placement latest'
    try:
        with urlopen(Request(url, data=data, headers=headers,
                             method=method)) as r:
            status, rheaders, payload = r.status, r.headers, r.read()
    except HTTPError as exc:
        status, rheaders, payload = exc.code, exc.headers, exc.read()
    if expect is not None:
        assert status == expect, (method, url, status, payload[:500])
    text = payload.decode(errors='replace')
    return status, rheaders, (json.loads(text) if text.strip().startswith(('{', '[')) else text)


def token(user, password, project, domain='Default'):
    body = {'auth': {
        'identity': {'methods': ['password'], 'password': {'user': {
            'name': user, 'domain': {'name': domain}, 'password': password}}},
        'scope': {'project': {'name': project, 'domain': {'name': domain}}}}}
    status, headers, data = call('POST', KEYSTONE + '/auth/tokens', body=body)
    return status, headers.get('X-Subject-Token'), data


def ensure(admin, kind, name, body):
    status, _, data = call('POST', KEYSTONE + '/' + kind, admin, body)
    assert status in (201, 409), (kind, name, status, data)
    _, _, data = call('GET', KEYSTONE + '/%s?name=%s' % (kind, name), admin,
                      expect=200)
    return data[kind][0]['id']


def grant(admin, project, user, role):
    call('PUT', KEYSTONE + '/projects/%s/users/%s/roles/%s'
         % (project, user, role), admin, expect=204)


def main():
    password = secrets.token_urlsafe(24)
    # Keystone, as its pkg-message says.
    shutil.copy(PREFIX + '/etc/keystone/keystone.conf.sample',
                PREFIX + '/etc/keystone/keystone.conf')
    as_user('keystone', 'keystone-manage db_sync')
    run('keystone-manage', 'fernet_setup', '--keystone-user', 'keystone',
        '--keystone-group', 'keystone')
    run('keystone-manage', 'credential_setup', '--keystone-user', 'keystone',
        '--keystone-group', 'keystone')
    # keystonemiddleware looks the identity endpoint up by its internal
    # interface, so the catalog needs all three, as pkg-message says.
    as_user('keystone', 'keystone-manage bootstrap '
            '--bootstrap-public-url {0}/ --bootstrap-internal-url {0}/ '
            '--bootstrap-admin-url {0}/ --bootstrap-region-id RegionOne'
            .format(KEYSTONE), env=dict(os.environ, OS_BOOTSTRAP_PASSWORD=password))
    run('sysrc', 'keystone_enable=YES')
    run('service', 'keystone', 'start')
    wait_ready('keystone')

    status, _, _ = token('admin', password + 'wrong', 'admin')
    assert status == 401, status
    status, admin, data = token('admin', password, 'admin')
    assert status == 201 and admin, (status, data)
    assert data['token']['user']['name'] == 'admin'
    req =Request(KEYSTONE + '/auth/tokens',
                  headers={'X-Auth-Token': admin, 'X-Subject-Token': admin})
    with urlopen(req) as r:
        assert r.status == 200
        assert json.load(r)['token']['user']['name'] == 'admin'
    print('PASS keystone: wrong password refused, token issued and validated',
          flush=True)

    # Accounts for Placement and a member-only user.
    service_pw = secrets.token_urlsafe(24)
    demo_pw = secrets.token_urlsafe(24)
    service_project = ensure(admin, 'projects', 'service',
                             {'project': {'name': 'service',
                                          'domain_id': 'default'}})
    demo_project = ensure(admin, 'projects', 'demo',
                          {'project': {'name': 'demo', 'domain_id': 'default'}})
    service_role = ensure(admin, 'roles', 'service',
                          {'role': {'name': 'service'}})
    member_role = ensure(admin, 'roles', 'member', {'role': {'name': 'member'}})
    placement_user = ensure(admin, 'users', 'placement', {'user': {
        'name': 'placement', 'domain_id': 'default', 'password': service_pw}})
    demo_user = ensure(admin, 'users', 'demo', {'user': {
        'name': 'demo', 'domain_id': 'default', 'password': demo_pw}})
    grant(admin, service_project, placement_user, service_role)
    grant(admin, demo_project, demo_user, member_role)

    # Placement, as its pkg-message says.
    conf = open(PREFIX + '/etc/placement/placement.conf.sample').read()
    assert 'password = CHANGE_ME' in conf
    with open(PREFIX + '/etc/placement/placement.conf', 'w') as f:
        f.write(conf.replace('password = CHANGE_ME', 'password = ' + service_pw))
    os.chmod(PREFIX + '/etc/placement/placement.conf', 0o640)
    shutil.chown(PREFIX + '/etc/placement/placement.conf', 'root', 'placement')
    as_user('placement', 'placement-manage db sync')
    run('sysrc', 'placement_enable=YES')
    run('service', 'placement', 'start')
    wait_ready('placement')

    rps = PLACEMENT + '/resource_providers'
    call('GET', rps, None, expect=401)
    status, demo, _ = token('demo', demo_pw, 'demo')
    assert status == 201 and demo
    call('GET', rps, demo, expect=403)
    _, _, data = call('GET', rps, admin, expect=200)
    assert data['resource_providers'] == [], data
    _, _, data = call('POST', rps, admin, {'name': '5bsd-guest-provider'},
                      expect=200)
    uuid = data['uuid']
    _, _, data = call('GET', rps + '/' + uuid, admin, expect=200)
    assert data['name'] == '5bsd-guest-provider', data
    call('DELETE', rps + '/' + uuid, admin, expect=204)
    call('GET', rps + '/' + uuid, admin, expect=404)
    print('PASS placement: no token 401, member token 403, admin token '
          'created, read and deleted a resource provider', flush=True)

    run('service', 'placement', 'stop')
    run('service', 'keystone', 'stop')
    print('PASS keystone-placement guest runtime test', flush=True)


if __name__ == '__main__':
    try:
        main()
    finally:
        for name in ('keystone', 'placement'):
            log = '/var/log/%s/gunicorn.log' % name
            if os.path.exists(log):
                sys.stdout.write('--- %s ---\n' % log)
                sys.stdout.write(open(log, errors='replace').read())
