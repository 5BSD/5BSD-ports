#!/bin/sh
# Dedicated disposable application-test guest; no CRI or kubelet is started.
set -eux
[ -f /tests/5bsd-cloud-disposable ]
PATH=/sbin:/bin:/usr/sbin:/usr/bin:/usr/local/bin:/rescue
export PATH
mount -uw /
hostname 5bsd-native-control-plane
ifconfig lo0 inet 127.0.0.1/8 up
ifconfig vtnet0 inet 10.0.2.15/24 up
ifconfig vtnet1 inet 172.30.56.1/24 up
route add default 10.0.2.2
mkdir -p /var/run/sshd /var/log /dev/fd
mount -t fdescfs fdescfs /dev/fd
/rescue/rescue ldconfig /lib /usr/lib /usr/local/lib
/usr/sbin/sshd -f /etc/ssh/sshd_config -E /var/log/sshd.log
printf 'NATIVE_CONTROL_PLANE_GUEST_SSH_STARTED\n'
while :; do sleep 60; done
