#!/bin/sh
# E5-2 guest checks: the POD-LEVEL CPU quota (nested quotas) through the real ocijail
# and the real /dev/rdom on a kernel with RDOM_CAP_CPU_NESTED
# (run by vm-provider.sh as EXTRA_SCRIPT, as root, before the suites).  Every
# verdict is one greppable line "E52_<LABEL>_<NAME>=PASS|FAIL ..."; the final
# line of each suite is "E52_<LABEL>_VERDICT=PASS|FAIL|UNJUDGED".
#
# The suite runs twice: with the shipped ocijail (label REAL), which must
# pass, and with the mutation build (label MUT, OCIJAIL_TEST_SKIP_RDOM_POLICY,
# compile-time only), which must FAIL the enforcement checks (design 6).
D=/root/vm-extra.d
R=/tmp/kyua-results/e52
mkdir -p "$R"
echo "E52_BEGIN"
uname -a
sysctl kern.rdom 2>&1 | sed 's/^/E52_SYSCTL: /'
sysctl -n hw.ncpu | sed 's/^/E52_NCPU: /'

SPIN=8          # spinning processes per container
WINDOW=20       # seconds per measurement

# ---- helpers ---------------------------------------------------------------
NCPU=$(sysctl -n hw.ncpu)
mul() { awk -v a="$1" -v k="$2" 'BEGIN { printf "%.3f", a * k }'; }
# $O and $DB are set by run_suite.
res()    { "$O" --root "$DB" resources "$1" 2>&1; }
field()  { res "$1" | grep -o "\"$2\":[-0-9a-z.]*" | head -1 | cut -d: -f2; }
usage()  { field "$1" usage_ns; }
rate() { # id seconds -> CPUs used over the window (3 decimals)
	u1=$(usage "$1"); t1=$(date +%s); sleep "$2"; u2=$(usage "$1"); t2=$(date +%s)
	awk -v a="$u1" -v b="$u2" -v t=$((t2 - t1)) 'BEGIN { printf "%.3f", (b - a) / (t * 1e9) }'
}
ge() { awk -v a="$1" -v b="$2" 'BEGIN { exit !(a >= b) }'; }
le() { awk -v a="$1" -v b="$2" 'BEGIN { exit !(a <= b) }'; }
verdict() { # name PASS|FAIL detail
	echo "E52_${LABEL}_$1=$2 $3"
	[ "$2" = PASS ] || FAILED=$((FAILED + 1))
}
check() { # name detail cmd...
	n=$1; d=$2; shift 2
	if "$@"; then verdict "$n" PASS "$d"; else verdict "$n" FAIL "$d"; fi
}
diag() { # what: processes, jails and the create logs, for a failed run
	echo "E52_${LABEL}_DIAG_BEGIN $1"
	ps -axo pid,jid,state,time,command 2>&1 | grep -v "ps -axo" | cut -c1-110 | sed "s/^/E52_${LABEL}_DIAG_PS: /" | head -40
	jls 2>&1 | cut -c1-120 | sed "s/^/E52_${LABEL}_DIAG_JLS: /" | head -10
	for f in "$R"/$LABEL.create.*.log; do [ -s "$f" ] && { echo "E52_${LABEL}_DIAG_LOG $f"; head -c 600 "$f"; echo; }; done
}
domains() { "$D/rdom-conformance" list 2>&1; }
count()   { sysctl -n kern.rdom.count; }

