#!/bin/sh
#
# guest-package-closure.sh -- package a staged port closure in a guest with
# the ports framework's own dependency resolution, then install it.
#
# Runs as root in a disposable 5BSD guest (vm-provider.sh EXTRA_SCRIPT),
# with the input tree from stage-closure.py mounted read-only at $IN:
#
#   $IN/ports            the ports tree (git archive of the branch)
#   $IN/pkg-static       pkg(8) from the 5BSD base
#   $IN/base-pkgs/       the guest test stage packages (TEST_PKGDIR), which
#                        the image carries unregistered
#   $IN/order.txt        "origin[@flavor] work-tarball [wrkdir pkgname]" in
#                        dependency order
#   $IN/work/            one tarball per port: its staged WRKDIR
#   $IN/options.conf     optional: per-port options (make.conf syntax) the
#                        host staging used
#   $IN/prebuilt/        optional: packages an earlier run built from this
#                        tree, installed first and not rebuilt
#
# For each port, in order: unpack its staged WRKDIR where the guest's ports
# framework expects it, check its RUN_DEPENDS and LIB_DEPENDS against the
# installed packages with the framework's run-depends/lib-depends targets
# (a missing or too old dependency makes make(1) try to build it with
# DEPENDS_TARGET=missing-dependency, which does not exist, so the check
# fails), make the package (the framework registers the dependencies from
# the installed packages), and pkg add it.  Ends with pkg check -d -a.
# Packages and the logs go to $OUT.

set -eu
IN=${IN:-/usr/src}
OUT=${OUT:-/tmp/kyua-results/openstack}
P=$IN/ports
PKG=$IN/pkg-static
WRK=/tmp/openstack-wrk
PACKAGES=/tmp/openstack-packages
[ -s "$IN/PROVENANCE" ] || { echo "EXPORT_INCOMPLETE: missing PROVENANCE"; exit 1; }
mkdir -p "$OUT" "$WRK" "$PACKAGES" /usr/local/sbin
ln -sf "$PKG" /usr/local/sbin/pkg-static
ln -sf "$PKG" /usr/local/sbin/pkg

MK="make PORTSDIR=$P WRKDIRPREFIX=$WRK PACKAGES=$PACKAGES BATCH=yes \
    PKG_BIN=$PKG TRYBROKEN=${TRYBROKEN:-no} OPTIONS_UNSET=DOCS \
    DISABLE_VULNERABILITIES=yes DEPENDS_TARGET=missing-dependency"
# Per-port option choices the host staging used, if any.
[ ! -f "$IN/options.conf" ] || MK="$MK __MAKE_CONF=$IN/options.conf"

# Install the selected archive even when the test image carries an older
# version of the same package. Keep dependency checks enabled and verify the
# resulting identity: a successful no-op must not count as an upgrade.
install_selected_package()
{
	archive=$1
	wanted=$("$PKG" query -F "$archive" '%o %n-%v') || return 1
	[ -n "$wanted" ] || { echo "PACKAGE_METADATA_FAIL $archive"; exit 1; }
	"$PKG" add -q -f "$archive" || return 1
	installed=$("$PKG" query '%o %n-%v' "${wanted#* }") || return 1
	[ "$installed" = "$wanted" ] || {
		echo "PACKAGE_IDENTITY_FAIL wanted=$wanted installed=$installed"
		exit 1
	}
}

# Register the test-stage packages the image already carries as files.
for f in "$IN"/base-pkgs/*.pkg; do
	install_selected_package "$f"
done

# Packages an earlier qualification run built from this tree, if any:
# pkg add resolves their dependencies among themselves.
for f in "$IN"/prebuilt/*.pkg; do
	[ -e "$f" ] || continue
	install_selected_package "$f"
done

n=0
while read -r origin tarball wrkdir pkgname; do
	[ -n "$origin" ] || continue	# every port prebuilt: an empty list
	n=$((n + 1))
	dir=${origin%@*}
	flavor=
	case $origin in *@*) flavor="FLAVOR=${origin#*@}";; esac
	# order.txt may carry WRKDIR and PKGNAME as computed by the exporter
	# for this tree's paths, which saves two make(1) runs per port.
	[ -n "$wrkdir" ] || wrkdir=$($MK -C "$P/$dir" $flavor -V WRKDIR)
	[ -n "$pkgname" ] || pkgname=$($MK -C "$P/$dir" $flavor -V PKGNAME)
	mkdir -p "$wrkdir"
	tar -xf "$IN/work/$tarball" -C "$wrkdir"
	log=$OUT/logs/$(echo "$origin" | tr '/@' '__').log
	mkdir -p "$OUT/logs"
	echo "PACKAGE_BEGIN $n $origin $pkgname"
	if ! $MK -C "$P/$dir" $flavor run-depends lib-depends package \
	    > "$log" 2>&1; then
		tail -40 "$log"
		echo "PACKAGE_FAIL $origin"
		exit 1
	fi
	install_selected_package "$PACKAGES/All/$pkgname.pkg" >> "$log" 2>&1 || {
		tail -40 "$log"
		echo "PKG_ADD_FAIL $origin"
		exit 1
	}
	# Keep each package with the results as soon as it is installed, so a
	# later port's failure does not lose the ones already built.
	mkdir -p "$OUT/packages"
	cp "$PACKAGES/All/$pkgname.pkg" "$OUT/packages/"
	echo "PACKAGE_OK $origin $pkgname"
done < "$IN/order.txt"

# The export records the exact selected runtime packages, including packages
# satisfied by the baseline and prebuilt archives. Old exports lack this file.
if [ -f "$IN/expected-packages.txt" ]; then
	while read -r origin pkgname; do
		[ -n "$origin" ] || continue
		installed=$("$PKG" query '%o %n-%v' "$pkgname")
		[ "$installed" = "${origin%@*} $pkgname" ] || {
			echo "RUNTIME_IDENTITY_FAIL $origin $pkgname: $installed"
			exit 1
		}
	done < "$IN/expected-packages.txt"
fi

"$PKG" check -d -a
"$PKG" query -a '%n-%v %o' | sort > "$OUT/installed.txt"
mkdir -p "$OUT/packages"
if [ "$n" -gt 0 ]; then
	(cd "$PACKAGES/All" && sha256 -r *.pkg) > "$OUT/packages.sha256"
	# Keep the packages with the results (the guest disk is a snapshot), so
	# a later guest can install exactly these.
	cp "$PACKAGES"/All/*.pkg "$OUT/packages/"
else
	: > "$OUT/packages.sha256"
fi
echo "PACKAGE_CLOSURE_PASS $n"
