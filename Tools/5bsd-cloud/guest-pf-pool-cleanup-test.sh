#!/bin/sh
# Run only in the marked disposable worker; the anchor is never referenced.
set -eu
[ "$(id -u)" = 0 ]
[ -f /tests/5bsd-cloud-disposable ]
[ "$(sysctl -n kern.mac_capability_isolation.enforce)" = 1 ]
a="qualification-pool-cleanup-$$"
work=$(mktemp -d /tmp/pf-pool-cleanup.XXXXXX)
cleanup() {
 pfctl -a "$a" -F rules >/dev/null 2>&1 || true
 pfctl -a "$a" -F Tables >/dev/null 2>&1 || true
 rm -rf "$work"
}
trap cleanup EXIT HUP INT TERM
cat > "$work/rules" <<'EOF'
table <local_sources> const { 192.0.2.100 }
match in inet proto udp from <local_sources> to 192.0.2.10 port 53 rdr-to { 192.0.2.2, 192.0.2.3 } port 53 round-robin
EOF
pfctl -a "$a" -f "$work/rules"
# Replace Local policy with Cluster policy, leaving its explicit table unused.
sed '/^table /d;s/from <local_sources>/from any/' "$work/rules" > "$work/cluster"
pfctl -a "$a" -f "$work/cluster"
pfctl -a "$a" -s Tables > "$work/before"
cat "$work/before"
# This is the port's post-load cleanup. Repeat to cover an already absent table.
for iteration in 1 2; do
 pfctl -a "$a" -t local_sources -T kill
 pfctl -a "$a" -s Tables > "$work/after"
 if grep -q '^local_sources' "$work/after"; then
  echo 'FAIL: obsolete policy table remains'; exit 1
 fi
 table=$(sed -n 's/^\(__automatic_[^@]*\)@.*$/\1/p' "$work/after")
 [ -n "$table" ]
 pfctl -a "$a" -t "$table" -T show > "$work/addresses"
 [ "$(wc -l < "$work/addresses" | tr -d ' ')" = 2 ]
 grep -q '192.0.2.2$' "$work/addresses"
 grep -q '192.0.2.3$' "$work/addresses"
 echo "PASS: iteration $iteration retained both endpoint addresses"
done
# Negative control: the old broad cleanup removes the pool while rules remain.
pfctl -a "$a" -F Tables
[ -z "$(pfctl -a "$a" -s Tables)" ]
pfctl -a "$a" -sr | grep -q rdr-to
echo 'PASS: old cleanup reproduced missing pool with surviving redirect rule'
