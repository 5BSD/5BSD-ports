"""Steps of guest-openstack.sh: set the services up as the package messages
say, and check them."""
import hashlib
import os
import pwd
import stat
import sys
import threading
import time

import osguest as og

ETC = og.PREFIX + '/etc/'


def keystone_setup():
    og.as_user('keystone', 'keystone-manage db_sync')
    for setup in ('fernet_setup', 'credential_setup'):
        og.run('keystone-manage', setup, '--keystone-user', 'keystone',
               '--keystone-group', 'keystone')
    og.check('keystone-has-a-password-to-set', og.password('admin'))


def keystone():
    og.start('keystone', 5000)
    status, _, _ = og.token('admin', 'admin', pw='not the password')
    og.check('keystone-refuses-a-wrong-password', status == 401, status)
    status, value, _ = og.token('admin', 'admin')
    og.check('keystone-issues-a-token', status == 201 and value, status)
    status, _, data = og.call('GET', og.KEYSTONE + '/auth/tokens', value,
                              headers={'X-Subject-Token': value})
    og.check('keystone-validates-its-token', status == 200 and
             data['token']['user']['name'] == 'admin', status)
    status, _, _ = og.call('GET', og.KEYSTONE + '/auth/tokens', value,
                           headers={'X-Subject-Token': value[:-6] + 'AAAAAA'})
    og.check('keystone-refuses-a-changed-token', status == 404, status)
    og.remember(token=value)
    og.account('demo', 'demo', 'member')
    for name in ('placement', 'glance', 'neutron', 'nova'):
        og.account(name, 'service', 'service')
    og.service('placement', 'placement', og.PLACEMENT)
    og.service('image', 'glance', 'http://127.0.0.1:9292')
    og.service('network', 'neutron', 'http://127.0.0.1:9696')
    og.service('compute', 'nova', og.NOVA)


def keystone_restarted():
    status, _, _ = og.call(
        'GET', og.KEYSTONE + '/auth/tokens', og.state()['token'],
        headers={'X-Subject-Token': og.state()['token']})
    og.check('token-outlives-a-restart', status == 200, status)


def keys():
    """Name, owner and mode of the Fernet keys."""
    path = ETC + 'keystone/fernet-keys/'
    found = {}
    for name in sorted(os.listdir(path)):
        st = os.stat(path + name)
        found[name] = (st.st_uid, stat.S_IMODE(st.st_mode))
    return found


def keystone_rotates_keys():
    """The way of the package message, while keystone runs."""
    before, old = keys(), og.tok('admin', 'admin')
    refused = og.status_of('keystone-manage', 'fernet_rotate')
    og.check('keystone-control-root-may-not-rotate-without-the-account',
             refused.returncode and keys() == before, refused.stdout)
    og.as_user('keystone', 'keystone-manage fernet_rotate')
    after = keys()
    og.check('keystone-rotation-makes-a-key', len(after) == len(before) + 1,
             after)
    og.check('keystone-owns-all-keys', set(after.values()) ==
             {(pwd.getpwnam('keystone').pw_uid, 0o600)}, after)
    for name, value in (('old', old), ('new', og.tok('admin', 'admin'))):
        status, _, _ = og.call('GET', og.KEYSTONE + '/auth/tokens', value,
                               headers={'X-Subject-Token': value})
        og.check('keystone-takes-the-%s-token-after-rotation' % name,
                 status == 200, status)


def placement():
    og.configure(ETC + 'placement/placement.conf', [
        ('password = CHANGE_ME', 'password = ' + og.password('placement'))])
    og.as_user('placement', 'placement-manage db sync')
    og.start('placement', 8778)
    url = og.PLACEMENT + '/resource_providers'
    latest = {'OpenStack-API-Version': 'placement latest'}
    status, _, _ = og.call('GET', url)
    og.check('placement-refuses-no-token', status == 401, status)
    status, _, _ = og.call('GET', url, og.tok('demo', 'demo'))
    og.check('placement-refuses-a-member', status == 403, status)
    admin = og.tok('admin', 'admin')
    status, _, made = og.call('POST', url, admin, {'name': 'guest-provider'},
                              headers=latest)
    og.check('placement-creates-a-provider', status == 200, (status, made))
    one = url + '/' + made['uuid']
    status, _, data = og.call('GET', one, admin)
    og.check('placement-reads-it-back', status == 200 and
             data['name'] == 'guest-provider', (status, data))
    og.must(204, 'DELETE', one, admin)
    status, _, _ = og.call('GET', one, admin)
    og.check('placement-deletes-it', status == 404, status)


