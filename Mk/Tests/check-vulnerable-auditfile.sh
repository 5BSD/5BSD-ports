#!/bin/sh
# Verify check-vulnerable uses the requested advisory database and fails closed.
set -eu
scripts=$(CDPATH= cd -- "$(dirname "$0")/../Scripts" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/auditfile-test.XXXXXXXX")
trap 'rm -rf "$tmp"' EXIT HUP INT TERM
cat > "$tmp/pkg" <<'MOCK'
#!/bin/sh
[ "$#" -eq 4 ] && [ "$1" = audit ] && [ "$2" = -f ] && [ "$4" = testport-1.0 ] || exit 2
[ "$(cat "$3")" = allowed ] || { echo 'synthetic advisory'; exit 1; }
MOCK
chmod +x "$tmp/pkg"
printf '%s\n' allowed > "$tmp/allowed audit.xml"
printf '%s\n' blocked > "$tmp/blocked audit.xml"
export dp_SCRIPTSDIR="$scripts" dp_ECHO_MSG=echo dp_PKG_BIN="$tmp/pkg"
export dp_PORTNAME=testport dp_PKGNAME=testport-1.0
export DEBUG_MK_SCRIPTS= DEBUG_MK_SCRIPTS_CHECK_VULNERABLE=
dp_AUDITFILE="$tmp/allowed audit.xml"; export dp_AUDITFILE
sh "$scripts/check-vulnerable.sh" > "$tmp/allowed.log" 2>&1 || { cat "$tmp/allowed.log" >&2; exit 1; }
dp_AUDITFILE="$tmp/blocked audit.xml"; export dp_AUDITFILE
if sh "$scripts/check-vulnerable.sh" > "$tmp/blocked.log" 2>&1; then
    echo 'vulnerable package was allowed' >&2; exit 1
fi
grep -q 'synthetic advisory' "$tmp/blocked.log" || { cat "$tmp/blocked.log" >&2; exit 1; }
echo 'AUDITFILE selection and vulnerability refusal: PASS'