mkbundle() { # dir cpu-json [parent-id]
	b=$1; mkdir -p "$b/root/dev"
	if [ ! -d "$SHARED/rescue" ]; then cp -a /rescue "$SHARED/rescue"; fi
	[ -d "$b/root/rescue" ] || cp -al "$SHARED/rescue" "$b/root/rescue"
	ann=""
	[ -z "$3" ] || ann="\"org.freebsd.parentJail\":\"$3\""
	[ -z "$4" ] || ann="${ann:+$ann,}\"io.5bsd.resources.rdom\":\"$4\""
	cmd='i=0; while [ $i -lt '$SPIN' ]; do (while :; do :; done) & i=$((i+1)); done; wait'
	[ -n "$SPINCMD" ] && cmd=$SPINCMD
	cat > "$b/config.json" <<JSON
{"ociVersion":"1.0.2","process":{"terminal":false,"user":{"uid":0,"gid":0},"args":["/rescue/sh","-c","$cmd"],"env":["PATH=/rescue"],"cwd":"/"},"root":{"path":"root"},"mounts":[{"destination":"/dev","type":"devfs","source":"devfs"}],"linux":{"resources":{"cpu":$2}},"annotations":{$ann}}
JSON
}
mkidle() { # dir id parent-less idle infra container
	b=$1; mkdir -p "$b/root/dev"
	cpu=${2:-'{"shares":2,"quota":-1,"period":100000}'}
	if [ ! -d "$SHARED/rescue" ]; then cp -a /rescue "$SHARED/rescue"; fi
	[ -d "$b/root/rescue" ] || cp -al "$SHARED/rescue" "$b/root/rescue"
	cat > "$b/config.json" <<JSON
{"ociVersion":"1.0.2","process":{"terminal":false,"user":{"uid":0,"gid":0},"args":["/rescue/sh","-c","sleep 100000"],"env":["PATH=/rescue"],"cwd":"/"},"root":{"path":"root"},"mounts":[{"destination":"/dev","type":"devfs","source":"devfs"}],"linux":{"resources":{"cpu":$cpu}}}
JSON
}
newid() { printf '%s' "$1" | awk '{ s = $0; while (length(s) < 64) s = s "x"; print substr(s, 1, 64) }'; }
up() { # id bundle: create and start, 0 on success
	"$O" --root "$DB" create --bundle "$2" "$1" > "$R/$LABEL.create.$1.log" 2>&1 || return 1
	"$O" --root "$DB" start "$1" >> "$R/$LABEL.create.$1.log" 2>&1
}
down() { "$O" --root "$DB" kill "$1" KILL >/dev/null 2>&1; "$O" --root "$DB" delete --force "$1" >/dev/null 2>&1; }

