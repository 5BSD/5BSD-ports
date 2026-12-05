"""Generate a lab-only persistent cluster-aware Linux pod egress NAT rule."""
import ipaddress


def render(node_cidr,cluster_cidr):
    node=ipaddress.IPv4Network(node_cidr,strict=True)
    cluster=ipaddress.IPv4Network(cluster_cidr,strict=True)
    if (node.prefixlen!=24 or not node.subnet_of(cluster) or cluster.prefixlen>16 or
            not cluster.subnet_of(ipaddress.IPv4Network('10.0.0.0/8')) or
            cluster.overlaps(ipaddress.IPv4Network('10.0.2.0/24'))):
        raise ValueError('disjoint lab pod /24 and cluster subnet required')
    rule='-t nat -s '+str(node)+' ! -d '+str(cluster)+' -o nat0 -j MASQUERADE'
    shell='''#!/bin/sh
set -eu
case "$1" in
 start) if /usr/sbin/iptables '''+rule+''' -C POSTROUTING 2>/dev/null; then :; else
          status=$?; test "$status" = 1 || exit "$status"
          /usr/sbin/iptables '''+rule+''' -A POSTROUTING
        fi ;;
 stop) if /usr/sbin/iptables '''+rule+''' -C POSTROUTING 2>/dev/null; then
         /usr/sbin/iptables '''+rule+''' -D POSTROUTING
       else status=$?; test "$status" = 1 || exit "$status"; fi ;;
 *) exit 64 ;;
esac
'''
    unit='''[Unit]
Description=5BSD disposable native lab external pod NAT
After=network-online.target
Wants=network-online.target
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/local/sbin/5bsd-native-egress start
ExecStop=/usr/local/sbin/5bsd-native-egress stop
[Install]
WantedBy=multi-user.target
'''
    return shell,unit
