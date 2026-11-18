#!/bin/sh
# Isolated API server + etcd on loopback in a disposable 5BSD guest only.
set -eu
[ -f /tests/5bsd-cloud-disposable ] && [ "$(id -u)" = 0 ]
d=${1:?fixture directory required}
case "$d" in /tmp/native-api-*) ;; *) exit 64;; esac
case "${d#/tmp/}" in *[!a-z0-9-]*) exit 64;; esac
[ -d "$d" ]
cleanup_only=${2:-}
owned() { case "$(ps -p "$pid" -o command= 2>/dev/null || :)" in "$d/$name "*) return 0;; *) return 1;; esac; }
stop_one() {
 name=$1
 [ -f "$d/$name.pid" ] || return 0
 pid=$(cat "$d/$name.pid")
 case "$pid" in ''|*[!0-9]*) return 1;; esac
 forced=0
 if owned; then
  kill -TERM "$pid"
  for n in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do owned || break; sleep 1; done
  if owned; then forced=1; kill -KILL "$pid"; fi
 fi
 status=0; wait "$pid" 2>/dev/null || status=$?
 printf 'STOP name=%s pid=%s exit=%s forced=%s\n' "$name" "$pid" "$status" "$forced"
 owned && return 1
 rm -f "$d/$name.pid"
 [ "$forced" = 0 ] || return 1
 [ "$status" = 0 ] || [ "$status" = 143 ] || [ "$cleanup_only" = --cleanup ]
}
cleanup() { result=0; stop_one kube-scheduler || result=1; stop_one kube-controller-manager || result=1; stop_one kube-apiserver || result=1; stop_one etcd || result=1; return "$result"; }
if [ "$cleanup_only" = --cleanup ]; then
 runner_forced=0
 if [ -f "$d/runner.pid" ]; then
  runner=$(cat "$d/runner.pid")
  case "$runner" in ''|*[!0-9]*) exit 65;; esac
  runner_owned() { [ "$(ps -p "$runner" -o command= 2>/dev/null || :)" = "/bin/sh $d/guest-test.sh $d" ]; }
  if runner_owned; then
   kill -TERM "$runner"
   for n in 1 2 3 4 5 6 7 8 9 10; do runner_owned || break; sleep 1; done
   if runner_owned; then runner_forced=1; kill -KILL "$runner"; fi
  fi
 fi
 cleanup_result=0; cleanup || cleanup_result=$?
 printf 'RUNNER_FORCED=%s CLEANUP_EXIT=%s\n' "$runner_forced" "$cleanup_result"
 [ "$runner_forced" = 0 ] && [ "$cleanup_result" = 0 ]
 exit $?
fi
finish() { initial_status=$?; trap - EXIT; set +e; cleanup; cleaned=$?; rm -f "$d/runner.pid"; printf 'TEST_EXIT=%s CLEANUP_EXIT=%s\n' "$initial_status" "$cleaned"; [ "$initial_status" != 0 ] || initial_status=$cleaned; exit "$initial_status"; }
trap finish EXIT
trap 'exit 143' TERM HUP
trap 'exit 130' INT
printf '%s\n' "$$" > "$d/runner.pid"
cd "$d"
while read -r hash file; do [ "$(sha256 -q "$file")" = "$hash" ]; done < binary-hashes.txt
"$d/etcd" --name=native-api --data-dir="$d/data" \
 --listen-client-urls=https://127.0.0.1:23793 --advertise-client-urls=https://127.0.0.1:23793 \
 --listen-peer-urls=https://127.0.0.1:23794 --initial-advertise-peer-urls=https://127.0.0.1:23794 \
 --initial-cluster=native-api=https://127.0.0.1:23794 \
 --cert-file="$d/server.crt" --key-file="$d/server.key" --trusted-ca-file="$d/ca.crt" --client-cert-auth \
 --peer-cert-file="$d/server.crt" --peer-key-file="$d/server.key" --peer-trusted-ca-file="$d/ca.crt" --peer-client-cert-auth \
 > "$d/etcd.log" 2>&1 &
printf '%s\n' "$!" > "$d/etcd.pid"
start_api() {
 set -- "$1"
 if [ -f "$d/front-proxy-ca.crt" ]; then
  set -- "$1" --requestheader-client-ca-file="$d/front-proxy-ca.crt" \
   --requestheader-allowed-names=front-proxy-client \
   --requestheader-extra-headers-prefix=X-Remote-Extra- \
   --requestheader-group-headers=X-Remote-Group --requestheader-username-headers=X-Remote-User \
   --proxy-client-cert-file="$d/front-proxy-client.crt" --proxy-client-key-file="$d/front-proxy-client.key"
 fi
 api_log=$1; shift
 "$d/kube-apiserver" --bind-address=127.0.0.1 --advertise-address=127.0.0.1 --secure-port=16443 \
  --tls-cert-file="$d/server.crt" --tls-private-key-file="$d/server.key" --client-ca-file="$d/ca.crt" \
  --authorization-mode=Node,RBAC --anonymous-auth=false --enable-admission-plugins=NodeRestriction \
  --service-account-issuer=https://kubernetes.default.svc.cluster.local \
  --service-account-signing-key-file="$d/sa.key" --service-account-key-file="$d/sa.pub" \
  --service-cluster-ip-range=10.97.0.0/24 --etcd-servers=https://127.0.0.1:23793 \
  --etcd-cafile="$d/ca.crt" --etcd-certfile="$d/etcd-client.crt" --etcd-keyfile="$d/etcd-client.key" \
  --cert-dir="$d/generated" "$@" > "$d/api-$api_log.log" 2>&1 &
 printf '%s\n' "$!" > "$d/kube-apiserver.pid"
}
probe() { timeout -k 5 240 "$d/native-api-probe" "$d" "$1"; }
probe etcd-ready
start_api first
probe ready
probe unauth
probe create
probe verify
stop_one kube-apiserver
start_api restarted
probe ready
probe verify
if [ -x "$d/kube-controller-manager" ]; then
 "$d/kube-controller-manager" --kubeconfig="$d/kube-controller-manager.kubeconfig" --use-service-account-credentials=true \
  --authentication-kubeconfig="$d/admin.kubeconfig" --authorization-kubeconfig="$d/admin.kubeconfig" \
  --leader-elect=true --bind-address=127.0.0.1 --secure-port=10257 \
  --tls-cert-file="$d/server.crt" --tls-private-key-file="$d/server.key" \
  --root-ca-file="$d/ca.crt" --service-account-private-key-file="$d/sa.key" \
  > "$d/controller.log" 2>&1 &
 printf '%s\n' "$!" > "$d/kube-controller-manager.pid"
 "$d/kube-scheduler" --kubeconfig="$d/kube-scheduler.kubeconfig" \
  --authentication-kubeconfig="$d/admin.kubeconfig" --authorization-kubeconfig="$d/admin.kubeconfig" \
  --leader-elect=true --bind-address=127.0.0.1 --secure-port=10259 \
  --tls-cert-file="$d/server.crt" --tls-private-key-file="$d/server.key" \
  > "$d/scheduler.log" 2>&1 &
 printf '%s\n' "$!" > "$d/kube-scheduler.pid"
 probe controllers
fi
probe delete
if [ -x "$d/kube-controller-manager" ]; then probe namespace-finalized; fi
cleanup
printf 'PASS servers-stopped\n'
