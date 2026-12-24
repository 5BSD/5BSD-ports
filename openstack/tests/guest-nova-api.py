#!/usr/bin/env python3
"""Guest runtime test of the packaged Nova control plane, and with
--compute of nova-compute on libvirt's bhyve driver.

Run as root in a disposable guest after py312-keystone, py312-openstack-
placement, py312-glance, py312-neutron, py312-nova, rabbitmq and
mariadb118-server are installed.  Following the packages' pkg-message:
Keystone, Placement and Glance on SQLite, the Neutron API server (Nova's
API reads every server's ports and security groups from it) and Nova's
three databases on a MariaDB test database (both support only
MySQL/MariaDB), RabbitMQ as the message bus, and nova-conductor,
nova-scheduler and nova-api started through rc.d.  It then
checks that:

  * the compute API refuses a request without a token (401) and a member's
    flavor creation and quota change (403);
  * an admin creates a flavor the member can list, and sets and reads the
    member project's instance quota;
  * a member's server create is accepted (202), the scheduler asks
    Placement for allocation candidates, finds no host (there is no
    compute service), and the server ends in ERROR with a "No valid host"
    fault; it then deletes cleanly (404). This control-plane-only case is
    skipped with --compute, because that run starts its compute service
    before testing server creation.

With --compute, libvirtd (the only privileged daemon) is started by rc.d
with its read-write socket open to the nova group, and nova-compute by
rc.d as the nova account over bhyve:///system.  Then:

  * the compute service sets its resource provider's inventory in
    Placement (the test waits for that PUT in Placement's access log),
    nova-manage cell_v2 discover_hosts maps the host, the hypervisor is
    listed as bhyve, up and enabled, and its resource provider has VCPU,
    MEMORY_MB and DISK_GB inventory;
  * a second server create is scheduled to that host (Placement records
    its allocation) and its build ends on the host, in ERROR with a fault
    other than "No valid host" (no guest networking or, in a guest without
    hardware virtualization, no bhyve) or ACTIVE.

Waits are on events only: gunicorn and MariaDB logs through kqueue
(osguest), RabbitMQ consumer creation through its event exchange (so the
API is not used before conductor and scheduler consume their queues), and
the conductor's scheduling-failure notification through the log
notification driver; a daemon(8) supervisor that exits ends a wait as a
failure.  HTTP calls block without a timeout.
"""
import fcntl
import os
import select
import secrets
import shutil
import sys
import threading
from urllib.request import Request, urlopen

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from osguest import (PREFIX, KEYSTONE, as_user, call, dump_logs,  # noqa: E402
                     ensure, grant, run, setup_keystone, token, wait_log,
                     wait_path, wait_ready)

import kombu  # noqa: E402  (a dependency of oslo.messaging)

NOVA = 'http://127.0.0.1:8774/v2.1'
GLANCE = 'http://127.0.0.1:9292/v2'
PLACEMENT = 'http://127.0.0.1:8778'
NEUTRON = 'http://127.0.0.1:9696'
NEUTRON_ETC = PREFIX + '/etc/neutron'
NOVA_ETC = PREFIX + '/etc/nova'
RABBIT_ETC = PREFIX + '/etc/rabbitmq'
LIBVIRT_ETC = PREFIX + '/etc/libvirt'
# --compute: also run libvirtd and nova-compute (virt_type bhyve).
COMPUTE = '--compute' in sys.argv[1:]


def supervisor_gone(pidfile):
    """A pipe that becomes readable when daemon(8) of pidfile exits."""
    r, w = os.pipe()

    def watch():
        with open(pidfile) as f:
            fcntl.flock(f, fcntl.LOCK_SH)
        os.write(w, b'x')

    threading.Thread(target=watch, daemon=True).start()
    return r


