#!/usr/bin/env python3
"""Guest runtime test of the packaged Glance image API.

Run as root in a disposable guest after py312-keystone and py312-glance are
installed.  It follows the packages' pkg-message: Keystone on SQLite, Glance
with the file store, schema created with glance-manage as the glance
account, service started through rc.d (gunicorn under daemon(8)).  It then
checks that:

  * a request without a token is refused (401) and a member may not make
    an image public (403);
  * a member creates an image, uploads data, sees it active with the
    upload's size and SHA-512 multihash, downloads the same bytes, and
    deletes it (404 afterwards), and the file store holds the data only
    while the image exists.

Waits are on events only (osguest.wait_ready); HTTP calls block without a
timeout, since the server owns the listener.
"""
import hashlib
import json
import os
import shutil
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from osguest import (PREFIX, as_user, call, dump_logs, run,  # noqa: E402
                     service_and_member, setup_keystone, token, wait_ready)

GLANCE = 'http://127.0.0.1:9292/v2'
ETC = PREFIX + '/etc/glance'
IMAGES = '/var/db/glance/images'


def raw(method, url, tok, data=None, content_type=None):
    headers = {'X-Auth-Token': tok}
    if content_type:
        headers['Content-Type'] = content_type
    try:
        with urlopen(Request(url, data=data, headers=headers, method=method)) as r:
            return r.status, r.read()
    except HTTPError as exc:
        return exc.code, exc.read()


def main():
    password = setup_keystone()
    status, admin, _ = token('admin', password, 'admin')
    assert status == 201 and admin
    service_pw, demo_pw = service_and_member(admin, 'glance')

    conf = """[DEFAULT]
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

[keystone_authtoken]
www_authenticate_uri = http://127.0.0.1:5000/v3
auth_url = http://127.0.0.1:5000/v3
auth_type = password
project_domain_name = Default
user_domain_name = Default
project_name = service
username = glance
password = %s

[paste_deploy]
flavor = keystone
""" % service_pw
    with open(ETC + '/glance-api.conf', 'w') as f:
        f.write(conf)
    os.chmod(ETC + '/glance-api.conf', 0o640)
    shutil.chown(ETC + '/glance-api.conf', 'root', 'glance')
    shutil.copy(ETC + '/glance-api-paste.ini.sample', ETC + '/glance-api-paste.ini')
    as_user('glance', 'glance-manage db_sync')
    run('sysrc', 'glance_api_enable=YES')
    run('service', 'glance-api', 'start')
    wait_ready('glance', 'glance_api')

    call('GET', GLANCE + '/images', None, expect=401)
    status, demo, _ = token('demo', demo_pw, 'demo')
    assert status == 201 and demo
    call('POST', GLANCE + '/images', demo, {
        'name': 'public-attempt', 'visibility': 'public',
        'disk_format': 'raw', 'container_format': 'bare'}, expect=403)
    print('PASS glance: no token 401, member may not create a public image 403',
          flush=True)

    _, _, image = call('POST', GLANCE + '/images', demo, {
        'name': '5bsd-guest-image', 'disk_format': 'raw',
        'container_format': 'bare'}, expect=201)
    assert image['status'] == 'queued', image
    payload = os.urandom(1 << 20)
    status, body = raw('PUT', GLANCE + '/images/%s/file' % image['id'], demo,
                       payload, 'application/octet-stream')
    assert status == 204, (status, body[:300])
    _, _, image = call('GET', GLANCE + '/images/' + image['id'], demo, expect=200)
    assert image['status'] == 'active', image
    assert image['size'] == len(payload), image
    assert image['os_hash_algo'] == 'sha512', image
    assert image['os_hash_value'] == hashlib.sha512(payload).hexdigest(), image
    assert os.listdir(IMAGES), 'file store is empty after upload'
    status, body = raw('GET', GLANCE + '/images/%s/file' % image['id'], demo)
    assert status == 200 and body == payload, (status, len(body))
    call('DELETE', GLANCE + '/images/' + image['id'], demo, expect=204)
    call('GET', GLANCE + '/images/' + image['id'], demo, expect=404)
    assert not os.listdir(IMAGES), os.listdir(IMAGES)
    print('PASS glance: member image created, 1 MiB uploaded, active with '
          'matching size and sha512, downloaded intact, deleted with its data',
          flush=True)

    run('service', 'glance-api', 'stop')
    run('service', 'keystone', 'stop')
    print('PASS glance-api guest runtime test', flush=True)


if __name__ == '__main__':
    try:
        main()
    finally:
        dump_logs(('keystone', 'glance'))
