#!/usr/bin/env python3.12
"""Exercise OCI assembly with fake compiler outputs; never run a compiler."""
import contextlib
import gzip
import io
import json
from pathlib import Path
import runpy
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

BUILDER = Path(__file__).with_name('build-probe-images.py')


class BuilderTests(unittest.TestCase):
    def build(self, udp=False, nnp=False, fail_tests=False, mutate=None, fail_build=False, event_change=None, events_pass=False, source_change=None):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        work = Path(temporary.name)/'images'
        calls = []
        sources = Path(temporary.name)/'sources'; sources.mkdir()
        for name in ('build-probe-images.py', 'workload-probe.go', 'udp-workload-probe.go', 'udp-workload-probe_test.go', 'nnp-probe.c', 'nnp-probe-linux.go'):
            shutil.copyfile(BUILDER.with_name(name), sources/name)
        if source_change is not None:
            path=sources/'udp-workload-probe_test.go';path.write_text(source_change(path.read_text()))
        builder = sources/BUILDER.name
        def fake_run(command, **kwargs):
            calls.append((command, kwargs.get('env') or {}))
            code = 0
            output_text = 'offline stdout\n'
            if command == ['go126', 'env', 'GOHOSTOS']: output_text = 'freebsd\n'
            elif command == ['go126', 'version']: output_text = 'go version FAKE-OFFLINE\n'
            elif 'test' in command:
                names=re.findall(r'^func (Test\w+)\(', (sources/'udp-workload-probe_test.go').read_text(),re.M)
                rows=[{'Action':'start','Package':'command-line-arguments'}]
                for name in names:
                    rows += [{'Action':action,'Package':'command-line-arguments','Test':name} for action in ('run','pass')]
                rows.append({'Action':'pass','Package':'command-line-arguments'})
                if event_change is not None: rows=event_change(rows)
                output_text=rows if isinstance(rows,str) else '\n'.join(json.dumps(row) for row in rows)+'\n'
                if fail_tests: code = 1
            elif '-o' in command:
                if fail_build: code = 2
                else:
                    output = Path(command[command.index('-o')+1])
                    output.write_bytes(('FAKE COMPILER OUTPUT ' + output.name).encode())
            elif command[:3] == ['brandelf', '-t', 'Linux']:
                self.assertTrue(Path(command[3]).is_file(), 'brand only a compiled Linux probe')
            else: self.fail('unexpected subprocess command')
            kwargs['stdout'].write(output_text.encode())
            kwargs['stderr'].write(b'offline stderr\n')
            if mutate and command == ['go126', 'version']:
                path = sources/mutate; path.write_bytes(path.read_bytes()+b'\n# mutation\n')
            return subprocess.CompletedProcess(command, code)
        argv = [str(builder), '--work', str(work)]
        if udp: argv += ['--with-udp']
        if nnp: argv += ['--with-nnp']
        # Only relax this filesystem guard inside the isolated offline test;
        # the actual builder retains its new /usr/obj-only directory guard.
        with patch.object(sys, 'argv', argv), patch.object(Path, 'is_relative_to', return_value=True), \
             patch.object(subprocess, 'run', side_effect=fake_run), \
             contextlib.redirect_stdout(io.StringIO()):
            if fail_tests or fail_build or mutate or (event_change is not None and not events_pass) or source_change is not None:
                with self.assertRaises((subprocess.CalledProcessError, RuntimeError)): runpy.run_path(str(builder), run_name='__main__')
            else:
                runpy.run_path(str(builder), run_name='__main__')
        return work, calls

    def contents(self, work, target):
        root = work/('oci-' + target)
        index = json.loads((root/'index.json').read_text())
        def blob(digest): return (root/'blobs/sha256'/digest.split(':')[1]).read_bytes()
        manifest = json.loads(blob(index['manifests'][0]['digest']))
        config = json.loads(blob(manifest['config']['digest']))
        with tarfile.open(fileobj=io.BytesIO(gzip.decompress(blob(manifest['layers'][0]['digest'])))) as tar:
            members = {m.name: m for m in tar.getmembers()}
        return config, members

    def test_default_modes_and_image_entrypoint_preserved(self):
        work, calls = self.build()
        self.assertFalse(any('test' in command for command, _ in calls))
        for target in ('freebsd', 'linux'):
            config, members = self.contents(work, target)
            self.assertIn('probe', members); self.assertNotIn('udp-probe', members)
            self.assertEqual(config['config']['Cmd'], ['/probe', 'serve'])

    def test_opt_in_tests_then_static_both_platforms(self):
        work, calls = self.build(udp=True)
        self.assertIn('test', calls[1][0])
        udp_builds = [(c, e) for c, e in calls if 'build' in c and c[-1].endswith('udp-workload-probe.go')]
        self.assertEqual({e['GOOS'] for c, e in udp_builds}, {'freebsd', 'linux'})
        for command, env in udp_builds:
            self.assertEqual(command[:3], ['nice', '-n', '20'])
            self.assertEqual(env['CGO_ENABLED'], '0')
            self.assertIn('-p', command)
        result = json.loads((work/'images.json').read_text())
        self.assertEqual(result['udp_tests'], 'PASS')
        for target in ('freebsd', 'linux'):
            config, members = self.contents(work, target)
            self.assertEqual(members['udp-probe'].mode, 0o755)
            self.assertEqual(config['config']['Cmd'], ['/probe', 'serve'])
            self.assertEqual(len(result[target]['udp_binary_sha256']), 64)

    def test_exit_zero_missing_duplicate_skipped_or_incomplete_rejects_images(self):
        def missing(rows):return [r for r in rows if r.get('Test')!='TestTCPEchoExactAndBounded']
        def not_run(rows):return [r for r in rows if not (r.get('Test')=='TestTCPEchoExactAndBounded' and r['Action']=='run')]
        def duplicate(rows):return rows[:-1]+[rows[1],rows[2]]+rows[-1:]
        def skipped(rows):rows[2]['Action']='skip';return rows
        def failed(rows):rows[2]['Action']='fail';return rows
        def subskip(rows):return rows[:-1]+[{'Action':'skip','Package':'command-line-arguments','Test':'TestTCPEchoExactAndBounded/sub'}]+rows[-1:]
        def incomplete_sub(rows):return rows[:-1]+[{'Action':'run','Package':'command-line-arguments','Test':'TestTCPEchoExactAndBounded/sub'}]+rows[-1:]
        def extra(rows):return rows[:-1]+[{'Action':'run','Package':'command-line-arguments','Test':'TestUnreviewed'}]+rows[-1:]
        for change in (missing,not_run,duplicate,skipped,failed,subskip,incomplete_sub,extra,
                       lambda rows:rows[:-1], lambda rows:rows+[rows[-1]],
                       lambda rows:[rows[0],rows[-1]],lambda rows:'not JSON\n'):
            with self.subTest(change=change):
                work,calls=self.build(udp=True,event_change=change)
                self.assertEqual(len(calls),2)
                self.assertFalse((work/'images.json').exists());self.assertFalse((work/'oci-freebsd').exists())
                record=json.loads((work/'build.json').read_text())
                self.assertEqual(record['state'],'FAIL');self.assertEqual(record['commands'][-1]['exit'],0)
                self.assertTrue((work/'udp-test-inventory.json').exists())
                self.assertTrue((work/'udp-tests.jsonl').exists())

    def test_passing_subtests_keep_exact_parent_inventory(self):
        def with_subtest(rows):
            name=rows[1]['Test']+'/sub'
            return rows[:2]+[{'Action':action,'Package':'command-line-arguments','Test':name} for action in ('run','output','pause','cont','pass')]+rows[2:]
        work,_=self.build(udp=True,event_change=with_subtest,events_pass=True)
        gate=json.loads((work/'images.json').read_text())['udp_test_gate']
        self.assertEqual(gate['top_level_count'],16);self.assertEqual(gate['subtest_count'],1)

    def test_unreviewed_or_duplicate_source_test_inventory_rejected(self):
        for change in (lambda text:text.replace('func TestTCPEchoExactAndBounded(', 'func TestDifferent('),
                       lambda text:text+'\nfunc TestTCPEchoExactAndBounded(t *testing.T) { }\n'):
            work,calls=self.build(udp=True,source_change=change)
            self.assertEqual(len(calls),1)
            self.assertFalse((work/'images.json').exists())
            self.assertIn('reviewed16',json.loads((work/'build.json').read_text())['error'])

    def test_udp_and_nnp_can_coexist(self):
        work, _ = self.build(udp=True, nnp=True)
        for target in ('freebsd', 'linux'):
            _, members = self.contents(work, target)
            self.assertIn('udp-probe', members); self.assertIn('nnp', members)
            self.assertEqual(members['nnp-suid'].mode, 0o4755)

    def test_every_linux_executable_is_branded_before_image_assembly(self):
        work, calls = self.build(udp=True, nnp=True)
        brand_calls = [command for command, _ in calls if command[:3] == ['brandelf', '-t', 'Linux']]
        self.assertEqual(brand_calls, [
            ['brandelf', '-t', 'Linux', str(work/'probe-linux')],
            ['brandelf', '-t', 'Linux', str(work/'udp-probe-linux')],
            ['brandelf', '-t', 'Linux', str(work/'nnp-linux')],
        ])
        self.assertFalse(any('freebsd' in command[-1] for command in brand_calls))

    def test_failed_go_tests_prevent_build_and_image_result(self):
        work, calls = self.build(udp=True, fail_tests=True)
        self.assertEqual(len(calls), 2)
        self.assertFalse((work/'images.json').exists())
        self.assertFalse((work/'oci-freebsd').exists())

    def test_exact_commands_logs_and_initial_hashes_persist(self):
        work, calls = self.build(udp=True, nnp=True)
        record = json.loads((work/'build.json').read_text())
        self.assertEqual(record['state'], 'PASS')
        self.assertEqual([c['argv'] for c in record['commands']], [c for c, _ in calls])
        self.assertEqual(len(record['inputs_sha256']), 6)
        test = next(c for c in record['commands'] if 'test' in c['argv'])
        self.assertEqual(test['exit'], 0)
        raw=(work/test['stdout']).read_text()
        self.assertEqual(raw,(work/'udp-tests.jsonl').read_text())
        events=[json.loads(line) for line in raw.splitlines()]
        self.assertEqual(events[-1],{'Action':'pass','Package':'command-line-arguments'})
        inventory=json.loads((work/'udp-test-inventory.json').read_text())
        self.assertEqual(len(inventory['required_tests']),16)
        self.assertIn('TestPersistentTCPIdleRefreshNeverExtendsHardLifetime',inventory['required_tests'])
        self.assertEqual(record['udp_test_gate']['required_tests'],inventory['required_tests'])
        self.assertIn('-json',test['argv'])
        self.assertEqual((work/test['stderr']).read_text(), 'offline stderr\n')
        self.assertEqual(json.loads((work/'images.json').read_text())['inputs_sha256'], record['inputs_sha256'])

    def test_input_and_builder_mutations_reject_publication(self):
        for name in ('build-probe-images.py', 'workload-probe.go', 'udp-workload-probe.go', 'udp-workload-probe_test.go', 'nnp-probe.c', 'nnp-probe-linux.go'):
            with self.subTest(name=name):
                work, _ = self.build(udp=True, nnp=True, mutate=name)
                self.assertFalse((work/'images.json').exists())
                record = json.loads((work/'build.json').read_text())
                self.assertEqual(record['state'], 'FAIL')
                self.assertIn('changed during build', record['error'])

    def test_failures_retain_logs_without_success_artifact(self):
        for fail in ({'fail_tests': True}, {'fail_build': True}):
            work, _ = self.build(udp=True, **fail)
            record = json.loads((work/'build.json').read_text())
            self.assertEqual(record['state'], 'FAIL')
            command = record['commands'][-1]
            self.assertNotEqual(command['exit'], 0)
            self.assertIn('offline stderr', (work/command['stderr']).read_text())
            self.assertFalse((work/'images.json').exists())


if __name__ == '__main__': unittest.main()