class ConsumerWatch:
    """Follow RabbitMQ's consumer.created events (rabbitmq_event_exchange)
    and report when every named queue has a consumer."""

    def __init__(self, url, queues):
        self.wanted = set(queues)
        self.seen = set()
        self.r, self.w = os.pipe()
        self.conn = kombu.Connection(url)
        self.conn.connect()
        exchange = kombu.Exchange('amq.rabbitmq.event', type='topic',
                                  passive=True)
        queue = kombu.Queue('', exchange=exchange,
                            routing_key='consumer.created', exclusive=True,
                            auto_delete=True)
        self.consumer = self.conn.Consumer(queue, callbacks=[self.event])
        self.consumer.consume()
        threading.Thread(target=self.loop, daemon=True).start()

    def event(self, body, message):
        name = message.headers.get('queue')
        if isinstance(name, bytes):
            name = name.decode()
        message.ack()
        print('rabbitmq: consumer.created on queue %s' % name, flush=True)
        if name in self.wanted and name not in self.seen:
            self.seen.add(name)
            print('rabbitmq: consumer on queue %s' % name, flush=True)
            if self.seen == self.wanted:
                os.write(self.w, b'x')

    def loop(self):
        while True:
            self.conn.drain_events()

    # An ERROR line, or a worker that cotyledon reports exited at startup
    # (its traceback goes to stderr, which daemon(8) sends to syslog).
    FAILED = r' ERROR |Child \d+ exited with status [1-9]'

    def wait(self, pidfiles, logs):
        """Return when every queue has a consumer.  Fail when a daemon(8)
        supervisor exits or a service logs an ERROR line first (for example
        a broker it cannot reach, which oslo.messaging retries forever) or a
        worker exits."""
        gone = {supervisor_gone(p): p for p in pidfiles}
        errors = {}
        for log in logs:
            r, w = os.pipe()
            errors[r] = log

            def watch(log=log, w=w):
                try:
                    wait_log(log, pidfiles[0], self.FAILED, r'(?!)', echo=True)
                except AssertionError:
                    pass
                os.write(w, b'x')

            threading.Thread(target=watch, daemon=True).start()
        kq = select.kqueue()
        changes = [select.kevent(fd, select.KQ_FILTER_READ, select.KQ_EV_ADD)
                   for fd in [self.r] + list(gone) + list(errors)]
        events = kq.control(changes, len(changes), None)
        kq.close()
        if any(e.ident == self.r for e in events):
            return
        dead = [gone[e.ident] for e in events if e.ident in gone]
        failed = [errors[e.ident] for e in events if e.ident in errors]
        raise AssertionError('before consuming (seen %s): exited %s, ERROR in %s'
                             % (sorted(self.seen), dead, failed))


def catalog(admin, stype, name, url):
    status, _, data = call('POST', KEYSTONE + '/services', admin,
                           {'service': {'type': stype, 'name': name}})
    assert status == 201, data
    sid = data['service']['id']
    for interface in ('public', 'internal', 'admin'):
        call('POST', KEYSTONE + '/endpoints', admin, {'endpoint': {
            'service_id': sid, 'interface': interface, 'url': url,
            'region_id': 'RegionOne'}}, expect=201)


def service_user(admin, name, project, role):
    pw = secrets.token_urlsafe(24)
    uid = ensure(admin, 'users', name, {'user': {
        'name': name, 'domain_id': 'default', 'password': pw}})
    grant(admin, project, uid, role)
    return pw


def authtoken(pw, user):
    return """[keystone_authtoken]
www_authenticate_uri = http://127.0.0.1:5000/v3
auth_url = http://127.0.0.1:5000/v3
auth_type = password
project_domain_name = Default
user_domain_name = Default
project_name = service
username = %s
password = %s
""" % (user, pw)


def write_conf(path, text, group):
    with open(path, 'w') as f:
        f.write(text)
    os.chmod(path, 0o640)
    shutil.chown(path, 'root', group)


