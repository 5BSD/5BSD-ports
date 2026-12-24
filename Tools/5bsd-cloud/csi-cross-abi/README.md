# r16 cross-ABI CSI lab qualification

This tool is specific to the disposable `.56` lab and its pinned control plane,
r16 worker, r20 hostpath CSI driver, and cached native and Linux probe images.
It is not a general-purpose CSI test or a production storage tool. It requires
the sibling `storage-recovery-owned` tools and the exact lab artifacts listed
in the runner. It refuses to run without `--execute` and a private, owned
work-root. A new run creates a fresh CSI volume and intentionally retains it.
There is no DeleteVolume or data deletion operation.

The runner records intents and server-returned UIDs in an fsync-backed journal,
creates a Retain PV and PVC, and runs native write, Linux read, and native read
in separate Pods on the r16 worker. It verifies the exact value, Pod UIDs,
node identity, and Pod cleanup including CRI sandbox and host-local IPAM lease
absence. PV/PVC removal uses UID preconditions. An ambiguous operation stops
and preserves remaining resources; do not retry or remove objects by name.
The runner does not implement general crash recovery or automatic CSI cleanup.

The checks assume a trusted same-UID/root lab. Driver binary hash, PID, command,
mount state, and API identity observations are point-in-time checks, not held
kernel identity fences. Kubernetes logs are addressed by name with UID checks
before and after, leaving a replacement race. CSI r20's data removal uses
pathname-based deletion after point-in-time mount checks, so the retained
volume must not be deleted without independently proving safe ownership and
mount/ancestor fencing or carrying out an independently qualified offline
procedure. The older staged orphan is unrelated and must remain untouched.

Run offline tests from this directory:

    python3.12 -m unittest discover -s . -p 'test_*.py' -v

The 2026-12-03 source candidate passed the cross-ABI lab flow with CSI volume
`dd2df9bc-ef44-11f1-8b90-525400550301`, retained deliberately. Its first run
stopped on an SSH banner timeout after the Linux read; a separately reviewed
journal-bound one-shot resume confirmed the last native read and verified
API/sandbox/lease cleanup. Receipt:
`/home/koryheard/csi-cross-abi-run-r1/csi-cross-5j053aqf/resume-result.json`,
SHA256 `362db52ae49f0e8cfd4f7b16f606022891afe76c3fed8d5dff1947483593080d`.
Original failure and full journal remain alongside it. This installed-layout
candidate changes the helper import path and has offline tests only; it has not
itself been run live. The one-off resume is not a general recovery mechanism.
