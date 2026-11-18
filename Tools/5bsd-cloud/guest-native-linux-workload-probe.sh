set -eu
check_dns() {
 name="$1"; expected="$2"; attempt=0
 while :; do
  nslookup -type=A "$name" > /scratch/dns 2>&1 || :
  if awk -v expected="$expected" '$1 ~ /^Address/ && $NF == expected {ok=1} END {exit !ok}' /scratch/dns; then cat /scratch/dns; break; fi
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
