"""Exact reviewed PF source gate; not a compiler or runtime qualification."""
import hashlib
import json
from pathlib import Path
import re

NATIVE_REQUIRED = {
    'TestUDPConditionalNativeLayout',
    'TestUDPInventoryNativeLayoutDecode',
    'TestUDPInventoryNativeBatchBoundariesAndCancellation',
    'TestUDPInventoryNativeCreatorEndian',
}


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def verify_go_package(package, record, expected_digest, required_tests, tier):
    """Return required tests only after matching the entire reviewed Go tree.

    The external record digest must come from the reviewed build invocation.
    Tests listed here still need actual run/pass/package events in Go JSON.
    """
    package, record = Path(package), Path(record)
    if not re.fullmatch('[0-9a-f]{64}', expected_digest) or digest(record) != expected_digest:
        raise ValueError('review record digest mismatch')
    proof = json.loads(record.read_text())
    if tier not in {'freebsd-cgo', 'freebsd-nocgo', 'freebsd-app'}:
        raise ValueError('unsupported source review tier')
    if proof.get('schema') != 1 or proof.get('tier') != tier:
        raise ValueError('source review tier mismatch')
    files = proof.get('go_files')
    tests = proof.get('required_tests')
    if not isinstance(files, dict) or not files or not isinstance(tests, list):
        raise ValueError('complete source/test record required')
    if any(not isinstance(n, str) or not re.fullmatch(r'[A-Za-z0-9_]+\.go', n)
           or not isinstance(h, str) or not re.fullmatch('[0-9a-f]{64}', h)
           for n, h in files.items()):
        raise ValueError('invalid source entry')
    if any(not isinstance(n, str) or not re.fullmatch(r'Test[A-Za-z0-9_]+', n) for n in tests):
        raise ValueError('invalid required test name')
    if not tests or not required_tests or len(tests) != len(set(tests)) or not set(required_tests) <= set(tests):
        raise ValueError('missing or duplicate mandatory tests')
    if package.is_symlink() or not package.is_dir():
        raise ValueError('regular source directory required')
    actual = {}
    for path in package.rglob('*'):
        if path.is_symlink():
            raise ValueError('symlink in PF source package')
        if path.suffix == '.go':
            if path.parent != package or not path.is_file():
                raise ValueError('unexpected nested/nonregular Go source')
            actual[path.name] = digest(path)
    if actual != files:
        raise ValueError('PF package differs from complete reviewed source')
    return set(tests)


def verify_pf_package(package, record, expected_digest, required_baseline):
    return verify_go_package(package, record, expected_digest,
                             set(required_baseline) | NATIVE_REQUIRED, 'freebsd-cgo')