run_suite() { # label binary
	LABEL=$1; O=$2; FAILED=0; UNJUDGED=0
	DB=/tmp/e52-state-$LABEL; SHARED=/tmp/e52-shared; mkdir -p "$DB" "$SHARED"
	: > "$DB/.ocijail-state.lock"
	base=$(count)
	# The runtime root domain 5bsd-cri is made by the first create and kept by design.
	rootmade=0; domains | grep -q "no 5bsd-cri" && rootmade=1
	echo "E52_${LABEL}_BEGIN binary=$O"
	"$O" features | grep -o '"enforce[^]]*]' | sed "s/^/E52_${LABEL}_FEATURES: /"
	check FEATURES_ENFORCE_NESTED "ocijail lists cpu.nested" sh -c '"$0" features | grep -q "cpu.nested"' "$O"
	bits=$(sysctl -n kern.rdom.features)
	[ $((bits & 9)) -eq 9 ] && verdict KERNEL_BITS PASS "kern.rdom.features=$bits has RDOM_CAP_CPU_BANDWIDTH and RDOM_CAP_CPU_NESTED" \
		|| verdict KERNEL_BITS FAIL "kern.rdom.features=$bits"

	# A pod with a quota of one CPU; one container ABOVE it (4 CPUs, 8 spinners),
	# one without a quota (4 spinners).  The pod binds: the two together get ~1 CPU.
	POD=$(newid pod); C1=$(newid c1); C2=$(newid c2)
	BP=/tmp/e52-b-$LABEL-pod; rm -rf "$BP"; mkidle "$BP" '{"shares":2,"quota":100000,"period":100000}'
	SPINCMD=; B1=/tmp/e52-b-$LABEL-c1; B2=/tmp/e52-b-$LABEL-c2; rm -rf "$B1" "$B2"
	mkbundle "$B1" '{"shares":2,"quota":400000,"period":100000}' "$POD"
	SPINCMD='i=0; while [ $i -lt 4 ]; do (while :; do :; done) & i=$((i+1)); done; wait'
	mkbundle "$B2" '{"shares":2,"quota":-1,"period":100000}' "$POD"
	SPINCMD=
	if up "$POD" "$BP" && up "$C1" "$B1" && up "$C2" "$B2"; then
		sleep 5
		diag after-start
		domains | sed "s/^/E52_${LABEL}_PODTREE: /" | cut -c1-60
		pr() { "$O" --root "$DB" resources --pod "$POD"; }
		pf() { pr | grep -o "\"$1\":[-0-9a-z.]*" | head -1 | cut -d: -f2; }
		[ "$(pf quota_us)" = 100000 ] && verdict POD_QUOTA_READBACK PASS "pod quota 100000us" || verdict POD_QUOTA_READBACK FAIL "$(pr | cut -c1-300)"
		[ "$(field "$C1" quota_us)" = 400000 ] && verdict CTR_ABOVE_POD_READBACK PASS "container quota 400000us above the pod's" || verdict CTR_ABOVE_POD_READBACK FAIL "$(res "$C1" | cut -c1-300)"
		res "$C1" | grep -q "\"effective\":{\"key\":\"$POD\"" && verdict EFFECTIVE_IS_THE_POD PASS "effective quota is the pod's level" \
			|| verdict EFFECTIVE_IS_THE_POD FAIL "$(res "$C1" | cut -c1-400)"
		# Two independent readings per window (RU and RB, as in guest-e51.sh): RU is what rdom
		# charged the domain, RB is how busy the whole guest was (kern.cp_time), which does not
		# depend on rdom.  The gates are RELATIVE, within this guest and run, and two-sided: no
		# absolute CPU number is asserted, and a domain that is not charged cannot pass a bound.
		pusage()  { pf usage_ns; }
		c1usage() { usage "$C1"; }
		mw() { # usage-function seconds -> RU, RB
			u1=$($1 2>/dev/null); c1=$(sysctl -n kern.cp_time); t1=$(date +%s)
			sleep "$2"
			u2=$($1 2>/dev/null); c2=$(sysctl -n kern.cp_time); t2=$(date +%s)
			RU=$(awk -v a="${u1:-0}" -v b="${u2:-0}" -v t=$((t2 - t1)) 'BEGIN { printf "%.3f", (b - a) / (t * 1e9) }')
			RB=$(awk -v a="$c1" -v b="$c2" -v n="$NCPU" 'BEGIN { split(a, x, " "); split(b, y, " "); tot = 0; for (i = 1; i <= 5; i++) tot += y[i] - x[i]; busy = tot - (y[5] - x[5]); printf "%.3f", n * busy / tot }')
			# RT: the guest's own ticks against what stathz should have delivered (guest-e51.sh, review 2
			# R-M3): below ~0.9 the guest was starved by its host and cp_time is lossy.
			SH=$(sysctl -n kern.clockrate | sed -n 's/.*stathz = \([0-9]*\).*/\1/p')
			RT=$(awk -v a="$c1" -v b="$c2" -v n="$NCPU" -v sh="${SH:-127}" -v t=$((t2 - t1)) 'BEGIN { split(a, x, " "); split(b, y, " "); tot = 0; for (i = 1; i <= 5; i++) tot += y[i] - x[i]; printf "%.3f", tot / (sh * n * t) }')
		}
		# Phase A: pod 1.0, 12 spinners (the pod's charge, then the 4-CPU container's charge).
		mw pusage $WINDOW; RU_A=$RU; RB_A=$RB; RT_A=$RT
		mw c1usage 10; RUC_A=$RU; RBC_A=$RB
		echo "E52_${LABEL}_RATE_POD_ONE_CPU: pod charged $RU_A, guest busy $RB_A of $NCPU (pod quota 1.0, 12 spinners); container-above-pod charged $RUC_A, busy $RBC_A"
		thr=$(pf nr_throttled)
		[ "${thr:-0}" -gt 0 ] 2>/dev/null && verdict POD_THROTTLED PASS "pod nr_throttled=$thr" || verdict POD_THROTTLED FAIL "pod nr_throttled=$thr"

		# update the pod quota through ocijail on the infra container: raise, lower, clear
		echo '{"cpu":{"quota":300000,"period":100000}}' | "$O" --root "$DB" update "$POD" --resources - > "$R/$LABEL.podupdate1.json" 2>&1
		s=$?
		[ "$s" = 0 ] && [ "$(pf quota_us)" = 300000 ] && verdict POD_UPDATE_RAISE PASS "pod quota 300000us" || verdict POD_UPDATE_RAISE FAIL "exit $s: $(cut -c1-200 "$R/$LABEL.podupdate1.json")"
		sleep 2; mw pusage $WINDOW; RU_B=$RU; RB_B=$RB; RT_B=$RT
		echo "E52_${LABEL}_RATE_POD_THREE_CPU: pod charged $RU_B, guest busy $RB_B (quota 3.0)"
		echo '{"cpu":{"quota":20000,"period":100000}}' | "$O" --root "$DB" update "$POD" --resources - > /dev/null 2>&1
		[ "$(pf quota_us)" = 20000 ] && [ "$(field "$C1" quota_us)" = 400000 ] && verdict POD_UPDATE_BELOW_CHILD PASS "pod 20000us below the container's 400000us, container untouched" \
			|| verdict POD_UPDATE_BELOW_CHILD FAIL "pod $(pf quota_us) container $(field "$C1" quota_us)"
		sleep 2; mw pusage $WINDOW; RU_C=$RU; RB_C=$RB; RT_C=$RT
		echo "E52_${LABEL}_RATE_POD_FIFTH: pod charged $RU_C, guest busy $RB_C (quota 0.2)"
		echo '{"cpu":{"quota":-1}}' | "$O" --root "$DB" update "$POD" --resources - > /dev/null 2>&1
		[ "$(pf quota_us)" = -1 ] && [ "$(field "$C1" quota_us)" = 400000 ] && verdict POD_UPDATE_CLEAR PASS "pod quota cleared, the container keeps 400000us" || verdict POD_UPDATE_CLEAR FAIL "pod $(pf quota_us) container $(field "$C1" quota_us)"
		# Phase D: the pod's quota is cleared (its group is no longer charged), the container's own
		# 4 CPU quota binds.
		sleep 2; mw c1usage $WINDOW; RUC_D=$RU; RB_D=$RB
		echo "E52_${LABEL}_RATE_OUTER_CLEARED: container charged $RUC_D, guest busy $RB_D (the container's 4 CPU quota binds now)"
		# refusals leave the kernel as it was
		for bad in '{"cpu":{"quota":999}}' '{"cpu":{"period":999}}' '{"cpu":{"quota":50000,"period":1000001}}'; do
			echo "$bad" | "$O" --root "$DB" update "$POD" --resources - > /dev/null 2>&1
			s=$?
			[ "$s" != 0 ] && [ "$(pf quota_us)" = -1 ] && verdict POD_BAD_REFUSED PASS "$bad refused (exit $s), pod quota still unlimited" || verdict POD_BAD_REFUSED FAIL "$bad exit $s pod quota $(pf quota_us)"
		done
		# Phase E: no quota anywhere: the unthrottled reference of this guest and run.
		echo '{"cpu":{"quota":-1}}' | "$O" --root "$DB" update "$C1" --resources - > /dev/null 2>&1
		sleep 2; mw pusage 10; RB_UNL=$RB
		echo "E52_${LABEL}_RATE_UNLIMITED: guest busy $RB_UNL CPUs of $NCPU (no quota anywhere, 12 spinners)"
		ge "$RB_UNL" 3.0 && verdict UNLIMITED_BUSY PASS "guest busy $RB_UNL >= 3.0 of $NCPU unlimited" || verdict UNLIMITED_BUSY FAIL "guest busy $RB_UNL"
		# Phase F: pod 2.0, container 0.5: the container binds.
		echo '{"cpu":{"quota":200000,"period":100000}}' | "$O" --root "$DB" update "$POD" --resources - > /dev/null 2>&1
		echo '{"cpu":{"quota":50000,"period":100000}}' | "$O" --root "$DB" update "$C1" --resources - > /dev/null 2>&1
		res "$C1" | grep -q "\"effective\":{\"key\":\"$C1\"" && verdict EFFECTIVE_IS_THE_CONTAINER PASS "container 0.5 under pod 2.0: the container binds" || verdict EFFECTIVE_IS_THE_CONTAINER FAIL "$(res "$C1" | cut -c1-400)"
		sleep 2; mw c1usage $WINDOW; RUC_F=$RU; RB_F=$RB
		echo "E52_${LABEL}_RATE_CTR_BELOW_POD: container charged $RUC_F, guest busy $RB_F (container 0.5 under pod 2.0)"

		# The verdicts.  RELATIVE and two-sided (review M2).
		le "$RB_A" "$(mul "$RB_UNL" 0.4)" && verdict POD_BUSY_THROTTLED PASS "pod 1.0: guest busy $RB_A <= 0.4 of the unthrottled $RB_UNL" \
			|| verdict POD_BUSY_THROTTLED FAIL "pod 1.0: guest busy $RB_A vs unthrottled $RB_UNL"
		ge "$RU_A" 0.4 && verdict POD_RATE_ENFORCED PASS "pod charged $RU_A >= 0.4 for quota 1.0 (and busy below)" || verdict POD_RATE_ENFORCED FAIL "pod charged $RU_A"
		{ awk -v a="$RB_C" -v b="$RB_A" -v c="$RB_B" 'BEGIN { exit !(a < b && b < c && c >= 1.5 * b) }'; } \
			&& verdict POD_RATE_RAISED PASS "busy $RB_C (0.2) < $RB_A (1.0) < $RB_B (3.0), 3x quota gave >= 1.5x" \
			|| verdict POD_RATE_RAISED FAIL "busy $RB_C / $RB_A / $RB_B"
		{ awk -v c="$RB_C" -v a="$RB_A" -v u="$RU_C" 'BEGIN { exit !(c <= 0.5 * a && u >= 0.05) }'; } \
			&& verdict POD_RATE_LOWERED PASS "pod 0.2: busy $RB_C <= half of the 1.0 run's $RB_A, charged $RU_C > 0" \
			|| verdict POD_RATE_LOWERED FAIL "pod 0.2: busy $RB_C vs $RB_A, charged $RU_C"
		{ awk -v u="$RUC_A" -v b="$RBC_A" -v un="$RB_UNL" 'BEGIN { exit !(u >= 0.1 && u <= b + 0.2 && b <= 0.5 * un) }'; } \
			&& verdict CTR_ABOVE_POD_BOUND PASS "4-CPU container under a 1 CPU pod: charged $RUC_A (> 0, <= busy $RBC_A + 0.2), busy <= half of $RB_UNL" \
			|| verdict CTR_ABOVE_POD_BOUND FAIL "charged $RUC_A busy $RBC_A unthrottled $RB_UNL"
		{ awk -v d="$RB_D" -v a="$RB_A" -v ud="$RUC_D" -v ua="$RUC_A" 'BEGIN { exit !(d >= 1.5 * a && ud >= 1.5 * ua) }'; } \
			&& verdict RATE_AFTER_OUTER_CLEARED PASS "pod cleared: busy $RB_D >= 1.5x $RB_A, the container's charge $RUC_D >= 1.5x $RUC_A" \
			|| verdict RATE_AFTER_OUTER_CLEARED FAIL "busy $RB_D vs $RB_A, charged $RUC_D vs $RUC_A"
		{ awk -v f="$RUC_F" -v d="$RUC_D" -v b="$RB_F" 'BEGIN { exit !(f >= 0.05 && f <= 0.5 * d && f <= b + 0.2) }'; } \
			&& verdict CTR_BELOW_POD_RATE PASS "container 0.5 under pod 2.0: charged $RUC_F > 0 and <= half of its 4 CPU run's $RUC_D" \
			|| verdict CTR_BELOW_POD_RATE FAIL "charged $RUC_F vs $RUC_D, busy $RB_F"
		{ awk -v a="$RU_A" -v ba="$RB_A" -v b="$RU_B" -v bb="$RB_B" -v c="$RU_C" -v bc="$RB_C" 'BEGIN { exit !(a <= ba + 0.2 && b <= bb + 0.2 && c <= bc + 0.2) }'; } \
			&& verdict CHARGE_NOT_ABOVE_BUSY PASS "the pod's charge never exceeded the guest's busy time by more than 0.2" \
			|| verdict CHARGE_NOT_ABOVE_BUSY FAIL "charged $RU_A/$RU_B/$RU_C vs busy $RB_A/$RB_B/$RB_C"
		# The other direction (under-charging): the pod's charge must account for what the guest ran,
		# judged only when the guest's own ticks are trustworthy (>= 0.9), a WARN line otherwise.
		for pt in "$RB_A $RU_A $RT_A 1.0" "$RB_B $RU_B $RT_B 3.0" "$RB_C $RU_C $RT_C 0.2"; do
			set -- $pt
			gap=$(awk -v b="$1" -v u="$2" 'BEGIN { printf "%.3f", b - u }')
			if awk -v g="$gap" 'BEGIN { exit !(g <= 0.2) }'; then
				verdict POD_CHARGE_NOT_BELOW_BUSY_$4 PASS "busy $1 charged $2 gap $gap <= 0.2 (ticks $3)"
			elif awk -v t="$3" 'BEGIN { exit !(t < 0.9) }'; then
				verdict POD_CHARGE_NOT_BELOW_BUSY_$4 PASS "WARN: gap $gap > 0.2 but the guest got only $3 of its ticks (starved host): not judged"
				UNJUDGED=$((UNJUDGED + 1))
				echo "E52_${LABEL}_UNDERCHARGE_WARN_$4: gap $gap ticks $3"
			else
				verdict POD_CHARGE_NOT_BELOW_BUSY_$4 FAIL "busy $1 charged $2 gap $gap > 0.2 with the guest's ticks at $3 (undisturbed): under-charging"
			fi
		done
	else
		verdict POD_CREATE FAIL "pod/container create failed: $(cat "$R/$LABEL.create.$POD.log" "$R/$LABEL.create.$C1.log" "$R/$LABEL.create.$C2.log" 2>/dev/null | tr '\n' ' ' | cut -c1-500)"
	fi
	down "$C2"; down "$C1"; down "$POD"
	sleep 1
	want=$((base + rootmade))
	[ "$(count)" = "$want" ] && verdict DELETE_RETIRES PASS "count back to $want (baseline $base, runtime root $rootmade)" || verdict DELETE_RETIRES FAIL "count $(count) want $want: $(domains | tr '\n' ' ')"

	# A container quota below a limited pod, on a kernel that would not nest, is
	# refused by the runtime: here the kernel nests, so it is accepted.  The
	# negative case is the unit suite's (fake without the bit) and CRI-O's.
	# Gates a starved guest could not judge are counted: VERDICT=PASS means every gate was judged and held.
	if [ "$FAILED" != 0 ]; then echo "E52_${LABEL}_VERDICT=FAIL failed=$FAILED unjudged=$UNJUDGED"
	elif [ "$UNJUDGED" != 0 ]; then echo "E52_${LABEL}_VERDICT=UNJUDGED unjudged=$UNJUDGED (every judged gate passed; the rest ran on a starved guest)"
	else echo "E52_${LABEL}_VERDICT=PASS unjudged=0"; fi
	echo "E52_${LABEL}_END"
}

