#!/bin/bash
# Diagnostic only: run inside the marked disposable Linux control-plane VM.
# Quiesce kubelet while leaving its containers running; always restore it.
set -eu
[ "$(id -u)" = 0 ]
[ -f /etc/5bsd-cloud-disposable ]
[ -f /etc/kubernetes/admin.conf ]
systemctl is-active --quiet kubelet
systemctl is-active --quiet containerd
restore_needed=0
restore() {
    if [ "$restore_needed" = 1 ]; then
        systemctl start kubelet
        systemctl is-active --quiet kubelet
        printf 'KUBELET_RESTORED_BY_EXIT_TRAP\n'
    fi
}
trap restore EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
printf 'RECOVERY_DIAGNOSTIC_BEGIN\n'
printf 'RECOVERY_DIAGNOSTIC_PID=%s\n' "$$"
date -u
cat /proc/pressure/cpu
restore_needed=1
systemctl stop kubelet
if systemctl is-active --quiet kubelet; then
    printf 'KUBELET_STOP_FAILED\n'
    exit 1
fi
printf 'KUBELET_QUIESCED_CONTAINERS_RETAINED\n'
healthy=0
deadline=$((SECONDS + 120))
while [ "$SECONDS" -lt "$deadline" ]; do
    date -u
    if timeout --kill-after=5s 15s kubectl --kubeconfig=/etc/kubernetes/admin.conf --request-timeout=5s get --raw=/readyz; then
        healthy=$((healthy + 1))
    else
        healthy=0
    fi
    printf '\nQUIESCENT_HEALTH_STREAK=%s\n' "$healthy"
    if [ "$healthy" -ge 3 ]; then break; fi
    sleep 5
done
cat /proc/pressure/cpu
systemctl start kubelet
systemctl is-active --quiet kubelet
restore_needed=0
printf 'KUBELET_RESTORED\n'
deadline=$((SECONDS + 120))
while [ "$SECONDS" -lt "$deadline" ]; do
    date -u
    if timeout --kill-after=5s 15s kubectl --kubeconfig=/etc/kubernetes/admin.conf --request-timeout=10s get --raw=/readyz; then
        printf '\nAPI_READY_AFTER_RESTORE\n'
        timeout --kill-after=5s 25s kubectl --kubeconfig=/etc/kubernetes/admin.conf --request-timeout=20s get nodes -o json
        exit 0
    fi
    sleep 5
done
printf 'API_RECOVERY_NOT_OBSERVED\n'
exit 1
