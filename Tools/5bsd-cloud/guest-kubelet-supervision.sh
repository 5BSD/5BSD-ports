#!/bin/sh
# Only for the disposable cloud worker: kill/restart its kubelet, never its pods.
set -eu
[ -f /tests/5bsd-cloud-disposable ]
childfile=/var/run/kubelet.pid
supervisorfile=/var/run/kubelet.supervisor.pid
service kubelet onestatus
old=$(cat "$childfile")
supervisor=$(cat "$supervisorfile")
[ "$(ps -p "$old" -o comm=)" = kubelet ]
[ "$(ps -p "$supervisor" -o comm=)" = daemon ]
echo "before supervisor=$supervisor child=$old"
trap 'service kubelet start >/dev/null 2>&1 || true' EXIT
kill -TERM "$old"
n=0
while :; do
 new=$(cat "$childfile" 2>/dev/null || true)
 if [ -n "$new" ] && [ "$new" != "$old" ] && kill -0 "$new" 2>/dev/null; then break; fi
 n=$((n + 1)); [ "$n" -lt 60 ]; sleep 1
done
[ "$(cat "$supervisorfile")" = "$supervisor" ]
[ "$(ps -p "$new" -o comm=)" = kubelet ]
echo "SUPERVISOR_RESTART_PASS child=$new"
service kubelet stop
sleep 7
if service kubelet onestatus; then exit 1; fi
if kill -0 "$supervisor" 2>/dev/null; then exit 1; fi
if kill -0 "$new" 2>/dev/null; then exit 1; fi
[ ! -e "$supervisorfile" ]
[ ! -e "$childfile" ]
echo INTENTIONAL_STOP_PASS
service kubelet start
service kubelet onestatus
trap - EXIT
echo SUPERVISION_COMPLETE
