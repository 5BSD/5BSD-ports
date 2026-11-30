#!/bin/sh
# Runs only in a disposable guest marked by the accompanying harness.
set -eux
[ -f /tests/5bsd-cloud-disposable ] || exit 2
PATH=/rescue:/sbin:/bin:/usr/sbin:/usr/bin:/usr/local/bin
export PATH
mount -uw /
mount -t devfs devfs /dev 2>/dev/null || true
# The harness preloads Linux modules before boot.
mkdir -p /var/run /var/run/ocijail /tmp
baseline=$(mount -p)
ocijail create -b /tests/parent cloud-parent
for kind in native linux nested child; do
    id="cloud-smoke-${kind}"
    # Exercise relative bundle and root paths; later calls run from /.
    (cd /tests && ocijail create -b "${kind}" "$id") > /tests/${kind}-output
    ocijail state "$id" > /tests/${kind}-created.json
    case $(cat /tests/${kind}-created.json) in *'"status":"created"'*|*'"status": "created"'*) ;; *) exit 1;; esac
    ocijail start "$id"
    n=0
    while [ "$n" -lt 30 ]; do
        ocijail state "$id" > /tests/${kind}-state.json
        case $(cat /tests/${kind}-state.json) in *'"status":"stopped"'*|*'"status": "stopped"'*) break;; esac
        sleep 1
        n=$((n + 1))
    done
    [ "$n" -lt 30 ]
    expected="${kind}-container-ok"
    case "$kind" in nested|child) expected=native-container-ok;; esac
    [ "$(cat /tests/${kind}-output)" = "$expected" ]
    ocijail delete "$id"
    if ocijail state "$id" >/dev/null 2>&1; then exit 1; fi
    [ "$(mount -p)" = "$baseline" ]
    echo "OCI_SMOKE_PASS ${kind}"
done
ocijail delete cloud-parent
for attempt in 1 2 3; do
    id="cloud-rollback-$attempt"
    if ocijail create -b /tests/rollback "$id" > /tests/rollback-output 2>&1; then
        echo "Unexpected successful create"; exit 1
    fi
    case $(cat /tests/rollback-output) in
        *"source path does not exist: /nonexistent-oci-rollback-source"*) ;;
        *) cat /tests/rollback-output; exit 1;;
    esac
    ocijail delete --force "$id" 2>/dev/null || true
    [ "$(mount -p)" = "$baseline" ]
    if ocijail state "$id" >/dev/null 2>&1; then exit 1; fi
    echo "OCI_ROLLBACK_PASS $attempt"
done
echo OCI_SMOKE_COMPLETE
