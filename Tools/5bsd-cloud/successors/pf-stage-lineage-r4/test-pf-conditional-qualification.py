#!/usr/bin/env python3.12
"""Offline qualification-oracle tests; no guest, network, build, or PF access."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

spec = importlib.util.spec_from_file_location('qualifier', Path(__file__).with_name('qualify-pf-conditional-lab.py'))
q = importlib.util.module_from_spec(spec); spec.loader.exec_module(q)


class Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.manifest = {'files': {'/boot/kernel/kernel': 'a'*64, '/usr/include/net/pfvar.h': 'b'*64},
                         'manifest_sha256': 'c'*64, 'kernel_version': 'FreeBSD test #1',
                         'hostname': 'pf-test', 'hostuuid': '11111111-1111-4111-8111-111111111111', 'guest_work': '/tmp/pf-test'}
        self.manifest['prerequisites'] = {'runtime': {'commands': {'python3.12': '/usr/local/bin/python3.12', 'kyua': '/usr/bin/kyua'}}, 'boot_identity': 'boot1', 'module_load': {'identity': '1 pf.ko'}}
        for name in ('test', 'report', 'cleanup', 'runner'):
            (self.work / (name + '-exit-status')).write_text('0\n')
        (self.work / 'manifest.sha256').write_text('c'*64 + '\n')
        values = {'rules': '', 'states': '', 'anchors': '', 'jails': 'jid\n', 'interfaces': 'lo0 vtnet0\n',
                  'identities': 'a'*64 + '\n' + 'b'*64 + '\n', 'version': 'FreeBSD test #1\n',
                  'boottime': 'boot1\n', 'pf_module': '1 pf.ko\n', 'cpus': '2\n', 'hostuuid': '11111111-1111-4111-8111-111111111111\n', 'filter_local': '0\n', 'pf_status': 'Status: Disabled\n'}
        for name, text in values.items():
            for suffix in ('before', 'after'):
                (self.work / (name + '.' + suffix)).write_text(text)
        self.xml = ET.Element('testsuite')
        for case in q.CASES:
            program, name = case.split(':'); ET.SubElement(self.xml, 'testcase', classname=program, name=name)
        self.write_xml()

    def write_xml(self):
        ET.ElementTree(self.xml).write(self.work / 'results.xml')

    def test_all_seventeen_pass(self):
        result = q.validate(self.manifest, self.work)
        self.assertEqual(result['result'], 'PASS')
        self.assertEqual(len(result['cases']), 17)
        self.assertFalse(result['state_invalidation_verified'])

    def test_missing_case_rejected(self):
        self.xml.remove(self.xml[-1]); self.write_xml()
        with self.assertRaisesRegex(ValueError, 'missing'): q.validate(self.manifest, self.work)

    def test_skip_failure_and_expected_failure_rejected(self):
        for tag in ('skipped', 'failure', 'error'):
            node = ET.SubElement(self.xml[0], tag); self.write_xml()
            with self.assertRaisesRegex(ValueError, 'nonpassing'): q.validate(self.manifest, self.work)
            self.xml[0].remove(node)
        ET.SubElement(self.xml[0], 'system-err').text = 'Expected failure result details: not supported'
        self.write_xml()
        with self.assertRaisesRegex(ValueError, 'nonpassing'): q.validate(self.manifest, self.work)

    def test_each_new_long_case_missing_or_skipped_rejected(self):
        for name in ('long_ambiguous', 'long_single', 'imported_ownership'):
            node = next(x for x in self.xml if x.get('name') == name)
            self.xml.remove(node); self.write_xml()
            with self.assertRaisesRegex(ValueError, 'missing'): q.validate(self.manifest, self.work)
            self.xml.append(node)
            skipped = ET.SubElement(node, 'skipped'); self.write_xml()
            with self.assertRaisesRegex(ValueError, 'nonpassing'): q.validate(self.manifest, self.work)
            node.remove(skipped); self.write_xml()

    def test_old_seven_case_manifest_cannot_authorize_core(self):
        self.manifest['cases'] = [x for x in q.CASES if x not in
            ('udp_state_cond_test:long_ambiguous', 'udp_state_cond_test:long_single', 'udp_state_cond_test:imported_ownership')]
        with self.assertRaisesRegex(ValueError, 'unsupported case tier'): q.guest_script(self.manifest)
        with self.assertRaisesRegex(ValueError, 'unsupported case tier'): q.validate(self.manifest, self.work)

    def test_old_nine_case_manifest_rejected(self):
        self.manifest['cases'] = [x for x in q.CASES if x != 'udp_state_cond_test:imported_ownership']
        with self.assertRaisesRegex(ValueError, 'unsupported case tier'): q.guest_script(self.manifest)
        with self.assertRaisesRegex(ValueError, 'unsupported case tier'): q.validate(self.manifest, self.work)

    def test_duplicate_rejected(self):
        ET.SubElement(self.xml, 'testcase', classname='udp_state_cond_test', name='conditional'); self.write_xml()
        with self.assertRaisesRegex(ValueError, 'duplicate'): q.validate(self.manifest, self.work)

    def test_cleanup_change_rejected(self):
        (self.work / 'interfaces.after').write_text('lo0 vtnet0 epair0a\n')
        with self.assertRaisesRegex(ValueError, 'cleanup'): q.validate(self.manifest, self.work)

    def test_wrong_running_version_even_with_correct_disk_hash(self):
        (self.work / 'version.before').write_text('older running kernel\n')
        with self.assertRaisesRegex(ValueError, 'running kernel'): q.validate(self.manifest, self.work)

    def test_reboot_or_module_reload_cannot_pass(self):
        (self.work / 'boottime.after').write_text('new boot')
        with self.assertRaisesRegex(ValueError, 'boot changed'): q.validate(self.manifest, self.work)
        (self.work / 'boottime.after').write_text('boot1')
        (self.work / 'pf_module.after').write_text('2 pf.ko')
        with self.assertRaisesRegex(ValueError, 'module identity'): q.validate(self.manifest, self.work)

    def test_wrong_header_or_helper_hash(self):
        (self.work / 'identities.after').write_text('wrong\n')
        with self.assertRaisesRegex(ValueError, 'identity'): q.validate(self.manifest, self.work)

    def test_nonzero_and_missing_runner_result(self):
        path = self.work / 'runner-exit-status'; path.write_text('1\n')
        with self.assertRaises(ValueError): q.validate(self.manifest, self.work)
        path.unlink()
        with self.assertRaises(FileNotFoundError): q.validate(self.manifest, self.work)

    def test_nonempty_initial_state_cannot_pass_equal_cleanup(self):
        for suffix in ('before', 'after'): (self.work / ('states.' + suffix)).write_text('existing state\n')
        with self.assertRaisesRegex(ValueError, 'nonempty'): q.validate(self.manifest, self.work)

    def test_source_drift_including_untracked(self):
        state = {'head': 'abc', 'diff_sha256': 'x', 'untracked_sha256': {'test.c': 'old'}}
        q.assert_stable({'source': state}, state)
        modified = dict(state, untracked_sha256={'test.c': 'changed'})
        with self.assertRaisesRegex(ValueError, 'source changed'): q.assert_stable({'source': state}, modified)

    def test_guest_script_guards_before_kyua_and_no_flush(self):
        script = q.guest_script(self.manifest)
        self.assertLess(script.index('hw.ncpu'), script.index('test --results-file'))
        self.assertLess(script.index('sha256 -q /usr/include/net/pfvar.h'), script.index('test --results-file'))
        self.assertIn('udp_state_cond_test:no_rules', script)
        self.assertIn('udp_state_cond_test:long_ambiguous', script)
        self.assertIn('udp_state_cond_test:long_single', script)
        self.assertIn('udp_state_cond_test:imported_ownership', script)
        self.assertNotIn('pfctl -F', script)
        self.assertNotIn('kldload', script)
        self.assertNotIn('pkg install', script)


class PrepareTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name); self.base = self.root / 'base'; self.image = self.root / 'image'
        self.source = self.root / 'source'; self.image.mkdir(); self.base.mkdir()
        self.state = {'head': 'head', 'diff_sha256': 'diff', 'full_diff_sha256': 'diff', 'untracked_sha256': {}}
        self.snapshot = {'result': 'SOURCE_SNAPSHOT', 'tool_sha256': q.digest(q.__file__), 'source': self.state}
        files = {}
        for logical in q.FILES:
            p = self.base / 'root' / logical.lstrip('/'); p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(b'fixture')
        for name in ('udp_state_cond_test', 'local_delivery_test', 'vnet_test'):
            path = self.source / 'tests/sys/netpfil/pf/openbsd' / (name + '.sh')
            path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(b'test script')
            (self.base / 'root' / q.TESTDIR.lstrip('/') / name).write_bytes(b'#! /usr/libexec/atf-sh\n' + path.read_bytes())
        (self.source / 'tests/sys/netpfil/pf/openbsd/udp_state_cond_fixture.py').write_bytes(b'fixture')
        header = self.source / 'contrib/openbsd-pf/sys/net/pfvar.h'; header.parent.mkdir(parents=True); header.write_bytes(b'fixture')
        (self.base / 'root/boot/kernel/kernel').write_bytes(b'ELF-prefix FreeBSD test #1\n\0suffix')
        self.version = self.root / 'version'; self.version.write_text('FreeBSD test #1\n')
        for logical in q.FILES: files['.' + logical] = q.digest(self.base / 'root' / logical.lstrip('/'))
        q.save(self.base / 'files-sha256.json', files); (self.base / 'base.mtree').write_text('metadata')
        stage = self.root / 'stage-result.json'; q.save(stage, {'result': 'STAGED_NOT_AUDITED'})
        self.stage_receipt = self.root / 'stage-record.json'
        q.save(self.stage_receipt, {'result': 'STAGE_WRAPPER_PASS', 'source_snapshot': self.snapshot, 'inputs_sha256': {}, 'stage_result_path': str(stage), 'stage_result_sha256': q.digest(stage)})
        self.candidate = self.root / 'candidate.json'
        q.save(self.candidate, {'result': 'CANDIDATE_INPUTS_VERIFIED', 'source_commit': 'head', 'source_diff_sha256': 'diff', 'inputs_sha256': {str(stage): q.digest(stage)}})
        q.save(self.base / 'result.json', {'result': 'PREPARED_NOT_BOOTED', 'inputs_sha256': {'candidate': q.digest(self.candidate)},
              'metalog_sha256': q.digest(self.base / 'base.mtree'), 'payload_hashes_sha256': q.digest(self.base / 'files-sha256.json')})
        q.save(self.image / 'inputs.json', {'result': 'IMAGE_BUILT_NOT_BOOTED', 'base_proof_sha256': q.digest(self.base / 'result.json'), 'overlays': {}, 'hostname': 'pf-test'})
        (self.image / 'guest.img').write_bytes(b'not a real disk')
        q.save(self.image / 'run-command.json', {'cpus': 2, 'command': ['qemu-system-x86_64', '-smp', '2', '-drive', f'file={self.image}/guest.img,format=raw,if=virtio']})
        runtime = self.root / 'runtime'; runtime.write_bytes(b'runtime')
        self.prerequisite = self.root / 'prerequisite.json'
        q.save(self.prerequisite, {'result': 'GUEST_PREREQUISITES_VERIFIED',
            'hostuuid': '11111111-1111-4111-8111-111111111111', 'kernel_version': 'FreeBSD test #1',
            'boot_identity': 'boot1', 'runtime': {'commands': {'python3.12': '/usr/local/bin/python3.12', 'kyua': '/usr/bin/kyua'},
            'dependency_scope': 'synthetic fixture', 'files': {x: {'staged_path': str(runtime), 'sha256': q.digest(runtime)} for x in ('/usr/local/bin/python3.12', '/usr/bin/kyua')}},
            'module_load': {'command': ['kldload', '/boot/kernel/pf.ko'], 'exit_status': 0, 'before_lookup_status': 1,
                'after_lookup_status': 0, 'disk_sha256': q.digest(self.base / 'root/boot/kernel/pf.ko'), 'identity': '1 pf.ko'}})
        self.addCleanup(patch.stopall)
        patch.object(q, 'obj', side_effect=lambda p: Path(p).resolve(strict=True)).start(); patch.object(q, 'SOURCE', self.source).start(); patch.object(q, 'source_state', return_value=self.state).start()

    def prepare(self):
        return q.prepare(self.snapshot, self.base, self.image, self.candidate, self.version, '11111111-1111-4111-8111-111111111111', self.stage_receipt, prerequisites=self.prerequisite)

    def test_complete_chain_prepares_without_execution(self):
        self.assertEqual(self.prepare()['result'], 'PREPARED_NOT_RUN')

    def test_runtime_drift_or_wrong_module_load_rejected(self):
        saved = json.loads(self.prerequisite.read_text())
        changed = json.loads(json.dumps(saved)); changed['module_load']['disk_sha256'] = 'wrong'
        q.save(self.prerequisite, changed)
        with self.assertRaisesRegex(ValueError, 'module load'): self.prepare()
        q.save(self.prerequisite, saved)
        (self.root / 'runtime').write_bytes(b'drift')
        with self.assertRaisesRegex(ValueError, 'runtime staged'): self.prepare()

    def test_changed_helper_is_rejected(self):
        (self.base / 'root' / q.TESTDIR.lstrip('/') / 'udp_state_cond').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'unverified'): self.prepare()

    def test_header_drift_is_rejected(self):
        (self.source / 'contrib/openbsd-pf/sys/net/pfvar.h').write_bytes(b'new header')
        with self.assertRaisesRegex(ValueError, 'header'): self.prepare()

    def test_version_not_in_kernel_is_rejected(self):
        self.version.write_text('different running version')
        with self.assertRaisesRegex(ValueError, 'embedded'): self.prepare()

    def test_changed_image_proof_chain_rejected(self):
        proof = json.loads((self.image / 'inputs.json').read_text()); proof['base_proof_sha256'] = 'changed'
        q.save(self.image / 'inputs.json', proof)
        with self.assertRaisesRegex(ValueError, 'proof chain'): self.prepare()

    def test_new_overlay_cannot_replace_verified_helper(self):
        proof = json.loads((self.image / 'inputs.json').read_text()); proof['overlays'] = {(q.TESTDIR + 'udp_state_cond').lstrip('/'): {}}
        q.save(self.image / 'inputs.json', proof)
        with self.assertRaisesRegex(ValueError, 'overlaid'): self.prepare()



class UpstreamTests(unittest.TestCase):
    setUp = Tests.setUp
    write_xml = Tests.write_xml
    def test_upstream_requires_both_raw_targets(self):
        self.manifest['cases'] = q.UPSTREAM_CASES
        self.xml = ET.Element('testsuite')
        case = ET.SubElement(self.xml, 'testcase', classname='openbsd_regress', name='pf_trans')
        output = ET.SubElement(case, 'system-out')
        for records in ('SUCCESS sys/net/pf_trans/iocmd-limit',
                        'SUCCESS sys/net/pf_trans/dev-limit\nFAIL sys/net/pf_trans/iocmd-limit', ''):
            output.text = '==== REGRESS_LOG BEGIN ====\n' + records + '\n==== REGRESS_LOG END ===='
            self.write_xml()
            with self.assertRaisesRegex(ValueError, 'upstream targets'): q.validate(self.manifest, self.work)
        output.text = '==== REGRESS_LOG BEGIN ====\nSUCCESS sys/net/pf_trans/dev-limit\nSUCCESS sys/net/pf_trans/iocmd-limit\n==== REGRESS_LOG END ===='
        self.write_xml()
        self.assertEqual(q.validate(self.manifest, self.work)['result'], 'PASS')
        self.assertIn('-v openbsd_regress_pf_trans_timeout=60', q.guest_script(self.manifest))

    def test_wrong_uuid_rejected(self):
        (self.work / 'hostuuid.after').write_text('different\n')
        with self.assertRaisesRegex(ValueError, 'UUID'): q.validate(self.manifest, self.work)


class FrontendTests(unittest.TestCase):
    def test_real_installed_read_only_plan_and_negative_variants(self):
        # Read-only: never invokes a build. This checks the actual installed schema.
        records = [json.loads(line) for line in q.subprocess.check_output([
            os.environ.get('BSD_BUILD_FRONTEND', '/usr/sbin/build-bsd'), 'plan', 'world', '--jobs', 'auto', '--kernel', 'GENERIC',
            '--build-profile', 'development', '--signing', 'unsigned', '--format', 'json'], text=True).splitlines()]
        q.check_plan(records, 'world', q.os.cpu_count())
        for field, value in [('jobs', 1), ('kernel', 'OTHER'), ('build_profile', 'production'), ('signing', 'signed')]:
            changed = json.loads(json.dumps(records)); changed[0][field] = value
            with self.assertRaises(ValueError): q.check_plan(changed, 'world', q.os.cpu_count())
        records.append({'record': 'step', 'name': 'installkernel', 'argv': []})
        with self.assertRaisesRegex(ValueError, 'steps'): q.check_plan(records, 'world', q.os.cpu_count())

    def test_native_dtrace_provenance_is_required(self):
        records = [json.loads(line) for line in q.subprocess.check_output([
            os.environ.get('BSD_BUILD_FRONTEND', '/usr/sbin/build-bsd'), 'plan', 'world',
            '--jobs', 'auto', '--kernel', 'GENERIC', '--build-profile', 'development',
            '--signing', 'unsigned', '--format', 'json'], text=True).splitlines()]
        q.check_plan(records, 'world', q.os.cpu_count())
        missing_tool = json.loads(json.dumps(records))
        missing_tool[2]['argv'].remove('DTRACE=/usr/sbin/dtrace')
        with self.assertRaisesRegex(ValueError, 'DTrace'):
            q.check_plan(missing_tool, 'world', q.os.cpu_count())
        missing_capture = json.loads(json.dumps(records))
        missing_capture[1]['argv'].remove('/usr/sbin/dtrace')
        with self.assertRaisesRegex(ValueError, 'provenance'):
            q.check_plan(missing_capture, 'world', q.os.cpu_count())

    def test_incremental_plan_is_world_only_and_retains_clean_prior_semantics(self):
        frontend = os.environ.get('BSD_BUILD_FRONTEND', '/usr/sbin/build-bsd')
        records = [json.loads(line) for line in q.subprocess.check_output([
            frontend, 'plan', 'world', '--incremental', '--jobs', 'auto', '--kernel', 'GENERIC',
            '--build-profile', 'development', '--signing', 'unsigned', '--format', 'json'], text=True).splitlines()]
        q.check_plan(records, 'world', q.os.cpu_count(), incremental=True)
        build = next(r for r in records if r.get('record') == 'step' and r.get('name') == 'buildworld')
        self.assertIn('WITHOUT_CLEAN=yes', build['argv'])
        with self.assertRaisesRegex(ValueError, 'clean build'):
            q.check_plan(records, 'world', q.os.cpu_count())
        kernel = json.loads(json.dumps(records)); kernel[0]['action'] = 'kernel'
        kernel[2]['name'] = 'buildkernel'; kernel[2]['argv'][-1] = 'buildkernel'
        with self.assertRaisesRegex(ValueError, 'incremental build must be a world'):
            q.check_plan(kernel, 'kernel', q.os.cpu_count(), incremental=True)

    def test_incremental_parent_requires_clean_world_and_same_configs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); parent = root / 'parent'; parent.mkdir()
            front = root / 'frontend'; front.write_text('frontend')
            receipt = root / 'frontend-receipt'; receipt.write_text('receipt')
            configs = {'src.conf': 'WITH_TESTS=yes\n', 'make.conf': '', 'src-env.conf': ''}
            for name, value in configs.items(): (parent / name).write_text(value)
            (parent / 'frontend.log').write_text('buildworld: env MAKEOBJDIRPREFIX=/usr/obj WITH_CLEAN=yes buildworld\n')
            proof = {'result': 'BUILD_PASS_NOT_BOOTED', 'kind': 'world', 'source_stable': True,
                     'source_snapshot': {'result': 'SOURCE_SNAPSHOT'}, 'source_head': 'h',
                     'source_diff_sha256': 'd', 'inputs_sha256': {str(front): q.digest(front),
                     str(receipt): q.digest(receipt)}}
            q.save(parent / 'result.json', proof)
            with patch.object(q, 'obj', side_effect=lambda value: Path(value).resolve()), \
                 patch.object(q, 'validate_build_receipt', return_value=proof):
                result = q.incremental_parent(parent, front, receipt, configs)
                self.assertEqual(result['result_sha256'], q.digest(parent / 'result.json'))
                (parent / 'frontend.log').write_text('buildworld: env MAKEOBJDIRPREFIX=/usr/obj WITHOUT_CLEAN=yes buildworld\n')
                with self.assertRaisesRegex(ValueError, 'not a clean standard-root'):
                    q.incremental_parent(parent, front, receipt, configs)
                (parent / 'frontend.log').write_text('buildworld: env MAKEOBJDIRPREFIX=/usr/obj WITH_CLEAN=yes buildworld\n')
                (parent / 'src.conf').write_text('different\n')
                with self.assertRaisesRegex(ValueError, 'configuration differs'):
                    q.incremental_parent(parent, front, receipt, configs)

    def test_frontend_exit_alone_not_completion(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); run = root / 'run'; run.mkdir()
            log = f'complete action=world logs={run} stage=/usr/obj/stage'
            (run / 'status').write_text('failed action=world')
            with self.assertRaisesRegex(ValueError, 'status'): q.frontend_completion(log, 'world', root)
            (run / 'status').write_text(log)
            with self.assertRaisesRegex(ValueError, 'step evidence'): q.frontend_completion(log, 'world', root)
            (run / '01-buildworld.log').write_text('completed')
            self.assertEqual(q.frontend_completion(log, 'world', root)[0], run)
            with self.assertRaisesRegex(ValueError, 'ambiguous'): q.frontend_completion(log + '\n' + log, 'world', root)

    def test_stage_make_resolution_failure_never_invokes_stager(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); dirs = [root / x for x in ('world', 'kernel', 'work')]
            for path in dirs: path.mkdir()
            state = {'head': 'head'}
            snapshot = {'result': 'SOURCE_SNAPSHOT', 'tool_sha256': q.digest(q.__file__), 'source': state}
            for path in dirs[:2]:
                inputs = {}
                for name in ('src.conf', 'make.conf', 'src-env.conf'):
                    (path / name).write_text(''); inputs[str(path / name)] = q.digest(path / name)
                q.save(path / 'result.json', {'result': 'BUILD_PASS_NOT_BOOTED', 'source_stable': True,
                                            'source_snapshot': snapshot, 'inputs_sha256': inputs})
            with patch.object(q, 'validate_build_receipt', side_effect=[{'frontend_run': 'world'}, {'frontend_run': 'kernel'}]), patch.object(q, 'source_state', return_value=state), patch.object(q.subprocess, 'check_output', return_value='/etc/src.conf\n/etc/make.conf\n/etc/src-env.conf\n'), patch.object(q.subprocess, 'run') as invoke:
                with self.assertRaisesRegex(ValueError, 'resolve explicit'): q.stage_record(snapshot, dirs[2], dirs[0], dirs[1], root / 'stage')
                invoke.assert_not_called()

    def stage_make_fixture(self):
        env = q.stage_environment(Path('/usr/obj/world'))
        values = [env[key] for key in q.STAGE_MAKE_VARIABLES[:5]] + [
            '', '/usr/src', '/usr/obj/usr/src/',
            *(['/usr/obj/usr/src/amd64.amd64'] * 4), '/usr/src', 'yes', '0']
        return env, values

    def test_consumed_prefix_accepts_exact_effective_objdirs(self):
        env, values = self.stage_make_fixture()
        result = q.validate_stage_make_resolution(env, values)
        self.assertEqual(result['MAKEOBJDIRPREFIX'], '')
        self.assertEqual(result['.OBJDIR'], '/usr/obj/usr/src/amd64.amd64')

    def test_every_resolved_field_is_required(self):
        env, values = self.stage_make_fixture()
        for index, field in enumerate(q.STAGE_MAKE_VARIABLES):
            with self.subTest(field=field):
                changed = values.copy(); changed[index] = 'wrong'
                with self.assertRaisesRegex(ValueError, 'resolve explicit'):
                    q.validate_stage_make_resolution(env, changed)
        for changed in (values[:-1], values + ['unexpected']):
            with self.assertRaisesRegex(ValueError, 'field count'):
                q.validate_stage_make_resolution(env, changed)

    def test_source_fallback_and_target_mismatch_rejected(self):
        env, values = self.stage_make_fixture()
        for key, value in [('.OBJDIR', '/usr/src'), ('OBJTOP', '/usr/obj/usr/src'),
                           ('MAKEOBJDIR', '/tmp/foreign'), ('__objdir', '/tmp/foreign'),
                           ('OBJROOT', '/home/user/obj/'), ('TARGET_ARCH', 'aarch64'),
                           ('MK_UNIFIED_OBJDIR', 'no'), ('.MAKE.LEVEL', '1'),
                           ('MAKEOBJDIRPREFIX', '/usr/obj')]:
            changed = values.copy(); changed[q.STAGE_MAKE_VARIABLES.index(key)] = value
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'resolve explicit'):
                q.validate_stage_make_resolution(env, changed)

    def test_stage_environment_matches_frontend_and_clears_overrides(self):
        import re
        source = Path('/usr/src/usr.sbin/bsd-build/build-bsd.c').read_text()
        block = source.split('sanitize(void)', 1)[1].split('};', 1)[0]
        self.assertEqual(set(q.SANITIZE_ENV), set(re.findall(r'"([A-Z_]+)"', block)))
        with patch.dict(q.os.environ, {key: 'polluted' for key in q.SANITIZE_ENV}):
            env = q.stage_environment(Path('/usr/obj/world'))
        for key in q.SANITIZE_ENV:
            if key not in ('SRCCONF', '__MAKE_CONF', 'SRC_ENV_CONF', 'MAKEOBJDIRPREFIX', 'TARGET', 'TARGET_ARCH'):
                self.assertNotIn(key, env)
        self.assertEqual(env['TARGET_ARCH'], 'amd64')
        self.assertEqual(env['SRC_ENV_CONF'], '/usr/obj/world/src-env.conf')

    def test_same_build_directory_rejected_before_stager(self):
        snapshot = {'result': 'SOURCE_SNAPSHOT', 'tool_sha256': q.digest(q.__file__), 'source': {}}
        with patch.object(q, 'source_state', return_value={}), patch.object(q.subprocess, 'run') as invoke:
            with self.assertRaisesRegex(ValueError, 'distinct'):
                q.stage_record(snapshot, Path('/tmp/work'), Path('/tmp/kernel'), Path('/tmp/kernel'), Path('/tmp/stage'))
            invoke.assert_not_called()

    def test_build_kind_and_changed_completion_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); run = root / 'run'; run.mkdir()
            proof = {'result': 'BUILD_PASS_NOT_BOOTED', 'kind': 'kernel', 'source_stable': True,
                     'source_snapshot': {}, 'inputs_sha256': {}}
            q.save(root / 'result.json', proof)
            with self.assertRaisesRegex(ValueError, 'world'):
                q.validate_build_receipt(root, 'world', {})
            (root / 'exit-status').write_text('0')
            (root / 'frontend.log').write_text('log')
            (run / 'status').write_text('status'); step = run / 'step'; step.write_text('step')
            proof.update(frontend_log_sha256=q.digest(root / 'frontend.log'), frontend_run=str(run),
                         frontend_status_sha256=q.digest(run / 'status'), frontend_step_sha256=q.digest(step))
            q.save(root / 'result.json', proof)
            with patch.object(q, 'frontend_completion', return_value=(run, step)):
                self.assertEqual(q.validate_build_receipt(root, 'kernel', {}), proof)
                step.write_text('changed')
                with self.assertRaisesRegex(ValueError, 'step changed'):
                    q.validate_build_receipt(root, 'kernel', {})
            (root / 'frontend.log').write_text('changed')
            with self.assertRaisesRegex(ValueError, 'completion log'):
                q.validate_build_receipt(root, 'kernel', {})

    def test_object_root_rejects_home_or_tmp(self):
        with self.assertRaisesRegex(ValueError, '/usr/obj'): q.obj('/tmp')


class RdomTests(unittest.TestCase):
    def setUp(self):
        # Reuse the existing synthetic PF evidence, not its test methods.
        self.write_xml = lambda: Tests.write_xml(self)
        Tests.setUp(self)
        self.manifest.update(qualification_features=['rdom'], rdom_cases=q.RDOM_CASES,
                             source_snapshot={'qualification_features': ['rdom']})
        self.manifest['files'].update({x: 'd'*64 for x in q.RDOM_FILES})
        identities = ''.join(x + '\n' for x in self.manifest['files'].values())
        for suffix in ('before', 'after'):
            (self.work / ('identities.' + suffix)).write_text(identities)
            (self.work / ('rdom_device.' + suffix)).write_text('0:0:600:1:2:3\n')
        for name in ('rdom-test', 'rdom-report'):
            (self.work / (name + '-exit-status')).write_text('0\n')
        self.rdom_xml = ET.Element('testsuite')
        for case in q.RDOM_CASES:
            program, name = case.split(':')
            ET.SubElement(self.rdom_xml, 'testcase', classname=program, name=name)
        self.write_rdom()

    def write_rdom(self):
        ET.ElementTree(self.rdom_xml).write(self.work / 'rdom-results.xml')

    def test_separate_exact_eleven_metadata_only(self):
        result = q.validate(self.manifest, self.work)
        self.assertEqual(len(result['cases']), 17)
        self.assertEqual(len(result['rdom']['cases']), 11)
        self.assertTrue(result['rdom']['metadata_verified'])
        self.assertFalse(result['rdom']['cpu_enforcement_verified'])
        self.assertFalse(result['rdom']['memory_enforcement_verified'])

    def test_each_case_missing_or_skipped_rejected(self):
        for node in list(self.rdom_xml):
            with self.subTest(name=node.get('name')):
                self.rdom_xml.remove(node); self.write_rdom()
                with self.assertRaisesRegex(ValueError, 'missing required rdom'): q.validate(self.manifest, self.work)
                self.rdom_xml.append(node)
                skip = ET.SubElement(node, 'skipped'); self.write_rdom()
                with self.assertRaisesRegex(ValueError, 'nonpassing rdom'): q.validate(self.manifest, self.work)
                node.remove(skip)

    def test_duplicate_unknown_and_xfail_rejected(self):
        for name in ('identity', 'unknown'):
            node = ET.SubElement(self.rdom_xml, 'testcase', classname='rdom_test', name=name); self.write_rdom()
            with self.assertRaisesRegex(ValueError, 'unexpected or duplicate rdom'): q.validate(self.manifest, self.work)
            self.rdom_xml.remove(node)
        ET.SubElement(self.rdom_xml[0], 'system-out').text = 'Expected failure result details'
        self.write_rdom()
        with self.assertRaisesRegex(ValueError, 'nonpassing rdom'): q.validate(self.manifest, self.work)

    def test_device_missing_wrong_permissions_or_changed_rejected(self):
        path = self.work / 'rdom_device.after'
        for value in ('', '0:0:666:1:2:3\n', '0:0:600:1:2:4\n'):
            path.write_text(value)
            with self.assertRaisesRegex(ValueError, 'device'): q.validate(self.manifest, self.work)
        path.unlink()
        with self.assertRaises(FileNotFoundError): q.validate(self.manifest, self.work)

    def test_execution_status_required(self):
        for name in ('rdom-test', 'rdom-report'):
            path = self.work / (name + '-exit-status'); path.write_text('1\n')
            with self.assertRaisesRegex(ValueError, name): q.validate(self.manifest, self.work)
            path.unlink()
            with self.assertRaises(FileNotFoundError): q.validate(self.manifest, self.work)
            path.write_text('0\n')

    def test_feature_and_inventory_fail_closed(self):
        for value in ([], ['unknown'], ['rdom', 'rdom']):
            self.manifest['qualification_features'] = value
            with self.assertRaises(ValueError): q.validate(self.manifest, self.work)
        self.manifest['qualification_features'] = ['rdom']
        for path in q.RDOM_FILES:
            saved = self.manifest['files'].pop(path)
            with self.assertRaisesRegex(ValueError, 'inventory'): q.validate(self.manifest, self.work)
            self.manifest['files'][path] = saved
        self.manifest['rdom_cases'] = q.RDOM_CASES[:-1]
        with self.assertRaisesRegex(ValueError, 'inventory'): q.guest_script(self.manifest)

    def test_shell_orders_guards_execution_and_cleanup(self):
        import subprocess
        script = q.guest_script(self.manifest)
        subprocess.run(['sh', '-n'], input=script, text=True, check=True)
        self.assertLess(script.index('[ -c /dev/rdom ]'), script.index('kyua  test'))
        self.assertLess(script.index('rdom-test-exit-status'), script.index('snapshot after'))
        self.assertLess(script.index('snapshot after'), script.index('runner-exit-status'))
        self.assertIn('pf_status rdom_device; do', script)
        for case in q.RDOM_CASES: self.assertIn(case, script)
        self.assertIn('[ "$rdom_status" = 0 ] && [ "$rdom_report_status" = 0 ]', script)

    def test_legacy_without_selection_needs_no_rdom_evidence(self):
        self.manifest.pop('qualification_features'); self.manifest.pop('rdom_cases'); self.manifest.pop('source_snapshot')
        for path in self.work.glob('rdom*'): path.unlink()
        result = q.validate(self.manifest, self.work)
        self.assertNotIn('rdom', result)
        self.assertNotIn('/dev/rdom', q.guest_script(self.manifest))


class RdomPrepareTests(unittest.TestCase):
    def setUp(self):
        PrepareTests.setUp(self)
        self.snapshot['qualification_features'] = ['rdom']
        receipt = json.loads(self.stage_receipt.read_text()); receipt['source_snapshot'] = self.snapshot
        q.save(self.stage_receipt, receipt)
        for logical in q.RDOM_FILES:
            path = self.base / 'root' / logical.lstrip('/')
            path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(b'rdom fixture')
        for name in ('rdom.h', 'jail.h'):
            path = self.source / 'sys/sys' / name
            path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(b'rdom fixture')
        hashes = json.loads((self.base / 'files-sha256.json').read_text())
        hashes.update({'.' + p: q.digest(self.base / 'root' / p.lstrip('/')) for p in q.RDOM_FILES})
        q.save(self.base / 'files-sha256.json', hashes)
        proof = json.loads((self.base / 'result.json').read_text())
        proof['payload_hashes_sha256'] = q.digest(self.base / 'files-sha256.json'); q.save(self.base / 'result.json', proof)
        proof = json.loads((self.image / 'inputs.json').read_text())
        proof['base_proof_sha256'] = q.digest(self.base / 'result.json'); q.save(self.image / 'inputs.json', proof)

    def prepare(self, requested=None):
        return q.prepare(self.snapshot, self.base, self.image, self.candidate, self.version,
            '11111111-1111-4111-8111-111111111111', self.stage_receipt,
            prerequisites=self.prerequisite, requested_features=['rdom'] if requested is None else requested)

    def test_feature_bound_complete_chain(self):
        result = self.prepare()
        self.assertEqual(result['qualification_features'], ['rdom'])
        self.assertEqual(result['rdom_cases'], q.RDOM_CASES)
        self.assertTrue(set(q.RDOM_FILES).issubset(result['files']))

    def test_request_must_match_snapshot_both_directions(self):
        with self.assertRaisesRegex(ValueError, 'features differ'): self.prepare([])
        self.snapshot.pop('qualification_features')
        with self.assertRaisesRegex(ValueError, 'features differ'): self.prepare()

    def test_both_source_headers_bound(self):
        for name in ('rdom.h', 'jail.h'):
            path = self.source / 'sys/sys' / name; original = path.read_bytes(); path.write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'header differs'): self.prepare()
            path.write_bytes(original)

    def test_all_staged_rdom_files_required(self):
        for logical in q.RDOM_FILES:
            path = self.base / 'root' / logical.lstrip('/'); original = path.read_bytes(); path.unlink()
            with self.assertRaisesRegex(ValueError, 'missing or unsafe'): self.prepare()
            path.write_bytes(original)

    def test_rdom_test_overlay_rejected(self):
        proof = json.loads((self.image / 'inputs.json').read_text())
        proof['overlays'] = {'usr/tests/sys/kern/rdom_test': 'override'}
        q.save(self.image / 'inputs.json', proof)
        with self.assertRaisesRegex(ValueError, 'overlaid'): self.prepare()


if __name__ == '__main__': unittest.main(verbosity=2)
