#!/usr/bin/env python3.12
"""Offline pin/patch audit tests with temporary ports and tiny local Git repos."""
import copy
import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('tracking', Path(__file__).with_name('check-support-port-tracking.py'))
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name); self.port = self.root/'sysutils/cri-tools'; (self.port/'files').mkdir(parents=True)
        self.makefile = 'PORTNAME=cri-tools\nDISTVERSION=1.36.0\nPORTREVISION=5\nGH_ACCOUNT=kubernetes-sigs\nGH_TAGNAME='+'a'*40+'\n'
        (self.port/'Makefile').write_text(self.makefile); (self.port/'distinfo').write_text('checksum fixture')
        (self.port/'files/patch-src_file').write_text('--- src/file.orig\n+++ src/file\n@@ -1 +1 @@\n-old\n+new\n')
        self.branch = {'name': 'cri-tools', 'url': 'https://github.com/kubernetes-sigs/cri-tools.git', 'ref': 'refs/heads/master', 'commit': 'a'*40, 'port': 'sysutils/cri-tools'}
        self.release = {'name': 'cri-tools', 'url': self.branch['url'], 'baseline': 'v1.36.0', 'pinned_baseline_commit': 'a'*40, 'ports': ['sysutils/cri-tools']}
    def audit(self): return m.audit('cri-tools', self.root, [self.branch], [self.release])
    def test_commit_pin_and_patch_inventory(self):
        row = self.audit()
        self.assertEqual(row['pin_consistency'], 'CONSISTENT')
        self.assertEqual(row['patches'][0]['paths'], ['src/file'])
        self.assertIn('distinfo', row['port_inputs_sha256'])
        self.assertEqual(row['compatibility'], 'NOT_TESTED')
    def test_tag_pins_for_conmon_and_etcd(self):
        for name, release_name, port, project, account, version in [('conmon', 'conmon', 'sysutils/conmon', 'conmon', 'containers', '2.2.1'), ('etcd36', 'etcd', 'devel/etcd36', 'etcd', 'etcd-io', '3.6.16')]:
            directory = self.root/port; (directory/'files').mkdir(parents=True)
            (directory/'Makefile').write_text('PORTNAME='+project+'\nDISTVERSION='+version+'\nDISTVERSIONPREFIX=v\nGH_ACCOUNT='+account+'\n')
            (directory/'distinfo').write_text('checksum')
            branch = dict(self.branch, name=name, port=port, url='https://github.com/'+account+'/'+project+'.git')
            release = dict(self.release, name=release_name, ports=[port], url=branch['url'], baseline='v'+version)
            row = m.audit(name, self.root, [branch], [release])
            self.assertEqual(row['port_source'], 'v'+version)
    def test_pin_release_repository_and_version_drift_rejected(self):
        for key, value in [('GH_TAGNAME', 'b'*40), ('GH_ACCOUNT', 'other'), ('DISTVERSION', '1.37.0')]:
            text = self.makefile
            import re
            text = re.sub(r'^'+key+r'=.*$', key+'='+value, text, flags=re.M)
            (self.port/'Makefile').write_text(text)
            with self.assertRaises(ValueError): self.audit()
        (self.port/'Makefile').write_text(self.makefile)
        self.release['pinned_baseline_commit'] = 'b'*40
        with self.assertRaises(ValueError): self.audit()
    def test_duplicate_and_nonliteral_assignments_fail_closed(self):
        for text in (self.makefile+'GH_TAGNAME='+'a'*40+'\n', self.makefile.replace('GH_TAGNAME=', 'GH_TAGNAME?='), self.makefile.replace('a'*40, '${PIN}')):
            (self.port/'Makefile').write_text(text)
            with self.assertRaises(ValueError): self.audit()
    def test_unparsed_patch_is_explicit_not_clean(self):
        (self.port/'files/patch-ambiguous').write_text('--- old file\n+++ new file\n')
        row = self.audit(); self.assertEqual(row['unparsed_patch_files'], ['files/patch-ambiguous'])
    def test_added_deleted_and_renamed_patch_paths(self):
        (self.port/'files/patch-src_file').write_text('--- a/old\n+++ /dev/null\n--- /dev/null\n+++ b/new\n')
        self.assertEqual(self.audit()['patches'][0]['paths'], ['new', 'old'])
    def test_duplicate_manifest_entry_and_missing_checksums_fail(self):
        with self.assertRaises(ValueError): m.audit('cri-tools', self.root, [self.branch]*2, [self.release])
        (self.port/'distinfo').unlink()
        with self.assertRaises(ValueError): self.audit()
    def test_real_cached_snapshot_overlap_without_ancestry_claim(self):
        def git(*args): return subprocess.check_output(['git', *map(str, args)], stderr=subprocess.DEVNULL).decode().strip()
        source = self.root/'source'; source.mkdir(); git('init', '-b', 'master', source)
        (source/'src').mkdir(); (source/'src/file').write_text('old')
        git('-C', source, 'add', '.'); git('-C', source, '-c', 'user.name=Fixture', '-c', 'user.email=f@example.invalid', 'commit', '-m', 'base')
        base = git('-C', source, 'rev-parse', 'HEAD')
        (source/'src/file').write_text('upstream'); (source/'other').write_text('other')
        git('-C', source, 'add', '.'); git('-C', source, '-c', 'user.name=Fixture', '-c', 'user.email=f@example.invalid', 'commit', '-m', 'target')
        target = git('-C', source, 'rev-parse', 'HEAD')
        cache = self.root/'cache'; cache.mkdir(); git('clone', '--bare', source, cache/'cri-tools.git')
        self.branch['commit'] = self.release['pinned_baseline_commit'] = base
        (self.port/'Makefile').write_text(self.makefile.replace('a'*40, base))
        observation = dict(self.branch, status='UPDATE_AVAILABLE', observed=target)
        row = m.audit('cri-tools', self.root, [self.branch], [self.release], [observation], cache)
        self.assertEqual(row['comparison']['local_patch_overlap'], ['src/file'])
        self.assertEqual(row['comparison']['changed_paths'], ['other', 'src/file'])
        self.assertEqual(row['comparison']['ancestry'], 'NOT_ASSESSED')
        observation['commit'] = 'c'*40
        with self.assertRaises(ValueError): m.audit('cri-tools', self.root, [self.branch], [self.release], [observation], cache)

if __name__ == '__main__': unittest.main()
