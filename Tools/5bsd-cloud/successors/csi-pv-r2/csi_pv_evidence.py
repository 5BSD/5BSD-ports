"""Fail-closed verifier for source-bound native/Linux CSI PV evidence.

This consumes observations collected by a disposable-cluster runner. It never
talks to Kubernetes or a guest; a PASS means the supplied raw observations
meet the contract, not that this module itself collected them.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from pathlib import Path

HEX256 = re.compile(r"[0-9a-f]{64}\Z")
IMAGE = re.compile(r"\S+@sha256:[0-9a-f]{64}\Z")
DRIVER = "hostpath.csi.k8s.io"


class EvidenceError(ValueError):
    pass


def need(condition: bool, message: str) -> None:
    if not condition:
        raise EvidenceError(message)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _text(obj: dict, key: str) -> str:
    value = obj.get(key)
    need(isinstance(value, str) and bool(value), f"missing {key}")
    return value


def _digest(obj: dict, key: str) -> str:
    value = _text(obj, key)
    need(HEX256.fullmatch(value) is not None, f"invalid {key}")
    return value


def parse_mounts(text: str) -> list[tuple[str, str, str, str]]:
    """Parse `mount -p` output; reject malformed rows rather than ignore them."""
    rows = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line:
            continue
        fields = line.split()
        need(len(fields) == 6, f"malformed mount row {number}")
        rows.append((fields[0], fields[1], fields[2], fields[3]))
    return rows


def verify_pod_mount(snapshot: str, *, state_dir: str, volume_id: str,
                     pod_uid: str, pv_name: str) -> dict:
    """Require exactly the expected nullfs source at this pod's CSI target."""
    need(state_dir.startswith("/") and ".." not in Path(state_dir).parts,
         "invalid state directory")
    for label, value in (("volume id", volume_id), ("pod UID", pod_uid),
                         ("PV name", pv_name)):
        need(bool(value) and "/" not in value and value not in (".", ".."),
             f"invalid {label}")
    source = str(Path(state_dir) / volume_id)
    target = f"/var/lib/kubelet/pods/{pod_uid}/volumes/kubernetes.io~csi/{pv_name}/mount"
    mounts = parse_mounts(snapshot)
    exact = [row for row in mounts if row[1] == target]
    need(len(exact) == 1, "expected exactly one CSI pod target mount")
    row = exact[0]
    need(row[0] == source and row[2] == "nullfs",
         "CSI mount source or filesystem type mismatch")
    return {"source": source, "target": target, "fstype": "nullfs"}


GUEST_CASES = {
    "TestFreeBSDCSIGuestFilesystemLifecycle",
    "TestFreeBSDCSIGuestOccupiedTargetRefusal",
    "TestFreeBSDCSIGuestOrphanPublicationRecovery",
    "TestFreeBSDCSIGuestUnpublishPreservesUnexpectedContents",
}


