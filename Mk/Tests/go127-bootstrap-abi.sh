#!/bin/sh
# Run the Go 1.27 port's ABI check with a real and a failing bootstrap.
set -eu
root=$(CDPATH= cd -- "$(dirname "$0")/../.." && pwd)
: "${BOOTSTRAP_GO_ROOT:?set BOOTSTRAP_GO_ROOT to a working Go bootstrap root}"
tmp=$(mktemp -d "${TMPDIR:-/tmp}/go-bootstrap-abi.XXXXXXXX")
trap 'rm -rf "$tmp"' EXIT HUP INT TERM
mkdir -p "$tmp/positive" "$tmp/negative" "$tmp/failing/bin"
make -C "$root/lang/go127" PORTSDIR="$root" WRKDIR="$tmp/positive" \
    BOOTSTRAP_WRKSRC="$BOOTSTRAP_GO_ROOT" BATCH=yes NO_DEPENDS=yes pre-build > "$tmp/positive.log" 2>&1
grep -q 'Go bootstrap filesystem ABI probe: PASS' "$tmp/positive.log"
printf '#!/bin/sh\nexit 42\n' > "$tmp/failing/bin/go"
chmod +x "$tmp/failing/bin/go"
if make -C "$root/lang/go127" PORTSDIR="$root" WRKDIR="$tmp/negative" \
    BOOTSTRAP_WRKSRC="$tmp/failing" BATCH=yes NO_DEPENDS=yes pre-build > "$tmp/negative.log" 2>&1; then
    echo 'failing bootstrap was accepted' >&2
    exit 1
fi
grep -q 'Error code 42' "$tmp/negative.log"
printf '%s\n' 'Go bootstrap ABI port check: PASS'
