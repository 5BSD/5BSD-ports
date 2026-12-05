#!/usr/bin/env python3.12
"""Test rescue aliases with names already present in the staged base."""
from pathlib import Path
import tempfile

from worker_rootfs import (link_rescue_commands, verify_root_copy_receipt,
                           write_root_copy_receipt)


with tempfile.TemporaryDirectory(prefix='worker-rootfs-') as temp:
    rescue = Path(temp) / 'rescue'
    rescue.mkdir()
    binary = rescue / 'rescue'
    binary.write_bytes(b'multicall rescue binary')

    # A normal base stage already includes hard links for rescue commands.
    existing = rescue / 'hostname'
    existing.hardlink_to(binary)
    original_inode = existing.stat().st_ino

    # Keep a staged command even if it is an independent file.
    independent = rescue / 'tar'
    independent.write_bytes(b'staged tar command')

    link_rescue_commands(temp)

    assert existing.stat().st_ino == original_inode
    assert independent.read_bytes() == b'staged tar command'
    assert (rescue / 'ps').samefile(binary)

    evidence = {'receipt_sha256': 'a' * 64,
                'stage_tree': {'root': '/usr/obj/stage', 'entries': 3,
                               'sha256': 'b' * 64}}
    receipt_path = Path(temp) / 'root-copy.json'
    write_root_copy_receipt(receipt_path, evidence)
    assert verify_root_copy_receipt(receipt_path, evidence)['copy_completed']
    try:
        verify_root_copy_receipt(receipt_path, {**evidence,
                                                'receipt_sha256': 'c' * 64})
    except ValueError:
        pass
    else:
        raise AssertionError('root-copy receipt accepted a different source')

print('worker rootfs rescue aliases: PASS')
