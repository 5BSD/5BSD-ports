#!/bin/sh
# Disposable 5BSD guest only; localhost test instance, never a host service.
set -eu
[ -f /tests/5bsd-cloud-disposable ]
[ "$(id -u)" = 0 ]
d=${1:?test directory required}
case "$d" in /tmp/etcd-native-*) ;; *) exit 64 ;; esac
case "${d#/tmp/}" in *[!a-z0-9-]*) exit 64 ;; esac
[ -d "$d" ]
pid=
cleanup_only=${2:-}
owned() {
    case "$(ps -p "$pid" -o command= 2>/dev/null || :)" in
        "$d/etcd "*) return 0 ;; *) return 1 ;;
    esac
}
stop_server() {
    if [ -z "$pid" ] && [ -f "$d/server.pid" ]; then pid=$(cat "$d/server.pid"); fi
    if [ -n "$pid" ]; then
        case "$pid" in *[!0-9]*|'') exit 65 ;; esac
        forced=0
        if owned; then
            kill -TERM "$pid"
            for n in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do
                owned || break
                sleep 1
            done
            if owned; then forced=1; kill -KILL "$pid"; fi
        fi
        status=0
        wait "$pid" 2>/dev/null || status=$?
        printf 'SERVER_STOP pid=%s exit=%s forced=%s\n' "$pid" "$status" "$forced"
        owned && return 1
        rm -f "$d/server.pid"
        pid=
        [ "$forced" = 0 ] || return 1
        [ "$status" = 0 ] || [ "$status" = 143 ] || [ "$cleanup_only" = --cleanup ]
    fi
}
if [ "${2:-}" = --cleanup ]; then stop_server; exit 0; fi
finish() {
    initial_status=$?
    trap - EXIT
    set +e
    stop_server
    cleanup_status=$?
    printf 'TEST_EXIT=%s CLEANUP_EXIT=%s\n' "$initial_status" "$cleanup_status" >&2
    if [ "$initial_status" = 0 ] && [ "$cleanup_status" != 0 ]; then initial_status=$cleanup_status; fi
    exit "$initial_status"
}
trap finish EXIT
trap 'exit 143' TERM HUP
trap 'exit 130' INT
cd "$d"
while read -r hash name; do
    [ "$(sha256 -q "$name")" = "$hash" ]
done < binary-hashes.txt
start_server() {
    "$d/etcd" --name=native --data-dir="$d/data" \
        --listen-client-urls=https://127.0.0.1:23791 \
        --advertise-client-urls=https://127.0.0.1:23791 \
        --listen-peer-urls=https://127.0.0.1:23792 \
        --initial-advertise-peer-urls=https://127.0.0.1:23792 \
        --initial-cluster=native=https://127.0.0.1:23792 \
        --cert-file="$d/server.crt" --key-file="$d/server.key" \
        --trusted-ca-file="$d/ca.crt" --client-cert-auth \
        --peer-cert-file="$d/server.crt" --peer-key-file="$d/server.key" \
        --peer-trusted-ca-file="$d/ca.crt" --peer-client-cert-auth \
        >> "$d/server.log" 2>&1 &
    pid=$!
    printf '%s\n' "$pid" > "$d/server.pid"
}
ctl() {
    timeout -k 5 15 "$d/etcdctl" --endpoints=https://127.0.0.1:23791 \
        --cacert="$d/ca.crt" --cert="$d/client.crt" --key="$d/client.key" \
        --dial-timeout=3s --command-timeout=5s "$@"
}
healthy() {
    deadline=$(($(date +%s) + 120))
    while [ "$(date +%s)" -lt "$deadline" ]; do
        owned || return 1
        printf 'HEALTH_ATTEMPT %s\n' "$(date -u +%FT%TZ)" >> "$d/health.log"
        if ctl endpoint health >> "$d/health.log" 2>&1; then return 0; fi
        sleep 2
    done
    return 1
}
start_server
healthy
printf 'PASS authenticated-tls-health\n'
ctl put /5bsd/qualification "$d" > "$d/put.log"
[ "$(ctl get /5bsd/qualification --print-value-only)" = "$d" ]
printf 'PASS authenticated-put-get\n'
if timeout -k 5 15 "$d/etcdctl" --endpoints=https://127.0.0.1:23791 \
    --cacert="$d/ca.crt" --dial-timeout=3s --command-timeout=5s \
    endpoint health > "$d/no-client-cert.log" 2>&1; then exit 1; fi
grep -q "client didn't provide a certificate" "$d/server.log"
healthy
printf 'PASS missing-client-certificate-rejected\n'
if timeout -k 5 15 "$d/etcdctl" --endpoints=https://127.0.0.1:23791 \
    --cacert="$d/bad-ca.crt" --cert="$d/client.crt" --key="$d/client.key" \
    --dial-timeout=3s --command-timeout=5s endpoint health \
    > "$d/wrong-server-ca.log" 2>&1; then exit 1; fi
grep -q 'unknown authority' "$d/wrong-server-ca.log"
healthy
printf 'PASS wrong-server-ca-rejected\n'
stop_server
start_server
healthy
[ "$(ctl get /5bsd/qualification --print-value-only)" = "$d" ]
printf 'PASS data-survives-restart\n'
ctl snapshot save "$d/snapshot.db" > "$d/snapshot-save.log" 2>&1
timeout -k 5 20 "$d/etcdutl" snapshot status "$d/snapshot.db" --write-out=json > "$d/snapshot-status.json"
printf 'PASS snapshot-created\n'
ctl put /5bsd/qualification "$d-after-snapshot" > "$d/put-after-snapshot.log"
[ "$(ctl get /5bsd/qualification --print-value-only)" = "$d-after-snapshot" ]
stop_server
mv "$d/data" "$d/data-before-restore"
timeout -k 5 120 "$d/etcdutl" snapshot restore "$d/snapshot.db" \
    --name=native --data-dir="$d/data" \
    --initial-advertise-peer-urls=https://127.0.0.1:23792 \
    --initial-cluster=native=https://127.0.0.1:23792 \
    > "$d/snapshot-restore.log" 2>&1
start_server
healthy
[ "$(ctl get /5bsd/qualification --print-value-only)" = "$d" ]
printf 'PASS snapshot-restores-original-value\n'
stop_server
[ ! -e "$d/server.pid" ]
printf 'PASS test-server-stopped\n'
