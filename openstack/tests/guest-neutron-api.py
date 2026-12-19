#!/usr/bin/env python3
"""Guest runtime test of the packaged Neutron API server (API only).

Run as root in a disposable guest after py312-keystone, py312-neutron and
mariadb118-server are installed.  Neutron supports only MySQL/MariaDB (its
migrations do not run on SQLite and upstream dropped PostgreSQL), so the
test database is MariaDB, a test prerequisite rather than a dependency of
the Neutron package.  It follows
the packages' pkg-message: Keystone on SQLite, Neutron configured from its
samples with the ML2 plugin and no mechanism driver, schema created with
neutron-db-manage as the neutron account, service started through rc.d
(gunicorn under daemon(8)).  It then checks that:

  * a request without a token is refused (401) and a member may not make
    admin-only changes (provider attributes, port binding host: 403);
  * a member creates and deletes a network in its own project;
  * an admin creates a network, a subnet and a port, reads them back, the
    port has a fixed address from the subnet and stays unbound
    (binding:vif_type "unbound"), and everything deletes cleanly (404).

Waits are on events only (osguest.wait_ready); HTTP calls block without a
timeout, since the server owns the listener.
"""
import os
import secrets
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from osguest import (PREFIX, as_user, call, dump_logs, run,  # noqa: E402
                     service_and_member, setup_keystone, token, wait_log,
                     wait_ready)

NEUTRON = 'http://127.0.0.1:9696/v2.0'
ETC = PREFIX + '/etc/neutron'


def setup_mariadb(dbpw):
    run('sysrc', 'mysql_enable=YES')
    run('service', 'mysql-server', 'start')
    # The rc.d script does not wait for the server to accept connections;
    # its error log says when it does (or that it aborted).
    wait_log('/var/log/mysql/mysqld.err', '/var/run/mysql/mysqld.pid',
             r'ready for connections', r'\[ERROR\] Aborting')
    # root authenticates by unix_socket as the operating system's root.
    run('mysql', '-e',
        "CREATE DATABASE neutron CHARACTER SET utf8mb4; "
        "CREATE USER 'neutron'@'127.0.0.1' IDENTIFIED BY '%s'; "
        "GRANT ALL PRIVILEGES ON neutron.* TO 'neutron'@'127.0.0.1';" % dbpw)


def main():
    password = setup_keystone()
    status, admin, _ = token('admin', password, 'admin')
    assert status == 201 and admin
    service_pw, demo_pw = service_and_member(admin, 'neutron')

    dbpw = secrets.token_urlsafe(18)
    setup_mariadb(dbpw)

    conf = open(ETC + '/neutron.conf.sample').read()
    for old, new in (
            ('connection = mysql+pymysql://neutron:CHANGE_ME_DB@127.0.0.1/neutron',
             'connection = mysql+pymysql://neutron:%s@127.0.0.1/neutron' % dbpw),
            ('password = CHANGE_ME', 'password = ' + service_pw)):
        assert old in conf, old
        conf = conf.replace(old, new)
    for name, text in (('neutron.conf', conf),):
        with open(os.path.join(ETC, name), 'w') as f:
            f.write(text)
    shutil.copy(ETC + '/api-paste.ini.sample', ETC + '/api-paste.ini')
    shutil.copy(ETC + '/plugins/ml2/ml2_conf.ini.sample',
                ETC + '/plugins/ml2/ml2_conf.ini')
    os.chmod(ETC + '/neutron.conf', 0o640)
    shutil.chown(ETC + '/neutron.conf', 'root', 'neutron')

    as_user('neutron', 'neutron-db-manage --config-file %s/neutron.conf '
            '--config-file %s/plugins/ml2/ml2_conf.ini upgrade heads' % (ETC, ETC))
    run('sysrc', 'neutron_server_enable=YES')
    run('service', 'neutron-server', 'start')
    wait_ready('neutron', 'neutron_server')

    nets = NEUTRON + '/networks'
    call('GET', nets, None, expect=401)
    status, demo, _ = token('demo', demo_pw, 'demo')
    assert status == 201 and demo
    call('POST', nets, demo, {'network': {
        'name': 'demo-provider', 'provider:network_type': 'flat',
        'provider:physical_network': 'physnet1'}}, expect=403)
    _, _, data = call('POST', nets, demo, {'network': {'name': 'demo-net'}},
                      expect=201)
    demo_net = data['network']['id']
    call('POST', NEUTRON + '/ports', demo, {'port': {
        'network_id': demo_net, 'binding:host_id': 'somehost'}}, expect=403)
    call('DELETE', nets + '/' + demo_net, demo, expect=204)
    print('PASS neutron: no token 401, member denied provider network and '
          'port binding (403), member network created and deleted', flush=True)

    _, _, data = call('POST', nets, admin, {'network': {'name': 'net1'}},
                      expect=201)
    net = data['network']
    assert net['provider:network_type'] == 'vxlan', net
    _, _, data = call('POST', NEUTRON + '/subnets', admin, {'subnet': {
        'network_id': net['id'], 'ip_version': 4, 'cidr': '10.10.0.0/24',
        'name': 'subnet1'}}, expect=201)
    subnet = data['subnet']
    _, _, data = call('POST', NEUTRON + '/ports', admin, {'port': {
        'network_id': net['id'], 'name': 'port1'}}, expect=201)
    port = data['port']
    _, _, data = call('GET', NEUTRON + '/ports/' + port['id'], admin, expect=200)
    port = data['port']
    assert port['binding:vif_type'] == 'unbound', port
    assert port['fixed_ips'][0]['subnet_id'] == subnet['id'], port
    assert port['fixed_ips'][0]['ip_address'].startswith('10.10.0.'), port
    _, _, data = call('GET', nets + '/' + net['id'], admin, expect=200)
    assert data['network']['subnets'] == [subnet['id']], data
    call('DELETE', NEUTRON + '/ports/' + port['id'], admin, expect=204)
    call('DELETE', NEUTRON + '/subnets/' + subnet['id'], admin, expect=204)
    call('DELETE', nets + '/' + net['id'], admin, expect=204)
    call('GET', nets + '/' + net['id'], admin, expect=404)
    print('PASS neutron: admin network, subnet and port created and read, '
          'port unbound with an address from the subnet, all deleted', flush=True)

    run('service', 'neutron-server', 'stop')
    run('service', 'keystone', 'stop')
    run('service', 'mysql-server', 'stop')
    print('PASS neutron-server API guest runtime test', flush=True)


if __name__ == '__main__':
    try:
        main()
    finally:
        dump_logs(('keystone', 'neutron'))
