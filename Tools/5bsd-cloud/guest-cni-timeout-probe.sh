#!/bin/sh
# Read-only with respect to lab services; starts and cleans up owned sleep daemons.
set -eu
[ -f /tests/5bsd-cloud-disposable ]
work=$(mktemp -d /tmp/5bsd-cni-timeout.XXXXXX)
printf 'PROBE_DIRECTORY=%s\n' "$work"
cleanup() {
 for name in default foreground; do
  if [ -f "$work/$name.pid" ]; then
   pid=$(cat "$work/$name.pid")
   case "$pid" in ''|*[!0-9]*) continue ;; esac
   if kill -0 "$pid" 2>/dev/null; then
    command=$(ps -p "$pid" -o command=)
    case "$command" in '/bin/sleep 30'|'sleep 30') kill -TERM "$pid" ;; *) echo UNEXPECTED_OWNED_PID_COMMAND; return 1 ;; esac
   fi
  fi
 done
}
trap cleanup EXIT
set +e
timeout -k 1 2 /usr/sbin/daemon -f -p "$work/default.pid" /bin/sleep 30
default_code=$?
set -e
printf 'DEFAULT_TIMEOUT_EXIT=%s\n' "$default_code"
[ "$default_code" = 124 ]
timeout --foreground -k 1 2 /usr/sbin/daemon -f -p "$work/foreground.pid" /bin/sleep 30
printf 'FOREGROUND_TIMEOUT_EXIT=0\n'
pid=$(cat "$work/foreground.pid")
kill -0 "$pid"
printf 'FOREGROUND_CHILD_ALIVE=yes\n'
cleanup
trap - EXIT
printf 'PROBE_PASS\n'
