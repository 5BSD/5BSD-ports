#!/usr/bin/env python3.12
"""Prepare and validate exact PF candidate qualification; uses maintained build/stage commands only in explicit modes; never contacts guests."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import uuid
import xml.etree.ElementTree as ET

SOURCE = Path('/usr/src')
K1 = ['conditional', 'securelevel', 'outbound', 'multiple_rdr', 'pass_rdr', 'concurrent', 'no_rules', 'long_ambiguous', 'long_single', 'imported_ownership']
CASES = ['udp_state_cond_test:' + name for name in K1] + [
    'local_delivery_test:ipv4', 'local_delivery_test:ipv6',
    *['vnet_test:' + name for name in ('isolation', 'limits', 'clones', 'teardown_live_states', 'nested')]]
UPSTREAM_CASES = ['openbsd_regress:pf_trans']
TESTDIR = '/usr/tests/sys/netpfil/pf/openbsd/'
UPSTREAM_FILES = [TESTDIR + 'openbsd_regress', TESTDIR + 'mk/bsd.regress.mk',
    *[TESTDIR + 'srctree/contrib/openbsd-pf/regress/sys/net/pf_trans/' + name for name in ('Makefile', 'dev-limit.c', 'iocmd-limit.c')]]
FILES = ['/boot/kernel/kernel', '/boot/kernel/pf.ko', '/usr/include/net/pfvar.h',
         TESTDIR + 'udp_state_cond', TESTDIR + 'udp_state_cond_test',
         TESTDIR + 'udp_state_cond_fixture.py', TESTDIR + 'local_delivery_test',
         TESTDIR + 'vnet_test', TESTDIR + 'Kyuafile', '/usr/tests/sys/common/vnet.subr']

RDOM_CASES = ['rdom_test:' + name for name in (
    'identity', 'association', 'rollback', 'authority', 'abi_errors',
    'concurrent_create', 'retire_race', 'legacy', 'depth_limit',
    'attach_retire', 'indexed_keys')]
RDOM_FILES = ['/usr/include/sys/rdom.h', '/usr/include/sys/jail.h',
              '/usr/tests/sys/kern/rdom_test', '/usr/tests/sys/kern/Kyuafile']

# The clean predecessor receipt predates this additive incremental recorder.
# Permit only its exact pinned verifier hash when consuming that receipt as a parent.
SUPERSEDED_QUALIFIER_HASHES = {'50927320e9eb9b53f0cd48e9c8c59bfa45e2b6d4d8c747c4fc8b7ed449a5f445'}


def features(value):
    if value not in ([], ['rdom']):
        raise ValueError('unsupported or duplicate qualification feature')
    return value


def rdom_selected(manifest):
    selected = features(manifest.get('qualification_features', []))
    if selected != features(manifest.get('source_snapshot', {}).get('qualification_features', [])):
        raise ValueError('qualification feature differs from build snapshot')
    if selected:
        if manifest.get('rdom_cases') != RDOM_CASES or not set(RDOM_FILES).issubset(manifest['files']):
            raise ValueError('incomplete rdom manifest inventory')
    elif 'rdom_cases' in manifest:
        raise ValueError('rdom inventory without explicit feature')
    return bool(selected)


def validate_rdom(evidence):
    for name in ('rdom-test', 'rdom-report'):
        if (evidence / (name + '-exit-status')).read_text().strip() != '0':
            raise ValueError('nonzero or incomplete ' + name)
    before = (evidence / 'rdom_device.before').read_text()
    after = (evidence / 'rdom_device.after').read_text()
    if before != after or not re.fullmatch(r'0:0:600:[0-9]+:[0-9]+:[0-9]+\n', before):
        raise ValueError('rdom character device identity/permissions changed or missing')
    root = ET.parse(evidence / 'rdom-results.xml').getroot()
    if root.tag != 'testsuite':
        raise ValueError('unexpected rdom JUnit root')
    seen = set()
    for case in root.findall('testcase'):
        key = case.get('classname', '') + ':' + case.get('name', '')
        if key not in RDOM_CASES or key in seen:
            raise ValueError('unexpected or duplicate rdom case: ' + key)
        if any(node.tag not in ('system-out', 'system-err') for node in case) or 'Expected failure result details' in ''.join(case.itertext()):
            raise ValueError('nonpassing rdom case: ' + key)
        seen.add(key)
    if seen != set(RDOM_CASES):
        raise ValueError('missing required rdom cases')
    return {'result': 'PASS', 'cases': sorted(seen),
            'metadata_verified': True, 'cpu_enforcement_verified': False,
            'memory_enforcement_verified': False,
            'junit_sha256': digest(evidence / 'rdom-results.xml'),
            'scope': 'Domain identity/lifetime/authority metadata only; no resource limits or runtime integration'}


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def obj(path):
    path = Path(path).resolve(strict=True)
    if not path.is_relative_to('/usr/obj'):
        raise ValueError('input must be under /usr/obj: ' + str(path))
    return path


def source_state(root=SOURCE):
    def git(*args):
        return subprocess.check_output(['git', '-C', str(root), *args])
    if git('diff', '--cached', '--name-only'):
        raise ValueError('index changes require an explicit source snapshot after review')
    untracked = {}
    for entry in git('ls-files', '--others', '--exclude-standard', '-z').split(b'\0'):
        if not entry:
            continue
        name = os.fsdecode(entry)
        path = root / name
        if not path.is_file() or path.is_symlink():
            raise ValueError('unsupported untracked source input: ' + name)
        untracked[name] = digest(path)
    return {'head': git('rev-parse', 'HEAD').decode().strip(),
            'diff_sha256': hashlib.sha256(git('diff')).hexdigest(),
            'full_diff_sha256': hashlib.sha256(git('diff', '--binary', 'HEAD')).hexdigest(),
            'untracked_sha256': untracked}


def assert_stable(snapshot, observed):
    if snapshot['source'] != observed:
        raise ValueError('source changed since pre-build snapshot')


def save(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


def selected_cases(manifest):
    cases = manifest.get('cases', CASES)
    if cases not in (CASES, UPSTREAM_CASES): raise ValueError('unsupported case tier')
    return cases


def guest_script(manifest):
    cases = selected_cases(manifest)
    rdom = rdom_selected(manifest)
    rdom_guard = '[ -c /dev/rdom ]' if rdom else ''
    rdom_snapshot = "[ -c /dev/rdom ]; stat -f '%u:%g:%Lp:%d:%i:%r' /dev/rdom > rdom_device.$1" if rdom else ''
    rdom_run = """rdom_status=0
