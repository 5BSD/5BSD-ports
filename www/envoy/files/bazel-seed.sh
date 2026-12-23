#!/bin/sh
#
# Build Bazel's repository cache and a file-based Go module proxy from the
# port's checksummed distfiles, as listed in bazel-inputs.manifest.
#
# usage: bazel-seed.sh manifest distfile-directory repository-cache goproxy
#
# Every file is copied, never linked, so Bazel cannot change a distfile.  A
# file whose content does not have the hash the manifest names is an error:
# the cache and the proxy hold only what the port's distinfo describes, with
# or without the checksum target.

set -eu

if [ $# -ne 4 ]; then
	echo "usage: bazel-seed.sh manifest distdir cache goproxy" >&2
	exit 64
fi
manifest=$1
dist=$2
cache=$3
goproxy=$4
cas=$cache/content_addressable/sha256

verify()
{
	have=$(sha256 -q "$1")
	if [ "$have" != "$2" ]; then
		echo "bazel-seed: $1: sha256 $have, expected $2" >&2
		exit 1
	fi
}

while read -r kind a b rest; do
	case "$kind" in
	''|'#'*)
		;;
	cas)
		verify "$dist/$a" "$b"
		mkdir -p "$cas/$b"
		cp "$dist/$a" "$cas/$b/file"
		for id in $rest; do
			: > "$cas/$b/$id"
		done
		;;
	gomod)
		verify "$dist/$a" "$b"
		mkdir -p "$goproxy/${rest%/*}"
		cp "$dist/$a" "$goproxy/$rest"
		;;
	goinfo)
		mkdir -p "$goproxy/${a%/*}"
		printf '{"Version":"%s"}\n' "$b" > "$goproxy/$a"
		;;
	*)
		echo "bazel-seed: $manifest: unknown entry: $kind" >&2
		exit 1
		;;
	esac
done < "$manifest"
