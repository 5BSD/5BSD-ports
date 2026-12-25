"""Steps of guest-nova.sh and guest-bhyve.sh."""
import os
import re
import sys
import time

import osguest as og

ETC = og.PREFIX + '/etc/'
LOG = '/var/log/nova/'
V = {'OpenStack-API-Version': 'compute 2.79'}
VIRSH = 'env HOME=/var/db/nova virsh -c bhyve:///system '


def bus():
    og.run('sysrc', 'rabbitmq_enable=YES')
    # Erlang does not start in a directory that its account cannot read.
    og.run('service', 'rabbitmq', 'start', cwd='/')
    env = dict(os.environ, HOME='/var/db/rabbitmq')
    # Without the argument, add_user reads the password from its input.
    og.as_user('rabbitmq', 'rabbitmqctl add_user nova', env=env, cwd='/',
               input=og.password('rabbit') + '\n', text=True)
    og.as_user('rabbitmq', 'rabbitmqctl set_permissions nova ".*" ".*" ".*"',
               env=env, cwd='/')


def nova():
    og.database('nova', 'nova_api', 'nova', 'nova_cell0')
    og.configure(ETC + 'nova/nova.conf', [
        ('CHANGE_ME_RABBIT', og.password('rabbit')),
        ('CHANGE_ME_DB', og.password('db-nova')),
        ('password = CHANGE_ME', 'password = ' + og.password('nova'))])
    for command in ('api_db sync', 'cell_v2 map_cell0',
                    'cell_v2 create_cell --name cell1', 'db sync'):
        og.as_user('nova', 'nova-manage ' + command)
    for rc in ('nova-conductor', 'nova-scheduler'):
        og.start(rc)
    og.start('nova-api', 8774)
    og.wait('conductor and scheduler report', 180, lambda: services_up(
        'nova-conductor', 'nova-scheduler'))

    status, _, _ = og.call('GET', og.NOVA + '/flavors')
    og.check('nova-refuses-no-token', status == 401, status)
    body = {'flavor': {'name': 'small', 'ram': 512, 'vcpus': 1, 'disk': 1}}
    status, _, _ = og.call('POST', og.NOVA + '/flavors',
                           og.tok('demo', 'demo'), body)
    og.check('nova-refuses-a-flavor-of-a-member', status == 403, status)
    data = og.must(200, 'POST', og.NOVA + '/flavors',
                   og.tok('admin', 'admin'), body)
    og.remember(flavor=data['flavor']['id'])
    og.remember(image=image('zeros', bytes(1 << 20)))


def services_up(*binaries):
    data = og.must(200, 'GET', og.NOVA + '/os-services',
                   og.tok('admin', 'admin'))['services']
    up = {s['binary'] for s in data if s['state'] == 'up'}
    return set(binaries) <= up


def image(name, payload, size=None, **properties):
    admin = og.tok('admin', 'admin')
    one = og.must(201, 'POST', og.GLANCE + '/images', admin, {
        'name': name, 'disk_format': 'raw', 'container_format': 'bare',
        'visibility': 'public', **properties})['id']
    og.must(204, 'PUT', og.GLANCE + '/images/%s/file' % one, admin,
            data=payload, timeout=1800, headers={
                'Content-Type': 'application/octet-stream',
                'Content-Length': str(size or len(payload))})
    return one


def create(name, networks='none', **more):
    return og.call('POST', og.NOVA + '/servers', og.tok('demo', 'demo'), {
        'server': {'name': name, 'imageRef': og.state()['image'],
                   'flavorRef': og.state()['flavor'], 'networks': networks,
                   **more}}, headers=V)


def show(server, user='demo', project='demo'):
    status, _, data = og.call('GET', og.NOVA + '/servers/' + server,
                              og.tok(user, project), headers=V)
    return data['server'] if status == 200 else {'status': status}


def until(server, *wanted, seconds=300):
    """Wait until the server is settled in one of the states."""
    def settled():
        now = show(server, 'admin', 'admin')
        if now['status'] in wanted and not now.get('OS-EXT-STS:task_state'):
            return now
        if now['status'] == 'ERROR':
            raise AssertionError('server in ERROR: %s' % now.get('fault'))
        return None
    return og.wait('%s is %s' % (server, wanted), seconds, settled)


