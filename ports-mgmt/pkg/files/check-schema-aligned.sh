#!/bin/sh
#
# 5BSD: keep pkg's local database format identical to FreeBSD's.
#
# 5BSD once patched libpkg to its own schema 1000, so a stock pkg could not
# open a 5BSD machine's database (2026-12-27; design
# 5bsd-designs/pkg-schema-realign.md).  This check runs before the port's
# patches are applied and refuses any patch that changes:
#   - the schema version (DB_SCHEMA_MAJOR, DB_SCHEMA_MINOR, user_version);
#   - the schema (CREATE/ALTER/DROP of a table, index, view or trigger);
#   - the migrations (libpkg/private/db_upgrades.h);
#   - the bundled SQLite build (external/libsqlite, -DSQLITE_ flags);
#   - a repository catalogue schema (libpkg/repo/).
# The one exception is the reviewed one-time conversion of 5BSD's schema 1000
# back to FreeBSD's layout, the function pkgdb_downgrade_5bsd() and its
# #define in patch-libpkg_pkgdb.c.
#
# Usage: check-schema-aligned.sh patch-file...

status=0
for p in "$@"; do
	[ -f "$p" ] || continue
	awk -v file="$p" '
	function bad(why) {
		printf("%s:%d: %s: %s\n", file, NR, why, $0) > "/dev/stderr"
		failed = 1
	}
	/^\+\+\+ / {
		target = $2
		if (target ~ /db_upgrades\.h$/)
			bad("patches the schema migrations")
		if (target ~ /^external\/libsqlite\//)
			bad("patches the bundled SQLite build")
		if (target ~ /^libpkg\/repo\//)
			bad("patches a repository catalogue")
		next
	}
	/^--- / { next }
	# The reviewed 1000 -> 42 conversion, added lines only.
	/^\+#define PKG_5BSD_DBVERSION[ \t]/ { next }
	/^\+pkgdb_downgrade_5bsd\(struct pkgdb \*db\)$/ { indown = 1; next }
	indown && /^\+\}$/ { indown = 0; next }
	indown && /^\+/ { next }
	/^[+-]/ {
		line = toupper($0)
		if (line ~ /DB_SCHEMA_(MAJOR|MINOR)/ || line ~ /USER_VERSION/)
			bad("changes the schema version")
		else if (line ~ /(CREATE|ALTER|DROP)[ \t"]+(TEMP[ \t]+|TEMPORARY[ \t]+|UNIQUE[ \t]+)?(TABLE|INDEX|VIEW|TRIGGER)/)
			bad("changes the schema")
		else if (line ~ /-DSQLITE_/)
			bad("changes the SQLite build")
	}
	END { exit failed }
	' "$p" || status=1
done
if [ $status -ne 0 ]; then
	echo "ports-mgmt/pkg: a 5BSD patch changes pkg's database format;" \
	    "FreeBSD's pkg must keep reading 5BSD's database" \
	    "(5bsd-designs/pkg-schema-realign.md)" >&2
fi
exit $status
