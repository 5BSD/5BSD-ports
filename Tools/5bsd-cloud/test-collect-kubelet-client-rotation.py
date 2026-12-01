#!/usr/bin/env python3.12
"""Offline tests for read-only kubelet rotation evidence collection."""
import base64
import hashlib
import json
from datetime import datetime, timezone, timedelta
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


HERE = Path(__file__).parent
COLLECTOR = HERE / "collect-kubelet-client-rotation.py"


class CollectorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.openssl = shutil.which("openssl")
        if not cls.openssl:
            raise unittest.SkipTest("OpenSSL is required")

    def setUp(self):
        self.td = tempfile.TemporaryDirectory(prefix="rotation-collector-test-")
        self.root = Path(self.td.name)
        self.pub = self.root / "fixtures"
        self.pub.mkdir()
        self.pki = self.root / "private-test-only"
        self.pki.mkdir()
        self.now = datetime.now(timezone.utc).replace(microsecond=0)
        self.run_ssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                     "-nodes", "-days", "365", "-sha256", "-subj", "/CN=rotation-test-ca",
                     "-addext", "basicConstraints=critical,CA:TRUE", "-addext",
                     "keyUsage=critical,keyCertSign,cRLSign", "-keyout", str(self.pki / "ca.key"),
                     "-out", str(self.pub / "ca.pem"))
        self.run_ssl("req", "-new", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                     "-nodes", "-sha256", "-subj", "/O=system:nodes/CN=system:node:worker-a",
                     "-addext", "keyUsage=digitalSignature,keyEncipherment", "-addext",
                     "extendedKeyUsage=clientAuth", "-keyout", str(self.pki / "client.key"),
                     "-out", str(self.pub / "rotation.csr"))
        self.run_ssl("x509", "-req", "-in", str(self.pub / "rotation.csr"), "-CA",
                     str(self.pub / "ca.pem"), "-CAkey", str(self.pki / "ca.key"), "-set_serial",
                     "0x22", "-days", "30", "-sha256", "-copy_extensions", "copy", "-out",
                     str(self.pub / "issued.pem"))
        self.run_ssl("req", "-new", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                     "-nodes", "-days", "365", "-sha256", "-subj", "/O=system:nodes/CN=system:node:worker-a",
                     "-addext", "basicConstraints=critical,CA:FALSE", "-addext",
                     "keyUsage=digitalSignature,keyEncipherment", "-addext", "extendedKeyUsage=clientAuth",
                     "-keyout", str(self.pki / "old.key"), "-out", str(self.pki / "old.csr"))
        self.run_ssl("x509", "-req", "-in", str(self.pki / "old.csr"), "-CA", str(self.pub / "ca.pem"),
                     "-CAkey", str(self.pki / "ca.key"), "-set_serial", "0x11", "-days", "10",
                     "-sha256", "-copy_extensions", "copy", "-out", str(self.pub / "old.pem"))
        # A kubelet current.pem is a cert+private-key file. The collector must
        # parse only the first public certificate and never copy the key.
        self.current = self.root / "current.pem"
        self.current.write_bytes((self.pub / "issued.pem").read_bytes() + (self.pki / "client.key").read_bytes())
        self.old = self.cert_meta(self.pub / "old.pem")
        self.before = self.root / "before.json"
        self.before.write_text(json.dumps(self.old))
        self.kubeconfig = self.root / "admin.conf"
        self.kubeconfig.write_text("TOP_SECRET_TEST_KUBECONFIG_MUST_NOT_BE_COPIED\n")
        self.csr_obj = {"apiVersion": "certificates.k8s.io/v1", "kind": "CertificateSigningRequestList",
                        "items": [{"metadata": {"name": "csr-worker-a"},
                                   "spec": {"signerName": "kubernetes.io/kube-apiserver-client-kubelet",
                                            "username": "system:node:worker-a", "usages":
                                            ["digital signature", "key encipherment", "client auth"],
                                            "request": base64.b64encode((self.pub / "rotation.csr").read_bytes()).decode()},
                                   "status": {"conditions": [{"type": "Approved", "status": "True"}],
                                              "certificate": base64.b64encode((self.pub / "issued.pem").read_bytes()).decode()}}]}
        self.node_obj = {"apiVersion": "v1", "kind": "Node", "metadata": {"name": "worker-a"}}
        self.fake_kubectl = self.root / "kubectl-fixture.py"
        self.fake_kubectl.write_text(
            "#!/usr/local/bin/python3.12\nimport json,sys\n"
            "args=sys.argv[1:]\n"
            "if 'get' not in args or '-o' not in args or args[args.index('-o')+1] != 'json': sys.exit(33)\n"
            "obj=" + repr(self.csr_obj) + " if args[args.index('get')+1]=='csr' else " + repr(self.node_obj) + "\n"
            "print(json.dumps(obj))\n")
        self.fake_kubectl.chmod(0o700)
        fp = self.cert_meta(self.pub / "issued.pem")["fingerprint_sha256"]
        installed = self.now + timedelta(seconds=2)
        audit_at = self.now + timedelta(seconds=3)
        self.audit = self.root / "audit.jsonl"
        event = {"verb": "update", "objectRef": {"resource": "nodes", "name": "worker-a", "subresource": "status"},
                 "user": {"username": "system:node:worker-a"}, "responseStatus": {"code": 200},
                 "stageTimestamp": audit_at.isoformat(),
                 "annotations": {"5bsd.io/tls-client-cert-sha256": fp}}
        self.audit.write_text(json.dumps(event) + "\n")
        self.restart = self.root / "restart.json"
        self.restart.write_text(json.dumps({"source": "rc-service-log", "service": "kubelet", "event": "started",
                                            "pid": 1234, "at": (self.now + timedelta(seconds=4)).isoformat(), "bootstrap_credential_used": False,
                                            "certificate_fingerprint_sha256": fp}))
        self.installed = installed.isoformat()
        self.output = self.root / "output"

    def tearDown(self):
        self.td.cleanup()

    def run_ssl(self, *args):
        result = subprocess.run([self.openssl, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))

    def cert_meta(self, path):
        result = subprocess.run([self.openssl, "x509", "-in", str(path), "-noout", "-serial", "-subject",
                                 "-issuer", "-startdate", "-enddate", "-fingerprint", "-sha256", "-nameopt", "RFC2253"],
                                check=True, stdout=subprocess.PIPE, text=True).stdout
        fields = dict(line.split("=", 1) for line in result.splitlines())
        subject = fields["subject"]
        import re
        return {"serial": fields["serial"], "fingerprint_sha256": fields["sha256 Fingerprint"].replace(":", "").lower(),
                "subject_cn": re.search(r"(?:^|,)CN=([^,]+)", subject).group(1),
                "subject_orgs": re.findall(r"(?:^|,)O=([^,]+)", subject), "issuer": fields["issuer"],
                "not_before": datetime.strptime(fields["notBefore"], "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc).isoformat(),
                "not_after": datetime.strptime(fields["notAfter"], "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc).isoformat()}

    def run_collector(self, output=None):
        return subprocess.run(["python3.12", str(COLLECTOR), "--node", "worker-a", "--kubectl", str(self.fake_kubectl),
                               "--kubeconfig", str(self.kubeconfig), "--before", str(self.before),
                               "--current-certificate", str(self.current), "--installed-at", self.installed,
                               "--api-audit-jsonl", str(self.audit), "--restart-receipt", str(self.restart),
                               "--trust-bundle", str(self.pub / "ca.pem"), "--output", str(output or self.output)],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def test_collects_public_evidence_and_evaluator_accepts(self):
        result = self.run_collector()
        self.assertEqual(result.returncode, 0, result.stderr)
        evidence = json.loads((self.output / "evidence.json").read_text())
        self.assertEqual(evidence["authenticated_node_update"]["certificate_fingerprint_sha256"],
                         evidence["after"]["fingerprint_sha256"])
        self.assertEqual(evidence["restart"]["bootstrap_credential_used"], False)
        self.assertNotIn(b"PRIVATE KEY-----", (self.output / "public/issued.pem").read_bytes())
        self.assertNotIn(b"TOP_SECRET_TEST_KUBECONFIG", b"".join(p.read_bytes() for p in self.output.rglob("*" ) if p.is_file()))
        self.assertNotIn("current.pem", [str(p.relative_to(self.output)) for p in self.output.rglob("*")])

    def test_requires_fingerprint_bound_audit_update(self):
        event = json.loads(self.audit.read_text())
        event["annotations"] = {}
        self.audit.write_text(json.dumps(event) + "\n")
        result = self.run_collector()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("binds the replacement TLS fingerprint", result.stderr)
        self.assertFalse(self.output.exists())

    def test_installed_certificate_must_match_an_approved_issued_csr(self):
        self.current.write_bytes((self.pub / "old.pem").read_bytes() + (self.pki / "old.key").read_bytes())
        result = self.run_collector()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("approved CSR whose issued certificate matches", result.stderr)
        self.assertFalse(self.output.exists())

    def test_rejects_bootstrap_restart_claim(self):
        receipt = json.loads(self.restart.read_text())
        receipt["bootstrap_credential_used"] = True
        self.restart.write_text(json.dumps(receipt))
        result = self.run_collector()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("bootstrap_credential_used=false", result.stderr)
        self.assertFalse(self.output.exists())

    def test_never_copies_unexpected_before_fields(self):
        before = json.loads(self.before.read_text())
        before["operator_private_note"] = "DO_NOT_COPY_SECRET_SENTINEL"
        self.before.write_text(json.dumps(before))
        result = self.run_collector()
        self.assertEqual(result.returncode, 0, result.stderr)
        all_output = b"".join(path.read_bytes() for path in self.output.rglob("*") if path.is_file())
        self.assertNotIn(b"DO_NOT_COPY_SECRET_SENTINEL", all_output)


if __name__ == "__main__":
    unittest.main(verbosity=2)
