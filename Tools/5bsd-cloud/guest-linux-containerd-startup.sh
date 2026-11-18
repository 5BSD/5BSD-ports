#!/bin/sh
# Disposable two-vCPU TCG lab startup allowance, not a workload test timeout.
set -eu
[ -f /etc/5bsd-cloud-disposable ]
[ "$(uname -s)" = Linux ] && [ "$(id -u)" = 0 ]
[ "$(getconf _NPROCESSORS_ONLN)" = 2 ]
dir=/etc/systemd/system/containerd.service.d
mkdir -p "$dir"
tmp=$(mktemp "$dir/.5bsd-startup.XXXXXX")
trap 'rm -f "$tmp"' EXIT HUP INT TERM
printf '%s\n' '# Managed by the 5BSD disposable TCG lab.' '[Service]' 'TimeoutStartSec=300' > "$tmp"
path="$dir/50-5bsd-tcg-startup.conf"
if [ -e "$path" ]; then
 cmp -s "$tmp" "$path" || { echo 'Unexpected existing lab drop-in' >&2; exit 64; }
else
 chmod 644 "$tmp"
 mv "$tmp" "$path"
fi
systemctl daemon-reload
systemctl show containerd -p TimeoutStartUSec
