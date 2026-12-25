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
	yes "private-log-$a" mode_is "root:$a 750" /var/log/$a
	no "$a-makes-no-file-in-its-log-directory" su -m "$a" -c "touch /var/log/$a/new"
done

echo "== keystone"
# message_bootstrap PASSWORD: the lines of the message from "(stty" to ")".  The
# password comes from the input; it must not be in the shell afterwards.
message_bootstrap() {
	"$D/pkg-static" info -qD py312-keystone | sed -n "/^ *(stty /,/RegionOne')/p" > "$W/bootstrap"
	grep -q 'keystone-manage bootstrap' "$W/bootstrap" || return 1
	echo 'echo "status=$? left=[$OS_BOOTSTRAP_PASSWORD]"' >> "$W/bootstrap"
	echo "$1" | sh "$W/bootstrap" > "$W/bootstrap.out" 2>&1
	cat "$W/bootstrap.out"
	grep -q '^status=0 left=\[\]$' "$W/bootstrap.out"
}
# message_upgrade PACKAGE: the commands from "service ... stop" to the end.
message_upgrade() {
	"$D/pkg-static" info -qD "py312-$1" | sed -n '/^ *service .* stop$/,$p' | grep '^     ' | grep -v '^ *(back up' > "$W/upgrade"
	[ "$(grep -c "su -m" "$W/upgrade")" -gt 0 ] || return 1
	sh -ex "$W/upgrade" < /dev/null
}
watch_ps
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
steps control.py keystone_setup
# The commands of the package message, as they are printed; nothing else makes
# the administrator.
no keystone-control-no-bootstrap-without-a-password message_bootstrap ""
yes keystone-message-bootstraps-and-forgets-the-password message_bootstrap "$(password admin)"
steps control.py keystone
yes keystone-loopback loopback 5000
yes keystone-account runs_as keystone keystone.wsgi

restarted keystone 5000 keystone.wsgi.api
steps control.py keystone_restarted
steps control.py keystone_rotates_keys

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
# That check must not take a Glance that is not there for one that is busy.
yes glance-stops-for-the-control service glance-api stop
no glance-control-dead-is-not-busy python3.12 "$D/control.py" uploads_block
sysrc glance_api_timeout=5 > /dev/null
yes glance-start-short-timeout service glance-api start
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

# The first worker is known by a file; one of an earlier run must not count.
steps control.py neutron_ranges_on
touch /var/run/neutron/neutron_first_worker1
yes neutron-restart-with-ranges service neutron-server restart
yes neutron-listens-with-ranges until_ok 60 loopback 9696
steps control.py neutron_ranges
one_first_worker() { ls /var/run/neutron/neutron_first_worker*; [ "$(ls /var/run/neutron/neutron_first_worker* | wc -l)" -eq 1 ] && [ ! -e /var/run/neutron/neutron_first_worker1 ]; }
yes neutron-has-one-first-worker one_first_worker
no neutron-no-file-in-tmp sh -c 'ls /tmp/neutron_first_worker* /tmp/neutron_start_time*'
steps control.py neutron_ranges_off

watched_ps

echo "== start from another directory"
# A service must not take files of the directory in which it is started.
mkdir "$W/caller" "$W/mark"; chmod 1777 "$W/mark"
for f in gunicorn.conf.py gunicorn.py; do echo "open('$W/mark/$f', 'w').close()" > "$W/caller/$f"; done
su -m keystone -c "cd '$W/caller' && python3.12 -m gunicorn --check-config keystone.wsgi.api:application" > /dev/null 2>&1
yes control-gunicorn-takes-files-of-its-directory test -e "$W/mark/gunicorn.py"
rm -f "$W/mark"/*
for s in keystone:5000 placement:8778 glance-api:9292 neutron-server:9696; do
	yes "${s%:*}-starts-from-another-directory" sh -c "cd '$W/caller' && /usr/local/etc/rc.d/${s%:*} restart"
	yes "${s%:*}-listens-from-another-directory" until_ok 60 loopback "${s#*:}"
done
no services-take-no-file-of-the-directory sh -c "ls '$W/mark' | grep ."

echo "== stop and restart"
restarted placement 8778 placement.wsgi.api
restarted glance-api 9292 glance.wsgi.api
restarted neutron-server 9696 neutron.wsgi.api
steps control.py answers
steps control.py secrets

echo "== logs"
no no-log-is-named-after-a-module sh -c 'ls /var/log/*/__main__*'
for f in keystone/keystone placement/placement glance/glance-api neutron/neutron-server neutron/neutron-periodic-workers; do
	yes "log-$f" test -s /var/log/$f.log
done
for a in keystone placement glance neutron; do
	yes "newsyslog-takes-$a" newsyslog -F -f $E/newsyslog.conf.d/$a.conf
done
steps control.py answers
# Written after the rotation: gunicorn on the signal, the service by itself.
for f in keystone/access placement/access glance/access neutron/access; do
	yes "log-goes-on-$f" until_ok 20 grep 'HTTP/1' /var/log/$f.log
	yes "log-is-kept-$f" sh -c "bzcat /var/log/$f.log.0.bz2 | grep 'HTTP/1'"
	yes "log-mode-$f" mode_is "${f%/*}:${f%/*} 640" /var/log/$f.log
done
yes log-goes-on-placement grep 'GET /resource_providers' /var/log/placement/placement.log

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
sh -c 'sleep 60; :' sh "$(password admin)" &
python3.12 "$D/control.py" secrets > "$W/control" 2>&1
if grep -q "^FAIL no-password-in-ps.*pw-admin" "$W/control"; then pass password-check-control; else fail password-check-control; fi
kill $! 2> /dev/null

finish OPENSTACK_GUEST
