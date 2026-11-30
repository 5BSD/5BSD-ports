set -eu
check_dns() {
 name="$1"; expected="$2"; attempt=0
 while :; do
  dns_output="${DNS_OUTPUT:-/scratch/dns}"
  if nslookup -type=A "$name" > "$dns_output" 2>&1 && awk -v name="$name" -v expected="$expected" '
   BEGIN {name=tolower(name); sub(/\.$/, "", name)}
   $1 == "Name:" {answer=tolower($2); sub(/\.$/, "", answer); matching=(answer==name)}
   matching && $1 ~ /^Address/ && $NF == expected {ok=1}
   END {exit !ok}
  ' "$dns_output"; then cat "$dns_output"; break; fi
  attempt=$((attempt+1)); test "$attempt" -lt 20; sleep 2
 done
}
check_dns kubernetes.default.svc.cluster.local 10.97.0.1
check_dns native-web.native-linux-proof-r1.svc.cluster.local "$SERVICE_IP"
test "$(wget -qO- http://native-web.native-linux-proof-r1.svc.cluster.local:8080/)" = "$(cat /fixture/expected)"
printf storage-ok > /scratch/probe
test "$(cat /scratch/probe)" = storage-ok
test -s /var/run/secrets/kubernetes.io/serviceaccount/token
echo DNS_SERVICE_CONFIGMAP_EMPTYDIR_PROJECTED_TOKEN_PASS
