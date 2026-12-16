#!/usr/bin/env python3.12
"""Tests for source-matched worker base repository gating and install order."""
import hashlib
import io
import json
from pathlib import Path
import tempfile
import tarfile
import unittest
from unittest.mock import Mock, patch

import worker_base_repository as repo
from worker_packages import REQUIRED_PACKAGES


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class BaseRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir='/usr/obj')
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.repo_parent = self.base / 'repository' / 'FreeBSD:16:amd64'
        self.generation = self.repo_parent / '16.test123'
        self.generation.mkdir(parents=True)
        self.latest = self.repo_parent / 'latest-built'
        self.latest.symlink_to(self.generation.name)
        self.files = {}
        for name in ('meta', 'meta.conf', 'packagesite.pkg', 'data.pkg'):
            item = self.generation / name
            item.write_text('fixture-' + name)
            self.files[name] = sha(item)
        self.base_archive = self.generation / '5BSD-set-base-16.test123.pkg'
        manifest = json.dumps({'name': '5BSD-set-base', 'version': '16.test123',
                               'abi': 'FreeBSD:16:amd64'}).encode()
        with tarfile.open(self.base_archive, 'w') as archive:
            info = tarfile.TarInfo('+COMPACT_MANIFEST')
            info.size = len(manifest)
            archive.addfile(info, io.BytesIO(manifest))
        self.source_receipt = self.base / 'source-provenance.json'
        self.source_receipt.write_text('{"source":"fixture"}\n')
        self.source = {'receipt_sha256': sha(self.source_receipt),
                       'source_root': '/usr/src', 'git_commit': 'a' * 40,
                       'git_branch': 'dev', 'worktree': 'dirty',
                       'status_sha256': 'b' * 64,
                       'tracked_diff_sha256': 'c' * 64,
                       'untracked_files_sha256': 'd' * 64}
        identity = {key: self.source[key] for key in (
            'source_root', 'git_commit', 'git_branch', 'worktree',
            'status_sha256', 'tracked_diff_sha256', 'untracked_files_sha256')}
        self.receipt = self.base / 'repository-provenance.json'
        self.report = {
            'schema': repo.SCHEMA, 'record': 'system-packages',
            'abi': 'FreeBSD:16:amd64', 'generation': self.generation.name,
            'repository_root': str(self.generation),
            'source_provenance_sha256': self.source['receipt_sha256'],
            'source_identity': identity, 'catalog_files': self.files,
            'package_set_identity': {'name': '5BSD-set-base',
                                     'version': '16.test123',
                                     'file': self.base_archive.name,
                                     'sha256': sha(self.base_archive)}}
        self.save()

    def save(self):
        self.receipt.write_text(json.dumps(self.report))

    def verify(self):
        with patch.object(repo, 'REPO_PARENT', self.repo_parent):
            return repo.verify_base_repository(self.source, self.source_receipt,
                                               self.receipt)

    def test_accepts_matching_source_catalog_and_latest_built(self):
        evidence = self.verify()
        self.assertEqual(evidence['generation'], self.generation.name)
        self.assertEqual(evidence['package_set_identity']['name'], '5BSD-set-base')

    def test_candidate_built_link_is_matched_only_when_asked(self):
        candidate = self.repo_parent / 'candidate-built'
        candidate.symlink_to(self.generation.name)
        self.latest.unlink()
        (self.repo_parent / '16.other').mkdir()
        self.latest.symlink_to('16.other')   # latest-built stays on another generation, as for an unpublished candidate
        with self.assertRaisesRegex(ValueError, 'stale for latest-built'):
            self.verify()
        with patch.object(repo, 'REPO_PARENT', self.repo_parent):
            evidence = repo.verify_base_repository(self.source, self.source_receipt,
                                                   self.receipt, link_name='candidate-built')
        self.assertEqual(evidence['generation'], self.generation.name)

    def test_rejects_unknown_link_name(self):
        with patch.object(repo, 'REPO_PARENT', self.repo_parent):
            with self.assertRaisesRegex(ValueError, 'unsupported base repository link'):
                repo.verify_base_repository(self.source, self.source_receipt,
                                            self.receipt, link_name='latest')

    def test_rejects_missing_receipt(self):
        with self.assertRaises(FileNotFoundError):
            with patch.object(repo, 'REPO_PARENT', self.repo_parent):
                repo.verify_base_repository(self.source, self.source_receipt,
                                            self.base / 'missing.json')

    def test_rejects_stale_generation(self):
        self.latest.unlink()
        self.latest.symlink_to('16.other')
        with self.assertRaisesRegex(ValueError, 'latest-built generation is stale'):
            self.verify()

    def test_rejects_mismatched_source_receipt_hash(self):
        self.report['source_provenance_sha256'] = '0' * 64
        self.save()
        with self.assertRaisesRegex(ValueError, 'different source receipt'):
            self.verify()

    def test_rejects_catalog_hash_drift(self):
        (self.generation / 'packagesite.pkg').write_text('changed')
        with self.assertRaisesRegex(ValueError, 'catalog/meta hash mismatch'):
            self.verify()

    def test_installs_base_before_worker_archives_and_checks_closure(self):
        root = self.base / 'root'
        root.mkdir()
        pkg = self.base / 'pkg-static'
        pkg.write_text('fake')
        archives = []
        runner = Mock(side_effect=[None, None, None, None,
                                   Mock(stdout='\n'.join(sorted(REQUIRED_PACKAGES | {'5BSD-set-base'})))])
        result = repo.install_base_then_worker_packages(
            pkg, root, self.generation, archives, runner=runner)
        calls = [call.args[0] for call in runner.call_args_list]
        self.assertIn('update', calls[0])
        self.assertIn('--force', calls[0])
        self.assertIn('5BSD-set-base', calls[1])
        self.assertEqual(calls[2][calls[2].index('add') - 1], 'REPOS_DIR=' + str(
            root / 'var/tmp/worker-pkg-repos'))
        self.assertIn('check', calls[3])
        self.assertEqual(result['registered_packages'], sorted(REQUIRED_PACKAGES | {'5BSD-set-base'}))

    def test_rejects_missing_worker_registration_after_install(self):
        root = self.base / 'root'
        root.mkdir()
        pkg = self.base / 'pkg-static'
        pkg.write_text('fake')
        runner = Mock(side_effect=[None, None, None, None,
                                   Mock(stdout='5BSD-set-base\n')])
        with self.assertRaisesRegex(ValueError, 'lacks required registrations'):
            repo.install_base_then_worker_packages(
                pkg, root, self.generation, [], runner=runner)


if __name__ == '__main__':
    unittest.main(verbosity=2)