def _validate(evidence: dict, *, package: Path, guest_test: Path,
              guest_test_result: Path, port_result: Path) -> dict:
    """Validate collected live observations and bind them to exact artifacts."""
    need(isinstance(evidence, dict), "evidence must be an object")
    need(evidence.get("schema") == "5bsd-csi-pv-evidence/v1", "unsupported evidence schema")
    need(evidence.get("collection_result") == "PASS", "live collection did not complete")
    artifacts = evidence.get("artifacts", {})
    expected = {
        "package_sha256": sha256_file(package),
        "guest_test_sha256": sha256_file(guest_test),
        "guest_test_result_sha256": sha256_file(guest_test_result),
        "port_result_sha256": sha256_file(port_result),
    }
    for key, digest in expected.items():
        need(_digest(artifacts, key) == digest, f"{key} does not match supplied artifact")

    try:
        build = json.loads(port_result.read_bytes())
        guest = json.loads(guest_test_result.read_bytes())
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise EvidenceError("port or guest test receipt is not valid JSON") from error
    need(build.get("result") == "BUILD_TEST_PACKAGE_PASS_NOT_GUEST_TESTED",
         "port receipt is not a passing package/source result")
    packages = build.get("packages", {})
    need(isinstance(packages, dict) and expected["package_sha256"] in packages.values(),
         "package hash is absent from port receipt")
    built_guest = build.get("ports", {}).get("csi-driver-host-path", {}).get("guest_binary", {})
    need(built_guest.get("sha256") == expected["guest_test_sha256"],
         "guest test binary is not the one in the port receipt")
    need(guest.get("schema") == "5bsd-csi-guest-test-result/v1" and
         guest.get("result") == "PASS", "current guest CSI test suite did not pass")
    need(guest.get("binary_sha256") == expected["guest_test_sha256"],
         "guest test receipt refers to a different binary")
    need(set(guest.get("passed_cases", [])) == GUEST_CASES and
         len(guest.get("passed_cases", [])) == len(GUEST_CASES) and
         guest.get("failed_cases") == [] and guest.get("skipped_cases") == [],
         "guest CSI lifecycle/recovery cases incomplete or failed")

    identity = evidence.get("identity", {})
    for key in ("cluster_anchor_uid", "namespace", "namespace_uid", "node_name", "node_uid",
                "volume_id", "pv_name", "pv_uid", "pvc_uid"):
        _text(identity, key)
    need(identity.get("driver") == DRIVER, "unexpected CSI driver")

    registration = evidence.get("registration", {})
    need(registration.get("csidriver_present") is True, "CSIDriver not observed")
    need(registration.get("attach_required") is False, "unexpected attach policy")
    need(registration.get("csinode_name") == identity["node_name"] and
         registration.get("csinode_driver_present") is True,
         "CSI node registration not observed on expected node")
    need(registration.get("plugin_socket_ready") is True, "CSI plugin socket not ready")

    binding = evidence.get("binding", {})
    need(binding.get("pv_phase") == "Bound" and binding.get("pvc_phase") == "Bound",
         "PV/PVC are not Bound")
    need(binding.get("pv_uid") == identity["pv_uid"] and
         binding.get("pvc_uid") == identity["pvc_uid"], "PV/PVC UID mismatch")
    need(binding.get("volume_name") == identity["pv_name"] and
         binding.get("claim_ref_uid") == identity["pvc_uid"], "PV/PVC binding mismatch")
    need(binding.get("csi_driver") == DRIVER and
         binding.get("volume_handle") == identity["volume_id"], "CSI volume identity mismatch")

    pods = evidence.get("pods")
    need(isinstance(pods, list) and len(pods) == 2, "exact native then Linux pod observations required")
    need(pods[0].get("pod_uid") != pods[1].get("pod_uid"),
         "native and Linux sessions must be distinct Pod instances")
    nonce = _text(evidence, "nonce")
    verified_mounts = []
    for pod, kind in zip(pods, ("native", "linux")):
        need(pod.get("kind") == kind, f"expected {kind} pod in lifecycle order")
        need(pod.get("node_name") == identity["node_name"] and
             pod.get("node_uid") == identity["node_uid"], f"{kind} pod ran on wrong node")
        _text(pod, "pod_uid")
        image = _text(pod, "image")
        need(IMAGE.fullmatch(image) is not None, f"{kind} image is not digest-pinned")
        runtime_image_id = _text(pod, "runtime_image_id")
        declared_digest = image.rsplit("sha256:", 1)[1]
        need(("sha256:" + declared_digest) in runtime_image_id,
             f"{kind} runtime image ID does not match declared digest")
        need(pod.get("ready") is True, f"{kind} pod did not become Ready")
        need(pod.get("read_value") == nonce, f"{kind} pod did not read the shared nonce")
        need(pod.get("mount_snapshot_sha256") == hashlib.sha256(
            _text(pod, "mount_snapshot").encode()).hexdigest(),
            f"{kind} mount snapshot hash mismatch")
        verified_mounts.append(verify_pod_mount(
            pod["mount_snapshot"], state_dir=_text(evidence, "state_dir"),
            volume_id=identity["volume_id"], pod_uid=pod["pod_uid"],
            pv_name=identity["pv_name"]))
    need(pods[0].get("write_value") == nonce, "native pod did not write the nonce")
    need(pods[1].get("write_value") == nonce + "-linux", "Linux pod did not write its follow-up value")
    need(pods[1].get("read_after_write") == nonce + "-linux", "Linux pod read-back failed")

    cleanup = evidence.get("cleanup", {})
    need(cleanup.get("native_pod_deleted") is True and cleanup.get("linux_pod_deleted") is True,
         "both lifecycle pods must be deleted")
    need(cleanup.get("pvc_retained") is True and cleanup.get("pv_reclaim_policy") == "Retain",
         "test must retain its static PVC/PV evidence")
    need(cleanup.get("remaining_csi_mounts") == [], "CSI mount remains after pod cleanup")
    return {"result": "PASS_LIVE_STATIC_PV_IO_AND_UNPUBLISH_EVIDENCE",
            "artifacts": expected, "identity": identity, "verified_mounts": verified_mounts,
            "scope": "static CSI PV; native write, Linux read/write, exact node mount and pod cleanup; no dynamic provisioning or crash durability claim"}


def validate(evidence: dict, *, package: Path, guest_test: Path,
             guest_test_result: Path, port_result: Path) -> dict:
    """Normalize malformed input failures to EvidenceError for callers."""
    try:
        return _validate(evidence, package=package, guest_test=guest_test,
                         guest_test_result=guest_test_result,
                         port_result=port_result)
    except EvidenceError:
        raise
    except Exception as error:
        raise EvidenceError(f"malformed evidence: {type(error).__name__}") from error


def load(path: Path) -> dict:
    raw = path.read_bytes()
    need(len(raw) <= 4 * 1024 * 1024, "evidence exceeds 4 MiB")
    value = json.loads(raw)
    need(isinstance(value, dict), "evidence root must be an object")
    return value


def write_result(path: Path, result: dict, *, root_path: Path = Path('/usr/obj')) -> None:
    """Create a new evidence result under /usr/obj without following links."""
    root = root_path.resolve(strict=True)
    need(path.is_absolute() and path.name not in ("", ".", ".."),
         "result path must be absolute")
    parent = path.parent.resolve(strict=True)
    need(parent.is_relative_to(root), "result must be under /usr/obj")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0)
    fd = os.open(path, flags, stat.S_IRUSR | stat.S_IWUSR)
    try:
        raw = (json.dumps(result, indent=2) + '\n').encode()
        view = memoryview(raw)
        while view:
            written = os.write(fd, view)
            need(written > 0, "short result write")
            view = view[written:]
        os.fsync(fd)
    finally:
        os.close(fd)
    dirfd = os.open(parent, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
    try:
        os.fsync(dirfd)
    finally:
        os.close(dirfd)
