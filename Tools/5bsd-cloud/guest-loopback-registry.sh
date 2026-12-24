#!/bin/sh
# Disposable lab registry carried over authenticated loopback-only SSH forwards.
set -eu
PATH=/sbin:/bin:/usr/sbin:/usr/bin:/usr/local/sbin:/usr/local/bin
export PATH
test -f /tests/5bsd-cloud-disposable
enforce=$(sysctl -n kern.mac_capability_isolation.enforce)
test "$enforce" = 1
pods=$(crictl --runtime-endpoint unix:///var/run/crio/crio.sock --timeout 120s pods -q)
test -z "$pods"
pid=$(cat /var/run/crio.pid)
test "$(ps -p "$pid" -o comm=)" = crio
test ! -e /usr/local/etc/containers/registries.conf.d/99-5bsd-loopback-lab.conf
mkdir -p /usr/local/etc/containers/registries.conf.d
umask 022
set -C
cat > /usr/local/etc/containers/registries.conf.d/99-5bsd-loopback-lab.conf <<'EOF'
# HTTP only inside the disposable guest's authenticated SSH registry tunnel.
[[registry]]
location = "127.0.0.1:5000"
insecure = true
EOF
sha256 /usr/local/etc/containers/registries.conf.d/99-5bsd-loopback-lab.conf
# CRI-O caches registry configuration unless explicitly reloaded.
kill -HUP "$pid"