kyua test --results-file="$w/rdom-results.db" --kyuafile=/usr/tests/sys/kern/Kyuafile \
 """ + ' '.join(RDOM_CASES) + """ > rdom-test.log 2>&1 || rdom_status=$?
printf '%s\\n' "$rdom_status" > rdom-test-exit-status
rdom_report_status=0
kyua report-junit --results-file="$w/rdom-results.db" > rdom-results.xml 2> rdom-report.stderr || rdom_report_status=$?
printf '%s\\n' "$rdom_report_status" > rdom-report-exit-status
""" if rdom else ''
    rdom_final = '[ "$rdom_status" = 0 ] && [ "$rdom_report_status" = 0 ]' if rdom else ':'
    kyua_config = '-v openbsd_regress_pf_trans_timeout=60' if cases == UPSTREAM_CASES else ''
    checks = '\n'.join(f'[ "$(sha256 -q {shlex.quote(path)})" = {sha} ]' for path, sha in manifest['files'].items())
    identities = '\n'.join(f'sha256 -q {shlex.quote(path)}' for path in manifest['files'])
    version = shlex.quote(manifest['kernel_version'])
    prerequisite = manifest['prerequisites']
    runtime_checks = '\n'.join('[ \"$(command -v ' + shlex.quote(command) + ')\" = ' + shlex.quote(path) + ' ]' for command, path in prerequisite['runtime']['commands'].items())
    return f'''#!/bin/sh
# Generated private disposable-guest script. No host installation or PF flush.
set -eu
PATH=/sbin:/bin:/usr/sbin:/usr/bin:/usr/local/sbin:/usr/local/bin
export PATH
[ "$(id -u)" = 0 ]
[ "$(sysctl -n kern.hostuuid)" = {shlex.quote(manifest["hostuuid"])} ]
[ "$(hostname)" = {shlex.quote(manifest['hostname'])} ]
[ "$(cat /tests/5bsd-cloud-disposable)" = 'matching-base Kubernetes lab' ]
[ "$(sysctl -n hw.ncpu)" = 2 ]
[ "$(sysctl -n kern.bootfile)" = /boot/kernel/kernel ]
[ "$(sysctl -n kern.version)" = {version} ]
[ "$(sysctl -n kern.mac_capability_isolation.enforce)" = 1 ]
[ "$(sysctl -n net.pf.filter_local)" = 0 ]
kldstat -q -m pf
{rdom_guard}
{runtime_checks}
[ "$(sysctl -n kern.boottime)" = {shlex.quote(prerequisite["boot_identity"])} ]
[ "$(kldstat -n pf.ko)" = {shlex.quote(prerequisite["module_load"]["identity"].rstrip(chr(10)))} ]
for process in kubelet kube-proxy crio critest; do
 code=0; pgrep -x "$process" >/dev/null || code=$?
 [ "$code" = 1 ]
done
[ "$(jls -h jid)" = jid ]
pfctl -si | grep -q '^Status: Disabled'
for selector in rules states Anchors; do [ -z "$(pfctl -s "$selector")" ]; done
{checks}
w={shlex.quote(manifest['guest_work'])}
mkdir -m 700 "$w"
cd "$w"
identity() {{
 {identities}
}}
snapshot() {{
 {rdom_snapshot}
 pfctl -sr > rules.$1
 pfctl -ss > states.$1
 pfctl -s Anchors > anchors.$1
 jls -h jid > jails.$1
 ifconfig -l > interfaces.$1
 identity > identities.$1
 sysctl -n vm.loadavg > load.$1
 uptime > uptime.$1
 sysctl -n kern.version > version.$1
 sysctl -n hw.ncpu > cpus.$1
 sysctl -n kern.hostuuid > hostuuid.$1
 sysctl -n kern.boottime > boottime.$1
 kldstat -n pf.ko > pf_module.$1
 sysctl -n net.pf.filter_local > filter_local.$1
 pfctl -si | sed -n '/^Status:/s/ since.*//p' > pf_status.$1
}}
printf '%s\\n' {manifest['manifest_sha256']} > manifest.sha256
snapshot before
uname -a > uname.txt
kldstat -v > modules.txt
status=0
kyua {kyua_config} test --results-file="$w/results.db" --kyuafile={TESTDIR}Kyuafile \\
 {' '.join(cases)} > test.log 2>&1 || status=$?
printf '%s\\n' "$status" > test-exit-status
report_status=0
kyua report-junit --results-file="$w/results.db" > results.xml 2> report.stderr || report_status=$?
printf '%s\\n' "$report_status" > report-exit-status
{rdom_run}
snapshot after
cleanup=0
for item in rules states anchors jails interfaces identities version cpus hostuuid boottime pf_module filter_local pf_status {'rdom_device' if rdom else ''}; do
 cmp "$item.before" "$item.after" || cleanup=1
done
printf '%s\\n' "$cleanup" > cleanup-exit-status
[ "$status" = 0 ] && [ "$report_status" = 0 ] && [ "$cleanup" = 0 ]
{rdom_final}
printf '0\\n' > runner-exit-status
printf 'COLLECT_AND_VALIDATE %s\\n' "$w"
'''


def validate(manifest, evidence):
    rdom = rdom_selected(manifest)
    cases = selected_cases(manifest)
    if (evidence / 'manifest.sha256').read_text().strip() != manifest['manifest_sha256']:
        raise ValueError('wrong qualification manifest')
    for name in ('test', 'report', 'cleanup', 'runner'):
        if (evidence / (name + '-exit-status')).read_text().strip() != '0':
            raise ValueError('nonzero or incomplete ' + name)
    identities = ''.join(sha + '\n' for sha in manifest['files'].values())
    for suffix in ('before', 'after'):
        if (evidence / ('identities.' + suffix)).read_text() != identities:
            raise ValueError('kernel/header/helper/test identity mismatch')
        if (evidence / ('version.' + suffix)).read_text().rstrip('\n') != manifest['kernel_version']:
            raise ValueError('running kernel version mismatch')
        if (evidence / ('hostuuid.' + suffix)).read_text().strip() != manifest['hostuuid']:
            raise ValueError('guest UUID mismatch')
        if (evidence / ('boottime.' + suffix)).read_text().strip() != manifest['prerequisites']['boot_identity']:
            raise ValueError('guest boot changed')
        if (evidence / ('pf_module.' + suffix)).read_text().rstrip('\n') != manifest['prerequisites']['module_load']['identity'].rstrip('\n'):
            raise ValueError('loaded module identity changed')
        if (evidence / ('cpus.' + suffix)).read_text().strip() != '2':
            raise ValueError('qualification requires two CPUs')
        if (evidence / ('filter_local.' + suffix)).read_text().strip() != '0':
            raise ValueError('root filter_local changed')
        if (evidence / ('pf_status.' + suffix)).read_text().strip() != 'Status: Disabled':
            raise ValueError('root PF status changed')
    for name in ('rules', 'states', 'anchors', 'jails', 'interfaces', 'identities', 'version', 'cpus', 'hostuuid', 'boottime', 'pf_module', 'filter_local', 'pf_status'):
        if (evidence / (name + '.before')).read_bytes() != (evidence / (name + '.after')).read_bytes():
            raise ValueError('cleanup mismatch: ' + name)
    if any((evidence / (name + '.before')).read_text().strip() for name in ('rules', 'states', 'anchors')):
        raise ValueError('nonempty initial PF baseline')
    if (evidence / 'jails.before').read_text().strip() != 'jid':
        raise ValueError('nonempty initial jail baseline')
    root = ET.parse(evidence / 'results.xml').getroot()
    if root.tag != 'testsuite':
        raise ValueError('unexpected JUnit root')
    seen = set()
    for case in root.findall('testcase'):
        key = case.get('classname', '') + ':' + case.get('name', '')
        if key not in cases or key in seen:
            raise ValueError('unexpected or duplicate case: ' + key)
        if any(node.tag not in ('system-out', 'system-err') for node in case) or 'Expected failure result details' in ''.join(case.itertext()):
            raise ValueError('nonpassing case: ' + key)
        seen.add(key)
    if seen != set(cases):
        raise ValueError('missing required cases')
    if cases == UPSTREAM_CASES:
        output = '\n'.join(''.join(node.itertext()) for node in root.findall('.//system-out'))
        start, end = '==== REGRESS_LOG BEGIN ====', '==== REGRESS_LOG END ===='
        if output.count(start) != 1 or output.count(end) != 1:
            raise ValueError('missing or ambiguous upstream raw log')
        log = output.split(start)[1].split(end)[0]
        records = [line.strip() for line in log.splitlines() if line.strip()]
        expected = ['SUCCESS sys/net/pf_trans/dev-limit', 'SUCCESS sys/net/pf_trans/iocmd-limit']
        if sorted(records) != sorted(expected):
            raise ValueError('incomplete or nonpassing upstream targets')
    result = {'result': 'PASS', 'cases': sorted(seen), 'state_invalidation_verified': False,
            'scope': 'Specified PF ioctl/regression cases only; no proxy fix, conformance or verified-boot claim',
            'junit_sha256': digest(evidence / 'results.xml')}
    if rdom:
        result['rdom'] = validate_rdom(evidence)
    return result


def qualification_prerequisites(path, selected, hostuuid, version):
    receipt = json.loads(obj(path).read_text())
    if receipt.get('result') != 'GUEST_PREREQUISITES_VERIFIED':
        raise ValueError('verified guest prerequisites receipt required')
    runtime = receipt['runtime']
    if set(runtime['commands']) != {'python3.12', 'kyua'}:
        raise ValueError('exact runtime commands required')
    files = {}
    for logical, entry in runtime['files'].items():
        if (not logical.startswith(('/usr/bin/', '/usr/lib/', '/usr/libexec/', '/lib/', '/usr/local/')) or
            '..' in Path(logical).parts or str(Path(logical)) != logical):
            raise ValueError('unsafe runtime destination')
        if digest(obj(entry['staged_path'])) != entry['sha256']:
            raise ValueError('runtime staged payload drift')
        if logical in selected and selected[logical] != entry['sha256']:
            raise ValueError('runtime payload conflicts with base')
        files[logical] = entry['sha256']
    for command, logical in runtime['commands'].items():
        if logical not in files or Path(logical).name != command:
            raise ValueError('runtime command not bound to verified payload')
    if not runtime.get('dependency_scope'):
        raise ValueError('explicit runtime dependency coverage required')
    module = receipt['module_load']
    if (receipt['hostuuid'] != hostuuid or receipt['kernel_version'] != version or
        module.get('command') != ['kldload', '/boot/kernel/pf.ko'] or
        module.get('exit_status') != 0 or module.get('before_lookup_status') != 1 or
        module.get('after_lookup_status') != 0 or
        module.get('disk_sha256') != selected['/boot/kernel/pf.ko'] or
        not module.get('identity') or 'pf.ko' not in module['identity']):
        raise ValueError('candidate module load provenance mismatch')
    if not receipt.get('boot_identity'):
        raise ValueError('guest boot identity required')
    return receipt, files


def prepare(snapshot, base, image, candidate, kernel_version, hostuuid, stage_receipt, tier="core", prerequisites=None, requested_features=None):
    selected_features = features([] if requested_features is None else requested_features)
    if selected_features != features(snapshot.get('qualification_features', [])):
        raise ValueError('requested features differ from build snapshot')
    if snapshot.get('result') != 'SOURCE_SNAPSHOT' or snapshot.get('tool_sha256') != digest(__file__):
        raise ValueError('invalid snapshot or changed qualification tool')
    assert_stable(snapshot, source_state())
    hostuuid = str(uuid.UUID(hostuuid))
    if hostuuid == str(uuid.UUID(int=0)): raise ValueError('zero guest UUID is not an identity')
    launch = json.loads((image / 'run-command.json').read_text())
    command = launch['command']
    if launch.get('cpus') != 2 or command[command.index('-smp') + 1] != '2' or command[command.index('-drive') + 1] != f'file={image}/guest.img,format=raw,if=virtio':
        raise ValueError('wrong two-CPU image launch receipt')
    proof = json.loads((base / 'result.json').read_text())
    image_proof = json.loads((image / 'inputs.json').read_text())
    candidate_proof = json.loads(candidate.read_text())
    stage_proof = json.loads(stage_receipt.read_text())
    if stage_proof.get('result') != 'STAGE_WRAPPER_PASS' or stage_proof.get('source_snapshot') != snapshot:
        raise ValueError('guarded stage receipt mismatch')
    if candidate_proof['inputs_sha256'].get(stage_proof['stage_result_path']) != stage_proof['stage_result_sha256']:
        raise ValueError('candidate not bound to guarded stage')
    for path, sha in stage_proof['inputs_sha256'].items():
        if digest(obj(path)) != sha: raise ValueError('stage input drift')
    if proof['result'] != 'PREPARED_NOT_BOOTED' or image_proof['result'] != 'IMAGE_BUILT_NOT_BOOTED' or candidate_proof['result'] != 'CANDIDATE_INPUTS_VERIFIED':
        raise ValueError('completed maintained build/stage/image proofs required')
    if proof['inputs_sha256']['candidate'] != digest(candidate) or image_proof['base_proof_sha256'] != digest(base / 'result.json'):
        raise ValueError('image/base/candidate proof chain mismatch')
    if candidate_proof['source_commit'] != snapshot['source']['head'] or candidate_proof['source_diff_sha256'] != snapshot['source']['diff_sha256']:
        raise ValueError('candidate source differs from snapshot')
    for path, sha in candidate_proof['inputs_sha256'].items():
        if digest(obj(path)) != sha:
            raise ValueError('candidate input drift: ' + path)
    for name, field in [('base.mtree', 'metalog_sha256'), ('files-sha256.json', 'payload_hashes_sha256')]:
        if digest(base / name) != proof[field]:
            raise ValueError('base payload metadata drift')
    hashes = json.loads((base / 'files-sha256.json').read_text())
    selected = {}
    required = list(FILES) + (RDOM_FILES if selected_features else [])
    if tier == 'upstream-trans':
        required += UPSTREAM_FILES
        required += [logical[1:] for logical in hashes if logical.startswith('./usr/share/mk/')]
    elif tier != 'core': raise ValueError('unknown tier')
    for logical in required:
        path = base / 'root' / logical.lstrip('/')
        if not path.resolve().is_relative_to(base / 'root') or path.is_symlink() or not path.is_file():
            raise ValueError('missing or unsafe staged identity: ' + logical)
        sha = digest(path)
        if sha != hashes.get('.' + logical) or logical.lstrip('/') in image_proof['overlays']:
            raise ValueError('unverified or overlaid identity: ' + logical)
        selected[logical] = sha
    if selected['/usr/include/net/pfvar.h'] != digest(SOURCE / 'contrib/openbsd-pf/sys/net/pfvar.h'):
        raise ValueError('staged PF header differs from source')
    if selected_features:
        for name in ('rdom.h', 'jail.h'):
            if selected['/usr/include/sys/' + name] != digest(SOURCE / 'sys/sys' / name):
                raise ValueError('staged rdom/jail header differs from source')
    for source_name, installed_name in [('udp_state_cond_test.sh', 'udp_state_cond_test'),
                                         ('local_delivery_test.sh', 'local_delivery_test'),
                                         ('vnet_test.sh', 'vnet_test')]:
        expected = b'#! /usr/libexec/atf-sh\n' + (SOURCE / 'tests/sys/netpfil/pf/openbsd' / source_name).read_bytes()
        if (base / 'root' / TESTDIR.lstrip('/') / installed_name).read_bytes() != expected:
            raise ValueError('staged ATF script differs from source: ' + source_name)
    if (base / 'root' / TESTDIR.lstrip('/') / 'udp_state_cond_fixture.py').read_bytes() != (SOURCE / 'tests/sys/netpfil/pf/openbsd/udp_state_cond_fixture.py').read_bytes():
        raise ValueError('staged fixture differs from source')
    if tier == 'upstream-trans':
        expected_wrapper = b'#! /usr/libexec/atf-sh\n' + (SOURCE / 'tests/sys/netpfil/pf/openbsd/openbsd_regress.sh').read_bytes()
        if (base / 'root' / TESTDIR.lstrip('/') / 'openbsd_regress').read_bytes() != expected_wrapper:
            raise ValueError('upstream wrapper differs from source')
    version = kernel_version.read_text().rstrip('\n')
    if not version or '\0' in version or (version + '\n\0').encode() not in (base / 'root/boot/kernel/kernel').read_bytes():
        raise ValueError('expected version is not embedded in staged kernel')
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,62}', image_proof['hostname']):
        raise ValueError('invalid image hostname')
    prerequisite, runtime_files = qualification_prerequisites(prerequisites, selected, hostuuid, version)
    selected.update(runtime_files)
    assert_stable(snapshot, source_state())
    result = {'result': 'PREPARED_NOT_RUN', 'source_snapshot': snapshot,
            'files': selected, 'prerequisites': prerequisite, 'prerequisites_sha256': digest(obj(prerequisites)),
            'kernel_version': version, 'hostname': image_proof['hostname'], 'hostuuid': hostuuid,
            'launch_receipt_sha256': digest(image / 'run-command.json'),
            'image_sha256_at_prepare': digest(image / 'guest.img'), 'image_inputs_sha256': digest(image / 'inputs.json'),
            'image_work': str(image), 'cases': UPSTREAM_CASES if tier == 'upstream-trans' else CASES,
            'tier': tier, 'upstream_timeout_seconds': 60 if tier == 'upstream-trans' else None,
            'guest_work': '/tmp/5bsd-pf-conditional-' + selected['/boot/kernel/kernel'][:16] + '-' + tier}
    if selected_features:
        result.update(qualification_features=selected_features, rdom_cases=RDOM_CASES)
        result['guest_work'] += '-rdom'
    assert_stable(snapshot, source_state())
    return result


def check_plan(records, kind, jobs, incremental=False):
    requests = [r for r in records if r.get('record') == 'request']
    steps = [r for r in records if r.get('record') == 'step']
    if len(requests) != 1 or requests[0].get('action') != kind or requests[0].get('jobs') != jobs or requests[0].get('kernel') != 'GENERIC':
        raise ValueError('frontend plan action/CPU mismatch')
    if requests[0].get('target') != 'amd64' or requests[0].get('target_arch') != 'amd64':
        raise ValueError('qualification requires amd64 target and architecture')
    if requests[0].get('build_profile') != 'development' or requests[0].get('signing') != 'unsigned':
        raise ValueError('expected unsigned development build profile')
    expected_names = ['source-provenance', 'build' + kind,
                      'source-provenance-check']
    if [r.get('name') for r in steps] != expected_names:
        raise ValueError('unexpected frontend build steps')
    capture = steps[0]['argv']
    build = steps[1]['argv']
    verify = steps[2]['argv']
    if (capture[:5] != ['/usr/local/bin/python3.12',
                        '/usr/src/usr.sbin/bsd-build/source-provenance.py',
                        'capture', '--source', '/usr/src'] or
        '--output' not in capture or '--dtrace' not in capture or
        capture.index('--output') + 1 >= len(capture) or
        capture.index('--dtrace') + 1 >= len(capture) or
        capture[capture.index('--dtrace') + 1] != '/usr/sbin/dtrace'):
        raise ValueError('frontend plan does not capture native DTrace provenance')
    receipt = capture[capture.index('--output') + 1]
    if (verify[:3] != ['/usr/local/bin/python3.12',
                       '/usr/src/usr.sbin/bsd-build/source-provenance.py',
                       'check'] or '--receipt' not in verify or
        verify[verify.index('--receipt') + 1] != receipt or
        '--source' not in verify or verify[verify.index('--source') + 1] != '/usr/src'):
        raise ValueError('frontend plan does not verify its source provenance receipt')
    argv = build
    if 'MAKEOBJDIRPREFIX=/usr/obj' not in argv or '-C' not in argv or argv[argv.index('-C') + 1] != '/usr/src':
        raise ValueError('frontend changed standard source/object roots')
    if 'TARGET=amd64' not in argv or 'TARGET_ARCH=amd64' not in argv:
        raise ValueError('frontend missing explicit target assignments')
    if 'DTRACE=/usr/sbin/dtrace' not in argv:
        raise ValueError('frontend build lacks pinned native DTrace bootstrap')
    if incremental:
        if kind != 'world' or 'WITHOUT_CLEAN=yes' not in argv or 'WITH_CLEAN=yes' in argv:
            raise ValueError('incremental build must be a world build with WITHOUT_CLEAN=yes')
    elif 'WITH_CLEAN=yes' not in argv:
        raise ValueError('clean build must explicitly set WITH_CLEAN=yes')
    if argv.count('-j') != 1 or argv[argv.index('-j') + 1] != str(jobs) or argv[-1] != 'build' + kind:
        raise ValueError('frontend jobs/target mismatch')


def frontend_completion(log, kind, run_root=Path('/usr/obj/usr/src/build-runs')):
    matches = re.findall(r'^complete action=' + re.escape(kind) + r' logs=(\S+) stage=(\S*)$', log, re.M)
    if len(matches) != 1:
        raise ValueError('missing or ambiguous frontend completion record')
    run = Path(matches[0][0]).resolve(strict=True)
    if run.parent != run_root or not run.is_dir():
        raise ValueError('unexpected frontend run path')
    expected = f'complete action={kind} logs={matches[0][0]} stage={matches[0][1]}'
    if (run / 'status').read_text().strip() != expected:
        raise ValueError('frontend status does not confirm completion')
    logs = list(run.glob('*-build' + kind + '.log'))
    if len(logs) != 1 or not logs[0].is_file():
        raise ValueError('missing frontend step evidence')
    return run, logs[0]


# Keep this list aligned with sanitize() in maintained build-bsd.c.
SANITIZE_ENV = ('MAKEFLAGS MFLAGS MAKEOVERRIDES MAKELEVEL MAKEOBJDIRPREFIX DESTDIR DISTDIR '
    'SRCCONF SRC_ENV_CONF __MAKE_CONF ALLOW_DEBUG_MALLOC TARGET TARGET_ARCH '
    'PKG_REPO_SIGNING_KEY HARDWARE_SIGNING_KEY KERNCONFDIR KERNFAST NO_KERNELCONFIG REPODIR PUBLISH_REPODIR '
    'BASE_REPOSITORY HARDWARE_REPO COMPLETE_REPOSITORY HARDWARE_ABI HARDWARE_ABI_FILE '
    'HARDWARE_BACKEND WSTAGEDIR KSTAGEDIR SSTAGEDIR').split()


def stage_environment(world):
    env = {key: value for key, value in os.environ.items() if key not in SANITIZE_ENV}
    env.update(SRCCONF=str(world / 'src.conf'), __MAKE_CONF=str(world / 'make.conf'),
               SRC_ENV_CONF=str(world / 'src-env.conf'), MAKEOBJDIRPREFIX='/usr/obj',
               TARGET='amd64', TARGET_ARCH='amd64')
    return env



# MAKEOBJDIRPREFIX is an input; src.sys.obj.mk consumes and clears it.
# Validate expanded effective paths, including make's actual working objdir.
STAGE_MAKE_VARIABLES = ('SRCCONF', '__MAKE_CONF', 'SRC_ENV_CONF', 'TARGET',
    'TARGET_ARCH', 'MAKEOBJDIRPREFIX', 'SRCTOP', 'OBJROOT', 'OBJTOP',
    'MAKEOBJDIR', '__objdir', '.OBJDIR', '.CURDIR', 'MK_UNIFIED_OBJDIR', '.MAKE.LEVEL')


def validate_stage_make_resolution(env, lines):
    if len(lines) != len(STAGE_MAKE_VARIABLES):
        raise ValueError('make did not resolve explicit configuration: wrong field count')
    resolved = dict(zip(STAGE_MAKE_VARIABLES, lines))
    expected = {key: env[key] for key in STAGE_MAKE_VARIABLES[:5]}
    expected.update(MAKEOBJDIRPREFIX='', SRCTOP='/usr/src',
                    OBJROOT='/usr/obj/usr/src/', OBJTOP='/usr/obj/usr/src/amd64.amd64',
                    MAKEOBJDIR='/usr/obj/usr/src/amd64.amd64',
                    __objdir='/usr/obj/usr/src/amd64.amd64',
                    MK_UNIFIED_OBJDIR='yes')
    expected.update({'.OBJDIR': '/usr/obj/usr/src/amd64.amd64',
                     '.CURDIR': '/usr/src', '.MAKE.LEVEL': '0'})
    if resolved != expected:
        mismatches = [key for key in STAGE_MAKE_VARIABLES if resolved[key] != expected[key]]
        raise ValueError('make did not resolve explicit configuration: ' + ', '.join(mismatches))
    return resolved


def validate_build_receipt(path, kind, snapshot, allow_superseded_qualifier=False):
    proof = json.loads((path / 'result.json').read_text())
    if proof.get('result') == 'RECOVERED_WORLD_COMPLETION_NOT_BOOTED':
        from recovered_build import validate
        return validate(path,kind,snapshot)
    if (proof.get('result') != 'BUILD_PASS_NOT_BOOTED' or proof.get('kind') != kind or
        not proof.get('source_stable') or proof.get('source_snapshot') != snapshot):
        raise ValueError('matching guarded ' + kind + ' build record required')
    if (path / 'exit-status').read_text().strip() != '0':
        raise ValueError('build exit status changed')
    for name, sha in proof['inputs_sha256'].items():
        if digest(name) != sha:
            if (allow_superseded_qualifier and Path(name).resolve() == Path(__file__).resolve() and
                sha in SUPERSEDED_QUALIFIER_HASHES and snapshot.get('tool_sha256') == sha):
                continue
            raise ValueError('build input changed: ' + name)
    if digest(path / 'frontend.log') != proof['frontend_log_sha256']:
        raise ValueError('frontend completion log changed')
    run, step = frontend_completion((path / 'frontend.log').read_text(), kind)
    if (str(run) != proof['frontend_run'] or digest(run / 'status') != proof['frontend_status_sha256'] or
        digest(step) != proof['frontend_step_sha256']):
        raise ValueError('frontend run/status/step changed')
    parent = proof.get('incremental_parent')
    if parent is not None:
        parent_result = Path(parent['result_path'])
        if digest(parent_result) != parent.get('result_sha256'):
            raise ValueError('incremental parent receipt changed')
        parent_proof = json.loads(parent_result.read_text())
        validate_build_receipt(parent_result.parent, 'world', parent_proof.get('source_snapshot'), allow_superseded_qualifier=True)
        parent_obj = Path(parent['object_root']).stat()
        after_obj = proof.get('object_root_after', {})
        if ((parent_obj.st_dev, parent_obj.st_ino) != (parent.get('object_root_dev'), parent.get('object_root_ino')) or
            after_obj.get('path') != parent['object_root'] or
            (after_obj.get('dev'), after_obj.get('ino')) != (parent_obj.st_dev, parent_obj.st_ino)):
            raise ValueError('incremental object root lineage changed')
    return proof


def check_frontend_receipt(path, frontend, snapshot):
    path = obj(path)
    receipt = json.loads(path.read_text())
    if receipt.get('result') == 'IMMUTABLE_FRONTEND_FROM_RECOVERED_WORLD':
        from recovered_build import check_frontend
        return check_frontend(path,frontend,snapshot)
    if (receipt.get('result') != 'BUILT_NOT_INSTALLED' or receipt.get('exit_code') != 0 or
        receipt.get('logical_cpus') != os.cpu_count() or
        obj(receipt['binary_path']) != frontend or receipt['binary_sha256'] != digest(frontend)):
        raise ValueError('frontend source/build receipt mismatch')
    root = SOURCE / 'usr.sbin/bsd-build'
    current = {str(p): digest(p) for p in root.rglob('*') if p.is_file() and not p.is_symlink()}
    if not current or receipt.get('source_inputs') != current:
        raise ValueError('frontend source inputs changed or incomplete')
    expected = [['nice', '-n', '20', 'make', '-C', str(root), '-j', str(os.cpu_count()), target]
                for target in ('obj', 'all')]
    if receipt.get('commands') != expected or set(receipt.get('logs', {})) != {'obj.log', 'all.log'}:
        raise ValueError('frontend receipt lacks maintained all-CPU build command/logs')
    for name, sha in receipt['logs'].items():
        if digest(path.parent / name) != sha: raise ValueError('frontend build log changed')
    return receipt


def incremental_parent(path, frontend, frontend_receipt, configs):
    path = obj(path)
    proof_path = path / 'result.json'
    proof = json.loads(proof_path.read_text())
    if (proof.get('result') != 'BUILD_PASS_NOT_BOOTED' or proof.get('kind') != 'world' or
        not proof.get('source_stable') or not isinstance(proof.get('source_snapshot'), dict)):
        raise ValueError('incremental world requires a successful prior clean world receipt')
    validate_build_receipt(path, 'world', proof['source_snapshot'], allow_superseded_qualifier=True)
    inputs = proof.get('inputs_sha256', {})
    if inputs.get(str(frontend)) != digest(frontend) or inputs.get(str(frontend_receipt)) != digest(frontend_receipt):
        raise ValueError('prior world used a different frontend or frontend receipt')
    for name, content in configs.items():
        prior = path / name
        if not prior.is_file() or prior.read_text() != content:
            raise ValueError('prior world build configuration differs: ' + name)
    lines = [line for line in (path / 'frontend.log').read_text().splitlines() if line.startswith('buildworld: ')]
    if (len(lines) != 1 or 'MAKEOBJDIRPREFIX=/usr/obj' not in lines[0] or
        'WITH_CLEAN=yes' not in lines[0] or 'WITHOUT_CLEAN=yes' in lines[0] or
        not lines[0].endswith('buildworld')):
        raise ValueError('prior world was not a clean standard-root build')
    objroot = Path('/usr/obj/usr/src/amd64.amd64')
    info = objroot.stat()
    return {'result_path': str(proof_path), 'result_sha256': digest(proof_path),
            'source_head': proof['source_head'], 'source_diff_sha256': proof['source_diff_sha256'],
            'object_root': str(objroot), 'object_root_dev': info.st_dev, 'object_root_ino': info.st_ino}


def build_record(snapshot, work, kind, frontend, frontend_receipt, incremental=False, prior_world=None):
    if snapshot.get('result') != 'SOURCE_SNAPSHOT':
        raise ValueError('invalid pre-build snapshot identity')
    if incremental != (prior_world is not None) or (incremental and kind != 'world'):
        raise ValueError('incremental mode requires exactly one prior world build and applies only to world')
    if snapshot.get('tool_sha256') != digest(__file__):
        if kind != 'kernel': raise ValueError('historical snapshot allowed only for recovered-world kernel continuation')
        from recovered_build import check_frontend
        check_frontend(frontend_receipt,frontend,snapshot)
    assert_stable(snapshot, source_state())
    jobs = os.cpu_count()
    if not jobs: raise ValueError('cannot determine all logical CPUs')
    frontend = obj(frontend)
    if not os.access(frontend, os.X_OK): raise ValueError('executable source-built frontend required')
    check_frontend_receipt(frontend_receipt, frontend, snapshot)
    configs = {'src.conf': 'WITH_TESTS=yes\n', 'make.conf': '', 'src-env.conf': ''}
    parent = incremental_parent(prior_world, frontend, frontend_receipt, configs) if incremental else None
    for name, content in configs.items(): (work / name).write_text(content)
    command = [str(frontend), kind, '--jobs', 'auto', '--kernel', 'GENERIC',
               '--build-profile', 'development', '--signing', 'unsigned',
               '--src-conf', str(work / 'src.conf'), '--make-conf', str(work / 'make.conf'),
               '--src-env-conf', str(work / 'src-env.conf')]
    if incremental: command.append('--incremental')
    inputs = {str(path): digest(path) for path in [frontend, obj(frontend_receipt), Path(__file__), *[work / name for name in configs]]}
    if json.loads(Path(frontend_receipt).read_text()).get('result') == 'IMMUTABLE_FRONTEND_FROM_RECOVERED_WORLD':
        for helper in ('recovered_build.py','qualification_lineage.py'):
            helper_path=Path(__file__).with_name(helper)
            inputs[str(helper_path)]=digest(helper_path)
    if incremental: inputs[str(Path(parent['result_path']))] = parent['result_sha256']
    plan_command = [command[0], 'plan', *command[1:], '--format', 'json']
    plan = subprocess.check_output(plan_command, text=True)
    (work / 'frontend-plan.jsonl').write_text(plan)
    records = [json.loads(line) for line in plan.splitlines()]
    check_plan(records, kind, jobs, incremental=incremental)
    step = next(record for record in records
                if record.get('record') == 'step' and
                record.get('name') == 'build' + kind)
    for variable, name in [('SRCCONF', 'src.conf'), ('__MAKE_CONF', 'make.conf'), ('SRC_ENV_CONF', 'src-env.conf')]:
        if variable + '=' + str(work / name) not in step['argv']:
            raise ValueError('frontend did not propagate explicit ' + variable)
    object_root = Path('/usr/obj/usr/src/amd64.amd64')
    before_obj = object_root.stat()
    if incremental and (before_obj.st_dev != parent['object_root_dev'] or before_obj.st_ino != parent['object_root_ino']):
        raise ValueError('incremental object root changed after prior world validation')
    (work / 'source-head').write_text(snapshot['source']['head'] + '\n')
    delta = subprocess.check_output(['git', '-C', str(SOURCE), 'diff'])
    if hashlib.sha256(delta).hexdigest() != snapshot['source']['diff_sha256']:
        raise ValueError('source delta changed before invocation')
    (work / 'source.diff').write_bytes(delta)
    (work / 'local_delivery_test.sh').write_bytes((SOURCE / 'tests/sys/netpfil/pf/openbsd/local_delivery_test.sh').read_bytes())
    save(work / 'build-attempt.json', {'command': command, 'plan_command': plan_command,
                                    'inputs_sha256': inputs, 'jobs': jobs, 'result': 'NOT_COMPLETED'})
    assert_stable(snapshot, source_state())
    with (work / 'frontend.log').open('wb') as log:
        completed = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT)
    (work / 'exit-status').write_text(str(completed.returncode) + '\n')
    if completed.returncode != 0:
        raise ValueError('build-bsd failed; preserve frontend.log and exit-status')
    run, step = frontend_completion((work / 'frontend.log').read_text(), kind)
    assert_stable(snapshot, source_state())
    after_obj = object_root.stat()
    if (before_obj.st_dev, before_obj.st_ino) != (after_obj.st_dev, after_obj.st_ino):
        raise ValueError('world object root identity changed during build')
    if any(digest(path) != sha for path, sha in inputs.items()):
        raise ValueError('frontend/configuration/tool changed during build')
    result = {'result': 'BUILD_PASS_NOT_BOOTED', 'kind': kind, 'source_stable': True,
              'frontend_log_sha256': digest(work / 'frontend.log'),
              'source_head': snapshot['source']['head'], 'source_diff_sha256': snapshot['source']['diff_sha256'],
              'source_snapshot': snapshot, 'jobs': jobs, 'frontend_run': str(run),
              'frontend_status_sha256': digest(run / 'status'), 'frontend_step_sha256': digest(step),
              'inputs_sha256': inputs, 'scope': 'Maintained development build completion; no boot/install/publication qualification'}
    if incremental:
        result['incremental_parent'] = parent
        result['object_root_after'] = {'path': str(object_root), 'dev': after_obj.st_dev, 'ino': after_obj.st_ino}
    if kind == 'kernel':
        result['kernel_sha256'] = digest('/usr/obj/usr/src/amd64.amd64/sys/GENERIC/kernel')
    return result


def stage_record(snapshot, work, world, kernel, stage_work, transition=None, transition_sha256=None):
    lineage = None
    if transition is not None:
        from qualification_lineage import validate_transition
        lineage = validate_transition(transition, transition_sha256, snapshot, Path(__file__), world, kernel)
    elif snapshot.get('result') != 'SOURCE_SNAPSHOT' or snapshot.get('tool_sha256') != digest(__file__):
        raise ValueError('invalid pre-build snapshot/tool identity')
    assert_stable(snapshot, source_state())
    if world.resolve() == kernel.resolve():
        raise ValueError('distinct world/kernel build records required')
    proofs = [validate_build_receipt(path, kind, snapshot)
              for path, kind in ((world, 'world'), (kernel, 'kernel'))]
    if proofs[0]['frontend_run'] == proofs[1]['frontend_run']:
        raise ValueError('distinct frontend world/kernel runs required')
    names = ('src.conf', 'make.conf', 'src-env.conf')
    for name in names:
        if (world / name).read_bytes() != (kernel / name).read_bytes():
            raise ValueError('world/kernel configuration differs: ' + name)
    env = stage_environment(world)
    probe = ['make', '-C', '/usr/src',
             *[arg for key in STAGE_MAKE_VARIABLES for arg in ('-V', '${' + key + '}')]]
    lines = subprocess.check_output(probe, env=env, text=True).splitlines()
    # Save what make actually resolved even when validation rejects it.
    save(work / 'make-preflight.json', {'command': probe,
         'variables': list(STAGE_MAKE_VARIABLES), 'resolved_lines': lines,
         'input_makeobjdirprefix': env['MAKEOBJDIRPREFIX']})
    validate_stage_make_resolution(env, lines)
    stage_work = stage_work.resolve()
    if not stage_work.is_relative_to('/usr/obj') or stage_work.exists():
        raise ValueError('new stage work under /usr/obj required')
    stager = Path(__file__).with_name('stage-matching-build.py')
    inputs = {str(path): digest(path) for path in [Path(__file__), stager, world / 'result.json', kernel / 'result.json',
              *[world / name for name in names], *[kernel / name for name in names]]}
    if lineage is not None:
        inputs.update(lineage['inputs_sha256'])
        inputs[str(Path(transition).absolute())] = transition_sha256
    command = ['python3.12', str(stager), '--world-build', str(world), '--kernel-build', str(kernel), '--work', str(stage_work)]
    save(work / 'stage-attempt.json', {'command': command, 'inputs_sha256': inputs})
    with (work / 'stager.log').open('wb') as log:
        completed = subprocess.run(command, env=env, stdout=log, stderr=subprocess.STDOUT)
    (work / 'exit-status').write_text(str(completed.returncode) + '\n')
    if completed.returncode != 0: raise ValueError('maintained stager failed')
    assert_stable(snapshot, source_state())
    if any(digest(path) != sha for path, sha in inputs.items()): raise ValueError('stage input drift')
    for path, kind in ((world, 'world'), (kernel, 'kernel')):
        validate_build_receipt(path, kind, snapshot)
    staged = json.loads((stage_work / 'result.json').read_text())
    if staged['result'] != 'STAGED_NOT_AUDITED': raise ValueError('stager did not record success')
    result = {'result': 'STAGE_WRAPPER_PASS', 'source_snapshot': snapshot, 'inputs_sha256': inputs,
            'stage_result_path': str(stage_work / 'result.json'), 'stage_result_sha256': digest(stage_work / 'result.json'),
            'scope': 'Existing development staging with explicit matching configuration; ELF/image/guest gates remain'}
    if lineage is not None:
        validate_transition(transition, transition_sha256, snapshot, Path(__file__), world, kernel)
        result['qualification_lineage'] = {'path': str(Path(transition).absolute()), 'sha256': transition_sha256}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['snapshot', 'build-record', 'stage-record', 'prepare', 'verify'])
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--kind', choices=['world', 'kernel'])
    parser.add_argument('--hostuuid')
    parser.add_argument('--frontend-receipt', type=Path)
    parser.add_argument('--frontend', type=Path, help='Explicit source-built build-bsd executable under /usr/obj')
    parser.add_argument('--incremental', action='store_true', help='world only; requires --prior-world-build')
    parser.add_argument('--prior-world-build', type=Path, help='Successful clean build-record used as incremental parent')
    parser.add_argument('--feature', action='append', choices=['rdom'], default=[])
    parser.add_argument('--tier', choices=['core', 'upstream-trans'], default='core')
    for name in ('snapshot', 'base', 'image', 'candidate', 'kernel-version', 'manifest', 'evidence', 'world-build', 'kernel-build', 'stage-work', 'stage-record', 'prerequisites'):
        parser.add_argument('--' + name, type=Path)
    args = parser.parse_args()
    features(args.feature)
    if args.feature and args.mode not in ('snapshot', 'prepare'):
        parser.error('--feature is only accepted for snapshot and prepare')
    work = args.work.resolve()
    if not work.is_relative_to('/usr/obj') or work.exists():
        parser.error('new evidence work directory under /usr/obj required')
    os.umask(0o077); work.mkdir(mode=0o700)
    result = {'result': 'FAIL', 'mode': args.mode}
    try:
        if args.mode == 'snapshot':
            result = {'result': 'SOURCE_SNAPSHOT', 'source': source_state(), 'tool_sha256': digest(__file__)}
            if args.feature: result['qualification_features'] = args.feature
        elif args.mode == 'build-record':
            if args.kind not in ('world', 'kernel'): raise ValueError('explicit build kind required')
            if args.incremental != (args.prior_world_build is not None): raise ValueError('--incremental requires --prior-world-build, and vice versa')
            result = build_record(json.loads(obj(args.snapshot).read_text()), work, args.kind, args.frontend, args.frontend_receipt, args.incremental, args.prior_world_build)
        elif args.mode == 'stage-record':
            result = stage_record(json.loads(obj(args.snapshot).read_text()), work, obj(args.world_build), obj(args.kernel_build), args.stage_work)
        elif args.mode == 'prepare':
            snapshot = json.loads(obj(args.snapshot).read_text())
            result = prepare(snapshot, obj(args.base), obj(args.image), obj(args.candidate), obj(args.kernel_version), args.hostuuid, obj(args.stage_record), args.tier, args.prerequisites, args.feature)
            result['manifest_sha256'] = hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()
            script = work / 'guest-run.sh'; script.write_text(guest_script(result)); script.chmod(0o500)
        else:
            manifest = json.loads(obj(args.manifest).read_text())
            expected = manifest.pop('manifest_sha256')
            if hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest() != expected:
                raise ValueError('manifest changed')
            manifest['manifest_sha256'] = expected
            if manifest['source_snapshot']['tool_sha256'] != digest(__file__):
                raise ValueError('qualification tool changed')
            assert_stable(manifest['source_snapshot'], source_state())
            if digest(obj(Path(manifest['image_work']) / 'run-command.json')) != manifest['launch_receipt_sha256']:
                raise ValueError('launch receipt changed')
            result = validate(manifest, obj(args.evidence))
    except Exception as error:
        result = {'result': 'FAIL', 'mode': args.mode, 'error': type(error).__name__ + ': ' + str(error)}
    save(work / 'result.json', result)
    print(json.dumps(result, indent=2))
    return int(result['result'] == 'FAIL')


if __name__ == '__main__':
    raise SystemExit(main())
