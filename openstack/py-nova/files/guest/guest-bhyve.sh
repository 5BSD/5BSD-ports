#!/bin/sh
# A real bhyve guest under Nova: boot, stop, start, soft and hard reboot,
# refused operations, delete.  Run it after guest-openstack.sh and
# guest-nova.sh in the same machine.
#
# usage: guest-bhyve.sh [DIRECTORY]   (root; default /root/vm-extra.d)
#
# The machine itself must be able to run guests: Intel VMX with extended page
# tables and unrestricted guest, or AMD SVM with nested paging and NRIPS.
# bhyve does not give these to its guests, so run this on real hardware or in
# a virtual machine whose hypervisor offers nested virtualization (KVM with
# nested=1 and -cpu host).  It needs 2 GB of memory and 5 GB of disk free, the
# UEFI firmware package (edk2-bhyve), and /rescue and /boot of the system,
# from which guest-image.sh makes the guest.
D=${1:-/root/vm-extra.d}
W=$(mktemp -d /tmp/bhyve.XXXXXX); chmod 755 "$W"
. "$D/lib.sh" || exit 2
cd / || exit 2
[ -f /root/openstack-guest.json ] || { fail "guest-nova.sh has not run"; finish BHYVE_GUEST; exit 1; }

kldload -n vmm nmdm
if [ "$(sysctl -n hw.vmm.vmx.initialized 2> /dev/null)" != 1 ] && [ "$(sysctl -n hw.vmm.svm.num_asids 2> /dev/null || echo 0)" -le 1 ]; then
	fail "this machine cannot run bhyve guests (no VT-x or AMD-V)"
	finish BHYVE_GUEST; exit 1
fi
yes install-firmware install_pkg edk2-bhyve
yes make-the-image sh "$D/guest-image.sh" "$W/guest.raw" || { finish BHYVE_GUEST; exit 1; }
yes libvirtd-restarts service libvirtd restart
yes nova-compute-restarts service nova-compute restart
steps compute.py compute_restarted

# Collect what the guest writes to its console.  Every start of the guest
# may use another nmdm(4) pair, so ask libvirt again each time.
: > /var/tmp/guest-console.log; : > "$W/collect"
virsh() { command virsh -c bhyve:///system "$@"; }
collect() {
	local dom dev
	while [ -e "$W/collect" ]; do
		dom=$(virsh list --name 2> /dev/null | head -1)
		dev=
		[ -n "$dom" ] && dev=$(virsh dumpxml "$dom" 2> /dev/null | sed -n "s/.*slave='\([^']*\)'.*/\1/p" | head -1)
		if [ -n "$dev" ]; then
			timeout 20 sh -c 'stty raw -echo; exec cat' < "$dev" >> /var/tmp/guest-console.log 2> /dev/null
		fi
		sleep 1
	done
}
collect &

steps compute.py boot "$W/guest.raw"
steps compute.py boot-1
steps compute.py stop
steps compute.py start
steps compute.py boot-2
steps compute.py reboot_soft
steps compute.py boot-3
steps compute.py reboot_hard
steps compute.py boot-4
# The guest must live through a restart of the services that manage it.
pid=$(pgrep -f '^bhyve: ')
yes nova-compute-restarts-under-the-guest service nova-compute restart
yes libvirtd-restarts-under-the-guest service libvirtd restart
steps compute.py compute_restarted
if [ -n "$pid" ] && [ "$pid" = "$(pgrep -f '^bhyve: ')" ]; then pass guest-survives-service-restarts; else fail "guest-survives-service-restarts ($pid)"; fi
steps compute.py refusals
steps compute.py remove
rm "$W/collect"
[ "$nfail" -eq 0 ] || tail -c 4000 /var/tmp/guest-console.log
finish BHYVE_GUEST