# A kernel WITHOUT RDOM_CAP_CPU_NESTED (kern.rdom.features exactly 1, dev E2): the negative paths
# (review M4).  Nothing here may nest; every refusal is loud and leaves nothing behind.
run_neg_suite() { # label binary
	LABEL=$1; O=$2; FAILED=0
	DB=/tmp/e52-state-$LABEL; SHARED=/tmp/e52-shared; mkdir -p "$DB" "$SHARED"
	: > "$DB/.ocijail-state.lock"
	base=$(count)
	rootmade=0; domains | grep -q "no 5bsd-cri" && rootmade=1
	echo "E52_${LABEL}_BEGIN binary=$O (negative suite: no nested quotas)"
	bits=$(sysctl -n kern.rdom.features)
	[ "$bits" = 1 ] && verdict KERNEL_BITS_ONE PASS "kern.rdom.features=$bits (bandwidth only)" || verdict KERNEL_BITS_ONE FAIL "kern.rdom.features=$bits"
	"$O" features | grep -o '"enforce[^]]*]' | sed "s/^/E52_${LABEL}_FEATURES: /"
	"$O" features | grep -q "cpu.quota" && ! "$O" features | grep -q "cpu.nested" \
		&& verdict FEATURES_NO_NESTED PASS "ocijail lists cpu.quota and not cpu.nested" || verdict FEATURES_NO_NESTED FAIL "$("$O" features | grep -o '"enforce[^]]*]')"
	"$O" rdom check > "$R/$LABEL.check.txt" 2>&1; sed "s/^/E52_${LABEL}_CHECK: /" "$R/$LABEL.check.txt"
	grep -q "^ok=1" "$R/$LABEL.check.txt" && verdict RDOM_CHECK_OK PASS "rdom check ok on a one-level kernel" || verdict RDOM_CHECK_OK FAIL "$(cat "$R/$LABEL.check.txt" | tr '\n' ' ')"

	POD=$(newid pod); C1=$(newid c1); C2=$(newid c2); C3=$(newid c3)
	BP=/tmp/e52-b-$LABEL-pod; rm -rf "$BP"; mkidle "$BP" '{"shares":2,"quota":100000,"period":100000}'
	SPINCMD='sleep 100000'
	B1=/tmp/e52-b-$LABEL-c1; B2=/tmp/e52-b-$LABEL-c2; rm -rf "$B1" "$B2"
	mkbundle "$B1" '{"shares":2,"quota":50000,"period":100000}' "$POD"
	mkbundle "$B2" '{"shares":2,"quota":-1,"period":100000}' "$POD"
	# 1. a pod quota alone is one quota on a chain: fine on dev E2
	if up "$POD" "$BP"; then
		verdict POD_QUOTA_ALONE PASS "the infra container with quota 100000us starts"
		pr() { "$O" --root "$DB" resources --pod "$POD"; }
		[ "$(pr | grep -o '"quota_us":[-0-9]*' | head -1 | cut -d: -f2)" = 100000 ] && verdict POD_QUOTA_ALONE_READBACK PASS "pod quota 100000us" || verdict POD_QUOTA_ALONE_READBACK FAIL "$(pr | cut -c1-300)"
		# 2. a container quota under the limited pod is refused before the kernel is asked, and leaves nothing
		cnt=$(count)
		"$O" --root "$DB" create --bundle "$B1" "$C1" > "$R/$LABEL.neg-c1.log" 2>&1; s=$?
		[ "$s" != 0 ] && grep -q "RDOM_CAP_CPU_NESTED" "$R/$LABEL.neg-c1.log" && [ "$(count)" = "$cnt" ] && [ ! -d "$DB/$C1" ] \
			&& verdict CTR_UNDER_POD_REFUSED PASS "container quota under a limited pod refused (exit $s), names RDOM_CAP_CPU_NESTED, no domain, no state" \
			|| verdict CTR_UNDER_POD_REFUSED FAIL "exit $s count $(count)/$cnt: $(head -c 300 "$R/$LABEL.neg-c1.log")"
		# 3. a container with no quota under the limited pod needs no nesting
		up "$C2" "$B2" && verdict CTR_NO_QUOTA_UNDER_POD PASS "container without a quota starts under the limited pod" \
			|| verdict CTR_NO_QUOTA_UNDER_POD FAIL "$(cat "$R/$LABEL.create.$C2.log" | head -c 300)"
		# 4. updating that container to a quota is refused the same way, nothing changes
		echo '{"cpu":{"quota":50000,"period":100000}}' | "$O" --root "$DB" update "$C2" --resources - > "$R/$LABEL.neg-upd.log" 2>&1; s=$?
		[ "$s" != 0 ] && grep -q "NESTED\|nest" "$R/$LABEL.neg-upd.log" && [ "$(field "$C2" quota_us)" = -1 ] \
			&& verdict CTR_UPDATE_UNDER_POD_REFUSED PASS "container quota update under a limited pod refused (exit $s), still unlimited" \
			|| verdict CTR_UPDATE_UNDER_POD_REFUSED FAIL "exit $s quota $(field "$C2" quota_us): $(head -c 300 "$R/$LABEL.neg-upd.log")"
		sleep 1; echo "E52_${LABEL}_DIAG_JLS: $(jls 2>&1 | tr '\n' ';' | cut -c1-200)"
	else
		verdict POD_QUOTA_ALONE FAIL "$(head -c 300 "$R/$LABEL.create.$POD.log")"
	fi
	down "$C2"; down "$POD"
	# 5. the other order: a limited container, then a pod quota over it is EBUSY and loud
	P2=$(newid pod2); BP2=/tmp/e52-b-$LABEL-pod2; rm -rf "$BP2"; mkidle "$BP2"
	B3=/tmp/e52-b-$LABEL-c3; rm -rf "$B3"; mkbundle "$B3" '{"shares":2,"quota":50000,"period":100000}' "$P2"
	if up "$P2" "$BP2" && up "$C3" "$B3"; then
		echo '{"cpu":{"quota":100000,"period":100000}}' | "$O" --root "$DB" update "$P2" --resources - > "$R/$LABEL.neg-pod.log" 2>&1; s=$?
		pq=$("$O" --root "$DB" resources --pod "$P2" | grep -o '"quota_us":[-0-9]*' | head -1 | cut -d: -f2)
		[ "$s" != 0 ] && grep -q "RDOM_CAP_CPU_NESTED" "$R/$LABEL.neg-pod.log" && [ "$pq" = -1 ] \
			&& verdict POD_QUOTA_OVER_LIMITED_CTR_REFUSED PASS "pod quota over a limited container refused (exit $s), names RDOM_CAP_CPU_NESTED, pod still unlimited" \
			|| verdict POD_QUOTA_OVER_LIMITED_CTR_REFUSED FAIL "exit $s pod quota $pq: $(head -c 300 "$R/$LABEL.neg-pod.log")"
	else
		verdict POD2_CREATE FAIL "$(head -c 300 "$R/$LABEL.create.$P2.log" "$R/$LABEL.create.$C3.log" 2>/dev/null | tr '\n' ' ')"
	fi
	down "$C3"; down "$P2"
	sleep 1
	want=$((base + rootmade))
	[ "$(count)" = "$want" ] && verdict DELETE_RETIRES PASS "count back to $want" || verdict DELETE_RETIRES FAIL "count $(count) want $want: $(domains | tr '\n' ' ')"
	if [ "$FAILED" = 0 ]; then echo "E52_${LABEL}_VERDICT=PASS unjudged=0"; else echo "E52_${LABEL}_VERDICT=FAIL failed=$FAILED unjudged=0"; fi
	echo "E52_${LABEL}_END"
}

