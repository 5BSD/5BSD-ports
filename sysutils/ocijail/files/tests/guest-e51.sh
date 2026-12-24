#!/bin/sh
# E5-1 guest checks: CPU quota through the real ocijail and the real /dev/rdom
# (run by vm-provider.sh as EXTRA_SCRIPT, as root, before the suites).  Every
# verdict is one greppable line "E51_<LABEL>_<NAME>=PASS|FAIL ..."; the final
# line of each suite is "E51_<LABEL>_VERDICT=PASS|FAIL|UNJUDGED".
#
# The suite runs twice: with the shipped ocijail (label REAL), which must
# pass, and with the mutation build (label MUT, OCIJAIL_TEST_SKIP_RDOM_POLICY,
# compile-time only, which skips the CPU and the memory policy call), which must
# FAIL the enforcement checks (design 6).
D=/root/vm-extra.d
R=/tmp/kyua-results/e51
mkdir -p "$R"
echo "E51_BEGIN"
uname -a
sysctl kern.rdom 2>&1 | sed 's/^/E51_SYSCTL: /'
sysctl -n hw.ncpu | sed 's/^/E51_NCPU: /'

SPIN=8          # spinning processes per container
WINDOW=20       # seconds per measurement

# ---- helpers ---------------------------------------------------------------
# $O and $DB are set by run_suite.
res()    { "$O" --root "$DB" resources "$1" 2>&1; }
field()  { res "$1" | grep -o "\"$2\":[-0-9a-z.]*" | head -1 | cut -d: -f2; }
usage()  { field "$1" usage_ns; }
rate() { # id seconds -> CPUs used over the window (3 decimals)
	u1=$(usage "$1"); t1=$(date +%s); sleep "$2"; u2=$(usage "$1"); t2=$(date +%s)
	awk -v a="$u1" -v b="$u2" -v t=$((t2 - t1)) 'BEGIN { printf "%.3f", (b - a) / (t * 1e9) }'
}
# One window, two independent readings (globals RU and RB):
#   RU  the domain's own usage_ns (what the kernel charged), in CPUs; rdom charges
#       a domain only when a quota group is on it, so an unlimited container reads 0.
#   RB  CPUs the whole guest was busy, from kern.cp_time (user+nice+sys+intr over
#       all ticks, times hw.ncpu): independent of rdom.  The guest is otherwise idle,
#       so a throttled container shows as idle CPUs here, an unthrottled one does not.
NCPU=$(sysctl -n hw.ncpu)
mrate() { # id seconds
	u1=$(usage "$1" 2>/dev/null); c1=$(sysctl -n kern.cp_time); t1=$(date +%s)
	sleep "$2"
	u2=$(usage "$1" 2>/dev/null); c2=$(sysctl -n kern.cp_time); t2=$(date +%s)
	RU=$(awk -v a="${u1:-0}" -v b="${u2:-0}" -v t=$((t2 - t1)) 'BEGIN { printf "%.3f", (b - a) / (t * 1e9) }')
	# RT: the guest's own tick count over the window against what the statistics clock should have
	# delivered (stathz x ncpu x seconds).  Below ~0.9 the guest was starved by its host and cp_time
	# is a lossy reading; at ~1 it is trustworthy (review 2 R-M3).
	SH=$(sysctl -n kern.clockrate | sed -n 's/.*stathz = \([0-9]*\).*/\1/p')
	RT=$(awk -v a="$c1" -v b="$c2" -v n="$NCPU" -v sh="${SH:-127}" -v t=$((t2 - t1)) 'BEGIN { split(a, x, " "); split(b, y, " "); tot = 0; for (i = 1; i <= 5; i++) tot += y[i] - x[i]; printf "%.3f", tot / (sh * n * t) }')
	RB=$(awk -v a="$c1" -v b="$c2" -v n="$NCPU" 'BEGIN { split(a, x, " "); split(b, y, " "); tot = 0; for (i = 1; i <= 5; i++) tot += y[i] - x[i]; busy = tot - (y[5] - x[5]); printf "%.3f", n * busy / tot }')
}
mul() { awk -v a="$1" -v k="$2" 'BEGIN { printf "%.3f", a * k }'; }
ge() { awk -v a="$1" -v b="$2" 'BEGIN { exit !(a >= b) }'; }
le() { awk -v a="$1" -v b="$2" 'BEGIN { exit !(a <= b) }'; }
verdict() { # name PASS|FAIL detail
	echo "E51_${LABEL}_$1=$2 $3"
	[ "$2" = PASS ] || FAILED=$((FAILED + 1))
}
check() { # name detail cmd...
	n=$1; d=$2; shift 2
	if "$@"; then verdict "$n" PASS "$d"; else verdict "$n" FAIL "$d"; fi
}
domains() { "$D/rdom-conformance" list 2>&1; }
count()   { sysctl -n kern.rdom.count; }

mkbundle() { # dir cpu-json [parent-id]
	b=$1; mkdir -p "$b/root"
	if [ ! -d "$SHARED/rescue" ]; then cp -a /rescue "$SHARED/rescue"; fi
	[ -d "$b/root/rescue" ] || cp -al "$SHARED/rescue" "$b/root/rescue"
	ann=""
	[ -z "$3" ] || ann="\"org.freebsd.parentJail\":\"$3\""
	[ -z "$4" ] || ann="${ann:+$ann,}\"io.5bsd.resources.rdom\":\"$4\""
	# One spinner as the main process.  A shell's background job opens /dev/null,
	# which the bare jail does not have, so the other spinners are `ocijail exec`.
	cmd='while :; do :; done'
	[ -n "$SPINCMD" ] && cmd=$SPINCMD
	hk=""
	[ -z "$HOOKS" ] || hk="\"hooks\":$HOOKS,"
	mem=""
	[ -z "$MEMORY_JSON" ] || mem=",\"memory\":$MEMORY_JSON"
	cat > "$b/config.json" <<JSON
{"ociVersion":"1.0.2",$hk"process":{"terminal":false,"user":{"uid":0,"gid":0},"args":["/rescue/sh","-c","$cmd"],"env":["PATH=/rescue"],"cwd":"/"},"root":{"path":"root"},"linux":{"resources":{"cpu":$2$mem}},"annotations":{$ann}}
JSON
}
mkidle() { # dir id parent-less idle infra container
	b=$1; mkdir -p "$b/root"
	[ -d "$b/root/rescue" ] || cp -al "$SHARED/rescue" "$b/root/rescue"
	cat > "$b/config.json" <<JSON
{"ociVersion":"1.0.2","process":{"terminal":false,"user":{"uid":0,"gid":0},"args":["/rescue/sh","-c","sleep 100000"],"env":["PATH=/rescue"],"cwd":"/"},"root":{"path":"root"},"linux":{"resources":{"cpu":{"shares":2,"quota":-1,"period":100000}}}}
JSON
}
newid() { printf '%s' "$1" | awk '{ s = $0; while (length(s) < 64) s = s "x"; print substr(s, 1, 64) }'; }
up() { # id bundle [extra-spinners]: create and start, 0 on success
	"$O" --root "$DB" create --bundle "$2" "$1" > "$R/$LABEL.create.$1.log" 2>&1 || return 1
	"$O" --root "$DB" start "$1" >> "$R/$LABEL.create.$1.log" 2>&1 || return 1
	n=${3:-0}
	cat > "$SHARED/spin.json" <<JSON
{"terminal":false,"user":{"uid":0,"gid":0},"args":["/rescue/sh","-c","while :; do :; done"],"env":["PATH=/rescue"],"cwd":"/"}
JSON
	while [ "$n" -gt 0 ]; do
		"$O" --root "$DB" exec --detach --process "$SHARED/spin.json" "$1" >> "$R/$LABEL.create.$1.log" 2>&1 || return 1
		n=$((n - 1))
	done
}
down() { "$O" --root "$DB" kill "$1" KILL >/dev/null 2>&1; "$O" --root "$DB" delete --force "$1" >/dev/null 2>&1; }