def delete(server):
    og.must(204, 'DELETE', og.NOVA + '/servers/' + server,
            og.tok('demo', 'demo'), headers=V)
    og.wait('server is deleted', 120,
            lambda: show(server)['status'] == 404)


def no_host(name):
    status, _, data = create('nowhere')
    if not og.check(name + '-accepts-a-server', status == 202,
                    (status, data)):
        return
    server = data['server']['id']
    now = until(server, 'ERROR')
    og.check(name + '-reports-no-valid-host',
             'No valid host' in now['fault']['message'], now['fault'])
    delete(server)


def control_plane():
    no_host('nova')


def after_bus_restart():
    og.wait('services report again', 300, lambda: services_up(
        'nova-conductor', 'nova-scheduler'))
    no_host('nova-after-rabbitmq-restart')


def after_database_restart():
    og.wait('MariaDB answers', 120, lambda: og.status_of(
        'mariadb', '-e', 'SELECT 1').returncode == 0)
    og.wait('services report again', 300, lambda: services_up(
        'nova-conductor', 'nova-scheduler'))
    no_host('nova-after-mariadb-restart')


def refuses_qcow2():
    """nova-compute must not start with images that bhyve cannot read."""
    og.start('nova-compute')

    def said():
        with open(LOG + 'nova-compute.log') as f:
            return re.search(r'raw.*images_type|images_type.*raw', f.read())
    og.check('nova-compute-refuses-qcow2-images',
             og.wait('refusal in the log', 120, said))
    og.check('nova-compute-with-qcow2-registers-nothing',
             not services_up('nova-compute'))
    og.status_of('service', 'nova-compute', 'stop')


def compute():
    og.start('nova-compute')
    og.wait('nova-compute reports', 180, lambda: services_up('nova-compute'))
    og.check('nova-compute-is-up', True)
    og.wait('nova-compute has inventory', 180, lambda: og.must(
        200, 'GET', og.PLACEMENT + '/resource_providers',
        og.tok('admin', 'admin'))['resource_providers'])
    og.as_user('nova', 'nova-manage cell_v2 discover_hosts')
    admin = og.tok('admin', 'admin')
    hosts = og.must(200, 'GET', og.NOVA + '/os-hypervisors/detail',
                    admin)['hypervisors']
    og.check('one-bhyve-hypervisor', len(hosts) == 1 and
             hosts[0]['hypervisor_type'].lower() == 'bhyve' and
             hosts[0]['state'] == 'up', hosts)
    provider = og.must(200, 'GET', og.PLACEMENT + '/resource_providers',
                       admin)['resource_providers'][0]['uuid']
    have = og.must(200, 'GET', og.PLACEMENT + '/resource_providers/%s/'
                   'inventories' % provider, admin)['inventories']
    for kind in ('VCPU', 'MEMORY_MB', 'DISK_GB'):
        og.check('inventory-' + kind, have.get(kind, {}).get('total', 0) > 0,
                 have)
    with open('/var/run/dmesg.boot') as f:
        real = int(re.search(r'^real memory +=? *(\d+)', f.read(),
                             re.M).group(1)) >> 20
    og.check('memory-is-that-of-the-host',
             0.8 * real < have['MEMORY_MB']['total'] < 1.2 * real,
             (real, have['MEMORY_MB']))


def compute_restarted():
    og.wait('nova-compute reports', 180, lambda: services_up('nova-compute'))
    data = og.must(200, 'GET', og.NOVA + '/os-hypervisors/detail',
                   og.tok('admin', 'admin'))['hypervisors']
    og.check('same-hypervisor-after-restart', len(data) == 1, data)


# Below: guest-bhyve.sh, on a machine that can run guests.

def domain(server):
    """libvirt's name, state and pid of the server."""
    out = og.as_user('nova', VIRSH + 'dominfo ' + server, stdout=-1,
                     text=True).stdout
    return dict(re.findall(r'^([\w() ]+): +(.*)$', out, re.M))


def running(server):
    return og.status_of('su', '-m', 'nova', '-c', VIRSH + 'domstate ' +
                        server).stdout.strip() == 'running'


def boots(server):
    """The different boots that the guest has announced on its console.

    The guest repeats a line with the boot id of its kernel and the uuid
    that it read from its config drive (guest-image.sh)."""
    try:
        with open('/var/tmp/guest-console.log', errors='replace') as f:
            return set(re.findall(r'GUEST-UP boot=(\S+) uuid=%s\b' % server,
                                  f.read()))
    except FileNotFoundError:
        return set()


