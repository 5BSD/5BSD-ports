#!/bin/sh
# The unit tests of the changes that the OpenStack ports carry, run against
# the installed packages in a disposable machine.  No network is used.
#
# usage: guest-units.sh [DIRECTORY]   (root; default /root/vm-extra.d)
# The directory holds pkg-static, lib.sh and the archives of py312-nova, the
# packages below, and everything they depend on.  If py312-networking-5bsd is
# there too, the packages must have been built with FABRIC on.
D=${1:-/root/vm-extra.d}
W=$(mktemp -d /tmp/units.XXXXXX); chmod 755 "$W"
. "$D/lib.sh" || exit 2
cd / || exit 2

for p in nova os-ken ddt fixtures oslotest osprofiler requests-mock testresources testscenarios testtools wsgi-intercept; do
	"$D/pkg-static" info -e "py312-$p" || yes "install-$p" install_pkg "py312-$p"
done
mkdir "$W/home"; chown nobody "$W/home"
# units NAME ARGUMENTS: the arguments of unittest.  With no matching test
# unittest fails.
unit() { su -m nobody -c "cd '$W/home' && env HOME='$W/home' python3.12 -m unittest $1"; }
units() {
	yes "$1" unit "$2" && grep -E '^(Ran|OK)' "$W/out"
}
no units-control-no-such-test unit "-k no_such_test oslo_messaging.tests.drivers.test_amqpdriver"
units units-oslo.messaging "-k procfs -k dev_shm oslo_messaging.tests.drivers.test_amqpdriver"
units units-os-ken os_ken.tests.unit.lib.test_vsctl
L=nova.tests.unit.virt.libvirt
units units-nova "-k bhyve -k procfs -k before_device_or_network -k while_the_guest_still_runs -k existing -k without_managed_save $L.test_blockinfo $L.test_driver $L.test_guest $L.test_host $L.test_vif"
if ls "$D" | grep -q '^py312-networking-5bsd-'; then
	yes install-networking-5bsd install_pkg py312-networking-5bsd
	yes install-webtest install_pkg py312-webtest
	units units-networking-5bsd "discover -t /usr/local/lib/python3.12/site-packages -s /usr/local/lib/python3.12/site-packages/networking_5bsd/tests"
	units units-nova-fabric "-k bsd -k xml_after_plug nova.tests.unit.network.test_os_vif_util $L.test_config $L.test_driver $L.test_vif"
	units units-neutron-fabric "-k fabric -k 5bsd -k fenced -k update_port_status_if_revision neutron.tests.unit.agent.test_rpc neutron.tests.unit.plugins.ml2.test_plugin neutron.tests.unit.plugins.ml2.test_rpc"
fi
finish UNITS_GUEST