# ---- review 1 cases (real binary only): H1 hooks, M2 rollback, M1 crash window ----
wait_fifo() { # path: until it exists, bounded (the test harness waits, ocijail does not poll)
	n=0; while [ ! -p "$1" ] && [ $n -lt 200 ]; do sleep 0.2; n=$((n + 1)); done; [ -p "$1" ]
}
extra_cases() {
	OF=$D/ocijail-fault
	# H1: the OCI poststop hook runs on delete (the pre-E5-1 behaviour).
	H=$(newid hook); BH=/tmp/e51-b-$LABEL-hook; rm -rf "$BH" /tmp/e51-poststop-ran
	SPINCMD='sleep 100000'; HOOKS='{"poststop":[{"path":"/rescue/sh","args":["sh","-c","echo ran > /tmp/e51-poststop-ran"]}]}'
	mkbundle "$BH" '{"shares":2,"quota":-1,"period":100000}'; HOOKS=; SPINCMD=
	if up "$H" "$BH"; then
		down "$H"
		[ -f /tmp/e51-poststop-ran ] && verdict H1_POSTSTOP_HOOK_RUNS PASS "the poststop hook ran on delete" || verdict H1_POSTSTOP_HOOK_RUNS FAIL "no hook output after delete"
	else
		verdict H1_POSTSTOP_HOOK_RUNS FAIL "create failed: $(cut -c1-200 "$R/$LABEL.create.$H.log")"
	fi

	# M2: a failed placement restores the CPU quota from the kernel's own values,
	# for a container created WITHOUT a quota (its record has no quota_us) and with one.
	for shape in noquota quota; do
		M=$(newid m$shape); BM=/tmp/e51-b-$LABEL-m; rm -rf "$BM"; SPINCMD='sleep 100000'
		if [ $shape = noquota ]; then mkbundle "$BM" '{"shares":2}'; want=-1; else mkbundle "$BM" '{"shares":2,"quota":50000,"period":100000}'; want=50000; fi
		SPINCMD=
		if up "$M" "$BM"; then
			echo '{"cpu":{"quota":200000,"period":100000,"cpus":"100"}}' | "$O" --root "$DB" update "$M" --resources - > "$R/$LABEL.m2-$shape.log" 2>&1
			s=$?
			got=$(field "$M" quota_us)
			[ "$s" != 0 ] && [ "$got" = "$want" ] && grep -q "CPU quota restored" "$R/$LABEL.m2-$shape.log" \
				&& verdict M2_PLACEMENT_FAILURE_RESTORES_$shape PASS "update refused (exit $s), quota back to $want" \
				|| verdict M2_PLACEMENT_FAILURE_RESTORES_$shape FAIL "exit $s quota_us=$got want $want: $(cut -c1-200 "$R/$LABEL.m2-$shape.log")"
		else
			verdict M2_PLACEMENT_FAILURE_RESTORES_$shape FAIL "create failed: $(cut -c1-200 "$R/$LABEL.create.$M.log")"
		fi
		down "$M"
	done
	# E5-3 integration: an invalid cpuset placement after both policy updates
	# must restore the live memory limit and CPU quota together.
	features=$(sysctl -n kern.rdom.features 2>/dev/null || echo 0)
	if [ $((features & 4)) -ne 0 ]; then
		M=$(newid mmrollback); BM=/tmp/e51-b-$LABEL-mmrollback; rm -rf "$BM"
		MEMORY_JSON='{"limit":134217728}'; mkbundle "$BM" '{"shares":2,"quota":50000,"period":100000}'; MEMORY_JSON=
		if up "$M" "$BM"; then
			echo '{"cpu":{"quota":200000,"period":100000,"cpus":"100"},"memory":{"limit":268435456}}' | "$O" --root "$DB" update "$M" --resources - > "$R/$LABEL.m2-memory.log" 2>&1
			s=$?; got_cpu=$(field "$M" quota_us); got_mem=$(field "$M" limit)
			[ "$s" != 0 ] && [ "$got_cpu" = 50000 ] && [ "$got_mem" = 134217728 ] && grep -q "memory limit restored; CPU quota restored" "$R/$LABEL.m2-memory.log" \
				&& verdict M2_PLACEMENT_FAILURE_RESTORES_CPU_AND_MEMORY PASS "quota=$got_cpu memory.limit=$got_mem" \
				|| verdict M2_PLACEMENT_FAILURE_RESTORES_CPU_AND_MEMORY FAIL "exit $s quota=$got_cpu memory.limit=$got_mem: $(cut -c1-200 "$R/$LABEL.m2-memory.log")"
		else
			verdict M2_PLACEMENT_FAILURE_RESTORES_CPU_AND_MEMORY FAIL "create failed: $(cut -c1-200 "$R/$LABEL.create.$M.log")"
		fi
		down "$M"
	else
		echo "E51_${LABEL}_M2_PLACEMENT_FAILURE_RESTORES_CPU_AND_MEMORY=DEFERRED_GUEST_SETUP RDOM_CAP_MEMORY is disabled"
	fi

	# M1: the crash window.  Needs the fault-point build (test define only).
	if [ ! -x "$OF" ]; then verdict M1_FAULT_BUILD_STAGED FAIL "no $OF"; return; fi
	base2=$(count)
	# a. a sweep while a create is paused (domain made, lock held) leaves the domain.
	F1=$(newid fa); BF=/tmp/e51-b-$LABEL-fa; rm -rf "$BF"; SPINCMD='sleep 100000'; mkbundle "$BF" '{"shares":2,"quota":50000,"period":100000}'; SPINCMD=
	OCIJAIL_TEST_RDOM_FAULT=pre "$OF" --root "$DB" create --bundle "$BF" "$F1" > "$R/$LABEL.fa.log" 2>&1 &
	fpid=$!
	if wait_fifo "$DB/fault.$F1.reached" && timeout 60 sh -c 'dd bs=1 count=1 of=/dev/null 2>/dev/null < "$1"' sh "$DB/fault.$F1.reached"; then
		[ "$(count)" = $((base2 + 1)) ] && verdict M1_PAUSED_CREATE_HAS_DOMAIN PASS "domain exists while the create is paused" || verdict M1_PAUSED_CREATE_HAS_DOMAIN FAIL "count $(count) base $base2"
		"$O" --root "$DB" rdom sweep > "$R/$LABEL.sweep-paused.json" 2>&1
		[ "$(count)" = $((base2 + 1)) ] && [ -d "$DB/$F1" ] && verdict M1_SWEEP_LEAVES_CREATE_IN_PROGRESS PASS "sweep skipped the create in progress" \
			|| verdict M1_SWEEP_LEAVES_CREATE_IN_PROGRESS FAIL "count $(count); $(cut -c1-300 "$R/$LABEL.sweep-paused.json")"
		timeout 60 sh -c 'echo go > "$1"' sh "$DB/fault.$F1.go"
		n=0; while kill -0 $fpid 2>/dev/null && [ $n -lt 300 ]; do sleep 0.5; n=$((n + 1)); done
		if kill -0 $fpid 2>/dev/null; then kill -9 $fpid; s=99; else wait $fpid; s=$?; fi
		"$O" --root "$DB" start "$F1" > /dev/null 2>&1
		[ "$s" = 0 ] && [ "$(field "$F1" quota_us)" = 50000 ] && verdict M1_PAUSED_CREATE_COMPLETES PASS "released create finished with its quota" || verdict M1_PAUSED_CREATE_COMPLETES FAIL "exit $s"
	else
		kill -9 $fpid 2>/dev/null; verdict M1_PAUSED_CREATE_HAS_DOMAIN FAIL "fault point never reached: $(cut -c1-200 "$R/$LABEL.fa.log")"
	fi
	down "$F1"
	# b. killed at the pause: intent record and domain remain; state says "create failed"; delete cleans.
	F2=$(newid fb); BF=/tmp/e51-b-$LABEL-fb; rm -rf "$BF"; SPINCMD='sleep 100000'; mkbundle "$BF" '{"shares":2,"quota":50000,"period":100000}'; SPINCMD=
	OCIJAIL_TEST_RDOM_FAULT=pre "$OF" --root "$DB" create --bundle "$BF" "$F2" > "$R/$LABEL.fb.log" 2>&1 &
	fpid=$!
	if wait_fifo "$DB/fault.$F2.reached" && timeout 60 sh -c 'dd bs=1 count=1 of=/dev/null 2>/dev/null < "$1"' sh "$DB/fault.$F2.reached"; then
		kill -9 $fpid; wait $fpid 2>/dev/null
		grep -q '"phase":"intent"\|"phase": *"intent"' "$DB/$F2/state.json" && ! grep -q '"jid"' "$DB/$F2/state.json" \
			&& [ "$(count)" = $((base2 + 1)) ] && verdict M1_CRASH_LEAVES_INTENT_AND_DOMAIN PASS "intent record, no jail, domain exists" \
			|| verdict M1_CRASH_LEAVES_INTENT_AND_DOMAIN FAIL "count $(count) $(cut -c1-200 "$DB/$F2/state.json")"
		"$O" --root "$DB" state "$F2" > "$R/$LABEL.fb.state.json" 2>&1
		s=$?
		[ "$s" = 0 ] && grep -q '"status":"stopped"' "$R/$LABEL.fb.state.json" && verdict M1_STATE_OF_JAILLESS_STATE PASS "state reports stopped (create failed)" \
			|| verdict M1_STATE_OF_JAILLESS_STATE FAIL "exit $s $(cut -c1-200 "$R/$LABEL.fb.state.json")"
		"$O" --root "$DB" delete "$F2" > "$R/$LABEL.fb.delete.log" 2>&1
		s=$?
		[ "$s" = 0 ] && [ "$(count)" = "$base2" ] && [ ! -d "$DB/$F2" ] && verdict M1_DELETE_OF_JAILLESS_STATE PASS "delete retired the domain and removed the state" \
			|| verdict M1_DELETE_OF_JAILLESS_STATE FAIL "exit $s count $(count) $(cut -c1-200 "$R/$LABEL.fb.delete.log")"
	else
		kill -9 $fpid 2>/dev/null; verdict M1_CRASH_LEAVES_INTENT_AND_DOMAIN FAIL "fault point never reached"
	fi
	# c. killed at the pause, then the sweep reclaims it (no keep list: nobody knows it).
	F3=$(newid fc); BF=/tmp/e51-b-$LABEL-fc; rm -rf "$BF"; SPINCMD='sleep 100000'; mkbundle "$BF" '{"shares":2,"quota":50000,"period":100000}'; SPINCMD=
	OCIJAIL_TEST_RDOM_FAULT=pre "$OF" --root "$DB" create --bundle "$BF" "$F3" > "$R/$LABEL.fc.log" 2>&1 &
	fpid=$!
	if wait_fifo "$DB/fault.$F3.reached" && timeout 60 sh -c 'dd bs=1 count=1 of=/dev/null 2>/dev/null < "$1"' sh "$DB/fault.$F3.reached"; then
		kill -9 $fpid; wait $fpid 2>/dev/null
		"$O" --root "$DB" rdom sweep > "$R/$LABEL.sweep-crashed.json" 2>&1
		[ "$(count)" = "$base2" ] && [ ! -d "$DB/$F3" ] && verdict M1_SWEEP_RECLAIMS_CRASHED_CREATE PASS "sweep retired the domain and removed the state" \
			|| verdict M1_SWEEP_RECLAIMS_CRASHED_CREATE FAIL "count $(count) base $base2 state $([ -d "$DB/$F3" ] && echo present || echo gone): $(cut -c1-300 "$R/$LABEL.sweep-crashed.json")"
	else
		kill -9 $fpid 2>/dev/null; verdict M1_SWEEP_RECLAIMS_CRASHED_CREATE FAIL "fault point never reached"
	fi
	# d. jail::create fails after the domain was made (a stray jail of the same name): retired, no state.
	F4=$(newid fd); BF=/tmp/e51-b-$LABEL-fd; rm -rf "$BF"; SPINCMD='sleep 100000'; mkbundle "$BF" '{"shares":2,"quota":50000,"period":100000}'; SPINCMD=
	jail -c name="$F4" path=/tmp persist > /dev/null 2>&1
	"$O" --root "$DB" create --bundle "$BF" "$F4" > "$R/$LABEL.fd.log" 2>&1
	s=$?
	jail -r "$F4" > /dev/null 2>&1
	[ "$s" != 0 ] && [ "$(count)" = "$base2" ] && [ ! -d "$DB/$F4" ] && verdict M1_RETIRE_AFTER_FAILED_JAIL_CREATE PASS "jail_set failed (exit $s); domain retired, no state" \
		|| verdict M1_RETIRE_AFTER_FAILED_JAIL_CREATE FAIL "exit $s count $(count) base $base2: $(cut -c1-250 "$R/$LABEL.fd.log")"

	# e. (review 2 M1) killed AFTER jail::create and BEFORE the jid is saved: a live jail, a
	# domain bound to it, a state with an intent/ready record and no jid.  delete must
	# remove the jail by name, or its name blocks every later create of the id.
	F5=$(newid fe); BF=/tmp/e51-b-$LABEL-fe; rm -rf "$BF"; SPINCMD='sleep 100000'; mkbundle "$BF" '{"shares":2,"quota":50000,"period":100000}'; SPINCMD=
	OCIJAIL_TEST_RDOM_FAULT=post "$OF" --root "$DB" create --bundle "$BF" "$F5" > "$R/$LABEL.fe.log" 2>&1 &
	fpid=$!
	if wait_fifo "$DB/fault.$F5.post.reached" && timeout 60 sh -c 'dd bs=1 count=1 of=/dev/null 2>/dev/null < "$1"' sh "$DB/fault.$F5.post.reached"; then
		kill -9 $fpid; wait $fpid 2>/dev/null
		jls -j "$F5" jid > /dev/null 2>&1 && ! grep -q '"jid"' "$DB/$F5/state.json" && [ "$(count)" = $((base2 + 1)) ] \
			&& verdict M1_POST_JAIL_CRASH_LEAVES_A_LIVE_JAIL PASS "live jail, domain, no jid in the state" \
			|| verdict M1_POST_JAIL_CRASH_LEAVES_A_LIVE_JAIL FAIL "jail $(jls -j "$F5" jid 2>&1 | head -1) count $(count) state $(cut -c1-160 "$DB/$F5/state.json")"
		"$O" --root "$DB" delete "$F5" > "$R/$LABEL.fe.delete.log" 2>&1
		s=$?
		! jls -j "$F5" jid > /dev/null 2>&1 && [ "$s" = 0 ] && [ "$(count)" = "$base2" ] && [ ! -d "$DB/$F5" ] \
			&& verdict M1_DELETE_REMOVES_THE_ORPHAN_JAIL PASS "delete removed the jail by name, retired the domain, removed the state" \
			|| verdict M1_DELETE_REMOVES_THE_ORPHAN_JAIL FAIL "exit $s jail $(jls -j "$F5" jid 2>&1 | head -1) count $(count): $(cut -c1-200 "$R/$LABEL.fe.delete.log")"
		# the id is usable again
		"$O" --root "$DB" create --bundle "$BF" "$F5" > "$R/$LABEL.fe.recreate.log" 2>&1 \
			&& verdict M1_ID_REUSABLE_AFTER_DELETE PASS "the same id created again" \
			|| verdict M1_ID_REUSABLE_AFTER_DELETE FAIL "$(cut -c1-200 "$R/$LABEL.fe.recreate.log")"
		down "$F5"
	else
		kill -9 $fpid 2>/dev/null; verdict M1_POST_JAIL_CRASH_LEAVES_A_LIVE_JAIL FAIL "post-jail fault point never reached: $(cut -c1-200 "$R/$LABEL.fe.log")"
	fi

	# f. (review 2 M3) a jail-less state runs no poststop hook: its create never reached the hooks.
	F6=$(newid ff); BF=/tmp/e51-b-$LABEL-ff; rm -rf "$BF" /tmp/e51-poststop-jailless
	SPINCMD='sleep 100000'; HOOKS='{"poststop":[{"path":"/rescue/sh","args":["sh","-c","echo ran > /tmp/e51-poststop-jailless"]}]}'
	mkbundle "$BF" '{"shares":2,"quota":50000,"period":100000}'; HOOKS=; SPINCMD=
	OCIJAIL_TEST_RDOM_FAULT=pre "$OF" --root "$DB" create --bundle "$BF" "$F6" > "$R/$LABEL.ff.log" 2>&1 &
	fpid=$!
	if wait_fifo "$DB/fault.$F6.reached" && timeout 60 sh -c 'dd bs=1 count=1 of=/dev/null 2>/dev/null < "$1"' sh "$DB/fault.$F6.reached"; then
		kill -9 $fpid; wait $fpid 2>/dev/null
		"$O" --root "$DB" delete "$F6" > "$R/$LABEL.ff.delete.log" 2>&1
		s=$?
		[ "$s" = 0 ] && [ ! -f /tmp/e51-poststop-jailless ] && [ "$(count)" = "$base2" ] \
			&& verdict M3_NO_POSTSTOP_FOR_A_JAILLESS_STATE PASS "delete of a never-started create ran no poststop hook" \
			|| verdict M3_NO_POSTSTOP_FOR_A_JAILLESS_STATE FAIL "exit $s hook-file $([ -f /tmp/e51-poststop-jailless ] && echo present || echo absent) count $(count)"
	else
		kill -9 $fpid 2>/dev/null; verdict M3_NO_POSTSTOP_FOR_A_JAILLESS_STATE FAIL "fault point never reached"
	fi

	# g. (review 2 M2) a retire that fails keeps the state, fails the delete, and the retry
	# retires without running the poststop hook again.  The failure is injected once
	# (test build only: OCIJAIL_TEST_RETIRE_FAIL_ONCE names a file the retire consumes).
	F7=$(newid fg); BF=/tmp/e51-b-$LABEL-fg; rm -rf "$BF" /tmp/e51-poststop-count /tmp/e51-failonce
	SPINCMD='sleep 100000'; HOOKS='{"poststop":[{"path":"/rescue/sh","args":["sh","-c","echo x >> /tmp/e51-poststop-count"]}]}'
	mkbundle "$BF" '{"shares":2,"quota":50000,"period":100000}'; HOOKS=; SPINCMD=
	if "$OF" --root "$DB" create --bundle "$BF" "$F7" > "$R/$LABEL.fg.log" 2>&1 && "$OF" --root "$DB" start "$F7" >> "$R/$LABEL.fg.log" 2>&1; then
		: > /tmp/e51-failonce
		OCIJAIL_TEST_RETIRE_FAIL_ONCE=/tmp/e51-failonce "$OF" --root "$DB" delete --force "$F7" > "$R/$LABEL.fg.delete1.log" 2>&1
		s1=$?
		hooks1=$(wc -l < /tmp/e51-poststop-count 2>/dev/null | tr -d ' ')
		[ "$s1" != 0 ] && [ -d "$DB/$F7" ] && grep -q '"poststop_done":true' "$DB/$F7/state.json" && [ "$(count)" = $((base2 + 1)) ] && [ "$hooks1" = 1 ] \
			&& verdict M2_FAILED_RETIRE_KEEPS_THE_STATE PASS "delete failed (exit $s1), state kept with poststop_done, domain still there, hook ran once" \
			|| verdict M2_FAILED_RETIRE_KEEPS_THE_STATE FAIL "exit $s1 state $([ -d "$DB/$F7" ] && echo kept || echo gone) count $(count) hooks=$hooks1: $(cut -c1-200 "$R/$LABEL.fg.delete1.log")"
		"$OF" --root "$DB" delete --force "$F7" > "$R/$LABEL.fg.delete2.log" 2>&1
		s2=$?
		hooks2=$(wc -l < /tmp/e51-poststop-count 2>/dev/null | tr -d ' ')
		[ "$s2" = 0 ] && [ ! -d "$DB/$F7" ] && [ "$(count)" = "$base2" ] && [ "$hooks2" = 1 ] \
			&& verdict M2_RETRY_RETIRES_WITHOUT_RERUNNING_HOOKS PASS "the retry retired the domain and removed the state; the hook ran once in all" \
			|| verdict M2_RETRY_RETIRES_WITHOUT_RERUNNING_HOOKS FAIL "exit $s2 state $([ -d "$DB/$F7" ] && echo kept || echo gone) count $(count) hooks=$hooks2: $(cut -c1-200 "$R/$LABEL.fg.delete2.log")"
	else
		verdict M2_FAILED_RETIRE_KEEPS_THE_STATE FAIL "create/start failed: $(cut -c1-200 "$R/$LABEL.fg.log")"
		down "$F7"
	fi

	# h. (R-M1) a same-name jail that is NOT this container's: its create failed after the
	# domain was made and the state stayed (here: a create killed at the pre fault point).  delete
	# must leave the foreign jail alone, retire the domain and remove the state.
	F8=$(newid fh); BF=/tmp/e51-b-$LABEL-fh; rm -rf "$BF"; SPINCMD='sleep 100000'; mkbundle "$BF" '{"shares":2,"quota":50000,"period":100000}'; SPINCMD=
	OCIJAIL_TEST_RDOM_FAULT=pre "$OF" --root "$DB" create --bundle "$BF" "$F8" > "$R/$LABEL.fh.log" 2>&1 &
	fpid=$!
	if wait_fifo "$DB/fault.$F8.reached" && timeout 60 sh -c 'dd bs=1 count=1 of=/dev/null 2>/dev/null < "$1"' sh "$DB/fault.$F8.reached"; then
		kill -9 $fpid; wait $fpid 2>/dev/null
		jail -c name="$F8" path=/tmp persist > /dev/null 2>&1
		"$O" --root "$DB" delete "$F8" > "$R/$LABEL.fh.delete.log" 2>&1
		s=$?
		kept=no; jls -j "$F8" jid > /dev/null 2>&1 && kept=yes
		jail -r "$F8" > /dev/null 2>&1
		[ "$s" = 0 ] && [ "$kept" = yes ] && [ ! -d "$DB/$F8" ] && [ "$(count)" = "$base2" ] \
			&& verdict R_M1_FOREIGN_JAIL_LEFT_ALONE PASS "delete left the foreign same-name jail, retired the domain, removed the state" \
			|| verdict R_M1_FOREIGN_JAIL_LEFT_ALONE FAIL "exit $s foreign jail kept=$kept count $(count): $(cut -c1-200 "$R/$LABEL.fh.delete.log")"
	else
		kill -9 $fpid 2>/dev/null; verdict R_M1_FOREIGN_JAIL_LEFT_ALONE FAIL "fault point never reached"
	fi

	# i. (R-M2) the state a failed retire keeps carries no jid, so the sweep (CRI-O start) reclaims
	# the domain even if CRI-O never calls delete again.
	F9=$(newid fi); BF=/tmp/e51-b-$LABEL-fi; rm -rf "$BF" /tmp/e51-failonce
	SPINCMD='sleep 100000'; mkbundle "$BF" '{"shares":2,"quota":50000,"period":100000}'; SPINCMD=
	if "$OF" --root "$DB" create --bundle "$BF" "$F9" > "$R/$LABEL.fi.log" 2>&1 && "$OF" --root "$DB" start "$F9" >> "$R/$LABEL.fi.log" 2>&1; then
		: > /tmp/e51-failonce
		OCIJAIL_TEST_RETIRE_FAIL_ONCE=/tmp/e51-failonce "$OF" --root "$DB" delete --force "$F9" > "$R/$LABEL.fi.delete.log" 2>&1
		s1=$?
		[ "$s1" != 0 ] && [ -d "$DB/$F9" ] && ! grep -q '"jid"' "$DB/$F9/state.json" && [ "$(count)" = $((base2 + 1)) ] \
			&& verdict R_M2_RETRY_STATE_HAS_NO_JID PASS "failed retire kept the state without a jid; domain still there" \
			|| verdict R_M2_RETRY_STATE_HAS_NO_JID FAIL "exit $s1 state $([ -d "$DB/$F9" ] && echo kept || echo gone) jid=$(grep -c '"jid"' "$DB/$F9/state.json" 2>/dev/null) count $(count)"
		"$O" --root "$DB" rdom sweep > "$R/$LABEL.fi.sweep.json" 2>&1
		sw=$?
		[ "$sw" = 0 ] && [ "$(count)" = "$base2" ] && grep -q '"action":"retired"' "$R/$LABEL.fi.sweep.json" \
			&& verdict R_M2_SWEEP_RECLAIMS_A_RETRY_STATE PASS "the sweep retired the domain of an abandoned retry state" \
			|| verdict R_M2_SWEEP_RECLAIMS_A_RETRY_STATE FAIL "exit $sw count $(count): $(cut -c1-300 "$R/$LABEL.fi.sweep.json")"
		"$O" --root "$DB" delete --force "$F9" > /dev/null 2>&1
	else
		verdict R_M2_RETRY_STATE_HAS_NO_JID FAIL "create/start failed: $(cut -c1-200 "$R/$LABEL.fi.log")"
		down "$F9"
	fi
}

