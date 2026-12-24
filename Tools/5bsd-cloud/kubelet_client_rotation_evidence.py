"""Validate public, credential-free evidence for kubelet client cert rotation."""
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess


class RotationEvidenceError(ValueError):
    pass


def _node_name(node):
    # Kubernetes node names are DNS subdomains. Restricting them also makes
    # RFC2253 separators and escapes impossible in the expected CN value.
    if (not isinstance(node, str) or len(node) > 253 or
            not all(re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', part)
                    for part in node.split('.'))):
        raise RotationEvidenceError('node name must be a DNS subdomain')


def _node_subject(subject, node, label):
    # Do not use substring membership: worker-a-evil and system:nodes-extra
    # must not be accepted as worker-a and system:nodes.
    expected = {'CN=system:node:' + node, 'O=system:nodes'}
    fields = subject.split(',')
    if len(fields) != 2 or set(fields) != expected:
        raise RotationEvidenceError(label + ' subject does not match node identity')


def _time(value, label):
    if not isinstance(value, str):
        raise RotationEvidenceError(label + " must be an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise RotationEvidenceError(label + " is not a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None:
        raise RotationEvidenceError(label + " must include a timezone")
    return parsed


def _cert(cert, label, node):
    required = ("serial", "fingerprint_sha256", "subject_cn", "subject_orgs",
                "issuer", "not_before", "not_after")
    if not isinstance(cert, dict) or any(not cert.get(k) for k in required):
        raise RotationEvidenceError(label + " certificate metadata is incomplete")
    if cert["subject_cn"] != "system:node:" + node or "system:nodes" not in cert["subject_orgs"]:
        raise RotationEvidenceError(label + " certificate has the wrong node identity")
    before = _time(cert["not_before"], label + ".not_before")
    after = _time(cert["not_after"], label + ".not_after")
    if after <= before:
        raise RotationEvidenceError(label + " certificate validity interval is empty")
    return cert, before, after


def _artifact(root, descriptor, label, expected_block):
    """Read a hash-pinned public PEM artifact without following symlinks."""
    if not isinstance(descriptor, dict) or not isinstance(descriptor.get("path"), str):
        raise RotationEvidenceError(label + " artifact path is required")
    supplied_hash = descriptor.get("sha256")
    if not isinstance(supplied_hash, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", supplied_hash):
        raise RotationEvidenceError(label + " artifact SHA-256 is invalid")
    rel = Path(descriptor["path"])
    if rel.is_absolute() or not rel.parts or any(p in ("", ".", "..") for p in rel.parts):
        raise RotationEvidenceError(label + " artifact path must be relative to evidence root")
    fd = None
    directory_fd = None
    try:
        directory_fd = os.open(root, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        for part in rel.parts[:-1]:
            next_fd = os.open(part, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) |
                              getattr(os, "O_NOFOLLOW", 0), dir_fd=directory_fd)
            os.close(directory_fd)
            directory_fd = next_fd
        fd = os.open(rel.parts[-1], os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0), dir_fd=directory_fd)
        os.close(directory_fd)
        directory_fd = None
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise RotationEvidenceError(label + " artifact is not a regular file")
        with os.fdopen(fd, "rb") as stream:
            fd = None
            data = stream.read()
    except RotationEvidenceError:
        raise
    except OSError as exc:
        raise RotationEvidenceError(label + " artifact cannot be read beneath evidence root (symlinks are rejected)") from exc
    finally:
        if fd is not None:
            os.close(fd)
        if directory_fd is not None:
            os.close(directory_fd)
    if hashlib.sha256(data).hexdigest() != supplied_hash.lower():
        raise RotationEvidenceError(label + " artifact SHA-256 mismatch")
    if b"PRIVATE KEY-----" in data:
        raise RotationEvidenceError(label + " artifact contains a private-key PEM block")
    if not data.startswith(b"-----BEGIN ") or expected_block not in data:
        raise RotationEvidenceError(label + " artifact has no expected public PEM block")
    return data


def _openssl(openssl, args, *, data=None, label):
    try:
        proc = subprocess.run([openssl, *args], input=data, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, check=False)
    except OSError as exc:
        raise RotationEvidenceError("cannot execute OpenSSL for " + label) from exc
    if proc.returncode != 0:
        raise RotationEvidenceError("OpenSSL rejected " + label)
    return proc.stdout


def _verify_v2_crypto(evidence, root, openssl, node, new, installed):
    crypto = evidence.get("crypto")
    if not isinstance(crypto, dict):
        raise RotationEvidenceError("v2 cryptographic artifact references are required")
    csr = _artifact(root, crypto.get("csr"), "CSR", b"-----BEGIN CERTIFICATE REQUEST-----")
    leaf = _artifact(root, crypto.get("leaf_certificate"), "leaf certificate", b"-----BEGIN CERTIFICATE-----")
    trust = _artifact(root, crypto.get("trust_bundle"), "trust bundle", b"-----BEGIN CERTIFICATE-----")
    intermediate_desc = crypto.get("intermediates")
    intermediates = None
    if intermediate_desc is not None:
        intermediates = _artifact(root, intermediate_desc, "intermediate bundle", b"-----BEGIN CERTIFICATE-----")

    csr_key = _openssl(openssl, ["req", "-in", "/dev/stdin", "-verify", "-noout", "-pubkey"],
                       data=csr, label="CSR signature")
    leaf_key = _openssl(openssl, ["x509", "-in", "/dev/stdin", "-pubkey", "-noout"],
                        data=leaf, label="leaf certificate")
    csr_der = _openssl(openssl, ["pkey", "-pubin", "-outform", "DER"], data=csr_key,
                       label="CSR public key")
    leaf_der = _openssl(openssl, ["pkey", "-pubin", "-outform", "DER"], data=leaf_key,
                        label="leaf public key")
    if csr_der != leaf_der:
        raise RotationEvidenceError("issued certificate public key does not match CSR")

    details = _openssl(openssl, ["x509", "-in", "/dev/stdin", "-noout", "-fingerprint", "-sha256",
                                 "-serial", "-subject", "-issuer", "-nameopt", "RFC2253",
                                 "-startdate", "-enddate"],
                       data=leaf, label="leaf certificate metadata").decode("utf-8", "replace")
    parsed = dict(line.split("=", 1) for line in details.splitlines() if "=" in line)
    fingerprint = parsed.get("sha256 Fingerprint", "").replace(":", "").lower()
    serial = parsed.get("serial", "").lstrip("0").lower() or "0"
    expected_serial = str(new["serial"]).removeprefix("0x").lstrip("0").lower() or "0"
    if fingerprint != str(new["fingerprint_sha256"]).replace(":", "").lower():
        raise RotationEvidenceError("issued leaf fingerprint does not match evidence metadata")
    if serial != expected_serial:
        raise RotationEvidenceError("issued leaf serial does not match evidence metadata")
    leaf_subject = parsed.get("subject", "")
    _node_subject(leaf_subject, node, 'issued leaf')
    if parsed.get("issuer") != str(new["issuer"]):
        raise RotationEvidenceError("issued leaf issuer does not match evidence metadata")
    try:
        actual_start = datetime.strptime(parsed["notBefore"], "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc)
        actual_end = datetime.strptime(parsed["notAfter"], "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc)
    except (KeyError, ValueError) as exc:
        raise RotationEvidenceError("issued leaf validity dates could not be parsed") from exc
    if actual_start != _time(new["not_before"], "after.not_before") or actual_end != _time(new["not_after"], "after.not_after"):
        raise RotationEvidenceError("issued leaf validity does not match evidence metadata")

    epoch = int(installed.astimezone(timezone.utc).timestamp())
    if intermediates is not None:
        # Use temporary files because `openssl verify` accepts filenames for
        # both trust and untrusted chain inputs.
        import tempfile
        with tempfile.TemporaryDirectory(prefix="kubelet-rotation-") as td:
            ca_path = Path(td) / "ca.pem"
            int_path = Path(td) / "intermediates.pem"
            cert_path = Path(td) / "leaf.pem"
            ca_path.write_bytes(trust)
            int_path.write_bytes(intermediates)
            cert_path.write_bytes(leaf)
            verify = subprocess.run([openssl, "verify", "-purpose", "sslclient", "-attime", str(epoch),
                                     "-CAfile", str(ca_path), "-untrusted", str(int_path), str(cert_path)],
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    else:
        import tempfile
        with tempfile.TemporaryDirectory(prefix="kubelet-rotation-") as td:
            ca_path = Path(td) / "ca.pem"
            cert_path = Path(td) / "leaf.pem"
            ca_path.write_bytes(trust)
            cert_path.write_bytes(leaf)
            verify = subprocess.run([openssl, "verify", "-purpose", "sslclient", "-attime", str(epoch),
                                     "-CAfile", str(ca_path), str(cert_path)],
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if verify.returncode != 0:
        raise RotationEvidenceError("issued leaf certificate chain/purpose/validity verification failed")

    # Check the CSR's actual subject, not only the API metadata supplied beside it.
    subject = _openssl(openssl, ["req", "-in", "/dev/stdin", "-noout", "-subject", "-nameopt", "RFC2253"],
                       data=csr, label="CSR subject").decode("utf-8", "replace").strip()
    if not subject.startswith('subject='):
        raise RotationEvidenceError('cryptographic CSR subject is malformed')
    _node_subject(subject[len('subject='):], node, 'cryptographic CSR')
    return True


def evaluate_rotation(evidence, *, evidence_root=None, openssl="openssl"):
    """Require CSR, replacement certificate, node update, and restart evidence.

    Input contains public certificate metadata only. The collector must inspect
    certificates locally and must never put PEM, private keys, or bootstrap
    tokens in this evidence document.
    """
    if not isinstance(evidence, dict):
        raise RotationEvidenceError("evidence must be an object")
    version = evidence.get("version", 1)
    if version not in (1, 2):
        raise RotationEvidenceError("unsupported evidence version")
    node = evidence.get("node")
    _node_name(node)
    old, old_start, old_end = _cert(evidence.get("before"), "before", node)
    new, new_start, new_end = _cert(evidence.get("after"), "after", node)
    if old["issuer"] != new["issuer"]:
        raise RotationEvidenceError("replacement certificate issuer changed")
    if old["serial"] == new["serial"] or old["fingerprint_sha256"] == new["fingerprint_sha256"]:
        raise RotationEvidenceError("replacement certificate did not change")
    if new_start < old_start or new_end <= old_end:
        raise RotationEvidenceError("replacement certificate does not extend validity")

    csr = evidence.get("csr")
    if not isinstance(csr, dict):
        raise RotationEvidenceError("client rotation CSR evidence is required")
    if csr.get("signer_name") != "kubernetes.io/kube-apiserver-client-kubelet":
        raise RotationEvidenceError("CSR has the wrong signer")
    if csr.get("username") != "system:node:" + node:
        raise RotationEvidenceError("CSR requester does not match the node")
    if csr.get("subject_cn") != "system:node:" + node or "system:nodes" not in csr.get("subject_orgs", []):
        raise RotationEvidenceError("CSR subject does not match the node")
    usages = set(csr.get("usages", []))
    if not {"digital signature", "key encipherment", "client auth"}.issubset(usages):
        raise RotationEvidenceError("CSR lacks required client certificate usages")
    if csr.get("approved") is not True or csr.get("issued") is not True:
        raise RotationEvidenceError("CSR was not both approved and issued")

    installed = _time(evidence.get("installed_at"), "installed_at")
    if installed < new_start or installed >= new_end:
        raise RotationEvidenceError("replacement certificate was not valid when installed")
    update = evidence.get("authenticated_node_update")
    if not isinstance(update, dict) or update.get("certificate_fingerprint_sha256") != new["fingerprint_sha256"]:
        raise RotationEvidenceError("authenticated node update did not use the replacement certificate")
    if _time(update.get("at"), "authenticated_node_update.at") < installed:
        raise RotationEvidenceError("authenticated node update predates certificate installation")
    restart = evidence.get("restart")
    if not isinstance(restart, dict) or restart.get("certificate_fingerprint_sha256") != new["fingerprint_sha256"]:
        raise RotationEvidenceError("kubelet restart did not use the replacement certificate")
    if _time(restart.get("at"), "restart.at") < installed:
        raise RotationEvidenceError("kubelet restart predates certificate installation")
    if restart.get("bootstrap_credential_used") is not False:
        raise RotationEvidenceError("restart must prove bootstrap credential was not used")
    if version == 2:
        if evidence_root is None:
            raise RotationEvidenceError("v2 requires a caller-selected evidence root")
        try:
            root = Path(evidence_root).resolve(strict=True)
        except OSError as exc:
            raise RotationEvidenceError("evidence root must be an existing directory") from exc
        if not root.is_dir():
            raise RotationEvidenceError("evidence root must be a directory")
        _verify_v2_crypto(evidence, root, openssl, node, new, installed)
    return {"result": "PASS", "node": node, "old_fingerprint_sha256": old["fingerprint_sha256"],
            "new_fingerprint_sha256": new["fingerprint_sha256"],
            "installed_at": evidence["installed_at"],
            "scope": ("Cryptographic artifact and evidence-contract validation only; not live CSR or kubelet rotation proof"
                      if version == 2 else
                      "Evidence-contract validation only; not live CSR or kubelet rotation proof")}
