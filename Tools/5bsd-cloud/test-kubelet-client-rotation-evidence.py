#!/usr/bin/env python3.12
"""Test the public evidence contract used to qualify kubelet client rotation."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone, timedelta
import unittest

from kubelet_client_rotation_evidence import evaluate_rotation, RotationEvidenceError


def fixture():
    return {
        "node": "worker-a",
        "before": {"serial": "01", "fingerprint_sha256": "old", "subject_cn": "system:node:worker-a",
                   "subject_orgs": ["system:nodes"], "issuer": "cluster-ca",
                   "not_before": "2026-01-01T00:00:00Z", "not_after": "2027-01-01T00:00:00Z"},
        "after": {"serial": "02", "fingerprint_sha256": "new", "subject_cn": "system:node:worker-a",
                  "subject_orgs": ["system:nodes"], "issuer": "cluster-ca",
                  "not_before": "2026-06-01T00:00:00Z", "not_after": "2027-06-01T00:00:00Z"},
        "csr": {"signer_name": "kubernetes.io/kube-apiserver-client-kubelet",
                "username": "system:node:worker-a", "subject_cn": "system:node:worker-a",
                "subject_orgs": ["system:nodes"],
                "usages": ["digital signature", "key encipherment", "client auth"],
                "approved": True, "issued": True},
        "installed_at": "2026-06-01T01:00:00Z",
        "authenticated_node_update": {"at": "2026-06-01T01:02:00Z", "certificate_fingerprint_sha256": "new"},
        "restart": {"at": "2026-06-01T01:03:00Z", "certificate_fingerprint_sha256": "new",
                    "bootstrap_credential_used": False},
    }


class RotationEvidence(unittest.TestCase):
    def test_complete_contract(self):
        self.assertEqual(evaluate_rotation(fixture())["result"], "PASS")

    def test_rejects_missing_or_unsafe_rotation_proof(self):
        mutations = [
            ("same fingerprint", lambda x: x["after"].update(fingerprint_sha256="old"), "did not change"),
            ("wrong signer", lambda x: x["csr"].update(signer_name="kubernetes.io/kubelet-serving"), "wrong signer"),
            ("wrong node identity", lambda x: x["csr"].update(username="system:node:other"), "requester"),
            ("missing client usage", lambda x: x["csr"].update(usages=["client auth"]), "usages"),
            ("not issued", lambda x: x["csr"].update(issued=False), "not both approved and issued"),
            ("stale node update", lambda x: x["authenticated_node_update"].update(at="2026-05-31T23:59:00Z"), "predates"),
            ("wrong update certificate", lambda x: x["authenticated_node_update"].update(certificate_fingerprint_sha256="old"), "replacement certificate"),
            ("restart used bootstrap", lambda x: x["restart"].update(bootstrap_credential_used=True), "bootstrap credential"),
            ("timezone missing", lambda x: x.update(installed_at="2026-06-01T01:00:00"), "timezone"),
        ]
        for name, mutate, message in mutations:
            with self.subTest(case=name):
                evidence = copy.deepcopy(fixture())
                mutate(evidence)
                with self.assertRaisesRegex(RotationEvidenceError, message):
                    evaluate_rotation(evidence)

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="rotation-evidence-test-")
        cls.root = Path(cls.temp.name) / "evidence"
        cls.root.mkdir()
        cls.openssl = shutil.which("openssl")
        if cls.openssl is None:
            raise unittest.SkipTest("OpenSSL is required for v2 cryptographic evidence tests")
        pki = Path(cls.temp.name) / "pki"
        pki.mkdir()
        cls.run_openssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                        "-nodes", "-days", "365", "-sha256", "-subj", "/CN=rotation-test-ca",
                        "-addext", "basicConstraints=critical,CA:TRUE",
                        "-addext", "keyUsage=critical,keyCertSign,cRLSign",
                        "-keyout", str(pki / "ca.key"), "-out", str(cls.root / "ca.pem"))
        cls.run_openssl("req", "-new", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                        "-nodes", "-sha256", "-subj", "/O=system:nodes/CN=system:node:worker-a",
                        "-addext", "keyUsage=digitalSignature,keyEncipherment",
                        "-addext", "extendedKeyUsage=clientAuth",
                        "-keyout", str(pki / "client.key"), "-out", str(cls.root / "client.csr"))
        cls.run_openssl("x509", "-req", "-in", str(cls.root / "client.csr"), "-CA", str(cls.root / "ca.pem"),
                        "-CAkey", str(pki / "ca.key"), "-set_serial", "0x02", "-days", "30", "-sha256",
                        "-copy_extensions", "copy", "-out", str(cls.root / "leaf.pem"))
        cls.ca_key = pki / "ca.key"
        cls.client_key = pki / "client.key"
        cls.good = fixture()
        now = datetime.now(timezone.utc).replace(microsecond=0)
        cls.good["before"].update(not_before=(now - timedelta(days=30)).isoformat(),
                                  not_after=(now + timedelta(days=1)).isoformat())
        cls.good["after"].update(not_before=(now - timedelta(minutes=2)).isoformat(),
                                 not_after=(now + timedelta(days=30)).isoformat())
        cls.good["installed_at"] = now.isoformat()
        cls.good["authenticated_node_update"]["at"] = (now + timedelta(seconds=30)).isoformat()
        cls.good["restart"]["at"] = (now + timedelta(seconds=60)).isoformat()
        cls.good["version"] = 2
        cls.good["crypto"] = {
            "csr": cls.artifact("client.csr"),
            "leaf_certificate": cls.artifact("leaf.pem"),
            "trust_bundle": cls.artifact("ca.pem"),
        }
        info = cls.run_openssl("x509", "-in", str(cls.root / "leaf.pem"), "-noout", "-fingerprint", "-sha256",
                               "-serial", "-issuer", "-nameopt", "RFC2253", "-startdate", "-enddate")
        fields = dict(line.split("=", 1) for line in info.splitlines())
        cls.good["after"]["fingerprint_sha256"] = fields["sha256 Fingerprint"].replace(":", "").lower()
        cls.good["after"]["serial"] = fields["serial"]
        cls.good["after"]["issuer"] = fields["issuer"]
        cls.good["before"]["issuer"] = fields["issuer"]
        cls.good["after"]["not_before"] = datetime.strptime(fields["notBefore"], "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc).isoformat()
        cls.good["after"]["not_after"] = datetime.strptime(fields["notAfter"], "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc).isoformat()
        cls.good["authenticated_node_update"]["certificate_fingerprint_sha256"] = cls.good["after"]["fingerprint_sha256"]
        cls.good["restart"]["certificate_fingerprint_sha256"] = cls.good["after"]["fingerprint_sha256"]

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    @classmethod
    def run_openssl(cls, *args):
        result = subprocess.run([cls.openssl, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if result.returncode:
            raise AssertionError("openssl " + " ".join(args[:2]) + " failed: " + result.stderr)
        return result.stdout

    @classmethod
    def artifact(cls, name):
        data = (cls.root / name).read_bytes()
        return {"path": name, "sha256": hashlib.sha256(data).hexdigest()}

    def clone_root(self):
        root = Path(tempfile.mkdtemp(prefix="rotation-case-"))
        for item in self.root.iterdir():
            if item.is_file():
                shutil.copyfile(item, root / item.name)
        self.addCleanup(shutil.rmtree, root)
        return root

    def test_v2_verifies_cryptographic_artifacts(self):
        self.assertEqual(evaluate_rotation(self.good, evidence_root=self.root,
                                           openssl=self.openssl)["result"], "PASS")

    def test_v2_rejects_signed_csr_identity_suffixes(self):
        for index, subject in enumerate((
                "/O=system:nodes/CN=system:node:worker-a-evil",
                "/O=system:nodes-extra/CN=system:node:worker-a")):
            with self.subTest(subject=subject):
                root = self.clone_root()
                evidence = copy.deepcopy(self.good)
                self.run_openssl("req", "-new", "-key", str(self.client_key),
                                 "-subj", subject, "-out", str(root / "bad.csr"))
                evidence["crypto"]["csr"] = self.artifact_from(root, "bad.csr")
                with self.assertRaisesRegex(RotationEvidenceError, "CSR subject"):
                    evaluate_rotation(evidence, evidence_root=root, openssl=self.openssl)

    def test_v2_rejects_signed_leaf_with_wrong_subject(self):
        root = self.clone_root()
        evidence = copy.deepcopy(self.good)
        self.run_openssl("req", "-new", "-key", str(self.client_key),
                         "-subj", "/O=system:nodes/CN=system:node:worker-a-evil",
                         "-out", str(root / "bad.csr"))
        self.run_openssl("x509", "-req", "-in", str(root / "bad.csr"),
                         "-CA", str(root / "ca.pem"), "-CAkey", str(self.ca_key),
                         "-set_serial", "0x02", "-days", "30", "-sha256",
                         "-out", str(root / "bad.pem"))
        evidence["crypto"]["csr"] = self.artifact_from(root, "bad.csr")
        evidence["crypto"]["leaf_certificate"] = self.artifact_from(root, "bad.pem")
        info = self.run_openssl("x509", "-in", str(root / "bad.pem"), "-noout",
                                "-fingerprint", "-sha256", "-startdate", "-enddate")
        fields = dict(line.split("=", 1) for line in info.splitlines())
        fingerprint = fields["sha256 Fingerprint"].replace(":", "").lower()
        evidence["after"]["fingerprint_sha256"] = fingerprint
        evidence["authenticated_node_update"]["certificate_fingerprint_sha256"] = fingerprint
        evidence["restart"]["certificate_fingerprint_sha256"] = fingerprint
        for source, target in (("notBefore", "not_before"), ("notAfter", "not_after")):
            evidence["after"][target] = datetime.strptime(fields[source], "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc).isoformat()
        installed = datetime.fromisoformat(evidence["after"]["not_before"]) + timedelta(seconds=2)
        evidence["installed_at"] = installed.isoformat()
        evidence["authenticated_node_update"]["at"] = (installed + timedelta(seconds=1)).isoformat()
        evidence["restart"]["at"] = (installed + timedelta(seconds=2)).isoformat()
        with self.assertRaisesRegex(RotationEvidenceError, "issued leaf subject"):
            evaluate_rotation(evidence, evidence_root=root, openssl=self.openssl)

    def test_exact_crypto_identity_fields(self):
        from kubelet_client_rotation_evidence import _node_subject
        for subject in ("CN=system:node:worker-a-evil,O=system:nodes",
                        "CN=system:node:worker-a,O=system:nodes-extra",
                        "CN=system:node:worker-a,O=system:nodes,CN=other"):
            with self.subTest(subject=subject), self.assertRaises(RotationEvidenceError):
                _node_subject(subject, "worker-a", "leaf")
        _node_subject("O=system:nodes,CN=system:node:worker-a", "worker-a", "leaf")

    def test_v2_rejects_bad_artifact_evidence(self):
        cases = ["hash", "symlink", "path-escape", "private-key", "tampered-csr", "wrong-key", "untrusted-ca"]
        for case in cases:
            with self.subTest(case=case):
                root = self.clone_root()
                evidence = copy.deepcopy(self.good)
                if case == "hash":
                    evidence["crypto"]["leaf_certificate"]["sha256"] = "0" * 64
                    message = "SHA-256 mismatch"
                elif case == "symlink":
                    (root / "leaf.pem").unlink()
                    (root / "leaf.pem").symlink_to(self.root / "leaf.pem")
                    message = "symlink"
                elif case == "path-escape":
                    evidence["crypto"]["leaf_certificate"]["path"] = "../leaf.pem"
                    message = "relative to evidence root"
                elif case == "private-key":
                    with (root / "ca.pem").open("ab") as stream:
                        stream.write(b"\n-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----\n")
                    evidence["crypto"]["trust_bundle"] = self.artifact_from(root, "ca.pem")
                    message = "private-key"
                elif case == "tampered-csr":
                    lines = (root / "client.csr").read_bytes().splitlines()
                    lines[1] = (b"A" if lines[1][:1] != b"A" else b"B") + lines[1][1:]
                    data = b"\n".join(lines) + b"\n"
                    (root / "client.csr").write_bytes(data)
                    evidence["crypto"]["csr"] = self.artifact_from(root, "client.csr")
                    message = "OpenSSL rejected CSR signature"
                elif case == "wrong-key":
                    pki = root / "other"
                    pki.mkdir()
                    self.run_openssl("req", "-new", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                                     "-nodes", "-sha256", "-subj", "/O=system:nodes/CN=system:node:worker-a",
                                     "-keyout", str(pki / "other.key"), "-out", str(root / "other.csr"))
                    evidence["crypto"]["csr"] = self.artifact_from(root, "other.csr")
                    message = "does not match CSR"
                else:
                    self.run_openssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                                     "-nodes", "-days", "365", "-subj", "/CN=untrusted",
                                     "-addext", "basicConstraints=critical,CA:TRUE",
                                     "-keyout", str(root / "untrusted.key"), "-out", str(root / "untrusted.pem"))
                    (root / "untrusted.key").unlink()
                    evidence["crypto"]["trust_bundle"] = self.artifact_from(root, "untrusted.pem")
                    message = "chain/purpose/validity"
                with self.assertRaisesRegex(RotationEvidenceError, message):
                    evaluate_rotation(evidence, evidence_root=root, openssl=self.openssl)

    @staticmethod
    def artifact_from(root, name):
        data = (root / name).read_bytes()
        return {"path": name, "sha256": hashlib.sha256(data).hexdigest()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    args = parser.parse_args()
    work = args.work.resolve()
    if work.exists() or not work.is_relative_to("/usr/obj"):
        parser.error("new /usr/obj work directory required")
    work.mkdir(mode=0o700)
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(RotationEvidence)
    result = unittest.TestResult()
    suite.run(result)
    for test, error in result.failures + result.errors:
        print("FAIL:", test, error)
    if result.failures or result.errors:
        raise SystemExit(1)
    here = Path(__file__).parent
    report = {"result": "PASS", "tests": result.testsRun,
              "scope": "Synthetic v1 metadata and v2 OpenSSL artifact tests; no live CSR issuance or kubelet rotation",
              "inputs_sha256": {name: hashlib.sha256((here / name).read_bytes()).hexdigest()
                                for name in ("kubelet_client_rotation_evidence.py", Path(__file__).name)}}
    (work / "result.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
