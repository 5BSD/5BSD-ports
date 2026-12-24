#!/bin/sh
# Disposable TCG lab startup allowance, not a workload test timeout.
set -eu
[ -f /etc/5bsd-cloud-disposable ]
[ "$(uname -s)" = Linux ] && [ "$(id -u)" = 0 ]
cpus=$(getconf _NPROCESSORS_ONLN)
case "$cpus" in ''|*[!0-9]*) echo 'Invalid CPU count' >&2; exit 64 ;; esac
[ "$cpus" -ge 1 ] && [ "$cpus" -le 16 ]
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
# Before package installation the drop-in is still useful, but the unit may
# not exist yet. Verify the effective property only when it is installed.
if systemctl cat containerd.service >/dev/null 2>&1; then
 systemctl show containerd -p TimeoutStartUSec
fi