def processes(name):
    """The bhyve processes of a domain; bhyve puts the name in its title."""
    return og.status_of('pgrep', '-f', r'^bhyve: %s\b' % name).stdout.split()


def boot():
    disk = sys.argv[2]
    size = os.stat(disk).st_size
    with open(disk, 'rb') as f:
        og.remember(image=image('os', f, size, hw_firmware_type='uefi'))
    status, _, data = create('guest')
    assert status == 202, (status, data)
    server = data['server']['id']
    og.remember(server=server)
    now = until(server, 'ACTIVE', seconds=900)
    og.check('server-is-active', now['status'] == 'ACTIVE', now)
    og.check('libvirt-runs-it', running(server), domain(server))
    og.check('one-bhyve-process', len(processes(domain(server)['Name'])) == 1)


def up(n):
    """The operating system in the guest has started for the nth time."""
    server = og.state()['server']
    og.wait('guest boot %d' % n, 600, lambda: len(boots(server)) >= n)
    og.check('guest-boot-%d' % n, len(boots(server)) == n, boots(server))


def action(body, wanted, seconds=600):
    server = og.state()['server']
    og.must(202, 'POST', '%s/servers/%s/action' % (og.NOVA, server),
            og.tok('demo', 'demo'), body, headers=V)
    time.sleep(2)
    return until(server, wanted, seconds=seconds)


def stop():
    server = og.state()['server']
    og.check('stop-shuts-off', action({'os-stop': None}, 'SHUTOFF'))
    og.check('stop-ends-the-guest', not running(server))
    left = processes(domain(server)['Name'])
    og.check('stop-leaves-no-bhyve', not left, left)


def restart(body, name):
    server = og.state()['server']
    before = domain(server)['Id']
    og.check(name + '-is-active', action(body, 'ACTIVE'))
    og.check(name + '-runs', running(server))
    og.check(name + '-is-a-new-process', domain(server)['Id'] != before,
             before)


def start():
    restart({'os-start': None}, 'start')


def reboot_soft():
    restart({'reboot': {'type': 'SOFT'}}, 'soft-reboot')


def reboot_hard():
    restart({'reboot': {'type': 'HARD'}}, 'hard-reboot')


def refusals():
    server = og.state()['server']
    demo = og.tok('demo', 'demo')
    status, _, _ = og.call('POST', '%s/servers/%s/action' % (
        og.NOVA, server), demo, {'suspend': None}, headers=V)
    time.sleep(5)
    now = until(server, 'ACTIVE')
    og.check('refused-suspend-leaves-the-guest-running', running(server),
             (status, now['status']))
    big = og.must(200, 'POST', og.NOVA + '/flavors', og.tok('admin', 'admin'),
                  {'flavor': {'name': 'big', 'ram': 1024, 'vcpus': 1,
                              'disk': 2}})['flavor']['id']
    status, _, _ = og.call('POST', '%s/servers/%s/action' % (
        og.NOVA, server), demo, {'resize': {'flavorRef': big}}, headers=V)
    time.sleep(5)
    now = until(server, 'ACTIVE')
    og.check('refused-resize-leaves-the-guest-running', running(server),
             (status, now['status']))


def remove():
    server = og.state()['server']
    name = domain(server)['Name']
    delete(server)
    og.check('delete-removes-the-domain', og.status_of(
        'su', '-m', 'nova', '-c', VIRSH + 'dominfo ' + server).returncode)
    left = processes(name)
    og.check('delete-leaves-no-bhyve', not left, left)
    og.check('delete-leaves-no-vm', not os.path.exists('/dev/vmm/' + name))
    og.check('delete-removes-the-disk', not os.path.exists(
        '/var/db/nova/instances/' + server))
    admin = og.tok('admin', 'admin')
    used = og.must(200, 'GET', og.PLACEMENT + '/allocations/' + server,
                   admin)['allocations']
    og.check('delete-frees-the-allocation', not used, used)


og.main({
    'boot-%d' % n: (lambda n=n: up(n)) for n in range(1, 5)} | {
    f.__name__: f for f in (
        bus, nova, control_plane, after_bus_restart, after_database_restart,
        refuses_qcow2, compute, compute_restarted, boot, stop, start,
        reboot_soft, reboot_hard, refusals, remove)})
