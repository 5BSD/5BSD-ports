#!/bin/sh
# Run only in one disposable two-CPU guest. Reports observations, not PASS.
set -eu
PATH=/sbin:/bin:/usr/sbin:/usr/bin
export PATH
refuse() { echo "RCTL experiment refused: $*" >&2; exit 2; }
[ "$#" = 3 ] || [ "$#" = 4 ] || refuse 'workdir, expected hostname, expected host UUID and optional all/rss mode required'
mode=${4:-all}
case "$mode" in all|rss) ;; *) refuse 'unknown matrix mode';; esac
work=$1; expected_name=$2; expected_uuid=$3
case "$expected_name" in 5bsd-ks1-?*) ;; *) refuse 'dedicated 5bsd-ks1-* guest required';; esac
[ "$(hostname)" = "$expected_name" ] || refuse 'hostname mismatch (never run on host)'
[ "$(sysctl -n kern.hostuuid)" = "$expected_uuid" ] || refuse 'host UUID mismatch'
case "$expected_uuid" in ????????-????-????-????-????????????) ;; *) refuse 'invalid UUID';; esac
case "$(sysctl -n kern.vm_guest)" in
 kvm|qemu|bhyve) ;;
 generic)
    # QEMU TCG with -cpu max can be reported as generic by this kernel.
    case "$(sysctl -n hw.model)" in
      'QEMU TCG CPU '*) ;;
      *) refuse 'generic VM without QEMU TCG CPU identity';;
    esac ;;
 *) refuse 'unsupported or non-VM system';;
esac
[ "$(id -u)" = 0 ] || refuse 'guest root required'
[ -f /tests/5bsd-cloud-disposable ] || refuse 'disposable guest marker missing'
[ "$(sysctl -n hw.ncpu)" = 2 ] || refuse 'two CPUs required'
[ "$(sysctl -n kern.racct.enable)" = 1 ] || refuse 'RACCT disabled'
getent passwd nobody >/dev/null || refuse 'nobody account missing'
case "$work" in /tmp/k-s1-?*) ;; *) refuse 'private /tmp/k-s1-* directory required';; esac
[ -d "$work" ] && [ ! -L "$work" ] || refuse 'work directory missing or symlink'
[ "$(realpath "$work")" = "$work" ] || refuse 'noncanonical work directory'
[ -x "$work/rctl-workload" ] && [ ! -L "$work/rctl-workload" ] || refuse 'workload missing or symlink'
[ ! -e "$work/results" ] && [ ! -L "$work/results" ] || refuse 'results already exist'
# Positional argument avoids interpreting caller paths as shell source.
SHELL=/bin/sh su -m nobody -c 'test -r "$1" && test -x "$1"' sh "$work/rctl-workload" ||
    refuse 'nobody cannot traverse/read/execute workload'
mkdir "$work/results"
parent=; child=; rule_added=0
cleanup() {
    cleanup_rc=0
    if [ -n "$child" ]; then
        if jail -r "$child"; then child=; else cleanup_rc=1; fi
    fi
    if [ -n "$parent" ]; then
        if [ "$rule_added" = 1 ]; then
            if rctl -r "jail:$parent"; then rule_added=0; else cleanup_rc=1; fi
        fi
        if jail -r "$parent"; then
            child=
            [ "$rule_added" = 1 ] || parent=
        else cleanup_rc=1; fi
    fi
    printf '%s\n' "$cleanup_rc" >> "$work/results/cleanup.status"
    return "$cleanup_rc"
}
on_exit() {
    exit_rc=$?
    trap - EXIT
    set +e
    cleanup
    cleanup_exit=$?
    [ "$cleanup_exit" = 0 ] || exit_rc=1
    printf '%s\n' "$exit_rc" > "$work/results/run.status"
    exit "$exit_rc"
}
trap on_exit EXIT
trap 'exit 125' HUP INT TERM
sysctl kern.racct > "$work/results/racct-config"
uname -a > "$work/results/kernel"
index=0
placements='direct nested'; kinds='cpu slow fast fork'
# A focused residency follow-up; do not repeat CPU/signal/VMEM cases.
if [ "$mode" = rss ]; then placements=direct; kinds=slow; fi
for placement in $placements; do
 for kind in $kinds; do
  case "$kind" in
   cpu) cases='none pcpu:deny=50 pcpu:throttle=50';;
   *) cases='none memoryuse:deny=67108864 memoryuse:sigkill=67108864 vmemoryuse:deny=67108864';;
  esac
  if [ "$mode" = rss ]; then cases='none memoryuse:deny=67108864'; fi
  for rule in $cases; do
   index=$((index+1)); out="$work/results/$index";mkdir "$out"
   newparent="ks1-$$-$index"
   jail -c name="$newparent" path=/ persist children.max=1 ip4=disable ip6=disable
   parent=$newparent
   target=$parent
   if [ "$placement" = nested ]; then
    newchild="$parent.child"
    jail -c name="$newchild" path=/ persist ip4=disable ip6=disable
    child=$newchild
    target=$child
   fi
   printf '%s\n' "$placement $kind $rule" > "$out/case"
   if [ "$rule" != none ]; then
    rc=0
    rctl -a "jail:$parent:$rule/jail" > "$out/add.stdout" 2> "$out/add.stderr" || rc=$?
    printf '%s\n' "$rc" > "$out/add.status"
    if [ "$rc" != 0 ]; then cleanup;continue;fi
    rule_added=1
   fi
   rctl "jail:$parent" > "$out/rules"
   rctl -u "jail:$parent" > "$out/usage.before"
   case "$kind" in
    cpu) set -- cpu 2 10;;
    slow) set -- memory 1 128 1024 50 2;;
    fast) set -- memory 1 128 65536 0 0;;
    fork) set -- memory 4 32 1024 0 2;;
   esac
   rc=0
   # This deadline is a hang bound, never a performance/enforcement assertion.
   timeout -k 5 90 jexec -u nobody "$target" "$work/rctl-workload" "$@" > "$out/workload.jsonl" 2> "$out/workload.stderr" || rc=$?
   printf '%s\n' "$rc" > "$out/workload.status"
   rctl -u "jail:$parent" > "$out/usage.after"
   cleanup
   if jls -j "ks1-$$-$index" jid >/dev/null 2>&1; then exit 1;fi
  done
 done
done
printf '%s\n' 'OBSERVATIONS_COMPLETE_NOT_ENFORCEMENT_VERDICT' > "$work/results/completed"
