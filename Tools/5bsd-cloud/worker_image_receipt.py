"""The worker image receipt: binds guest.img to the inputs.json it was built from.

build-worker.py removes the image outputs before it writes a new inputs.json
(so a failed or resumed build never leaves an old image beside new inputs) and
writes image-receipt.json atomically after mkimg.  worker_image_provenance.py
verifies the receipt against inputs.json, guest.img and the kernel (E5-3
review 1 M3).

Trust boundary (review 2 L-6): the receipt says which bytes this builder wrote
for which inputs; nothing compares the image's contents with the staging root
(the root kernel the verifier hashes is the copy in work/root, not one read
out of the UFS image).  The receipt and the image are written by the same
builder in the same work directory, so whoever can rewrite the image can
rewrite the receipt: it detects stale and half-finished builds, not tampering.
"""
import hashlib
import json
import os
from pathlib import Path

SCHEMA = 'org.5bsd.worker-image-receipt.v1'
RECEIPT = 'image-receipt.json'
IMAGE = 'guest.img'
# Everything a build derives from inputs.json, removed before a new inputs.json
# is written.  guest.img.host-sha256 is the lab's host-side sidecar of an image.
IMAGE_OUTPUTS = (RECEIPT, IMAGE, 'root.ufs', 'guest.img.host-sha256')


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as source:
        for block in iter(lambda: source.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def discard_image_outputs(work):
    """Remove the receipt first, then the image and what was made with it."""
    work = Path(work)
    for name in IMAGE_OUTPUTS:
        path = work / name
        if path.is_symlink() or path.exists():
            path.unlink()


def write_image_receipt(work, kernel_sha256):
    """Write image-receipt.json atomically for work/inputs.json and work/guest.img."""
    work = Path(work)
    receipt = {
        'schema': SCHEMA,
        'image': IMAGE,
        'image_sha256': sha256(work / IMAGE),
        'inputs_sha256': sha256(work / 'inputs.json'),
        'kernel_sha256': kernel_sha256,
    }
    tmp = work / (RECEIPT + '.tmp')
    with tmp.open('w') as out:
        out.write(json.dumps(receipt, indent=2, sort_keys=True) + '\n')
        out.flush()
        os.fsync(out.fileno())
    os.replace(tmp, work / RECEIPT)
    fd = os.open(work, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    return receipt