# ---- 0. the fake against the kernel, with the E5-1 and E5-2 scenarios ---------------------
"$D/rdom-conformance" real > "$R/conformance-real.txt" 2>&1; echo "E52_REAL_STATUS=$?"
"$D/rdom-conformance" fake > "$R/conformance-fake.txt" 2>&1; echo "E52_FAKE_STATUS=$?"
"$D/rdom-conformance" diff > "$R/conformance-diff.txt" 2>&1; st=$?
sed 's/^/E52_CONF: /' "$R/conformance-diff.txt" | head -60
echo "E52_CONFORMANCE_STATUS=$st"
grep -E '^S1[01]' "$R/conformance-real.txt" | sed 's/^/E52_S1X_REAL: /'

# ---- 1. the real binary, then the mutation build ----------------------------------
KBITS=$(sysctl -n kern.rdom.features)
if [ $((KBITS & 8)) -eq 0 ]; then
	# One-level kernel: the negative suite only (the mutation proof needs nesting).
	if [ -x "$D/ocijail" ]; then run_neg_suite REAL "$D/ocijail" > "$R/suite-REAL.txt" 2>&1; cat "$R/suite-REAL.txt"
	else echo "E52_OCIJAIL_NOT_STAGED"; fi
	echo "E52_END"
	exit 0
fi
if [ -x "$D/ocijail" ]; then
	run_suite REAL "$D/ocijail" > "$R/suite-REAL.txt" 2>&1; cat "$R/suite-REAL.txt"
else
	echo "E52_OCIJAIL_NOT_STAGED"
fi
if [ -x "$D/ocijail-mut" ]; then
	run_suite MUT "$D/ocijail-mut" > "$R/suite-MUT.txt" 2>&1; cat "$R/suite-MUT.txt"
	# The mutation build keeps every validation and skips the policy call: the
	# enforcement checks MUST fail on it.  A pass would mean the tests do not
	# measure enforcement.
	if grep -q 'E52_MUT_POD_BUSY_THROTTLED=FAIL' "$R/suite-MUT.txt" \
	    && grep -q 'E52_MUT_POD_QUOTA_READBACK=FAIL' "$R/suite-MUT.txt" \
	    && grep -q 'E52_REAL_POD_BUSY_THROTTLED=PASS' "$R/suite-REAL.txt"; then
		echo "E52_MUTATION_PROOF=PASS the shipped build enforces and the mutation build does not"
	else
		echo "E52_MUTATION_PROOF=FAIL"
	fi
fi
echo "E52_END"
exit 0
