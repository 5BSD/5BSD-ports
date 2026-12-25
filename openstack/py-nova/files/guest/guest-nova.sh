#!/bin/sh
# Nova's control plane with RabbitMQ and MariaDB, libvirt and nova-compute, in
# the disposable machine that guest-openstack.sh has set up.  No server is
# booted here: see guest-bhyve.sh.  No network is used.
#
# usage: guest-nova.sh [DIRECTORY]   (root; default /root/vm-extra.d)
# The directory holds what guest-openstack.sh needs, compute.py, and the
# archives of the packages below and of everything they depend on.
D=${1:-/root/vm-extra.d}
W=$(mktemp -d /tmp/nova.XXXXXX); chmod 755 "$W"
. "$D/lib.sh" || exit 2
cd / || exit 2
E=/usr/local/etc
[ -f /root/openstack-guest.json ] || { fail "guest-openstack.sh has not run"; finish NOVA_GUEST; exit 1; }

echo "== install"
for p in rabbitmq libvirt py312-nova; do yes "install-$p" install_pkg "$p"; done
yes dependencies-complete "$D/pkg-static" check -d -a
private_config nova $E/nova/nova.conf
yes private-state-nova mode_is "nova:nova 750" /var/db/nova
yes private-log-nova mode_is "nova:nova 750" /var/log/nova
for s in nova-conductor nova-scheduler nova-compute; do off $s -; done
off nova-api 8774

echo "== control plane"
steps compute.py bus
steps compute.py nova
private_config nova $E/nova/nova.conf
yes nova-api-loopback loopback 8774
for p in nova.wsgi.osapi_compute nova-conductor nova-scheduler; do yes "account-$p" runs_as nova "$p"; done
steps compute.py control_plane

echo "== restarts under the services"
yes rabbitmq-restarts service rabbitmq restart
steps compute.py after_bus_restart
yes mariadb-restarts service mysql-server restart
steps compute.py after_database_restart
restarted nova-api 8774 nova.wsgi.osapi_compute
restarted nova-conductor - bin/nova-conductor
restarted nova-scheduler - bin/nova-scheduler

echo "== compute"
yes libvirtd-off-by-default grep "^Cannot 'start'" "$(service libvirtd start > "$W/libvirtd" 2>&1; echo "$W/libvirtd")"
cat >> $E/libvirt/libvirtd.conf <<EOF
unix_sock_group = "nova"
unix_sock_rw_perms = "0770"
EOF
kldload -n vmm nmdm || echo "NOTE this machine cannot load vmm(4); no guest is started here"
sysrc libvirtd_enable=YES > /dev/null
yes libvirtd-starts service libvirtd start
virsh_as() { su -m "$1" -c "env HOME=/var/tmp virsh -c bhyve:///system version"; }
yes nova-may-use-libvirt until_ok 60 virsh_as nova
no nobody-may-use-libvirt virsh_as nobody
yes libvirtd-listens-on-no-port silent 16509
sed -i '' 's/^images_type = raw$/images_type = qcow2/' $E/nova/nova.conf
yes qcow2-configured grep '^images_type = qcow2$' $E/nova/nova.conf
steps compute.py refuses_qcow2
sed -i '' 's/^images_type = qcow2$/images_type = raw/' $E/nova/nova.conf
private_config nova $E/nova/nova.conf
steps compute.py compute
yes nova-compute-account runs_as nova bin/nova-compute
restarted nova-compute - bin/nova-compute
steps compute.py compute_restarted
yes libvirtd-restarts service libvirtd restart
yes nova-may-use-libvirt-again until_ok 60 virsh_as nova
steps compute.py compute_restarted
steps control.py secrets

finish NOVA_GUEST