def glance():
    og.configure(ETC + 'glance/glance-api.conf', [
        ('[DEFAULT]\n', '[DEFAULT]\nlog_dir = /var/log/glance\n'
         'log_file = glance-api.log\n'
         'enabled_backends = fs:file\n'),
        ('\n[glance_store]\n', '\n[glance_store]\ndefault_backend = fs\n'),
        ('\n[database]\n', '\n[database]\n'
         'connection = sqlite:////var/db/glance/glance.sqlite\n'),
        ('\n[keystone_authtoken]\n', '''
[keystone_authtoken]
www_authenticate_uri = http://127.0.0.1:5000/v3
auth_url = http://127.0.0.1:5000/v3
auth_type = password
project_domain_name = Default
user_domain_name = Default
project_name = service
username = glance
password = %s
''' % og.password('glance'))], '''
[fs]
filesystem_store_datadir = /var/db/glance/images/
[os_glance_staging_store]
filesystem_store_datadir = /var/db/glance/staging/
[os_glance_tasks_store]
filesystem_store_datadir = /var/db/glance/tasks/
''')
    og.as_user('glance', 'glance-manage db_sync')
    og.start('glance-api', 9292)
    images = og.GLANCE + '/images'
    status, _, _ = og.call('GET', images)
    og.check('glance-refuses-no-token', status == 401, status)
    demo = og.tok('demo', 'demo')
    status, _, _ = og.call('POST', images, demo, {
        'name': 'x', 'visibility': 'public', 'disk_format': 'raw',
        'container_format': 'bare'})
    og.check('glance-refuses-a-public-image-of-a-member', status == 403,
             status)
    payload = os.urandom(1 << 20)
    one, status = upload('guest-image', payload)
    og.check('glance-stores-an-image', status == 204, status)
    data = og.must(200, 'GET', one, demo)
    og.check('glance-image-is-active-and-intact', data['status'] == 'active'
             and data['os_hash_value'] == hashlib.sha512(payload).hexdigest(),
             data)
    status, _, raw = og.call('GET', one + '/file', demo)
    og.check('glance-returns-the-same-bytes', status == 200 and
             raw == payload, status)
    status, _, _ = og.call('GET', one, og.tok('nova', 'service'))
    og.check('glance-hides-it-from-another-project', status == 404, status)
    stored = os.listdir('/var/db/glance/images')
    og.must(204, 'DELETE', one, demo)
    og.check('glance-deletes-the-data', stored and
             not os.listdir('/var/db/glance/images'), stored)


def upload(name, payload, size=None, demo=None):
    demo = demo or og.tok('demo', 'demo')
    one = og.GLANCE + '/images/' + og.must(
        201, 'POST', og.GLANCE + '/images', demo, {
            'name': name, 'disk_format': 'raw',
            'container_format': 'bare'})['id']
    status, _, _ = og.call(
        'PUT', one + '/file', demo, data=payload,
        headers={'Content-Type': 'application/octet-stream',
                 'Content-Length': str(size or len(payload))})
    return one, status


def slow_upload():
    """An upload that takes 4 times the timeout of the gunicorn workers."""
    def body():
        for _ in range(20):
            time.sleep(1)
            yield bytes(4096)
    one, status = upload('slow', body(), 20 * 4096)
    if status == 204:
        status, _, data = og.call('GET', one, og.tok('demo', 'demo'))
        status = 204 if data['size'] == 20 * 4096 else -1
    og.remember(slow=status)
    print('slow upload:', status)
    og.call('DELETE', one, og.tok('demo', 'demo'))


def answer_during_uploads():
    """The status of a request while three uploads of 20 seconds run."""
    def body():
        for _ in range(20):
            time.sleep(1)
            yield bytes(4096)
    results = []
    demo = og.tok('demo', 'demo')
    threads = [threading.Thread(target=lambda n=n: results.append(upload(
        'parallel-%d' % n, body(), 20 * 4096, demo))) for n in range(3)]
    for t in threads:
        t.start()
    time.sleep(5)
    status, _, data = og.call('GET', og.GLANCE + '/images', demo, timeout=8)
    print('answer during uploads:', status, str(data)[:200])
    for t in threads:
        t.join()
    for one, _ in results:
        og.call('DELETE', one, demo)
    return status, data, [s for _, s in results]


def uploads_do_not_block():
    status, _, uploads = answer_during_uploads()
    og.check('glance-answers-during-uploads', status == 200, status)
    og.check('glance-stores-parallel-uploads', uploads == [204] * 3, uploads)


def uploads_block():
    status, data, uploads = answer_during_uploads()
    og.check('glance-control-one-thread-does-not-answer', status == 0 and
             'timed out' in str(data), (status, data))
    og.check('glance-control-one-thread-was-busy-not-dead',
             uploads == [204] * 3, uploads)


def slow_upload_works():
    slow_upload()
    og.check('glance-upload-longer-than-the-timeout',
             og.state()['slow'] == 204, og.state()['slow'])


def slow_upload_fails():
    slow_upload()
    og.check('glance-control-sync-worker-is-killed-in-the-same-upload',
             og.state()['slow'] != 204, og.state()['slow'])


