#!/usr/bin/env python3.12
"""Focused tests for source-bound worker base-stage assembly."""
import json
from pathlib import Path
import tempfile
import unittest

from worker_provenance import SCHEMA, stage_tree_digest, verify_staged_source


class WorkerProvenanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir='/usr/obj')
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.stage = self.base / 'stage'
        (self.stage / 'etc').mkdir(parents=True)
        (self.stage / 'etc/rc.conf').write_text('sshd_enable="YES"\n')
        self.receipt = self.base / 'source-provenance.json'
        self.write_receipt()

    def write_receipt(self, **overrides):
        receipt = {
            'schema': SCHEMA,
            'record': 'source-state',
            'source_tree_stable': True,
            'source_root': '/usr/src',
            'git_commit': 'a' * 40,
            'git_branch': 'dev',
            'worktree': 'dirty',
            'stage_tree': stage_tree_digest(self.stage),
        }
        receipt.update(overrides)
        self.receipt.write_text(json.dumps(receipt))

    def test_accepts_exact_build_bsd_stage_and_records_receipt_hash(self):
        evidence = verify_staged_source(self.stage, self.receipt)
        self.assertEqual(evidence['stage_tree']['sha256'],
                         stage_tree_digest(self.stage)['sha256'])
        self.assertEqual(len(evidence['receipt_sha256']), 64)
        self.assertEqual(evidence['git_commit'], 'a' * 40)

    def test_accepts_verified_local_copy_with_canonical_receipt_path(self):
        canonical = '/usr/obj/build-runs/example/package-stage/worker'
        data = json.loads(self.receipt.read_text())
        data['stage_tree']['root'] = canonical
        self.receipt.write_text(json.dumps(data))
        evidence = verify_staged_source(
            self.stage, self.receipt, receipt_stage_root=canonical)
        self.assertEqual(evidence['stage_tree']['root'], canonical)
        self.assertEqual(evidence['stage_tree']['sha256'],
                         stage_tree_digest(self.stage)['sha256'])

    def test_rejects_local_copy_with_wrong_canonical_receipt_path(self):
        with self.assertRaisesRegex(ValueError, 'different stage'):
            verify_staged_source(
                self.stage, self.receipt,
                receipt_stage_root='/usr/obj/build-runs/other-stage')

    def test_rejects_stage_modified_after_build(self):
        (self.stage / 'etc/rc.conf').write_text('sshd_enable="NO"\n')
        with self.assertRaisesRegex(ValueError, 'does not match'):
            verify_staged_source(self.stage, self.receipt)

    def test_rejects_receipt_for_different_stage(self):
        data = json.loads(self.receipt.read_text())
        data['stage_tree']['root'] = str(self.base / 'other-stage')
        self.receipt.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'different stage'):
            verify_staged_source(self.stage, self.receipt)

    def test_rejects_unstable_source_snapshot(self):
        self.write_receipt(source_tree_stable=False)
        with self.assertRaisesRegex(ValueError, 'not stable'):
            verify_staged_source(self.stage, self.receipt)

    def test_rejects_symlink_receipt(self):
        link = self.base / 'receipt-link.json'
        link.symlink_to(self.receipt)
        with self.assertRaisesRegex(ValueError, 'must not be a symlink'):
            verify_staged_source(self.stage, link)

    def test_rejects_symlink_stage(self):
        link = self.base / 'stage-link'
        link.symlink_to(self.stage, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'real directory'):
            verify_staged_source(link, self.receipt)


if __name__ == '__main__':
    unittest.main(verbosity=2)
