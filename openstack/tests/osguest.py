"""Helpers shared by the OpenStack guest runtime tests (run as root in a
disposable guest).  Waits are on events only: see wait_ready()."""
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


def run(*argv, **kw):
    print('+', ' '.join(argv), flush=True)
    subprocess.run(argv, check=True, **kw)


def as_user(user, command, env=None):
    run('su', '-m', user, '-c', command, env=env)


def wait_ready(service, rcname=None):
    """Return when gunicorn logs that it listens; fail if daemon(8) exits.

    service names the /var/run and /var/log directories, rcname the rc.d
    name (the pidfile), when it differs."""
    pidfile = '/var/run/%s/%s.pid' % (service, rcname or service)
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


def call(method, url, token=None, body=None, expect=None, nova_version=None):
    headers = {'Accept': 'application/json'}
    if nova_version:
        headers['OpenStack-API-Version'] = 'compute ' + nova_version
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers['Content-Type'] = 'application/json'
    if token:
        headers['X-Auth-Token'] = token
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


def setup_keystone():
    """Set Keystone up as its pkg-message says; return the admin password."""
    password = secrets.token_urlsafe(24)
    shutil.copy(PREFIX + '/etc/keystone/keystone.conf.sample',
                PREFIX + '/etc/keystone/keystone.conf')
    as_user('keystone', 'keystone-manage db_sync')
    run('keystone-manage', 'fernet_setup', '--keystone-user', 'keystone',
        '--keystone-group', 'keystone')
    run('keystone-manage', 'credential_setup', '--keystone-user', 'keystone',
        '--keystone-group', 'keystone')
    as_user('keystone', 'keystone-manage bootstrap '
            '--bootstrap-public-url {0}/ --bootstrap-internal-url {0}/ '
            '--bootstrap-admin-url {0}/ --bootstrap-region-id RegionOne'
            .format(KEYSTONE), env=dict(os.environ, OS_BOOTSTRAP_PASSWORD=password))
    run('sysrc', 'keystone_enable=YES')
    run('service', 'keystone', 'start')
    wait_ready('keystone')
    return password


def service_and_member(admin, service_user):
    """Create service_user (service role in project service) and a member
    user demo in project demo; return their passwords."""
    service_pw = secrets.token_urlsafe(24)
    demo_pw = secrets.token_urlsafe(24)
    service_project = ensure(admin, 'projects', 'service',
                             {'project': {'name': 'service', 'domain_id': 'default'}})
    demo_project = ensure(admin, 'projects', 'demo',
                          {'project': {'name': 'demo', 'domain_id': 'default'}})
    service_role = ensure(admin, 'roles', 'service', {'role': {'name': 'service'}})
    member_role = ensure(admin, 'roles', 'member', {'role': {'name': 'member'}})
    user = ensure(admin, 'users', service_user, {'user': {
        'name': service_user, 'domain_id': 'default', 'password': service_pw}})
    demo = ensure(admin, 'users', 'demo', {'user': {
        'name': 'demo', 'domain_id': 'default', 'password': demo_pw}})
    grant(admin, service_project, user, service_role)
    grant(admin, demo_project, demo, member_role)
    return service_pw, demo_pw


def dump_logs(names):
    for name in names:
        log = '/var/log/%s/gunicorn.log' % name
        if os.path.exists(log):
            sys.stdout.write('--- %s ---\n' % log)
            sys.stdout.write(open(log, errors='replace').read())


