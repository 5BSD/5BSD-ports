"""Helpers for constructing the disposable worker root filesystem."""
import os
import json
from pathlib import Path


RESCUE_COMMANDS = (
    'hostname', 'ifconfig', 'route', 'ps', 'kill', 'rm', 'chmod', 'chown', 'tar',
)


def link_rescue_commands(root):
    """Add convenience hard links only when the staged base lacks them."""
    rescue = Path(root) / 'rescue'
    binary = rescue / 'rescue'
    if not binary.is_file():
        raise FileNotFoundError(binary)
    for name in RESCUE_COMMANDS:
        target = rescue / name
        if target.exists() or target.is_symlink():
            continue
        os.link(binary, target)


def write_root_copy_receipt(path, source_evidence):
    receipt = {
        'copy_completed': True,
        'source_receipt_sha256': source_evidence['receipt_sha256'],
        'stage_tree': source_evidence['stage_tree'],
    }
    Path(path).write_text(json.dumps(receipt, indent=2) + '\n')
    return receipt


def verify_root_copy_receipt(path, source_evidence):
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError('root-copy receipt must be a regular file')
    receipt = json.loads(path.read_text())
    if (receipt.get('copy_completed') is not True
            or receipt.get('source_receipt_sha256') != source_evidence['receipt_sha256']
            or receipt.get('stage_tree') != source_evidence['stage_tree']):
        raise ValueError('root-copy receipt does not match verified staged source')
    return receipt