def neutron():
    og.start_mariadb()
    og.database('neutron', 'neutron')
    og.configure(ETC + 'neutron/neutron.conf', [
        ('CHANGE_ME_DB', og.password('db-neutron')),
        ('password = CHANGE_ME', 'password = ' + og.password('neutron'))])
    og.as_user('neutron', 'neutron-db-manage '
               '--config-file %(e)sneutron/neutron.conf --config-file '
               '%(e)sneutron/plugins/ml2/ml2_conf.ini upgrade heads'
               % {'e': ETC})
    og.start('neutron-server', 9696)
    og.start('neutron-periodic-workers')
    nets = og.NEUTRON + '/networks'
    status, _, _ = og.call('GET', nets)
    og.check('neutron-refuses-no-token', status == 401, status)
    demo = og.tok('demo', 'demo')
    status, _, _ = og.call('POST', nets, demo, {'network': {
        'name': 'p', 'provider:network_type': 'flat',
        'provider:physical_network': 'physnet1'}})
    og.check('neutron-refuses-a-provider-network-of-a-member', status == 403,
             status)
    net = og.must(201, 'POST', nets, demo,
                  {'network': {'name': 'net1'}})['network']['id']
    subnet = og.must(201, 'POST', og.NEUTRON + '/subnets', demo, {'subnet': {
        'network_id': net, 'ip_version': 4,
        'cidr': '10.10.0.0/24'}})['subnet']['id']
    status, _, _ = og.call('POST', og.NEUTRON + '/ports', demo, {'port': {
        'network_id': net, 'binding:host_id': 'elsewhere'}})
    og.check('neutron-refuses-a-port-binding-of-a-member', status == 403,
             status)
    port = og.must(201, 'POST', og.NEUTRON + '/ports', demo,
                   {'port': {'network_id': net}})['port']['id']
    data = og.must(200, 'GET', og.NEUTRON + '/ports/' + port,
                   og.tok('admin', 'admin'))['port']
    og.check('neutron-gives-the-port-an-address',
             data['fixed_ips'][0]['ip_address'].startswith('10.10.0.'), data)
    og.check('neutron-leaves-the-port-unbound',
             data['binding:vif_type'] == 'unbound', data)
    status, _, _ = og.call('DELETE', nets + '/' + net, demo)
    og.check('neutron-keeps-a-network-in-use', status == 409, status)
    og.must(204, 'DELETE', og.NEUTRON + '/ports/' + port, demo)
    og.must(204, 'DELETE', og.NEUTRON + '/subnets/' + subnet, demo)
    og.must(204, 'DELETE', nets + '/' + net, demo)
    status, _, _ = og.call('GET', nets + '/' + net, demo)
    og.check('neutron-deletes-the-network', status == 404, status)


RANGES = ('service_plugins =', 'service_plugins = network_segment_range')


def neutron_ranges_on():
    og.configure(ETC + 'neutron/neutron.conf', [RANGES])
    og.check('neutron-ranges-configured', True)


def neutron_ranges_off():
    og.configure(ETC + 'neutron/neutron.conf', [RANGES[::-1]])
    og.check('neutron-ranges-not-configured', True)


def neutron_ranges():
    """Only the first worker writes the default ranges."""
    data = og.must(200, 'GET', og.NEUTRON + '/network_segment_ranges',
                   og.tok('admin', 'admin'))['network_segment_ranges']
    og.check('neutron-has-its-default-range', [
        (r['minimum'], r['maximum']) for r in data
        if r['network_type'] == 'vxlan' and r['default']] == [(1, 1000)],
        data)


def secrets():
    shown = og.secret_in_arguments()
    og.check('no-password-in-ps', not shown, shown)


def watch():
    """Look at ps(1) until the file argv[2] exists; names go to argv[2].seen.

    Each step of the setup runs under this, because a command that is given a
    password is gone when the setup is over.
    """
    seen, looks = set(), 0
    while not os.path.exists(sys.argv[2]):
        seen.update(og.secret_in_arguments())
        looks += 1
        time.sleep(0.1)
    with open(sys.argv[2] + '.seen', 'w') as f:
        f.write(' '.join(sorted(seen)))
    og.check('ps-was-watched', looks, looks)


def answers():
    """Every API answers an authorized request (after a restart)."""
    admin = og.tok('admin', 'admin')
    for name, url in (('placement', og.PLACEMENT + '/resource_providers'),
                      ('glance', og.GLANCE + '/images'),
                      ('neutron', og.NEUTRON + '/networks')):
        status, _, _ = og.call('GET', url, admin)
        og.check(name + '-answers-after-restart', status == 200, status)


og.main({f.__name__: f for f in (
    keystone_setup, keystone, keystone_restarted, keystone_rotates_keys, placement, glance,
    uploads_do_not_block, uploads_block, slow_upload_works,
    slow_upload_fails, neutron, neutron_ranges_on, neutron_ranges,
    neutron_ranges_off, secrets, watch, answers)})
