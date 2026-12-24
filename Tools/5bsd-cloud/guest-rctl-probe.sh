#!/bin/sh
# Mechanism experiment only: this jail shares the disposable guest's root.
# Never run on a host. Does not establish Kubernetes or OCI limit enforcement.
set -eu
[ -f /tests/5bsd-cloud-disposable ]
[ "$(id -u)" = 0 ]
[ "$(sysctl -n kern.racct.enable)" = 1 ]
getent passwd nobody >/dev/null
work=${1:-/tmp/cloud-rctl-probe}
resource=${2:-memoryuse}
case "$work" in /tmp/cloud-rctl-probe|/tmp/cloud-rctl-reservation-*) ;; *) exit 2;; esac
case "$resource" in memoryuse) action=sigkill; hold=10;; swapuse) action=deny; hold=0;; *) exit 2;; esac
cd "$work"
name="cloud-rctl-probe-$$"
created=0
rule=0
cleanup() {
    if [ "$rule" = 1 ]; then rctl -r "jail:$name"; fi
    if [ "$created" = 1 ]; then jail -r "$name"; fi
}
trap cleanup EXIT
trap 'exit 125' HUP INT TERM
jail -c name="$name" path=/ persist ip4=disable ip6=disable
created=1
for abi in freebsd linux; do
    for test in unlimited control over; do
        amount=134217728
        if [ "$test" = control ]; then amount=16777216; fi
        if [ "$test" != unlimited ]; then
            rctl -a "jail:$name:$resource:$action=67108864/jail"
            rule=1
        fi
        rctl "jail:$name" > "$abi-$test.rules"
        set +e
        jexec -u nobody "$name" "$work/held-probe-$abi" allocate "$amount" "$hold" > "$abi-$test.stdout" 2> "$abi-$test.stderr"
        rc=$?
        set -e
        echo "$rc" > "$abi-$test.exit"
        echo "RCTL_CASE $abi $test exit=$rc"
        if [ "$rule" = 1 ]; then rctl -r "jail:$name"; rule=0; fi
        rctl "jail:$name" > "$abi-$test.after-rules"
        [ ! -s "$abi-$test.after-rules" ]
    done
done
jail -r "$name"
created=0
if jls -j "$name" jid >/dev/null 2>&1; then exit 1; fi
echo RCTL_PROBE_COMPLETE