run_suite() { # label binary
	LABEL=$1; O=$2; FAILED=0; UNJUDGED=0
	DB=/tmp/e51-state-$LABEL; SHARED=/tmp/e51-shared; mkdir -p "$DB" "$SHARED"
	: > "$DB/.ocijail-state.lock"
	# The runtime root domain 5bsd-cri persists (one per runtime manager): make it first.
	"$D/rdom-conformance" seed
	base=$(count)
	echo "E51_${LABEL}_BEGIN binary=$O"
	"$O" features | grep -o '"enforce[^]]*]' | sed "s/^/E51_${LABEL}_FEATURES: /"
	check FEATURES_ENFORCE_QUOTA "ocijail lists cpu.quota" sh -c '"$0" features | grep -q "cpu.quota"' "$O"

	# 1. a container with half a CPU, 8 spinners
	Q=$(newid q); B1=/tmp/e51-b-$LABEL-q; SPINCMD=
	mkbundle "$B1" '{"shares":2,"quota":50000,"period":100000}'
	if up "$Q" "$B1" 3; then
		sleep 5
		[ "$(field "$Q" quota_us)" = 50000 ] && [ "$(field "$Q" period_us)" = 100000 ] \
			&& verdict Q_READBACK PASS "quota 50000us period 100000us" \
			|| verdict Q_READBACK FAIL "$(res "$Q" | cut -c1-300)"
		mrate "$Q" $WINDOW; r1=$RU
		echo "E51_${LABEL}_RATE_HALF: charged $RU CPUs, guest busy $RB of $NCPU CPUs over ${WINDOW}s (quota 0.5, 4 spinners)"
		# The charged CPU is quota * time plus the measured overdraw band; under
		# TCG the window is coarse, so the band is wide but still far below the
		# unlimited rate of the same container (checked next).
		# Enforcement is measured by the guest's own CPU time, which rdom does not
		# produce: 4 spinners busy 4 CPUs unless the quota holds them near 0.5.
		RB_HALF=$RB; RU_HALF=$r1; RT_HALF=$RT
		thr=$(field "$Q" nr_throttled)
		[ "${thr:-0}" -gt 0 ] 2>/dev/null && verdict Q_THROTTLED PASS "nr_throttled=$thr" || verdict Q_THROTTLED FAIL "nr_throttled=$thr"
		domains | sed "s/^/E51_${LABEL}_TREE: /" | cut -c1-60

		# 2. update through ocijail: 2 CPUs, then period alone, then unlimited
		echo '{"cpu":{"quota":200000,"period":100000}}' | "$O" --root "$DB" update "$Q" --resources - > "$R/$LABEL.update1.json" 2>&1
		s=$?
		[ "$s" = 0 ] && verdict U_EXIT PASS "update to 200000/100000" || verdict U_EXIT FAIL "exit $s: $(cut -c1-200 "$R/$LABEL.update1.json")"
		grep -q '"source":"live"' "$R/$LABEL.update1.json" && verdict U_READBACK_JSON PASS "update printed the live readback" || verdict U_READBACK_JSON FAIL "$(cut -c1-200 "$R/$LABEL.update1.json")"
		[ "$(field "$Q" quota_us)" = 200000 ] && verdict U_READBACK PASS "quota_us=200000" || verdict U_READBACK FAIL "$(res "$Q" | cut -c1-300)"
		sleep 2
		mrate "$Q" $WINDOW; r2=$RU
		echo "E51_${LABEL}_RATE_TWO: charged $RU, guest busy $RB (quota 2.0)"
		RB_TWO=$RB; RU_TWO=$r2; RT_TWO=$RT
		# failures leave state and kernel untouched
		for bad in '{"cpu":{"quota":999}}' '{"cpu":{"period":999}}' '{"cpu":{"quota":50000,"period":1000001}}' '{"memory":{"limit":67108864}}' '{"cpu":{"shares":1024}}'; do
			echo "$bad" | "$O" --root "$DB" update "$Q" --resources - > /dev/null 2>"$R/$LABEL.update-bad.err"
			s=$?
			[ "$s" != 0 ] && [ "$(field "$Q" quota_us)" = 200000 ] \
				&& verdict U_BAD_REFUSED PASS "$bad refused (exit $s), quota still 200000" \
				|| verdict U_BAD_REFUSED FAIL "$bad exit $s quota $(field "$Q" quota_us)"
		done
		echo '{"cpu":{"quota":-1}}' | "$O" --root "$DB" update "$Q" --resources - > /dev/null 2>&1
		[ "$(field "$Q" quota_us)" = -1 ] && verdict U_CLEAR PASS "quota cleared" || verdict U_CLEAR FAIL "$(res "$Q" | cut -c1-300)"
		sleep 2
		mrate "$Q" $WINDOW
		echo "E51_${LABEL}_RATE_UNLIMITED: guest busy $RB CPUs (charged $RU: not accounted without a quota)"
		ge "$RB" 3.0 && verdict U_RATE_UNLIMITED PASS "guest busy $RB >= 3.0 of $NCPU unlimited" || verdict U_RATE_UNLIMITED FAIL "guest busy $RB"
		RB_UNL=$RB
		# The rate gates are RELATIVE, within this guest and this run (review 2 M5):
		# no absolute CPU number is asserted, so host load that scales every reading
		# does not move a verdict, and nothing here claims rate accuracy.
		#  - throttled: the half-CPU container ran at most half of what the same four
		#    spinners ran unthrottled (the quota is 1/8 of that, so 2x margin);
		#  - ordered: quota 0.5 < quota 2.0 < unlimited, and the 4x quota gave at least 1.5x the CPU;
		#  - charged: the domain was charged, the 4x quota was charged 1.5x..8x as much, and
		#    never more than the machine ran (charged <= busy + 0.2).
		le "$RB_HALF" "$(mul "$RB_UNL" 0.25)" && verdict Q_RATE_ENFORCED PASS "busy $RB_HALF <= a quarter of the unthrottled $RB_UNL (quota 0.5, 4 spinners)" \
			|| verdict Q_RATE_ENFORCED FAIL "busy $RB_HALF vs unthrottled $RB_UNL"
		{ awk -v a="$RB_HALF" -v b="$RB_TWO" -v c="$RB_UNL" 'BEGIN { exit !(a < b && b < c && b >= 1.5 * a) }'; } \
			&& verdict U_RATE_RAISED PASS "busy $RB_HALF (0.5) < $RB_TWO (2.0) < $RB_UNL (unlimited), 4x quota gave >= 1.5x" \
			|| verdict U_RATE_RAISED FAIL "busy $RB_HALF / $RB_TWO / $RB_UNL"
		{ awk -v h="$RU_HALF" -v t="$RU_TWO" 'BEGIN { exit !(h > 0 && t / h >= 1.5 && t / h <= 8) }'; } \
			&& verdict Q_CHARGED PASS "charged $RU_HALF (0.5) and $RU_TWO (2.0): ratio in [1.5, 8]" \
			|| verdict Q_CHARGED FAIL "charged $RU_HALF and $RU_TWO"
		{ awk -v h="$RU_HALF" -v bh="$RB_HALF" -v t="$RU_TWO" -v bt="$RB_TWO" 'BEGIN { exit !(h <= bh + 0.2 && t <= bt + 0.2) }'; } \
			&& verdict CHARGE_NOT_ABOVE_BUSY PASS "charged never exceeded the guest's busy time by more than 0.2" \
			|| verdict CHARGE_NOT_ABOVE_BUSY FAIL "charged $RU_HALF/$RU_TWO vs busy $RB_HALF/$RB_TWO"
		# The other direction (under-charging: the domain ran more than it was charged).  The gap is only
		# a verdict when the guest's own ticks show cp_time is a trustworthy reading (tick ratio >= 0.9);
		# on a starved guest it is a WARN line, never silently a pass.
		for pt in "$RB_HALF $RU_HALF $RT_HALF 0.5" "$RB_TWO $RU_TWO $RT_TWO 2.0"; do
			set -- $pt
			gap=$(awk -v b="$1" -v u="$2" 'BEGIN { printf "%.3f", b - u }')
			if awk -v g="$gap" 'BEGIN { exit !(g <= 0.2) }'; then
				verdict CHARGE_NOT_BELOW_BUSY_$4 PASS "busy $1 charged $2 gap $gap <= 0.2 (ticks $3)"
			elif awk -v t="$3" 'BEGIN { exit !(t < 0.9) }'; then
				verdict CHARGE_NOT_BELOW_BUSY_$4 PASS "WARN: gap $gap > 0.2 but the guest got only $3 of its ticks (starved host): not judged"
				UNJUDGED=$((UNJUDGED + 1))
				echo "E51_${LABEL}_UNDERCHARGE_WARN_$4: gap $gap ticks $3"
			else
				verdict CHARGE_NOT_BELOW_BUSY_$4 FAIL "busy $1 charged $2 gap $gap > 0.2 with the guest's ticks at $3 (undisturbed): under-charging"
			fi
		done
		# Informational, not a gate: busy minus charged.  Run 9 of the first campaign showed
		# 0.34 and 1.57 CPUs at host load 20-47; its cause is not established (see the README).
		echo "E51_${LABEL}_GAP: busy-charged $(awk -v a="$RB_HALF" -v b="$RU_HALF" 'BEGIN { printf "%.3f", a - b }') at 0.5, $(awk -v a="$RB_TWO" -v b="$RU_TWO" 'BEGIN { printf "%.3f", a - b }') at 2.0"
		echo '{"cpu":{"quota":50000}}' | "$O" --root "$DB" update "$Q" --resources - > /dev/null 2>&1
		[ "$(field "$Q" quota_us)" = 50000 ] && [ "$(field "$Q" period_us)" = 100000 ] \
			&& verdict U_REMEMBERED_PERIOD PASS "quota back on with the remembered period" \
			|| verdict U_REMEMBERED_PERIOD FAIL "$(res "$Q" | cut -c1-300)"
	else
		verdict Q_CREATE FAIL "create/start failed: $(cat "$R/$LABEL.create.$Q.log" | tr '\n' ' ' | cut -c1-300)"
	fi
	down "$Q"
	sleep 1
	[ "$(count)" = "$base" ] && verdict DELETE_RETIRES PASS "kern.rdom.count back to $base" || verdict DELETE_RETIRES FAIL "count $(count) base $base"
	[ -f "$B1/rdom-final.json" ] && verdict DELETE_FINAL_READBACK PASS "rdom-final.json written" || verdict DELETE_FINAL_READBACK FAIL "no rdom-final.json in $B1"

	# 3. pod and container: the pod domain stays unlimited, the container limited,
	#    an unlimited neighbour is not throttled by its limited sibling
	POD=$(newid pod); C1=$(newid c1); C2=$(newid c2)
	BP=/tmp/e51-b-$LABEL-pod; mkidle "$BP"
	SPINCMD=; B2=/tmp/e51-b-$LABEL-c1; B3=/tmp/e51-b-$LABEL-c2
	mkbundle "$B2" '{"shares":2,"quota":50000,"period":100000}' "$POD"
	SPINCMD=
	mkbundle "$B3" '{"shares":2,"quota":-1,"period":100000}' "$POD"
	SPINCMD=
	if up "$POD" "$BP" && up "$C1" "$B2" 3 && up "$C2" "$B3" 3; then
		sleep 5
		domains | sed "s/^/E51_${LABEL}_PODTREE: /" | cut -c1-60
		[ "$(res "$POD" >/dev/null; "$O" --root "$DB" resources --pod "$POD" | grep -o '"quota_us":[-0-9]*' | head -1)" = '"quota_us":-1' ] \
			&& verdict POD_UNLIMITED PASS "pod domain carries no quota" || verdict POD_UNLIMITED FAIL "$("$O" --root "$DB" resources --pod "$POD" | cut -c1-300)"
		[ "$(field "$C1" quota_us)" = 50000 ] && verdict CTR_LIMITED PASS "container quota 50000us under the pod" || verdict CTR_LIMITED FAIL "$(res "$C1" | cut -c1-300)"
		# C1 (limited, 4 spinners) and C2 (unlimited, 4 spinners) run together.
		mrate "$C1" $WINDOW; a=$RU
		echo "E51_${LABEL}_RATE_POD: limited container charged $RU, guest busy $RB of $NCPU"
		# A band, not just an upper bound: a build that never throttles charges 0.
		# Relative: the same quota in a pod is charged like the stand-alone container's (0.5x..1.5x).
		{ awk -v a="$a" -v h="${RU_HALF:-0}" 'BEGIN { exit !(h > 0 && a >= 0.5 * h && a <= 1.5 * h) }'; } \
			&& verdict CTR_RATE PASS "limited container charged $a, like the stand-alone one ($RU_HALF) within 0.5x..1.5x" \
			|| verdict CTR_RATE FAIL "limited container charged $a vs stand-alone ${RU_HALF:-unset}"
		# The unlimited sibling is not throttled by its limited sibling: the guest
		# is busy well beyond the 0.5 the limited one may use.
		# M1: a sweep over a live pod (real jails, real members) retires nothing.
		domains > "$R/$LABEL.tree-before-sweep.txt"
		"$O" --root "$DB" rdom sweep > "$R/$LABEL.sweep-live.json" 2>&1; sw=$?
		domains > "$R/$LABEL.tree-after-sweep.txt"
		skipped=$(grep -o '"action":"skipped"' "$R/$LABEL.sweep-live.json" | wc -l)
		[ "$sw" = 0 ] && [ "$skipped" -ge 3 ] && ! grep -q '"action":"retired"' "$R/$LABEL.sweep-live.json" \
			&& cmp -s "$R/$LABEL.tree-before-sweep.txt" "$R/$LABEL.tree-after-sweep.txt" \
			&& verdict SWEEP_LIVE_POD_KEPT PASS "sweep exit 0, the pod and both running containers judged skipped ($skipped), nothing retired" \
			|| verdict SWEEP_LIVE_POD_KEPT FAIL "exit $sw skipped=$skipped: $(cut -c1-300 "$R/$LABEL.sweep-live.json")"
		# What CRI-O passes: the pod in the keep list; and a keep list that names nothing alive.
		"$O" --root "$DB" rdom sweep --keep "$POD" > "$R/$LABEL.sweep-keep.json" 2>&1; sw=$?
		domains > "$R/$LABEL.tree-after-keep.txt"
		[ "$sw" = 0 ] && grep -q '"action":"kept"' "$R/$LABEL.sweep-keep.json" && ! grep -q '"action":"retired"' "$R/$LABEL.sweep-keep.json" \
			&& cmp -s "$R/$LABEL.tree-before-sweep.txt" "$R/$LABEL.tree-after-keep.txt" \
			&& verdict SWEEP_KEEP_POD PASS "sweep --keep <pod>: exit 0, the pod kept, nothing retired" \
			|| verdict SWEEP_KEEP_POD FAIL "exit $sw: $(cut -c1-300 "$R/$LABEL.sweep-keep.json")"
		"$O" --root "$DB" rdom sweep --keep "$(newid nobody)" > "$R/$LABEL.sweep-wrongkeep.json" 2>&1; sw=$?
		domains > "$R/$LABEL.tree-after-wrongkeep.txt"
		[ "$sw" = 0 ] && ! grep -q '"action":"retired"' "$R/$LABEL.sweep-wrongkeep.json" \
			&& cmp -s "$R/$LABEL.tree-before-sweep.txt" "$R/$LABEL.tree-after-wrongkeep.txt" \
			&& verdict SWEEP_WRONG_KEEP_STILL_SAFE PASS "a keep list that names nothing alive: a live pod still protected by its jails" \
			|| verdict SWEEP_WRONG_KEEP_STILL_SAFE FAIL "exit $sw: $(cut -c1-300 "$R/$LABEL.sweep-wrongkeep.json")"
		"$O" --root "$DB" exec --detach --process "$SHARED/spin.json" "$C1" > "$R/$LABEL.exec-after-sweep.log" 2>&1 \
			&& verdict EXEC_AFTER_SWEEP PASS "exec into the limited container after the sweep (not ESTALE)" \
			|| verdict EXEC_AFTER_SWEEP FAIL "$(cut -c1-200 "$R/$LABEL.exec-after-sweep.log")"
		ge "$RB" 2.5 && verdict NEIGHBOUR_NOT_THROTTLED PASS "guest busy $RB >= 2.5 with the limited sibling at ~0.5" || verdict NEIGHBOUR_NOT_THROTTLED FAIL "guest busy $RB"
	else
		verdict POD_CREATE FAIL "pod/container create failed: $(cat "$R/$LABEL.create.$POD.log" "$R/$LABEL.create.$C1.log" "$R/$LABEL.create.$C2.log" 2>/dev/null | tr '\n' ' ' | cut -c1-400)"
	fi
	down "$C2"; down "$C1"; down "$POD"
	sleep 1
	[ "$(count)" = "$base" ] && verdict POD_DELETE_RETIRES PASS "count back to $base" || verdict POD_DELETE_RETIRES FAIL "count $(count) base $base: $(domains | tr '\n' ' ')"

	# 4. create refusals leave nothing behind
	for bad in '{"quota":999,"period":100000}' '{"quota":50000,"period":999}' '{"quota":50000}' '{"shares":1024}' '{"quota":50000,"period":100000,"burst":1}'; do
		X=$(newid x); BX=/tmp/e51-b-$LABEL-x; rm -rf "$BX"; SPINCMD=; mkbundle "$BX" "{\"shares\":2,${bad#\{}" 
		"$O" --root "$DB" create --bundle "$BX" "$X" > "$R/$LABEL.badcreate.log" 2>&1
		s=$?
		[ "$s" != 0 ] && [ "$(count)" = "$base" ] && [ ! -d "$DB/$X" ] \
			&& verdict CREATE_REFUSED PASS "$bad refused (exit $s); no domain, no state" \
			|| verdict CREATE_REFUSED FAIL "$bad exit $s count $(count) base $base state $(ls "$DB" | cut -c1-8 | tr '\n' ' ')"
	done
	X=$(newid y); BX=/tmp/e51-b-$LABEL-y; rm -rf "$BX"; mkbundle "$BX" '{"shares":2,"quota":50000,"period":100000}' "" off
	"$O" --root "$DB" create --bundle "$BX" "$X" > "$R/$LABEL.off.log" 2>&1
	[ "$?" != 0 ] && [ "$(count)" = "$base" ] && verdict RDOM_OFF_WITH_QUOTA_REFUSED PASS "quota with io.5bsd.resources.rdom=off refused" \
		|| verdict RDOM_OFF_WITH_QUOTA_REFUSED FAIL "$(cat "$R/$LABEL.off.log" | cut -c1-200)"

	# 5. leak: create and delete cycles return to the baseline
	i=0; leak=0
	while [ $i -lt 100 ]; do
		L=$(newid l$i); BL=/tmp/e51-b-$LABEL-l; rm -rf "$BL"; SPINCMD='sleep 100000'
		mkbundle "$BL" '{"shares":2,"quota":50000,"period":100000}'
		up "$L" "$BL" || leak=$((leak + 1))
		down "$L"
		i=$((i + 1))
	done
	SPINCMD=
	sleep 1
	[ "$leak" = 0 ] && [ "$(count)" = "$base" ] && verdict LEAK_CYCLES PASS "100 create/delete cycles, count back to $base" \
		|| verdict LEAK_CYCLES FAIL "failures=$leak count $(count) base $base"

	# 6. memory (E5-3), on a kernel with RDOM_CAP_MEMORY only.  The main process
	#    doubles a shell string (user-space copies into fresh pages) to 128 MiB under
	#    a 64 MiB limit: the shipped build must refuse the pages (SIGBUS BUS_OOMERR,
	#    counted in the domain's mem_oomerr), and the first stopped `state` must
	#    write rdom-final.json with memory_evidence true and the oom marker
	#    (design 3.5, option A).  The mutation build skips the policy call and the
	#    memory readback comparison (rdom_apply.cpp memory_limit_reads_back), so
	#    its container runs unlimited, the string completes, and these checks MUST
	#    fail on it; a create that failed would prove nothing about enforcement.
	features=$(sysctl -n kern.rdom.features 2>/dev/null || echo 0)
	if [ $((features & 4)) -ne 0 ]; then
		MM=$(newid memhog); BMM=/tmp/e51-b-$LABEL-memhog; rm -rf "$BMM"
		# No double quote in the command: mkbundle puts it into a JSON string as is.
		SPINCMD='x=a; i=0; while [ $i -lt 27 ]; do x=$x$x; i=$((i + 1)); done; exit 0'
		MEMORY_JSON='{"limit":67108864}'; mkbundle "$BMM" '{"shares":2}'; MEMORY_JSON=; SPINCMD=
		if up "$MM" "$BMM"; then
			mpid=$("$O" --root "$DB" state "$MM" 2>/dev/null | grep -o '"pid":[0-9]*' | head -1 | cut -d: -f2)
			# The exit of the container's process is the event (pwait, bounded).
			[ -n "$mpid" ] && pwait -t 120 "$mpid" > /dev/null 2>&1
			"$O" --root "$DB" state "$MM" > "$R/$LABEL.memhog.state.json" 2>&1
			ev=$(grep -o '"memory_evidence":[a-z]*' "$BMM/rdom-final.json" 2>/dev/null | head -1 | cut -d: -f2)
			oe=$(grep -o '"oomerr":[0-9]*' "$BMM/rdom-final.json" 2>/dev/null | head -1 | cut -d: -f2)
			fc=$(grep -o '"failcnt":[0-9]*' "$BMM/rdom-final.json" 2>/dev/null | head -1 | cut -d: -f2)
			[ "${fc:-0}" -gt 0 ] && verdict MEM_LIMIT_ENFORCED PASS "the 64 MiB limit refused pages (failcnt $fc)" \
				|| verdict MEM_LIMIT_ENFORCED FAIL "failcnt ${fc:-none}: $(cut -c1-300 "$BMM/rdom-final.json" 2>/dev/null)"
			[ "$ev" = true ] && [ "${oe:-0}" -gt 0 ] && [ -f "$BMM/oom" ] \
				&& verdict MEM_OOM_EVIDENCE PASS "own-domain oomerr $oe, memory_evidence true, oom marker present" \
				|| verdict MEM_OOM_EVIDENCE FAIL "evidence ${ev:-none} oomerr ${oe:-none} marker $([ -f "$BMM/oom" ] && echo present || echo absent)"
		else
			# Both verdicts on every path (review 2 M-A): the proof greps each.
			verdict MEM_LIMIT_ENFORCED FAIL "create failed: $(cut -c1-200 "$R/$LABEL.create.$MM.log")"
			verdict MEM_OOM_EVIDENCE FAIL "create failed"
		fi
		down "$MM"
	else
		echo "E51_${LABEL}_MEM_LIMIT_ENFORCED=DEFERRED_GUEST_SETUP RDOM_CAP_MEMORY is disabled"
		echo "E51_${LABEL}_MEM_OOM_EVIDENCE=DEFERRED_GUEST_SETUP RDOM_CAP_MEMORY is disabled"
	fi

	[ "$LABEL" != REAL ] || extra_cases

	# A gate the guest's starved ticks made unjudgeable is counted here, so a starved guest never reads
	# as a plain PASS: VERDICT=PASS means every gate was judged and held.
	if [ "$FAILED" != 0 ]; then echo "E51_${LABEL}_VERDICT=FAIL failed=$FAILED unjudged=$UNJUDGED"
	elif [ "$UNJUDGED" != 0 ]; then echo "E51_${LABEL}_VERDICT=UNJUDGED unjudged=$UNJUDGED (every judged gate passed; the rest ran on a starved guest)"
	else echo "E51_${LABEL}_VERDICT=PASS unjudged=0"; fi
	echo "E51_${LABEL}_END"
}

