#!/bin/sh
#
# 5BSD: keep pkg's local database format identical to FreeBSD's.
#
# 5BSD once patched libpkg to its own schema 1000, so a stock pkg could not
# write a 5BSD machine's database (2026-12-27; design
# 5bsd-designs/pkg-schema-realign.md).  This check runs before the port's
# patches are applied and refuses any patch that changes:
#   - the schema version (DB_SCHEMA_MAJOR, DB_SCHEMA_MINOR, user_version);
#   - the schema (CREATE/ALTER/DROP of a table, index, view or trigger, also
#     when the words are split over two lines or C string literals);
#   - the migrations (libpkg/private/db_upgrades.h);
#   - the bundled SQLite build (external/libsqlite, -DSQLITE_ flags);
#   - a repository catalogue schema (libpkg/repo/).
# The one exception is the reviewed one-time conversion of 5BSD's schema 1000
# back to FreeBSD's layout in libpkg/pkgdb.c: the function
# pkgdb_downgrade_5bsd() and its #define.
#
# This is a tripwire against honest mistakes, not a sandbox: review remains
# the control.
#
# Usage: check-schema-aligned.sh patch-file[:-pN]...

status=0
for arg in "$@"; do
	p=${arg%%:*}		# EXTRA_PATCHES may carry a :-pN suffix
	if [ ! -f "$p" ]; then
		echo "check-schema-aligned.sh: $p: no such patch file" >&2
		status=1
		continue
	fi
	awk -v file="$p" '
	function bad(n, why) {
		printf("%s:%d: %s: %s\n", file, n, why, line[n]) > "/dev/stderr"
		failed = 1
	}
	function target_of(s) {
		sub(/^(\+\+\+|---)[ \t]+/, "", s)
		sub(/[ \t].*$/, "", s)
		sub(/^[ab]\//, "", s)
		return s
	}
	function words(s) {
		# Content without the diff sign, C quotes and escapes.
		s = toupper(substr(s, 2))
		gsub(/\\[nt]/, " ", s)
		gsub(/["\\]/, " ", s)
		return s
	}
	function schema_change(s) {
		return s ~ /(^|[^A-Z_])(CREATE|ALTER|DROP)[ \t]+((TEMP|TEMPORARY|UNIQUE)[ \t]+)?(TABLE|INDEX|VIEW|TRIGGER)([^A-Z_]|$)/
	}
	{ line[NR] = $0 }
	END {
		target = ""
		for (n = 1; n <= NR; n++) {
			l = line[n]
			# Inside a hunk every line is content (its counts say how
			# many); outside, a file header is "--- " then "+++ ".
			inhunk = rold > 0 || rnew > 0
			if (!inhunk && l ~ /^--- / && n < NR &&
			    line[n + 1] ~ /^\+\+\+ /) {
				target = target_of(line[n + 1])
				if (target ~ /(^|\/)db_upgrades\.h$/)
					bad(n + 1, "patches the schema migrations")
				if (target ~ /^external\/libsqlite\//)
					bad(n + 1, "patches the bundled SQLite build")
				if (target ~ /^libpkg\/repo\//)
					bad(n + 1, "patches a repository catalogue")
				n++
				prev = ""
				indown = 0
				continue
			}
			if (!inhunk && l ~ /^@@ /) {
				h = l
				sub(/^@@ -/, "", h)
				split(h, f, /[ ,+]+/)
				# @@ -a[,b] +c[,d] @@: a missing count is 1.
				if (h ~ /^[0-9]+,[0-9]+ /) {
					rold = f[2]; nf = 3
				} else {
					rold = 1; nf = 2
				}
				rest = h
				sub(/^[^+]*\+/, "", rest)
				if (rest ~ /^[0-9]+,[0-9]+/) {
					split(rest, g, /[, ]/); rnew = g[2]
				} else
					rnew = 1
				prev = ""
				indown = 0	# the exception never spans hunks
				continue
			}
			if (inhunk) {
				c = substr(l, 1, 1)
				if (c == "\\")
					continue	# "\ No newline at end of file"
				if (c == "-")
					rold--
				else if (c == "+")
					rnew--
				else {
					rold--; rnew--
				}
			} else if (l !~ /^[+-]/)
				continue
			if (target == "libpkg/pkgdb.c") {
				if (l ~ /^\+#define PKG_5BSD_DBVERSION[ \t]/)
					continue
				if (l ~ /^\+pkgdb_downgrade_5bsd\(struct pkgdb \*db[,)]/) {
					indown = 1
					continue
				}
				# The function ends at its closing brace, added or
				# context.
				if (indown && l ~ /^[ +]\}$/) {
					indown = 0
					continue
				}
				if (indown && l ~ /^\+/)
					continue
			}
			if (l !~ /^[+-]/) {
				prev = ""
				continue
			}
			w = words(l)
			if (w ~ /DB_SCHEMA_(MAJOR|MINOR)/ || w ~ /USER_VERSION/)
				bad(n, "changes the schema version")
			else if (schema_change(w) ||
			    (substr(prev, 1, 1) == substr(l, 1, 1) &&
			    schema_change(words(prev) " " w)))
				bad(n, "changes the schema")
			else if (w ~ /-DSQLITE_/)
				bad(n, "changes the SQLite build")
			prev = l
		}
		exit failed
	}
	' "$p" || status=1
done
if [ $status -ne 0 ]; then
	echo "ports-mgmt/pkg: a 5BSD patch changes pkg's database format;" \
	    "FreeBSD's pkg must keep reading 5BSD's database" \
	    "(5bsd-designs/pkg-schema-realign.md)" >&2
fi
exit $status
