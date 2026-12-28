#!/bin/sh
# Run the tests with the ocijail package on a disposable guest, as root, and
# compare it with an older binary.  $D has pkg-static, ocijail.pkg, the
# packages of python312, tests.tar (the test directory of the patched source),
# with_subreaper, compare.py, and maybe ocijail-old.
D=${1:-/root/vm-extra.d}; cd /tmp || exit 1
# The roots of the containers go here, which must not be a tmpfs: unmounting a
# devfs from one makes WITNESS report a lock order reversal at shutdown.
: ${TMPDIR:=/var/tmp/oci}; export TMPDIR; mkdir -p $TMPDIR || exit 1
npass=0 nfail=0
yes() { local n=$1; shift; if "$@"; then npass=$((npass+1)); echo "PASS $n"; else nfail=$((nfail+1)); echo "FAIL $n"; fi; }
ulimit -c 0
for p in indexinfo libiconv gettext-runtime libffi expat mpdecimal readline python312 ocijail; do
	$D/pkg-static info -e $p || yes install-$p $D/pkg-static add $D/$p.pkg
done
yes check $D/pkg-static check -s ocijail
yes version ocijail --version
yes linked sh -c '! ldd /usr/local/bin/ocijail | grep "not found"'
yes features sh -c 'ocijail features | python3.12 -m json.tool > /dev/null'
yes refuses-by-default sh -c 'mkdir -p b/root && echo "{\"ociVersion\":\"1.0.2\",\"process\":{\"args\":[\"/x\"],\"cwd\":\"/\"},\"linux\":{\"resources\":{\"rdma\":{\"a\":{\"hcaHandles\":1}}}}}" > b/config.json && ! ocijail --testing validation create -b b x && ocijail --limit-policy warn --testing validation create -b b x'
chmod +x $D/with_subreaper; [ ! -f $D/ocijail-old ] || chmod +x $D/ocijail-old
yes tests $D/with_subreaper python3.12 $D/compare.py $D
yes nothing-is-left sh -c '[ -z "$(jls -q jid)" ] && ! mount -p | grep -E "$TMPDIR/tmp|/var/run/ocijail"'
yes delete $D/pkg-static delete -y ocijail
echo "OCIJAIL_GUEST pass=$npass fail=$nfail"
[ $nfail -eq 0 ]