def main():
    # Services start from /, as rc does at boot: Erlang's code server stops
    # the VM when it cannot read its working directory (root's home is not
    # readable by the rabbitmq account).
    os.chdir('/')
    password = setup_keystone()
    status, admin, _ = token('admin', password, 'admin')
    assert status == 201 and admin
    service_project = ensure(admin, 'projects', 'service', {'project': {
        'name': 'service', 'domain_id': 'default'}})
    demo_project = ensure(admin, 'projects', 'demo', {'project': {
        'name': 'demo', 'domain_id': 'default'}})
    service_role = ensure(admin, 'roles', 'service', {'role': {'name': 'service'}})
    member_role = ensure(admin, 'roles', 'member', {'role': {'name': 'member'}})
    placement_pw = service_user(admin, 'placement', service_project, service_role)
    glance_pw = service_user(admin, 'glance', service_project, service_role)
    nova_pw = service_user(admin, 'nova', service_project, service_role)
    neutron_pw = service_user(admin, 'neutron', service_project, service_role)
    demo_pw = secrets.token_urlsafe(24)
    demo_user = ensure(admin, 'users', 'demo', {'user': {
        'name': 'demo', 'domain_id': 'default', 'password': demo_pw}})
    grant(admin, demo_project, demo_user, member_role)
    catalog(admin, 'placement', 'placement', PLACEMENT)
    catalog(admin, 'image', 'glance', 'http://127.0.0.1:9292')
    catalog(admin, 'compute', 'nova', NOVA)
    catalog(admin, 'network', 'neutron', NEUTRON)

    # Placement (SQLite), as in guest-keystone-placement.py.
    conf = open(PREFIX + '/etc/placement/placement.conf.sample').read()
    write_conf(PREFIX + '/etc/placement/placement.conf',
               conf.replace('password = CHANGE_ME', 'password = ' + placement_pw),
               'placement')
    as_user('placement', 'placement-manage db sync')
    run('sysrc', 'placement_enable=YES')
    run('service', 'placement', 'start')
    wait_ready('placement')

    # Glance (SQLite, file store), as in guest-glance-api.py.
    write_conf(PREFIX + '/etc/glance/glance-api.conf', """[DEFAULT]
log_dir = /var/log/glance
enabled_backends = fs:file
[glance_store]
default_backend = fs
[fs]
filesystem_store_datadir = /var/db/glance/images/
[os_glance_staging_store]
filesystem_store_datadir = /var/db/glance/staging/
[os_glance_tasks_store]
filesystem_store_datadir = /var/db/glance/tasks/
[database]
connection = sqlite:////var/db/glance/glance.sqlite
[paste_deploy]
flavor = keystone
""" + authtoken(glance_pw, 'glance'), 'glance')
    shutil.copy(PREFIX + '/etc/glance/glance-api-paste.ini.sample',
                PREFIX + '/etc/glance/glance-api-paste.ini')
    as_user('glance', 'glance-manage db_sync')
    run('sysrc', 'glance_api_enable=YES')
    run('service', 'glance-api', 'start')
    wait_ready('glance', 'glance_api')
    _, _, image = call('POST', GLANCE + '/images', admin, {
        'name': 'guest-image', 'disk_format': 'raw', 'container_format': 'bare',
        'visibility': 'public'}, expect=201)
    req = Request(GLANCE + '/images/%s/file' % image['id'], data=os.urandom(4096),
                  method='PUT', headers={'X-Auth-Token': admin,
                                         'Content-Type': 'application/octet-stream'})
    with urlopen(req) as r:
        assert r.status == 204

    # MariaDB for Neutron and for Nova's API, cell0 and cell1 databases.
    dbpw = secrets.token_urlsafe(18)
    run('sysrc', 'mysql_enable=YES')
    run('service', 'mysql-server', 'start')
    wait_log('/var/log/mysql/mysqld.err', '/var/run/mysql/mysqld.pid',
             r'ready for connections', r'\[ERROR\] Aborting')
    run('mysql', '-e', "CREATE USER 'nova'@'127.0.0.1' IDENTIFIED BY '%s'; "
        "CREATE DATABASE nova_api; CREATE DATABASE nova; CREATE DATABASE nova_cell0; "
        "GRANT ALL PRIVILEGES ON nova_api.* TO 'nova'@'127.0.0.1'; "
        "GRANT ALL PRIVILEGES ON nova.* TO 'nova'@'127.0.0.1'; "
        "GRANT ALL PRIVILEGES ON nova_cell0.* TO 'nova'@'127.0.0.1'; "
        "CREATE DATABASE neutron CHARACTER SET utf8mb4; "
        "CREATE USER 'neutron'@'127.0.0.1' IDENTIFIED BY '%s'; "
        "GRANT ALL PRIVILEGES ON neutron.* TO 'neutron'@'127.0.0.1';" % (dbpw, dbpw))

    # Neutron API server, as in guest-neutron-api.py.
    conf = open(NEUTRON_ETC + '/neutron.conf.sample').read()
    for old, new in (('CHANGE_ME_DB', dbpw), ('password = CHANGE_ME', 'password = ' + neutron_pw)):
        assert old in conf, old
        conf = conf.replace(old, new)
    write_conf(NEUTRON_ETC + '/neutron.conf', conf, 'neutron')
    shutil.copy(NEUTRON_ETC + '/api-paste.ini.sample', NEUTRON_ETC + '/api-paste.ini')
    shutil.copy(NEUTRON_ETC + '/plugins/ml2/ml2_conf.ini.sample',
                NEUTRON_ETC + '/plugins/ml2/ml2_conf.ini')
    as_user('neutron', 'neutron-db-manage --config-file %s/neutron.conf '
            '--config-file %s/plugins/ml2/ml2_conf.ini upgrade heads'
            % (NEUTRON_ETC, NEUTRON_ETC))
    run('sysrc', 'neutron_server_enable=YES')
    run('service', 'neutron-server', 'start')
    wait_ready('neutron', 'neutron_server')

    # RabbitMQ, with the event exchange so consumer creation is observable.
    rabbitpw = secrets.token_urlsafe(18)
    with open(RABBIT_ETC + '/enabled_plugins', 'w') as f:
        f.write('[rabbitmq_event_exchange].\n')
    run('sysrc', 'rabbitmq_enable=YES')
    # The rc.d script returns after "rabbitmqctl wait" on the broker's pidfile.
    run('service', 'rabbitmq', 'start')
    # rabbitmqctl reads the broker's Erlang cookie from the account's home.
    rabbit_env = dict(os.environ, HOME='/var/db/rabbitmq')
    as_user('rabbitmq', 'rabbitmqctl add_user nova %s' % rabbitpw, env=rabbit_env)
    as_user('rabbitmq', 'rabbitmqctl set_permissions -p / nova ".*" ".*" ".*"',
            env=rabbit_env)
    rabbit_url = 'amqp://nova:%s@127.0.0.1:5672//' % rabbitpw

    # Nova, as its pkg-message says.
    conf = open(NOVA_ETC + '/nova.conf.sample').read()
    for old, new in (('CHANGE_ME_RABBIT', rabbitpw), ('CHANGE_ME_DB', dbpw),
                     ('password = CHANGE_ME', 'password = ' + nova_pw)):
        assert old in conf, old
        conf = conf.replace(old, new)
    # The log notification driver writes the conductor's scheduling-failure
    # notification to its log, which the test waits for.
    conf += '\n[oslo_messaging_notifications]\ndriver = log\n'
    if COMPUTE:
        # One scheduling attempt, so a build failure on the only host is the
        # server's fault (not "exceeded maximum retries"), and an
        # instance.update notification when vm_state changes, which the test
        # waits for.
        conf += ('\n[scheduler]\nmax_attempts = 1\n'
                 '\n[notifications]\nnotify_on_state_change = vm_state\n')
    write_conf(NOVA_ETC + '/nova.conf', conf, 'nova')
    shutil.copy(NOVA_ETC + '/api-paste.ini.sample', NOVA_ETC + '/api-paste.ini')
    as_user('nova', 'nova-manage api_db sync')
    as_user('nova', 'nova-manage cell_v2 map_cell0 --database_connection '
            'mysql+pymysql://nova:%s@127.0.0.1/nova_cell0' % dbpw)
    as_user('nova', 'nova-manage cell_v2 create_cell --name cell1')
    as_user('nova', 'nova-manage db sync')

    watch = ConsumerWatch(rabbit_url, ('conductor', 'scheduler'))
    run('sysrc', 'nova_conductor_enable=YES', 'nova_scheduler_enable=YES',
        'nova_api_enable=YES')
    run('service', 'nova-conductor', 'start')
    run('service', 'nova-scheduler', 'start')
    watch.wait(['/var/run/nova/nova_conductor.pid', '/var/run/nova/nova_scheduler.pid'],
               ['/var/log/nova/nova-conductor.log', '/var/log/nova/nova-scheduler.log'])
    run('service', 'nova-api', 'start')
    wait_ready('nova', 'nova_api')

    call('GET', NOVA + '/flavors', None, expect=401)
    status, demo, _ = token('demo', demo_pw, 'demo')
    assert status == 201 and demo
    flavor = {'flavor': {'name': 'm1.guest', 'ram': 64, 'vcpus': 1, 'disk': 1}}
    call('POST', NOVA + '/flavors', demo, flavor, expect=403)
    _, _, data = call('POST', NOVA + '/flavors', admin, flavor, expect=200)
    flavor_id = data['flavor']['id']
    _, _, data = call('GET', NOVA + '/flavors', demo, expect=200)
    assert flavor_id in [f['id'] for f in data['flavors']], data
    quota = NOVA + '/os-quota-sets/' + demo_project
    call('PUT', quota, demo, {'quota_set': {'instances': 3}}, expect=403)
    _, _, data = call('PUT', quota, admin, {'quota_set': {'instances': 3}},
                      expect=200)
    assert data['quota_set']['instances'] == 3, data
    _, _, data = call('GET', quota, demo, expect=200)
    assert data['quota_set']['instances'] == 3, data
    print('PASS nova: no token 401, member flavor create and quota change 403, '
          'admin flavor visible to the member, instance quota set and read',
          flush=True)

    if not COMPUTE:
        status, _, data = call('POST', NOVA + '/servers', demo, {'server': {
            'name': 'guest-server', 'imageRef': image['id'],
            'flavorRef': flavor_id, 'networks': 'none'}}, nova_version='2.37')
        assert status == 202, (status, data)
        server = data['server']['id']
        wait_log('/var/log/nova/nova-conductor.log',
                 '/var/run/nova/nova_conductor.pid',
                 r'compute_task\.build_instances',
                 # The conductor logs the scheduling failure's traceback
                 # before the notification, so only its exit counts as a
                 # failure here.
                 r'(?!)')
        _, _, data = call('GET', NOVA + '/servers/' + server, demo, expect=200)
        assert data['server']['status'] == 'ERROR', data
        assert 'No valid host' in data['server']['fault']['message'], data
        access = open('/var/log/placement/access.log').read()
        assert 'GET /allocation_candidates' in access, \
            'scheduler did not ask Placement'
        call('DELETE', NOVA + '/servers/' + server, demo, expect=204)
        call('GET', NOVA + '/servers/' + server, demo, expect=404)
        print('PASS nova: server accepted, Placement asked for allocation '
              'candidates, ERROR with "No valid host", deleted', flush=True)

    if COMPUTE:
        compute(admin, demo, image, flavor_id)

    for name in ((['nova-compute', 'libvirtd'] if COMPUTE else []) +
                 ['nova-api', 'nova-scheduler', 'nova-conductor', 'neutron-server',
                  'glance-api', 'placement', 'keystone', 'rabbitmq', 'mysql-server']):
        run('service', name, 'stop')
    print('PASS nova %s guest runtime test'
          % ('compute' if COMPUTE else 'control plane'), flush=True)


