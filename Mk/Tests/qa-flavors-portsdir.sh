#!/bin/sh
# Check flavor QA against this checkout even when it is not /usr/ports.
set -eu

portsdir=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd -P)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/qa-flavors.XXXXXXXX")
trap 'rm -rf "$tmp"' EXIT HUP INT TERM

mkdir -p "$tmp/good" "$tmp/broken" "$tmp/duplicate"
cat > "$tmp/good/Makefile" <<'EOF'
PORTNAME=qa-flavor
PORTVERSION=1
CATEGORIES=misc
MAINTAINER=test@example.invalid
COMMENT=QA flavor regression fixture
FLAVORS=one two
one_PKGNAMEPREFIX=one-
two_PKGNAMEPREFIX=two-
NO_BUILD=yes
NO_ARCH=yes
.include <bsd.port.mk>
EOF
cp "$tmp/good/Makefile" "$tmp/broken/Makefile"
cat >> "$tmp/broken/Makefile" <<'EOF'
.if ${FLAVOR:U} == two
.error deliberate flavor failure
.endif
EOF
sed 's/two_PKGNAMEPREFIX=two-/two_PKGNAMEPREFIX=one-/' \
    "$tmp/good/Makefile" > "$tmp/duplicate/Makefile"

portmake() {
	port=$1
	shift
	make -C "$tmp/$port" "PORTSDIR=$portsdir" \
	    "WRKDIR=$tmp/$port/work" "STAGEDIR=$tmp/$port/stage" \
	    "TMPPLIST=$tmp/$port/plist" "$@"
}

prepare_stage() {
	port=$1
	mkdir -p "$tmp/$port/work" "$tmp/$port/stage/usr/local"
	: > "$tmp/$port/plist"
	cookie=$(portmake "$port" -V STAGE_COOKIE)
	: > "$cookie"
}

portmake good flavors-package-names > "$tmp/names"
printf 'one-qa-flavor-1\ntwo-qa-flavor-1\n' > "$tmp/expected"
cmp "$tmp/expected" "$tmp/names"
portmake good pretty-flavors-package-names > "$tmp/pretty"
grep -q '^one: one-qa-flavor-1$' "$tmp/pretty"
grep -q '^two: two-qa-flavor-1$' "$tmp/pretty"

for port in good broken duplicate; do
	prepare_stage "$port"
done
portmake good stage-qa > "$tmp/good.log" 2>&1
if portmake broken flavors-package-names > "$tmp/broken-names.log" 2>&1; then
	echo 'failed flavor unexpectedly produced successful names' >&2
	exit 1
fi
if portmake broken stage-qa > "$tmp/broken.log" 2>&1; then
	echo 'failed flavor unexpectedly passed QA' >&2
	exit 1
fi
grep -q 'Unable to determine package names for flavors' "$tmp/broken.log"
if portmake duplicate stage-qa > "$tmp/duplicate.log" 2>&1; then
	echo 'duplicate package names unexpectedly passed QA' >&2
	exit 1
fi
grep -q 'Package names are not unique with flavors' "$tmp/duplicate.log"
echo 'Flavor QA uses the selected ports checkout and detects failures'
