#!/bin/sh
# Keystone, Placement, Glance and the Neutron API server, set up in a
# disposable machine as the package messages say.  No network is used.
#
# usage: guest-openstack.sh [DIRECTORY]   (root; default /root/vm-extra.d)
# The directory holds pkg-static, lib.sh, osguest.py, control.py and the
# archives, by their full names, of the packages below and of everything they
# depend on.  pkg add takes the dependencies from the same directory.
D=${1:-/root/vm-extra.d}
W=$(mktemp -d /tmp/openstack.XXXXXX); chmod 755 "$W"
. "$D/lib.sh" || exit 2
cd / || exit 2
E=/usr/local/etc

echo "== install"
for p in py312-keystone py312-openstack-placement py312-glance py312-neutron mariadb118-server mariadb118-client; do
	yes "install-$p" install_pkg "$p"
done
no install-of-a-missing-package install_pkg no-such-package
yes dependencies-complete "$D/pkg-static" check -d -a
command -v python3.12 > /dev/null || { fail "python3.12"; finish OPENSTACK_GUEST; exit 1; }

echo "== files"
private_config keystone $E/keystone/keystone.conf
private_config placement $E/placement/placement.conf
for f in api cache manage scrubber; do private_config glance $E/glance/glance-$f.conf; done
private_config neutron $E/neutron/neutron.conf
for a in keystone placement glance neutron; do
	yes "private-state-$a" mode_is "$a:$a 750" /var/db/$a
	yes "private-log-$a" mode_is "$a:$a 750" /var/log/$a
done

echo "== keystone"
# message_bootstrap: the lines from "(stty" to ")".  The password comes from
# the input; it must not be in the shell afterwards.
message_bootstrap() {
	"$D/pkg-static" info -qD py312-keystone | sed -n "/^ *(stty /,/RegionOne')/p" > "$W/bootstrap"
	grep -q 'keystone-manage bootstrap' "$W/bootstrap" || return 1
	echo 'echo "left=[$OS_BOOTSTRAP_PASSWORD]"' >> "$W/bootstrap"
	sed -n 's/.*"pw-admin": "\([^"]*\)".*/\1/p' /root/openstack-guest.json | sh "$W/bootstrap" > "$W/bootstrap.out" 2>&1
	cat "$W/bootstrap.out"
	grep -q '^left=\[\]$' "$W/bootstrap.out" && ! grep -q Traceback "$W/bootstrap.out"
}
# message_upgrade PACKAGE: the commands from "service ... stop" to the end.
message_upgrade() {
	"$D/pkg-static" info -qD "py312-$1" | sed -n '/^ *service .* stop$/,$p' | grep '^     ' | grep -v '^ *(back up' > "$W/upgrade"
	[ "$(grep -c "su -m" "$W/upgrade")" -gt 0 ] || return 1
	sh -ex "$W/upgrade" < /dev/null
}
off keystone 5000
off placement 8778
off glance-api 9292
off neutron-server 9696
off neutron-rpc-server -
off neutron-periodic-workers -
# A configuration that the account cannot read must stop the start.
chmod 600 $E/keystone/keystone.conf
no keystone-refuses-an-unreadable-configuration service keystone onestart
cp "$W/out" "$W/refusal"
yes keystone-says-why grep "cannot read" "$W/refusal"
chmod 640 $E/keystone/keystone.conf
steps control.py keystone
yes keystone-loopback loopback 5000
yes keystone-account runs_as keystone keystone.wsgi

restarted keystone 5000 keystone.wsgi.api
steps control.py keystone_restarted
steps control.py keystone_rotates_keys
# The commands of the package message, as they are printed.
yes keystone-message-bootstraps-and-forgets-the-password message_bootstrap

echo "== placement"
steps control.py placement
yes placement-loopback loopback 8778
yes placement-account runs_as placement placement.wsgi

echo "== glance"
steps control.py glance
yes glance-loopback loopback 9292
yes glance-account runs_as glance glance.wsgi
steps control.py uploads_do_not_block
sysrc glance_api_threads=1 > /dev/null
yes glance-restart-one-thread service glance-api restart
yes glance-listens-one-thread until_ok 60 loopback 9292
steps control.py uploads_block
sysrc glance_api_timeout=5 > /dev/null
yes glance-restart-short-timeout service glance-api restart
yes glance-listens until_ok 60 loopback 9292
steps control.py slow_upload_works
sysrc glance_api_gunicorn_args="--worker-class sync" > /dev/null
yes glance-restart-sync-worker service glance-api restart
yes glance-listens-sync until_ok 60 loopback 9292
steps control.py slow_upload_fails
sysrc -x glance_api_timeout glance_api_threads glance_api_gunicorn_args

echo "== neutron"
steps control.py neutron
yes neutron-loopback loopback 9696
yes neutron-account runs_as neutron neutron.wsgi
yes neutron-periodic-workers-run until_ok 60 runs_as neutron neutron-periodic-workers

echo "== stop and restart"
restarted placement 8778 placement.wsgi.api
restarted glance-api 9292 glance.wsgi.api
restarted neutron-server 9696 neutron.wsgi.api
steps control.py answers
steps control.py secrets

echo "== upgrade"
yes keystone-message-upgrades message_upgrade keystone
yes keystone-listens-after-upgrade until_ok 60 loopback 5000
yes glance-message-upgrades message_upgrade glance
yes glance-listens-after-upgrade until_ok 60 loopback 9292
yes placement-message-upgrades message_upgrade openstack-placement
yes placement-listens-after-upgrade until_ok 60 loopback 8778
yes neutron-message-upgrades message_upgrade neutron
yes neutron-listens-after-upgrade until_ok 60 loopback 9696
steps control.py answers
# The check for passwords must see one that is there.
sh -c 'sleep 60; :' sh "$(sed -n 's/.*"pw-admin": "\([^"]*\)".*/\1/p' /root/openstack-guest.json)" &
python3.12 "$D/control.py" secrets > "$W/control" 2>&1
if grep -q "^FAIL no-password-in-ps.*pw-admin" "$W/control"; then pass password-check-control; else fail password-check-control; fi
kill $! 2> /dev/null

finish OPENSTACK_GUEST
