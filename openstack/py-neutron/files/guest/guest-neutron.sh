#!/bin/sh
# Neutron's RPC server and periodic tasks, in the disposable machine that
# guest-openstack.sh and guest-nova.sh have set up: a program makes the calls
# of an agent on the message bus.  No network is used.
#
# usage: guest-neutron.sh [DIRECTORY]   (root; default /root/vm-extra.d)
# The directory holds what guest-openstack.sh needs, and neutron_rpc.py.
D=${1:-/root/vm-extra.d}
W=$(mktemp -d /tmp/neutron.XXXXXX); chmod 755 "$W"
. "$D/lib.sh" || exit 2
cd / || exit 2
[ -f /root/openstack-guest.json ] || { fail "guest-openstack.sh has not run"; finish NEUTRON_GUEST; exit 1; }
yes the-bus-runs service rabbitmq status

echo "== RPC server"
off neutron-rpc-server -
steps neutron_rpc.py bus
private_config neutron /usr/local/etc/neutron/neutron.conf
yes neutron-server-on-the-bus service neutron-server restart
yes neutron-server-listens until_ok 60 loopback 9696
# neutron-server alone does not answer an agent.
steps neutron_rpc.py unanswered
sysrc neutron_rpc_server_enable=YES > /dev/null
yes neutron-rpc-server-starts service neutron-rpc-server start
steps neutron_rpc.py answered
yes neutron-rpc-server-account runs_as neutron neutron-rpc-server
yes neutron-rpc-server-log test -s /var/log/neutron/neutron-rpc-server.log
restarted neutron-rpc-server - neutron-rpc-server
steps neutron_rpc.py answered
yes rabbitmq-restarts-under-neutron service rabbitmq restart
steps neutron_rpc.py answered

echo "== periodic tasks"
steps neutron_rpc.py reservation
yes neutron-periodic-workers-stop service neutron-periodic-workers stop
sleep 150
steps neutron_rpc.py reservation_stays
yes neutron-periodic-workers-start service neutron-periodic-workers start
steps neutron_rpc.py reservation_goes
yes neutron-periodic-workers-account runs_as neutron neutron-periodic-workers
yes neutron-periodic-workers-log test -s /var/log/neutron/neutron-periodic-workers.log
restarted neutron-periodic-workers - neutron-periodic-workers

finish NEUTRON_GUEST
