"""Verify that a worker base stage is bound to a stable build-bsd receipt."""
import base64
import hashlib
import json
import os
from pathlib import Path
import stat


SCHEMA = 'org.5bsd.build-source-provenance.v1'


def _hash_file(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def stage_tree_digest(stage):
    """Match build-bsd source-provenance.py's deterministic stage digest."""
    stage = os.path.realpath(stage)
    entries = []
    for root, dirs, files in os.walk(stage, topdown=True, followlinks=False):
        dirs.sort()
        files.sort()
        for name in list(dirs):
            if os.path.islink(os.path.join(root, name)):
                dirs.remove(name)
                files.append(name)
        for name in dirs + files:
            path = os.path.join(root, name)
            rel = os.fsencode(os.path.relpath(path, stage))
            info = os.lstat(path)
            entry = {'path_b64': base64.b64encode(rel).decode('ascii'),
                     'mode': stat.S_IMODE(info.st_mode)}
            if stat.S_ISREG(info.st_mode):
                entry.update(type='file', size=info.st_size, sha256=_hash_file(path))
            elif stat.S_ISDIR(info.st_mode):
                entry['type'] = 'directory'
            elif stat.S_ISLNK(info.st_mode):
                target = os.fsencode(os.readlink(path))
                entry.update(type='symlink', target_b64=base64.b64encode(target).decode('ascii'),
                             sha256=hashlib.sha256(target).hexdigest())
            else:
                entry.update(type='special', rdev=info.st_rdev)
            entries.append(entry)
    entries.sort(key=lambda item: item['path_b64'])
    payload = json.dumps(entries, sort_keys=True, separators=(',', ':')).encode()
    return {'root': stage, 'entries': len(entries),
            'sha256': hashlib.sha256(payload).hexdigest()}


def verify_staged_source(source_root, receipt_path, *, receipt_stage_root=None):
    """Require the exact, unchanged stage recorded by build-bsd.

    This verifies binding and integrity, not signer identity: callers must
    still preserve the receipt as qualification evidence.
    """
    stage_input = Path(source_root).absolute()
    stage = stage_input.resolve(strict=True)
    local_workdisk = Path('/mnt/workdisk')
    on_local_workdisk = (stage.is_relative_to(local_workdisk)
                         and os.path.ismount(local_workdisk))
    if stage != stage_input or not (stage.is_relative_to('/usr/obj') or on_local_workdisk):
        raise ValueError('staged source root must be a real directory under /usr/obj or the mounted local work disk')
    if not stage.is_dir():
        raise ValueError('staged source root must be a directory')
    receipt_input = Path(receipt_path).absolute()
    if receipt_input.is_symlink():
        raise ValueError('source provenance receipt must not be a symlink')
    receipt_file = receipt_input.resolve(strict=True)
    if not receipt_file.is_relative_to('/usr/obj') or not receipt_file.is_file():
        raise ValueError('source provenance receipt must be a regular file under /usr/obj')
    receipt = json.loads(receipt_file.read_text())
    if receipt.get('schema') != SCHEMA or receipt.get('record') != 'source-state':
        raise ValueError('recognized build-bsd source provenance receipt required')
    if receipt.get('source_tree_stable') is not True:
        raise ValueError('source tree was not stable during build')
    expected = receipt.get('stage_tree')
    expected_root = str(stage)
    if receipt_stage_root is not None:
        receipt_root_input = Path(receipt_stage_root).absolute()
        if (receipt_root_input != Path(receipt_stage_root)
                or not receipt_root_input.is_relative_to('/usr/obj')):
            raise ValueError('source provenance stage identity must be an absolute path under /usr/obj')
        expected_root = str(receipt_root_input)
    if not isinstance(expected, dict) or expected.get('root') != expected_root:
        raise ValueError('source provenance receipt names a different stage')
    actual = stage_tree_digest(stage)
    if expected.get('sha256') != actual['sha256'] or expected.get('entries') != actual['entries']:
        raise ValueError('staged base does not match source provenance digest')
    # Keep the receipt's canonical build path in downstream evidence when a
    # byte-for-byte verified local work-disk copy avoids slow 9P path walks.
    actual['root'] = expected_root
    untracked = receipt.get('untracked_files')
    untracked_digest = (hashlib.sha256(json.dumps(
        untracked, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        if isinstance(untracked, list) else None)
    return {'receipt': str(receipt_file), 'receipt_sha256': _hash_file(receipt_file),
            'source_root': receipt.get('source_root'),
            'git_commit': receipt.get('git_commit'),
            'git_branch': receipt.get('git_branch'),
            'worktree': receipt.get('worktree'),
            'status_sha256': receipt.get('status_sha256'),
            'tracked_diff_sha256': receipt.get('tracked_diff_sha256'),
            'untracked_files_sha256': untracked_digest,
            'stage_tree': actual}
