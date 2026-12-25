# Functions of the OpenStack guest scripts.  Sourced; needs $D (the directory
# of the packages and helpers) and $W (a private work directory).
export PATH=/sbin:/bin:/usr/sbin:/usr/bin:/usr/local/sbin:/usr/local/bin
npass=0 nfail=0
pass() { npass=$((npass + 1)); echo "PASS $*"; }
fail() { nfail=$((nfail + 1)); echo "FAIL $*"; }
# yes NAME COMMAND...: the command must succeed.
yes() {
	local name
	name=$1; shift
	if "$@" > "$W/out" 2>&1; then pass "$name"; return 0; fi
	fail "$name"; tail -15 "$W/out" | cut -c1-400 | sed 's/^/    /'; return 1
}
# no NAME COMMAND...: the command must fail.
no() {
	local name
	name=$1; shift
	if "$@" > "$W/out" 2>&1; then
		fail "$name (it succeeded)"; tail -5 "$W/out" | sed 's/^/    /'; return 1
	fi
	pass "$name"
}
# until_ok SECONDS COMMAND...
until_ok() {
	local left
	left=$1; shift
	while ! "$@" > "$W/until" 2>&1; do
		left=$((left - 1))
		[ "$left" -gt 0 ] || { cat "$W/until"; return 1; }
		sleep 1
	done
}
install_pkg() { "$D/pkg-static" add "$D/$(cd "$D" && ls | grep -E "^$1-g?[0-9][^-]*\.pkg\$" | head -1)"; }
# listens PORT: something listens there.  loopback PORT: and only on loopback.
listeners() { sockstat -46lq | awk -v p=":$1" '$5 ~ /^tcp/ && substr($6, length($6) - length(p) + 1) == p { print $6 }' | sort -u; }
listens() { [ -n "$(listeners "$1")" ]; }
silent() { ! listens "$1"; }
loopback() {
	listens "$1" || { echo "nothing listens on $1"; return 1; }
	! listeners "$1" | grep -vE '^(127\.0\.0\.1|\[?::1\]?):'
}
# runs_as ACCOUNT PATTERN: every process of the service is of this account.
# daemon(8), which supervises, stays root and is not counted.
runs_as() {
	local users
	users=$(ps -axo user,command | awk -v p="$2" '$2 != "daemon:" && $2 !~ /awk/ && index($0, p) { print $1 }' | sort -u)
	echo "$2 runs as: $users"
	[ "$users" = "$1" ]
}
mode_is() { stat -f '%Su:%Sg %Lp %N' "$2"; [ "$(stat -f '%Su:%Sg %Lp' "$2")" = "$1" ]; }
readable_by() { su -m "$1" -c "test -r '$2'"; }
# private_config ACCOUNT FILE: mode, and that it does what it says.
private_config() {
	yes "mode-$(basename "$2")" mode_is "root:$1 640" "$2"
	yes "own-account-reads-$(basename "$2")" readable_by "$1" "$2"
	no "other-account-reads-$(basename "$2")" readable_by nobody "$2"
}
# steps PROGRAM STEP [ARGUMENT]: run a Python program and count its PASS and FAIL
# lines; its exit status must agree.
steps() {
	local out status p f
	out="$W/$1.$2.out"
	python3.12 "$D/$1" "$2" ${3:+"$3"} 2>&1 | cut -c1-600 | tee "$out"
	p=$(grep -c '^PASS ' "$out"); f=$(grep -c '^FAIL ' "$out")
	npass=$((npass + p)); nfail=$((nfail + f))
	status=$(sed -n 's/^STEPS_EXIT=//p' "$out")
	[ "$status" = 0 ] && [ "$p" -gt 0 ] || { [ "$f" -gt 0 ] || fail "$1 $2 did not finish"; }
}
# watch_ps, watched_ps: look for the passwords of this test in ps(1) while the
# commands between the two run.  A password that is there must be found.
watch_ps() {
	rm -f "$W/watched" "$W/watched.seen"
	python3.12 "$D/control.py" watch "$W/watched" > "$W/watch.out" 2>&1 &
	watcher=$!
	python3.12 -c "import sys; sys.path.insert(0, '$D'); import osguest; osguest.password('watch-control')"
	sh -c 'sleep 3; :' sh "$(password watch-control)"
}
watched_ps() {
	touch "$W/watched"; wait $watcher
	echo "passwords in ps: $(cat "$W/watched.seen")"
	yes password-watch-control grep -w pw-watch-control "$W/watched.seen"
	no no-password-in-ps-during-the-setup sh -c "tr ' ' '\n' < '$W/watched.seen' | grep -v '^pw-watch-control\$' | grep ."
}
# password NAME: what osguest.py keeps under this name.
password() { sed -n "s/.*\"pw-$1\": \"\([^\"]*\)\".*/\1/p" /root/openstack-guest.json; }
# off SERVICE PORT: not enabled in rc.conf, so "start" starts nothing.
off() {
	service "$1" start > "$W/out" 2>&1
	if grep "^Cannot 'start'" "$W/out" && { [ "$2" = - ] || silent "$2"; }; then pass "$1-is-off-by-default"; else fail "$1-is-off-by-default"; fi
}
# restarted SERVICE PORT PATTERN: stop, then start, with new processes.  PORT
# is - for a service that listens nowhere.
restarted() {
	local old new
	old=$(pgrep -f "$3" | sort | tr '\n' ' ')
	yes "$1-stops" service "$1" stop
	[ "$2" = - ] || yes "$1-port-closed" silent "$2"
	no "$1-processes-gone" pgrep -f "$3"
	no "$1-status-when-stopped" service "$1" status
	yes "$1-starts-again" service "$1" start
	[ "$2" = - ] || yes "$1-listens-again" until_ok 60 loopback "$2"
	yes "$1-status" service "$1" status
	yes "$1-restarts" service "$1" restart
	[ "$2" = - ] || yes "$1-listens-after-restart" until_ok 60 loopback "$2"
	yes "$1-runs-after-restart" until_ok 60 pgrep -f "$3"
	new=$(pgrep -f "$3" | sort | tr '\n' ' ')
	if [ -n "$old" ] && [ -n "$new" ] && [ "$old" != "$new" ]; then pass "$1-new-processes"; else fail "$1-new-processes ($old, $new)"; fi
}
# finish NAME: the summary, which is the last line, and the exit status.
finish() {
	if [ "$nfail" -gt 0 ]; then
		for log in /var/log/keystone /var/log/placement /var/log/glance /var/log/neutron /var/log/nova; do
			for f in "$log"/*.log; do
				[ -f "$f" ] && { echo "== $f"; tail -40 "$f" | cut -c1-300; }
			done
		done
		tail -40 /var/log/messages | cut -c1-300
	fi
	echo "$1 pass=$npass fail=$nfail"
	[ "$nfail" -eq 0 ] && [ "$npass" -gt 0 ]
}
