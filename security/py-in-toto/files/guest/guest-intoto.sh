#!/bin/sh
# in-toto in a disposable guest.  $D: pkg-static and the packages, NN-*.pkg in install order.
D=${1:-/root/vm-extra.d}; W=$(mktemp -d /tmp/intoto.XXXXXX); cd $W || exit 1
npass=0 nfail=0
pass() { npass=$((npass+1)); echo "PASS $*"; }
fail() { nfail=$((nfail+1)); echo "FAIL $*"; }
yes() { n=$1; shift; if "$@" >$W/out 2>&1; then pass "$n"; else fail "$n"; tail -12 $W/out | sed 's/^/    /'; fi; }
# refused NAME REGEX cmd...: it fails, and for the expected reason.
refused() { n=$1 r=$2; shift 2; if "$@" >$W/out 2>&1; then fail "$n (accepted)"; elif grep -qE "$r" $W/out; then pass "$n"; else fail "$n (another reason)"; tail -4 $W/out | sed 's/^/    /'; fi; }
mkdir r; for p in $(ls $D/*.pkg); do cp $p r/; done
yes installs env ASSUME_ALWAYS_YES=yes $D/pkg-static add -M $(ls r/*.pkg)
for t in run record sign verify mock match-products; do yes tool-$t in-toto-$t --help; done
cat > setup.py <<'P'
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PrivateFormat, PublicFormat, NoEncryption
from securesystemslib.signer import CryptoSigner
from in_toto.models.layout import Layout, Step
from in_toto.models.metadata import Envelope
s = {}
for n in ("owner", "alice", "bob", "mallory"):
    k = Ed25519PrivateKey.generate(); s[n] = CryptoSigner(k)
    open(n, "wb").write(k.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
    open(n + ".pub", "wb").write(k.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo))
l = Layout(); l.set_relative_expiration(days=1)
for n in ("alice", "bob"):
    d = s[n].public_key.to_dict(); d["keyid"] = s[n].public_key.keyid; l.keys[d["keyid"]] = d
w = Step(name="write"); w.pubkeys = [s["alice"].public_key.keyid]; w.expected_products = [["CREATE", "app.c"], ["DISALLOW", "*"]]
b = Step(name="build"); b.pubkeys = [s["bob"].public_key.keyid]
b.expected_materials = [["MATCH", "app.c", "WITH", "PRODUCTS", "FROM", "write"], ["DISALLOW", "*"]]
b.expected_products = [["CREATE", "app"], ["ALLOW", "app.c"], ["DISALLOW", "*"]]
l.steps = [w, b]
e = Envelope.from_signable(l); e.create_signature(s["owner"]); e.dump("root.layout")
P
yes layout python3.12 setup.py
cat > good.sh <<'S'
set -e
rm -rf w; mkdir w; cd w; cp ../root.layout .
in-toto-run -n write --signing-key ../${WRITER:-alice} --use-dsse -p app.c -- sh -c 'echo "int main(void){return 0;}" > app.c'
[ -z "$TAMPER" ] || echo "/* changed */" >> app.c
in-toto-run -n build --signing-key ../bob --use-dsse -m app.c -p app app.c -- cc -o app app.c
S
v() { (cd w && in-toto-verify -l root.layout --verification-keys ../${1:-owner}.pub -v); }
yes build sh good.sh
yes verify-good v
refused wrong-owner-key 'ignature|threshold|key' v mallory
mv w/write.*.link x.link; refused missing-step "write|link" v; mv x.link w/$(python3.12 -c 'import json,base64;print("write.%s.link"%json.load(open("x.link"))["signatures"][0]["keyid"][:8])')
yes verify-good-again v
yes tampered-build env TAMPER=1 sh good.sh
refused changed-source 'DISALLOW|disallow' v
yes wrong-writer-build env WRITER=mallory sh good.sh
refused wrong-person "write|threshold|link" v
echo "INTOTO_GUEST pass=$npass fail=$nfail"; cd /; [ $nfail = 0 ]
