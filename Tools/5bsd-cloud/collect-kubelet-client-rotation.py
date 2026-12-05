#!/usr/bin/env python3.12
"""Collect read-only, public evidence for one kubelet client certificate rotation.

The collector invokes kubectl only for GETs, reads certificate material through
OpenSSL's x509 parser, and writes public CSR/certificate/CA artifacts. It never
reads, serializes, or copies a private key or kubeconfig. See README.native-tls-bootstrap
for the required API audit and restart receipt contracts.
"""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

from kubelet_client_rotation_evidence import RotationEvidenceError, evaluate_rotation


SIGNER = "kubernetes.io/kube-apiserver-client-kubelet"


def fail(message):
    raise RotationEvidenceError(message)


def read_json(path, label):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, json.JSONDecodeError) as exc:
        fail(label + " is not readable JSON")


def command(argv, label):
    try:
        result = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, check=False, text=True)
    except OSError as exc:
        fail("cannot execute " + label)
    if result.returncode:
        fail(label + " failed (exit " + str(result.returncode) + ")")
    return result.stdout


def kubectl_json(kubectl, kubeconfig, *args):
    return json.loads(command([kubectl, "--kubeconfig", str(kubeconfig), *args, "-o", "json"],
                              "kubectl read request"))


def public_cert_metadata(openssl, path, label):
    # x509 consumes only the first public PEM certificate from kubelet's
    # combined current.pem; private-key bytes are never returned or persisted.
    output = command([openssl, "x509", "-in", str(path), "-noout", "-serial", "-subject",
                      "-issuer", "-startdate", "-enddate", "-fingerprint", "-sha256",
                      "-nameopt", "RFC2253"], label)
    fields = dict(line.split("=", 1) for line in output.splitlines() if "=" in line)
    try:
        subject = fields["subject"]
        cn = re.search(r"(?:^|,)CN=([^,]+)", subject).group(1)
        orgs = re.findall(r"(?:^|,)O=([^,]+)", subject)
        nb = datetime.strptime(fields["notBefore"], "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc)
        na = datetime.strptime(fields["notAfter"], "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc)
        fingerprint = fields["sha256 Fingerprint"].replace(":", "").lower()
        serial = fields["serial"]
        issuer = fields["issuer"]
    except (KeyError, AttributeError, ValueError) as exc:
        fail(label + " certificate metadata could not be parsed")
    if not re.fullmatch(r"[0-9a-f]{64}", fingerprint):
        fail(label + " certificate fingerprint is malformed")
    return {"serial": serial, "fingerprint_sha256": fingerprint, "subject_cn": cn,
            "subject_orgs": orgs, "issuer": issuer, "not_before": nb.isoformat(),
            "not_after": na.isoformat()}


def b64_public(value, label):
    if not isinstance(value, str) or not value:
        fail(label + " is missing")
    try:
        return base64.b64decode(value, validate=True)
    except (ValueError, base64.binascii.Error):
        fail(label + " is not valid base64")


def csr_request(openssl, csr_data, node):
    with tempfile.NamedTemporaryFile(prefix="rotation-csr-", suffix=".pem") as f:
        f.write(csr_data)
        f.flush()
        output = command([openssl, "req", "-in", f.name, "-verify", "-noout", "-subject", "-nameopt", "RFC2253"],
                         "CSR signature verification")
    subject = output.strip().split("subject=", 1)[-1]
    cn = re.search(r"(?:^|,)CN=([^,]+)", subject)
    orgs = re.findall(r"(?:^|,)O=([^,]+)", subject)
    if cn is None or cn.group(1) != "system:node:" + node or "system:nodes" not in orgs:
        fail("CSR cryptographic subject does not match requested node")
    return cn.group(1), orgs


def candidate_csrs(csr_list, node):
    matches = []
    for item in csr_list.get("items", []):
        spec = item.get("spec", {})
        if (spec.get("signerName") != SIGNER or
                spec.get("username") != "system:node:" + node):
            continue
        condition_list = item.get("status", {}).get("conditions", [])
        conditions = {c.get("type"): c.get("status") for c in condition_list}
        request = spec.get("request")
        cert = item.get("status", {}).get("certificate")
        if (conditions.get("Approved") == "True" and conditions.get("Denied") != "True" and
                conditions.get("Failed") != "True" and cert and request):
            matches.append(item)
    return matches


def read_audit(path, node, fingerprint, after_time):
    found = []
    try:
        lines = Path(path).read_text().splitlines()
    except OSError:
        fail("API audit evidence cannot be read")
    for line in lines:
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        ref = event.get("objectRef") or {}
        user = (event.get("user") or {}).get("username")
        annotations = event.get("annotations") or {}
        fp = annotations.get("5bsd.io/tls-client-cert-sha256")
        code = (event.get("responseStatus") or {}).get("code", 500)
        if isinstance(code, str) and code.isdigit():
            code = int(code)
        if (event.get("verb") == "update" and ref.get("resource") == "nodes" and
                ref.get("name") == node and ref.get("subresource") == "status" and
                user == "system:node:" + node and fp == fingerprint and
                isinstance(code, int) and 200 <= code < 300):
            at = event.get("stageTimestamp") or event.get("requestReceivedTimestamp")
            try:
                parsed = datetime.fromisoformat(at.replace("Z", "+00:00"))
            except (AttributeError, ValueError):
                continue
            if parsed.tzinfo is not None and parsed >= after_time:
                found.append(parsed)
    if not found:
        fail("no successful Node status update audit event binds the replacement TLS fingerprint")
    return min(found).astimezone(timezone.utc).isoformat()


def collect(args):
    node = args.node
    output = Path(args.output)
    if output.exists():
        fail("output directory must not already exist")
    if not re.fullmatch(r"[a-z0-9](?:[-a-z0-9.]*[a-z0-9])?", node):
        fail("node name is malformed")
    old_input = read_json(args.before, "pre-rotation public metadata")
    public_fields = ("serial", "fingerprint_sha256", "subject_cn", "subject_orgs", "issuer", "not_before", "not_after")
    if not isinstance(old_input, dict) or any(field not in old_input for field in public_fields):
        fail("pre-rotation public metadata is incomplete")
    # Project the allowed schema so accidental extra fields (including a key,
    # token, or kubeconfig snippet) can never be copied into the output.
    old = {field: old_input[field] for field in public_fields}
    # GET-only API calls. kubeconfig bytes are never opened by this process.
    csr_list = kubectl_json(args.kubectl, args.kubeconfig, "get", "csr")
    node_obj = kubectl_json(args.kubectl, args.kubeconfig, "get", "node", node)
    if node_obj.get("metadata", {}).get("name") != node:
        fail("API returned a different Node")
    after = public_cert_metadata(args.openssl, args.current_certificate, "installed replacement")
    matching = []
    for item in candidate_csrs(csr_list, node):
        issued_candidate = b64_public(item["status"]["certificate"], "issued public certificate")
        if b"PRIVATE KEY-----" in issued_candidate:
            fail("API-issued certificate unexpectedly contains private-key material")
        with tempfile.NamedTemporaryFile(prefix="rotation-issued-", suffix=".pem") as f:
            f.write(issued_candidate)
            f.flush()
            metadata = public_cert_metadata(args.openssl, f.name, "issued")
        if metadata["fingerprint_sha256"] == after["fingerprint_sha256"]:
            matching.append((item, issued_candidate, metadata))
    if len(matching) != 1:
        fail("expected exactly one approved CSR whose issued certificate matches the installed fingerprint; found " + str(len(matching)))
    csr_obj, issued_data, issued = matching[0]
    csr_data = b64_public(csr_obj["spec"]["request"], "CSR request")
    if b"PRIVATE KEY-----" in csr_data:
        fail("API CSR unexpectedly contains private-key material")
    csr_cn, csr_orgs = csr_request(args.openssl, csr_data, node)
    conditions = {c.get("type"): c.get("status") for c in csr_obj.get("status", {}).get("conditions", [])}
    usages = [u.lower() for u in csr_obj.get("spec", {}).get("usages", [])]
    installed_at = args.installed_at
    try:
        installed_time = datetime.fromisoformat(installed_at.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        fail("--installed-at must be an ISO-8601 timestamp")
    if installed_time.tzinfo is None:
        fail("--installed-at must include timezone")
    update_at = read_audit(args.api_audit_jsonl, node, after["fingerprint_sha256"], installed_time)
    restart = read_json(args.restart_receipt, "restart receipt")
    if restart.get("source") not in ("systemd-journal", "rc-service-log"):
        fail("restart receipt must identify trusted systemd or rc service-manager telemetry")
    if restart.get("service") != "kubelet" or restart.get("event") != "started":
        fail("restart receipt must identify a kubelet started event")
    if not isinstance(restart.get("pid"), int) or restart["pid"] <= 0:
        fail("restart receipt must contain the started kubelet process ID")
    if restart.get("bootstrap_credential_used") is not False:
        fail("restart receipt must state bootstrap_credential_used=false")
    if restart.get("certificate_fingerprint_sha256") != after["fingerprint_sha256"]:
        fail("restart receipt does not bind the installed replacement certificate")
    if not isinstance(restart.get("at"), str):
        fail("restart receipt timestamp is missing")
    output.mkdir(mode=0o700, parents=True)
    try:
        artifacts = output / "public"
        artifacts.mkdir(mode=0o700)
        (artifacts / "rotation.csr").write_bytes(csr_data)
        (artifacts / "issued.pem").write_bytes(issued_data)
        ca_data = Path(args.trust_bundle).read_bytes()
        if b"PRIVATE KEY-----" in ca_data:
            fail("trust bundle contains private-key material")
        (artifacts / "trust.pem").write_bytes(ca_data)
        def desc(name):
            data = (artifacts / name).read_bytes()
            return {"path": "public/" + name, "sha256": hashlib.sha256(data).hexdigest()}
        evidence = {"version": 2, "node": node, "before": old, "after": after,
                    "csr": {"name": csr_obj["metadata"]["name"], "signer_name": csr_obj["spec"]["signerName"],
                            "username": csr_obj["spec"]["username"], "subject_cn": csr_cn,
                            "subject_orgs": csr_orgs, "usages": usages,
                            "approved": conditions.get("Approved") == "True", "issued": bool(issued_data)},
                    "installed_at": installed_at,
                    "authenticated_node_update": {"at": update_at,
                        "certificate_fingerprint_sha256": after["fingerprint_sha256"]},
                    "restart": {"at": restart["at"],
                        "certificate_fingerprint_sha256": after["fingerprint_sha256"],
                        "source": restart["source"], "service": "kubelet", "pid": restart["pid"],
                        "bootstrap_credential_used": False},
                    "crypto": {"csr": desc("rotation.csr"), "leaf_certificate": desc("issued.pem"),
                               "trust_bundle": desc("trust.pem")}}
        # Ensure the emitted contract is accepted by the strict existing checker.
        evaluate_rotation(evidence, evidence_root=output, openssl=args.openssl)
        (output / "evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")
        return evidence
    except Exception:
        import shutil
        shutil.rmtree(output, ignore_errors=True)
        raise


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--node", required=True)
    p.add_argument("--kubectl", default="kubectl")
    p.add_argument("--kubeconfig", required=True, help="path only; contents are never read or emitted")
    p.add_argument("--before", required=True, help="public metadata JSON captured before rotation")
    p.add_argument("--current-certificate", required=True, help="kubelet current.pem; only x509 public certificate is parsed")
    p.add_argument("--installed-at", required=True, help="observed install time in ISO-8601 with timezone")
    p.add_argument("--api-audit-jsonl", required=True, help="API audit events with TLS fingerprint annotation")
    p.add_argument("--restart-receipt", required=True, help="sanitized service restart receipt JSON")
    p.add_argument("--trust-bundle", required=True, help="public CA certificate bundle")
    p.add_argument("--output", required=True)
    p.add_argument("--openssl", default="openssl")
    args = p.parse_args()
    os.umask(0o077)
    try:
        evidence = collect(args)
        print(json.dumps({"result": "PASS", "node": args.node,
                          "evidence": str(Path(args.output) / "evidence.json"),
                          "new_fingerprint_sha256": evidence["after"]["fingerprint_sha256"],
                          "scope": "Read-only source collection; live acceptance still requires trusted audit and restart sources"}, indent=2))
    except RotationEvidenceError as exc:
        print("FAIL: " + str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
