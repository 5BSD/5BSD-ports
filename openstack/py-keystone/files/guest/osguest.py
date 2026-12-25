"""Helpers of the OpenStack guest programs (root, disposable machine)."""
import json
import os
import secrets
import subprocess
import sys
import time
import traceback
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

PREFIX = '/usr/local'
STATE = '/root/openstack-guest.json'
KEYSTONE = 'http://127.0.0.1:5000/v3'
PLACEMENT = 'http://127.0.0.1:8778'
GLANCE = 'http://127.0.0.1:9292/v2'
NEUTRON = 'http://127.0.0.1:9696/v2.0'
NOVA = 'http://127.0.0.1:8774/v2.1'

_failed = 0


def check(name, good, detail=''):
    global _failed
    if good:
        print('PASS', name, flush=True)
    else:
        _failed += 1
        print('FAIL', name, str(detail)[:500].replace('\n', ' '), flush=True)
    return bool(good)


def main(steps):
    """Run steps[sys.argv[1]]; the last line tells the caller the status."""
    try:
        steps[sys.argv[1]]()
    except Exception as exc:
        traceback.print_exc(file=sys.stdout)
        check(sys.argv[1] + '-completes', False, repr(exc))
    print('STEPS_EXIT=%d' % (1 if _failed else 0), flush=True)
    sys.exit(1 if _failed else 0)


def state():
    try:
        with open(STATE) as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def remember(**values):
    data = {**state(), **values}
    # secret_in_arguments() reads this while a step writes it.
    with open(os.open(STATE + '.new', os.O_WRONLY | os.O_CREAT | os.O_TRUNC,
                      0o600), 'w') as f:
        json.dump(data, f)
    os.rename(STATE + '.new', STATE)


def password(name):
    """The password of an account of this test, made on first use."""
    data = state()
    if 'pw-' + name not in data:
        remember(**{'pw-' + name: secrets.token_urlsafe(24)})
    return state()['pw-' + name]


def run(*argv, **kw):
    print('+', ' '.join(argv), flush=True)
    return subprocess.run(argv, check=True, **kw)


def as_user(user, command, **kw):
    return run('su', '-m', user, '-c', command, **kw)


def status_of(*argv):
    return subprocess.run(argv, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True)


def wait(what, seconds, function):
    """Call function until its result is true; return the result."""
    end = time.monotonic() + seconds
    while True:
        result = function()
        if result:
            return result
        if time.monotonic() > end:
            raise AssertionError('timeout: ' + what)
        time.sleep(1)


def call(method, url, tok=None, body=None, data=None, headers=(),
         timeout=300):
    """Return status, headers and the decoded body; status 0: no answer."""
    h = {'Accept': 'application/json', **dict(headers)}
    if body is not None:
        data = json.dumps(body).encode()
        h['Content-Type'] = 'application/json'
    if tok:
        h['X-Auth-Token'] = tok
    try:
        try:
            with urlopen(Request(url, data=data, headers=h, method=method),
                         timeout=timeout) as r:
                status, rh, raw = r.status, r.headers, r.read()
        except HTTPError as exc:
            status, rh, raw = exc.code, exc.headers, exc.read()
    except (URLError, OSError) as exc:
        return 0, {}, repr(exc)
    if rh.get('Content-Type', '').startswith('application/json') and raw:
        return status, rh, json.loads(raw)
    return status, rh, raw


def must(want, method, url, tok=None, body=None, **kw):
    """call() that has to return the status want; returns the body."""
    status, _, data = call(method, url, tok, body, **kw)
    assert status == want, (method, url, 'wanted', want, 'got', status,
                            str(data)[:300])
    return data


def token(user, project, pw=None):
    status, headers, data = call('POST', KEYSTONE + '/auth/tokens', body={
        'auth': {'identity': {'methods': ['password'], 'password': {'user': {
            'name': user, 'domain': {'name': 'Default'},
            'password': password(user) if pw is None else pw}}},
            'scope': {'project': {'name': project,
                                  'domain': {'name': 'Default'}}}}})
    return status, headers.get('X-Subject-Token'), data


def tok(user, project):
    status, value, data = token(user, project)
    assert status == 201 and value, (user, status, data)
    return value


def ensure(kind, body, **query):
    """The id of an identity object, made if it does not exist."""
    admin = tok('admin', 'admin')
    name = body['name']
    found = must(200, 'GET', '%s/%ss?name=%s' % (KEYSTONE, kind, name), admin)
    if found[kind + 's']:
        return found[kind + 's'][0]['id']
    return must(201, 'POST', '%s/%ss' % (KEYSTONE, kind), admin,
                {kind: body})[kind]['id']


def account(user, project, role):
    pid = ensure('project', {'name': project, 'domain_id': 'default'})
    uid = ensure('user', {'name': user, 'domain_id': 'default',
                          'password': password(user)})
    rid = ensure('role', {'name': role})
    must(204, 'PUT', '%s/projects/%s/users/%s/roles/%s' % (
        KEYSTONE, pid, uid, rid), tok('admin', 'admin'))


def service(kind, name, url):
    admin = tok('admin', 'admin')
    if must(200, 'GET', KEYSTONE + '/services?type=' + kind, admin)['services']:
        return
    sid = must(201, 'POST', KEYSTONE + '/services', admin, {
        'service': {'type': kind, 'name': name}})['service']['id']
    for interface in ('public', 'internal', 'admin'):
        must(201, 'POST', KEYSTONE + '/endpoints', admin, {'endpoint': {
            'service_id': sid, 'interface': interface, 'url': url,
            'region_id': 'RegionOne'}})


def configure(path, replacements, append=''):
    """Edit an installed configuration; ownership and mode stay."""
    before = os.stat(path)
    with open(path) as f:
        text = f.read()
    for old, new in replacements:
        assert old in text, (path, old)
        text = text.replace(old, new)
    with open(path, 'w') as f:
        f.write(text + append)
    after = os.stat(path)
    assert (before.st_mode, before.st_uid, before.st_gid) == (
        after.st_mode, after.st_uid, after.st_gid)


def database(user, *names):
    """Databases and an account in MariaDB; the statement goes to stdin."""
    sql = "CREATE USER IF NOT EXISTS '%s'@'127.0.0.1' IDENTIFIED BY '%s';\n" \
        % (user, password('db-' + user))
    for name in names:
        sql += ('CREATE DATABASE IF NOT EXISTS %s CHARACTER SET utf8mb4;\n'
                "GRANT ALL PRIVILEGES ON %s.* TO '%s'@'127.0.0.1';\n"
                % (name, name, user))
    run('mariadb', input=sql, text=True)


def start_mariadb():
    run('sysrc', 'mysql_enable=YES')
    run('service', 'mysql-server', 'start')
    # root authenticates by its unix credentials.
    wait('MariaDB answers', 120, lambda: status_of(
        'mariadb', '-e', 'SELECT 1').returncode == 0)


def start(rc, port=None):
    run('sysrc', rc.replace('-', '_') + '_enable=YES')
    run('service', rc, 'start')
    if port:
        wait(rc + ' answers', 120, lambda: call(
            'GET', 'http://127.0.0.1:%d/' % port, timeout=30)[0])


def secret_in_arguments():
    """Passwords of this test that ps(1) shows; there must be none."""
    shown = subprocess.run(['ps', '-axwwo', 'command'], text=True,
                           stdout=subprocess.PIPE).stdout
    return [k for k, v in state().items() if k.startswith('pw-') and v in shown]
