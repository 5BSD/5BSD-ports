#!/bin/sh
# Static invariant of E5-3 (design kubernetes-e5-runtime-enforcement.md O4/O5,
# 6.1 "Static invariant"): the sampled-RSS RCTL memory path stays removed.
# Usage: rss-path-removed.sh <patched ocijail source directory>
# Fails if any source installs an RCTL rule, names the RCTL memoryuse resource,
# or names the old annotation anywhere but resource.h's refusal.  delete.cpp's
# removal of a pre-E5-3 container's recorded rule (rctl_remove_rule) is allowed.
src=${1:?usage: rss-path-removed.sh <ocijail source dir>}
[ -f "$src/create.cpp" ] || { echo "rss-path-removed: no $src/create.cpp" >&2; exit 2; }
bad=0
for f in "$src"/*.cpp "$src"/*.h; do
	if grep -nE 'rctl_add_rule|memoryuse|add_rss_rule|(^|[^_])rss_limit\(|(^|[^_])rss_rule\(' "$f"; then
		echo "rss-path-removed: RCTL memory path in $f" >&2; bad=1
	fi
	case "${f##*/}" in resource.h) continue ;; esac
	if grep -n 'io\.5bsd\.resources\.rss\.max' "$f"; then
		echo "rss-path-removed: the removed annotation is named in $f" >&2; bad=1
	fi
done
grep -q 'refuse_rss_annotation(config)' "$src/create.cpp" || { echo "rss-path-removed: create no longer refuses the annotation" >&2; bad=1; }
[ "$bad" = 0 ] && echo "PASS rss path removed"
exit $bad