def compute(admin, demo, image, flavor_id):
    """libvirtd (the only privileged daemon) and nova-compute as the nova
    account, over bhyve:///system."""
    conf = open(LIBVIRT_ETC + '/libvirtd.conf.sample').read()
    conf += ('\n# Test: the nova group may use the read-write socket.\n'
             'unix_sock_group = "nova"\nunix_sock_rw_perms = "0770"\n'
             'auth_unix_rw = "none"\n'
             'log_outputs = "3:file:/var/log/libvirt/libvirtd.log"\n')
    with open(LIBVIRT_ETC + '/libvirtd.conf', 'w') as f:
        f.write(conf)
    os.makedirs('/var/log/libvirt', exist_ok=True)
    run('sysrc', 'libvirtd_enable=YES', 'nova_compute_enable=YES')
    run('service', 'libvirtd', 'start')
    wait_path('/var/run/libvirt/libvirt-sock', '/var/run/libvirtd.pid')
    as_user('nova', 'virsh -c bhyve:///system capabilities')
    as_user('nova', 'virsh -c bhyve:///system nodeinfo')

    run('service', 'nova-compute', 'start')
    # The resource tracker has created the compute node and its resource
    # provider, and set the provider's inventory, when Placement logs the
    # inventory PUT.
    wait_log('/var/log/placement/access.log', '/var/run/nova/nova_compute.pid',
             r'"PUT /resource_providers/[0-9a-f-]+/inventories HTTP/1\.1" 200',
             r'(?!)')
    as_user('nova', 'nova-manage cell_v2 discover_hosts --verbose')

    _, _, data = call('GET', NOVA + '/os-hypervisors/detail', admin, expect=200)
    hyps = data['hypervisors']
    assert len(hyps) == 1, data
    hyp = hyps[0]
    assert hyp['hypervisor_type'].lower() == 'bhyve', hyp
    assert hyp['state'] == 'up' and hyp['status'] == 'enabled', hyp
    _, _, data = call('GET', PLACEMENT + '/resource_providers', admin, expect=200)
    rps = data['resource_providers']
    assert [rp['name'] for rp in rps] == [hyp['hypervisor_hostname']], data
    _, _, inv = call('GET', PLACEMENT + '/resource_providers/%s/inventories'
                     % rps[0]['uuid'], admin, expect=200)
    for rc in ('VCPU', 'MEMORY_MB', 'DISK_GB'):
        assert inv['inventories'].get(rc, {}).get('total', 0) > 0, inv
    print('PASS nova-compute: bhyve hypervisor %s up, resource provider with '
          'VCPU %d, MEMORY_MB %d, DISK_GB %d' % (
              hyp['hypervisor_hostname'], inv['inventories']['VCPU']['total'],
              inv['inventories']['MEMORY_MB']['total'],
              inv['inventories']['DISK_GB']['total']), flush=True)

    status, _, data = call('POST', NOVA + '/servers', demo, {'server': {
        'name': 'guest-server-2', 'imageRef': image['id'], 'flavorRef': flavor_id,
        'networks': 'none'}}, nova_version='2.37')
    assert status == 202, (status, data)
    server = data['server']['id']
    # nova-compute sends instance.update when the server's vm_state changes;
    # the build ends on this host either active or in error.
    wait_log('/var/log/nova/nova-compute.log', '/var/run/nova/nova_compute.pid',
             r'compute\.instance\.update(?=.*%s)(?=.*"state": "(error|active)")'
             % server, r'(?!)')
    _, _, data = call('GET', NOVA + '/servers/' + server, admin, expect=200)
    srv = data['server']
    print('server after the build: status %s host %s fault %s' % (
        srv['status'], srv.get('OS-EXT-SRV-ATTR:host'), srv.get('fault')), flush=True)
    assert srv['status'] in ('ERROR', 'ACTIVE'), srv
    if srv['status'] == 'ERROR':
        assert 'No valid host' not in srv['fault']['message'], srv
    access = open('/var/log/placement/access.log').read()
    assert 'PUT /allocations/' + server in access, 'no allocation for the server'
    call('DELETE', NOVA + '/servers/' + server, demo, expect=204)
    print('PASS nova-compute: server scheduled to the bhyve host (allocation '
          'claimed), build ended %s' % srv['status'], flush=True)


if __name__ == '__main__':
    try:
        main()
    finally:
        dump_logs(('keystone', 'placement', 'glance', 'neutron', 'nova'))
        novalogs = sorted(os.path.join('/var/log/nova', f)
                          for f in (os.listdir('/var/log/nova')
                                    if os.path.isdir('/var/log/nova') else ())
                          if f != 'gunicorn.log')
        for log in novalogs + ['/var/log/libvirt/libvirtd.log', '/var/log/messages']:
            if os.path.exists(log):
                sys.stdout.write('--- %s ---\n' % log)
                sys.stdout.write(open(log, errors='replace').read())