# ---- 0. the fake against the kernel, with the E5-1 scenarios ---------------------
"$D/rdom-conformance" real > "$R/conformance-real.txt" 2>&1; echo "E51_REAL_STATUS=$?"
"$D/rdom-conformance" fake > "$R/conformance-fake.txt" 2>&1; echo "E51_FAKE_STATUS=$?"
"$D/rdom-conformance" diff > "$R/conformance-diff.txt" 2>&1; st=$?
sed 's/^/E51_CONF: /' "$R/conformance-diff.txt" | head -60
echo "E51_CONFORMANCE_STATUS=$st"
grep '^S10' "$R/conformance-real.txt" | sed 's/^/E51_S10_REAL: /'

# ---- 1. the real binary, then the mutation build ----------------------------------
if [ -x "$D/ocijail" ]; then
	run_suite REAL "$D/ocijail" > "$R/suite-REAL.txt" 2>&1; cat "$R/suite-REAL.txt"
else
	echo "E51_OCIJAIL_NOT_STAGED"
fi
if [ -x "$D/ocijail-mut" ]; then
	run_suite MUT "$D/ocijail-mut" > "$R/suite-MUT.txt" 2>&1; cat "$R/suite-MUT.txt"
	# The mutation build keeps every validation and skips the policy call: the
	# enforcement checks MUST fail on it.  A pass would mean the tests do not
	# measure enforcement.
	if grep -q 'E51_MUT_Q_RATE_ENFORCED=FAIL' "$R/suite-MUT.txt" \
	    && grep -q 'E51_MUT_CTR_LIMITED=FAIL' "$R/suite-MUT.txt" \
	    && grep -q 'E51_REAL_Q_RATE_ENFORCED=PASS' "$R/suite-REAL.txt" \
	    && grep -q 'E51_REAL_CTR_LIMITED=PASS' "$R/suite-REAL.txt"; then
		echo "E51_MUTATION_PROOF=PASS the shipped build enforces and the mutation build does not"
	else
		echo "E51_MUTATION_PROOF=FAIL"
	fi
	# The memory half (E5-3): judged only where the kernel has RDOM_CAP_MEMORY.
	if grep -q 'E51_REAL_MEM_LIMIT_ENFORCED=DEFERRED_GUEST_SETUP' "$R/suite-REAL.txt"; then
		echo "E51_MEMORY_MUTATION_PROOF=DEFERRED_GUEST_SETUP RDOM_CAP_MEMORY is disabled"
	elif grep -q 'E51_MUT_MEM_LIMIT_ENFORCED=FAIL create failed' "$R/suite-MUT.txt"; then
		echo "E51_MEMORY_MUTATION_PROOF=FAIL the mutation build failed the create instead of running unlimited"
	elif grep -q 'E51_MUT_MEM_LIMIT_ENFORCED=FAIL' "$R/suite-MUT.txt" \
	    && grep -q 'E51_MUT_MEM_OOM_EVIDENCE=FAIL' "$R/suite-MUT.txt" \
	    && grep -q 'E51_REAL_MEM_LIMIT_ENFORCED=PASS' "$R/suite-REAL.txt" \
	    && grep -q 'E51_REAL_MEM_OOM_EVIDENCE=PASS' "$R/suite-REAL.txt"; then
		echo "E51_MEMORY_MUTATION_PROOF=PASS the shipped build limits memory and reports the OOM, the mutation build does neither"
	else
		echo "E51_MEMORY_MUTATION_PROOF=FAIL"
	fi
fi
echo "E51_END"
exit 0
