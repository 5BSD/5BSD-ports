#!/bin/sh
# Disposable integration guest, launched by the fixture PID 1.
set -eux
[ -f /tests/5bsd-cloud-disposable ]
PATH=/sbin:/bin:/usr/sbin:/usr/bin:/usr/local/bin:/rescue
export PATH
mount -uw /
hostname 5bsd-worker
ifconfig lo0 inet 127.0.0.1/8 up
ifconfig vtnet0 inet 10.0.2.15/24 up
ifconfig vtnet1 inet 172.30.55.2/24 up
route add default 10.0.2.2
sysctl net.inet.ip.forwarding=1
# Match the normal 5BSD rc.d/linux setup for unbranded Linux ELF files.
sysctl kern.elf64.fallback_brand=3
mkdir -p /var/run/sshd /var/log /var/db/containers/storage /var/run/containers/storage /dev/fd
mount -t fdescfs fdescfs /dev/fd
/rescue/rescue ldconfig /lib /usr/lib /usr/local/lib
/usr/sbin/sshd -f /etc/ssh/sshd_config -E /var/log/sshd.log
service crio start
service crio onestatus
echo WORKER_GUEST_SERVICES_STARTED
# Keep the parent shell alive while PID 1 reaps orphaned runtime processes.
while :; do sleep 60; done