def wait_log(log, pidfile, ready, failed, echo=False):
    """Wait until the file log matches ready, with kqueue.

    Fails when the log matches failed or when the process named by pidfile
    (once it is written) exits first.  For daemons whose rc.d script
    returns before they accept connections.  With echo, new log text is
    copied to stdout as it is written."""
    ready_re, failed_re = re.compile(ready), re.compile(failed)
    kq = select.kqueue()
    dirfds = [os.open(d, os.O_RDONLY)
              for d in sorted({os.path.dirname(log), os.path.dirname(pidfile)})]
    changes = [select.kevent(fd, select.KQ_FILTER_VNODE,
                             select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                             select.KQ_NOTE_WRITE) for fd in dirfds]
    logf, pidf, pid, seen = None, None, None, ''
    try:
        while True:
            if logf is None and os.path.exists(log):
                logf = open(log, errors='replace')
                changes.append(select.kevent(
                    logf.fileno(), select.KQ_FILTER_VNODE,
                    select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                    select.KQ_NOTE_WRITE | select.KQ_NOTE_EXTEND))
            if pidf is None and os.path.exists(pidfile):
                pidf = open(pidfile)
                changes.append(select.kevent(
                    pidf.fileno(), select.KQ_FILTER_VNODE,
                    select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                    select.KQ_NOTE_WRITE | select.KQ_NOTE_EXTEND))
            if pidf is not None and pid is None:
                pidf.seek(0)
                text = pidf.read().strip()
                if text:
                    pid = int(text)
                    try:
                        kq.control([select.kevent(pid, select.KQ_FILTER_PROC,
                                                  select.KQ_EV_ADD,
                                                  select.KQ_NOTE_EXIT)], 0, None)
                    except ProcessLookupError:
                        raise AssertionError('pid %d exited before it was ready:\n%s'
                                             % (pid, seen))
            if logf is not None:
                chunk = logf.read()
                if echo and chunk:
                    sys.stdout.write(''.join('%s: %s' % (os.path.basename(log), line)
                                             for line in chunk.splitlines(True)))
                    sys.stdout.flush()
                seen += chunk
                if failed_re.search(seen):
                    raise AssertionError('%s reports failure:\n%s' % (log, seen))
                if ready_re.search(seen):
                    print('%s: ready' % log, flush=True)
                    return
            events = kq.control(changes, 8, None)
            changes = []
            if any(e.filter == select.KQ_FILTER_PROC for e in events):
                if logf is not None:
                    seen += logf.read()
                if not ready_re.search(seen):
                    raise AssertionError('pid %s exited before it was ready:\n%s'
                                         % (pid, seen))
                return
    finally:
        kq.close()
        for fd in dirfds:
            os.close(fd)
        for f in (logf, pidf):
            if f is not None:
                f.close()


def wait_path(path, pidfile):
    """Wait until path exists (a daemon's socket, for example), with kqueue
    on its nearest existing ancestor directory.  Fails when the process named
    by pidfile, once that is written, exits first."""
    kq = select.kqueue()
    watched, pid = {}, None
    try:
        while True:
            # Register the directory watches before looking, so a change
            # between the look and the wait is not missed.
            changes = []
            for target in (path, pidfile):
                d = os.path.dirname(target)
                while not os.path.isdir(d):
                    d = os.path.dirname(d)
                if d not in watched:
                    watched[d] = os.open(d, os.O_RDONLY)
                    changes.append(select.kevent(
                        watched[d], select.KQ_FILTER_VNODE,
                        select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                        select.KQ_NOTE_WRITE))
            if changes:
                kq.control(changes, 0, None)
            if os.path.exists(path):
                print('%s: present' % path, flush=True)
                return
            if pid is None and os.path.exists(pidfile):
                with open(pidfile) as f:
                    text = f.read().strip()
                if text:
                    pid = int(text)
                    try:
                        kq.control([select.kevent(pid, select.KQ_FILTER_PROC,
                                                  select.KQ_EV_ADD,
                                                  select.KQ_NOTE_EXIT)], 0, None)
                    except ProcessLookupError:
                        raise AssertionError('pid %d exited before %s appeared'
                                             % (pid, path))
                    continue
            events = kq.control(None, 8, None)
            if any(e.filter == select.KQ_FILTER_PROC for e in events) and \
                    not os.path.exists(path):
                raise AssertionError('pid %s exited before %s appeared' % (pid, path))
    finally:
        kq.close()
        for fd in watched.values():
            os.close(fd)
