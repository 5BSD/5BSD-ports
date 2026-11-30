#!/bin/bash
# Guest-only service recovery; preserves data and uses the existing service policy.
set -eu
[ "$(id -u)" = 0 ] && [ -f /etc/5bsd-cloud-disposable ]
[ "$(uname -s)" = Linux ] && [ -f /etc/kubernetes/admin.conf ]
[ "$(systemctl show containerd -p KillMode --value)" = process ]
systemctl is-active --quiet kubelet
before=$(systemctl show containerd -p MainPID --value)
case "$before" in ''|0|*[!0-9]*) exit 65;; esac
printf 'BEFORE_CONTAINERD_PID=%s\n' "$before"
date -u
systemctl restart --no-block containerd
end=$((SECONDS + 120))
restarted=0
while [ "$SECONDS" -lt "$end" ]; do
 after=$(systemctl show containerd -p MainPID --value)
 if [ "$after" != 0 ] && [ "$after" != "$before" ] && systemctl is-active --quiet containerd; then restarted=1; break; fi
 sleep 3
done
systemctl show containerd -p ActiveState -p SubState -p MainPID -p KillMode
[ "$restarted" = 1 ] || { printf 'SERVICE_RECOVERY_NOT_OBSERVED\n'; exit 1; }
printf 'CONTAINERD_RESTART_OBSERVED\n'
systemctl is-active --quiet kubelet
end=$((SECONDS + 180))
while [ "$SECONDS" -lt "$end" ]; do
 if timeout -k 5 25 kubectl --kubeconfig=/etc/kubernetes/admin.conf --request-timeout=15s get --raw=/readyz; then
  printf '\nAPI_READY_AFTER_RUNTIME_RESTART\n'
  exit 0
 fi
 sleep 5
done
printf 'API_RECOVERY_NOT_OBSERVED\n'
exit 1
