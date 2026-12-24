#!/bin/sh
# kubelet-rdom-labels: the boot and runtime feature check of the 5BSD worker.
#
# Run by the kubelet rc script on every kubelet start (design
# kubernetes-e5-runtime-enforcement.md, 2.3 and 7).  It REPORTS and never
# enables: it prints, on stdout, the kubelet argument "--node-labels=..." that
# advertises the resource controls the runtime really enforces on this kernel,
# and nothing when there is nothing to advertise.  Every fact it used goes to
# stderr as one "rdom check:" line, which the rc script appends to the kubelet
# log.  It always exits 0: a worker whose runtime or kernel lacks a feature
# simply does not advertise it (the loud failure for a limit that cannot be
# applied is at CRI-O create, not here).
#
# A label is advertised only when ocijail says it enforces the control AND the
# running kernel has the bit it needs; a downgrade between starts is not seen
# by a running kubelet and is caught by the CRI-O handshake.
#
# With --pod-quota (E5-2) it prints instead "1" when the node nests CPU quotas
# (the runtime enforces cpu.nested AND the kernel has RDOM_CAP_CPU_BANDWIDTH and
# RDOM_CAP_CPU_NESTED: the same test as the label) and "0" otherwise, for every
# reason it would print no label.  The rc script hands it to the kubelet as
# KUBELET_FREEBSD_POD_CPU_QUOTA, which makes the kubelet send the pod's quota to
# the runtime; a runtime that cannot apply it still refuses the pod loudly.
#
# With --pod-memory (E5-3) it prints "1" when the node enforces memory limits
# (the runtime enforces memory.limit AND the kernel has RDOM_CAP_MEMORY: the
# same test as the memory label) and "0" otherwise.  The rc script hands it to
# the kubelet as KUBELET_FREEBSD_POD_MEMORY_LIMIT, which makes the kubelet send
# the pod's declared-all memory limit to the runtime (design 3.3, K12).
MODE=labels
[ "$1" = --pod-quota ] && MODE=pod-quota
[ "$1" = --pod-memory ] && MODE=pod-memory
OCIJAIL=${KUBELET_RDOM_OCIJAIL:-%%PREFIX%%/bin/ocijail}
SYSCTL=${KUBELET_RDOM_SYSCTL:-/sbin/sysctl}

say() { echo "rdom check: $*" >&2; }
# Nothing to advertise: no label, or "0" in the pod-quota mode.
nothing() { [ "$MODE" != labels ] && echo 0; exit 0; }

if [ ! -x "$OCIJAIL" ]; then
	say "no runtime at $OCIJAIL: no resource labels"
	nothing
fi
# `rdom check` fails (and still prints) when the kernel lacks a bit an enforced
# control needs, so its exit status is not used.
out=$("$OCIJAIL" rdom check 2>/dev/null)
kf=$(echo "$out" | sed -n 's/^kernel_features=//p')
enforce=$(echo "$out" | sed -n 's/^enforce=//p')
if [ -z "$kf" ]; then
	say "runtime has no resource-domain client (old ocijail): no resource labels"
	nothing
fi
ksys=$($SYSCTL -n kern.rdom.features 2>/dev/null)
[ -n "$ksys" ] || ksys=none
if [ "$kf" != "$ksys" ]; then
	say "mismatch: runtime reports kernel_features=$kf, sysctl kern.rdom.features=$ksys: no resource labels"
	nothing
fi
if [ "$ksys" = none ]; then
	say "kernel has no resource domains: no resource labels"
	nothing
fi
if [ "$enforce" = none ] || [ -z "$enforce" ]; then
	say "kernel_features=$ksys, the runtime enforces no resource control yet: no resource labels"
	nothing
fi

labels=""
add() { labels="${labels:+$labels,}$1"; }
quota=0
nested=0
memory=0
oldifs=$IFS
IFS=,
for control in $enforce; do
	case "$control" in
	cpu.quota) need=1 label="5bsd.io/cpu-quota=enforced" ;;
	cpu.nested) need=9 label="5bsd.io/cpu-quota-nested=enforced" ;;
	memory.limit) need=4 label="5bsd.io/memory-limit=enforced-swap-backed" ;;
	*) say "withheld: unknown enforced control $control"; continue ;;
	esac
	if [ $((ksys & need)) -ne "$need" ]; then
		say "withheld: $control needs kernel bit $need, kernel has $ksys"
		continue
	fi
	add "$label"
	[ "$control" = cpu.quota ] && quota=1
	[ "$control" = cpu.nested ] && nested=1
	[ "$control" = memory.limit ] && memory=1
done
IFS=$oldifs
if [ "$MODE" = pod-memory ]; then
	echo "$memory"
	exit 0
fi
if [ "$MODE" = pod-quota ]; then
	# Nesting is meaningful with the quota only (the runtime lists both).
	if [ "$nested" -eq 1 ] && [ "$quota" -eq 1 ]; then echo 1; else echo 0; fi
	exit 0
fi
# There is no CPU weight on this node; say so together with the quota.
[ "$quota" -eq 1 ] && add "5bsd.io/cpu-weight=none"
if [ -n "$labels" ]; then
	say "kernel_features=$ksys, advertising $labels"
	echo "--node-labels=$labels"
else
	say "kernel_features=$ksys: no resource labels"
fi
exit 0
