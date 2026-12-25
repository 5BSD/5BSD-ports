#!/bin/sh
#
# Copy the discovery document and the keys of a SPIRE OIDC discovery provider
# that the internet cannot reach to a directory, and from there to wherever
# the issuer URL is served (README.5BSD, "An issuer that cannot be public").
#
# usage: oidc-publish.sh -c ca.pem -i issuer -u provider-url -d directory
#	[command [argument ...]]
#
# provider-url is the provider's own HTTPS address, for example
# https://localhost:8443 ("localhost" must be in its "domains" and in its
# certificate), and ca.pem the certificate that proves it.  Plain HTTP is
# refused: what this script reads becomes the trust root of every verifier.
#
# When the keys or the document changed, "command ... DOCUMENT KEYS" uploads
# the two files; only when it succeeds are they put in the directory.  A failed
# upload is therefore tried again at the next run.  Run it from cron(8) every
# few minutes, as a user of its own; it is silent unless something failed.

usage() { echo "usage: ${0##*/} -c ca -i issuer -u provider-url -d directory [command ...]" >&2; exit 64; }
die() { echo "${0##*/}: $*" >&2; exit 1; }

ca= issuer= url= dir=
while getopts c:d:i:u: o; do
	case $o in
	c) ca=$OPTARG ;;
	d) dir=$OPTARG ;;
	i) issuer=$OPTARG ;;
	u) url=${OPTARG%/} ;;
	*) usage ;;
	esac
done
shift $((OPTIND - 1))
[ -n "$ca" ] && [ -n "$issuer" ] && [ -n "$url" ] && [ -n "$dir" ] || usage
case $url in https://*) ;; *) die "$url: not an https URL" ;; esac
[ -r "$ca" ] || die "$ca: cannot read"

mkdir -p "$dir/.well-known" || exit 1
new=$(mktemp -d "$dir/.new.XXXXXX") || exit 1
trap 'rm -rf "$new"' EXIT
trap 'exit 1' HUP INT TERM

get() { fetch -q -T 20 --no-proxy='*' --ca-cert="$ca" -o "$2" "$url$1" || die "$url$1: not fetched, nothing published"; }
get /.well-known/openid-configuration "$new/doc"
get /keys "$new/keys"
grep -Fq "\"issuer\": \"$issuer\"" "$new/doc" || die "the document is not for issuer $issuer"
grep -q '"kid": "' "$new/keys" || die "the provider returned no keys"
chmod 0644 "$new/doc" "$new/keys"

# The provider lists the keys in no fixed order: compare sorted lines.
same() { [ -f "$2" ] && [ "$(sort "$1")" = "$(sort "$2")" ]; }
same "$new/doc" "$dir/.well-known/openid-configuration" &&
    same "$new/keys" "$dir/keys" && exit 0

if [ $# -gt 0 ]; then
	"$@" "$new/doc" "$new/keys" || die "$1 failed, will be tried again"
fi
mv "$new/keys" "$dir/keys" &&
    mv "$new/doc" "$dir/.well-known/openid-configuration"
