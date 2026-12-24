#!/bin/sh
# Disposable routed lab: exempt unmarked inter-pod traffic from bridge CNI SNAT.
set -eu
test -f /etc/5bsd-cloud-disposable
test "$(hostname)" = linux-matching-cp
ip -4 -o address show dev cluster0 | grep -F '172.30.57.1/24'
# The mark exclusion preserves kube-proxy's explicit SNAT decisions.
iptables -w 10 -t nat -C KUBE-MARK-MASQ -j MARK --set-xmark 0x4000/0x4000
ip route get 10.246.1.2 | grep -F 'via 172.30.57.4 dev cluster0'
if ! iptables -w 10 -t nat -C POSTROUTING -s 10.246.0.0/24 -d 10.246.0.0/16 -m mark ! --mark 0x4000/0x4000 -m comment --comment 5bsd-lab-routed-pods -j ACCEPT 2>/dev/null; then
    iptables -w 10 -t nat -I POSTROUTING 1 -s 10.246.0.0/24 -d 10.246.0.0/16 -m mark ! --mark 0x4000/0x4000 -m comment --comment 5bsd-lab-routed-pods -j ACCEPT
fi
iptables -w 10 -t nat -C POSTROUTING -s 10.246.0.0/24 -d 10.246.0.0/16 -m mark ! --mark 0x4000/0x4000 -m comment --comment 5bsd-lab-routed-pods -j ACCEPT
iptables-save -c -t nat
