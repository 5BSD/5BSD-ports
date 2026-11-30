#!/usr/local/bin/python3.12
"""Stage a recovered world only with its exact reviewed recovery evidence.

This is an explicit continuation path for RECOVERED_WORLD_COMPLETION_NOT_BOOTED.
It never changes the original failure receipt or converts recovery into an
ordinary build pass. It stages only through maintained /usr/src targets.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
QUALIFIER = HERE / 'qualify-pf-conditional-lab.py'
STAGE_TARGETS = ('stage-packages-world', 'stage-packages-kernel')
CONFIGS = ('src.conf', 'make.conf', 'src-env.conf')


def sha(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError('regular nonsymlink evidence required: ' + str(path))
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def read_json(path, expected):
    if sha(path) != expected:
        raise ValueError('evidence digest mismatch: ' + str(path))
    return json.loads(Path(path).read_bytes())


def load_module(name, path, expected):
    path = Path(path).resolve(strict=True)
    if sha(path) != expected:
        raise ValueError('pinned module digest mismatch: ' + str(path))
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def validate_recovery(snapshot_path, snapshot_sha, world_result, world_sha,
                      recovery_evaluator, evaluator_sha, recovery_lineage,
                      lineage_sha, recovery_validator, validator_sha,
                      recovery_policy, policy_sha):
    snapshot = read_json(snapshot_path, snapshot_sha)
    if snapshot.get('result') != 'SOURCE_SNAPSHOT':
        raise ValueError('original source snapshot required')
    proof = read_json(world_result, world_sha)
    if (proof.get('result') != 'RECOVERED_WORLD_COMPLETION_NOT_BOOTED' or
            proof.get('kind') != 'world' or proof.get('source_stable') is not True or
            proof.get('source_snapshot') != snapshot):
        raise ValueError('exact recovered world proof/source mismatch')
    pins = proof.get('inputs_sha256', {})
    if str(Path(recovery_evaluator).resolve()) not in pins:
        raise ValueError('recovery evaluator path absent from proof pins')
    exact = {
        str(Path(recovery_evaluator).resolve()): evaluator_sha,
        str(Path(recovery_lineage).resolve()): lineage_sha,
        str(Path(recovery_validator).resolve()): validator_sha,
        str(Path(recovery_policy).resolve()): policy_sha,
    }
    for path, expected in exact.items():
        if pins.get(path) != expected or sha(path) != expected:
            raise ValueError('recovery provenance mismatch: ' + path)
    if (Path(recovery_lineage).resolve() != Path(recovery_evaluator).resolve().with_name('qualification_lineage.py') or
            Path(recovery_policy).resolve() != Path(proof['policy_path']).resolve() or
            Path(recovery_validator).resolve() != Path(proof['validator_path']).resolve() or
            proof.get('policy_sha256') != policy_sha or proof.get('validator_sha256') != validator_sha):
        raise ValueError('recovery policy/evaluator paths differ from proof')

    # The pinned evaluator imports its adjacent lineage helper by module name.
    # Put only that helper directory first and reject any already-loaded impostor.
    sys.modules.pop('qualification_lineage', None)
    sys.path.insert(0, str(Path(recovery_evaluator).resolve().parent))
    try:
        evaluator = load_module('recovered_build_pinned', recovery_evaluator, evaluator_sha)
        validated = evaluator.validate(Path(world_result).resolve().parent, 'world', snapshot)
    finally:
        sys.path.pop(0)
        sys.modules.pop('qualification_lineage', None)
    if validated != proof:
        raise ValueError('recovery evaluator did not reproduce consumed proof')
    return snapshot, proof


def validate_config_origins(recovery, original, world, kernel, kernel_proof):
    original, world, kernel = map(Path, (original, world, kernel))
    for name in CONFIGS:
        expected = recovery['inputs_sha256'].get(str(original / name))
        if expected is None or sha(original / name) != expected or sha(world / name) != expected:
            raise ValueError('original/copied configuration mismatch: ' + name)
        if (kernel_proof['inputs_sha256'].get(str(kernel / name)) != expected or
                sha(kernel / name) != expected):
            raise ValueError('kernel configuration differs from recovered world: ' + name)


def validate_kernel_receipt(kernel, snapshot, recovery_validator, q):
    """Use the recovery-pinned parser for the exact kernel receipt.

    The normal frontend completion marker for kernel builds has an empty
    ``stage=`` field. The original ports qualifier rejects it; the reviewed
    recovery validator accepts that field while preserving the rest of the
    receipt checks. Require that exact adjacent validator and its proof pin.
    """
    kernel = Path(kernel).resolve()
    recovery_validator = Path(recovery_validator).resolve(strict=True)
    amended = recovery_validator.with_name('qualify-pf-conditional-lab.py')
    proof = json.loads((kernel / 'result.json').read_bytes())
    expected = proof.get('inputs_sha256', {}).get(str(amended))
    if expected is None or sha(amended) != expected:
        raise ValueError('kernel receipt lacks its exact recovery-pinned validator')
    amended_q = load_module('recovery_pinned_kernel_qualifier', amended, expected)
    if amended_q.source_state() != q.source_state():
        raise ValueError('kernel qualifier source view differs from maintained qualifier')
    return amended_q.validate_build_receipt(kernel, 'kernel', snapshot)


def validate_and_stage(args):
    snapshot, recovery = validate_recovery(
        args.snapshot, args.snapshot_sha256, args.world_result, args.world_sha256,
        args.recovery_evaluator, args.evaluator_sha256, args.recovery_lineage,
        args.lineage_sha256, args.recovery_validator, args.validator_sha256,
        args.recovery_policy, args.policy_sha256)
    world = Path(args.world_result).resolve().parent
    kernel = Path(args.kernel_build).resolve()
    stage_work = Path(args.work).resolve()
    if not all(p.is_relative_to('/usr/obj') for p in (world, kernel, stage_work)) or stage_work.exists():
        raise ValueError('existing build evidence and a new stage path under /usr/obj required')
    if world == kernel:
        raise ValueError('world and kernel evidence must be distinct')

    q = load_module('pf_conditional_qualifier', QUALIFIER, args.qualifier_sha256)
    if snapshot.get('tool_sha256') != args.qualifier_sha256:
        raise ValueError('maintained qualifier differs from original source snapshot')
    q.assert_stable(snapshot, q.source_state())
    kernel_proof = validate_kernel_receipt(kernel, snapshot, args.recovery_validator, q)
    if kernel_proof.get('result') != 'BUILD_PASS_NOT_BOOTED':
        raise ValueError('matching normal kernel build receipt required')
    if recovery['source_head'] != kernel_proof['source_head'] or recovery['source_diff_sha256'] != kernel_proof['source_diff_sha256']:
        raise ValueError('recovered world and kernel source identity differs')

    original = Path(recovery['original_build']).resolve(strict=True)
    if original == world:
        raise ValueError('recovery copy and original build must be distinct')
    validate_config_origins(recovery, original, world, kernel, kernel_proof)
    origin_pins = {}
    for name in CONFIGS:
        source = original / name
        copied = world / name
        expected = recovery['inputs_sha256'].get(str(source))
        origin_pins[str(source)] = expected
        origin_pins[str(copied)] = expected
        origin_pins[str(kernel / name)] = expected

    # Preserve all evidence consumed by both validators and the selected config.
    evidence = {
        str(Path(args.snapshot).resolve()): args.snapshot_sha256,
        str(Path(args.world_result).resolve()): args.world_sha256,
        str(Path(args.kernel_build).resolve() / 'result.json'): sha(kernel / 'result.json'),
        str(QUALIFIER): args.qualifier_sha256,
        str(Path(args.recovery_evaluator).resolve()): args.evaluator_sha256,
        str(Path(args.recovery_lineage).resolve()): args.lineage_sha256,
        str(Path(args.recovery_validator).resolve()): args.validator_sha256,
        str(Path(args.recovery_policy).resolve()): args.policy_sha256,
    }
    evidence.update(origin_pins)
    for path, expected in recovery['inputs_sha256'].items():
        if sha(path) != expected:
            raise ValueError('recovery evidence drift: ' + path)
        evidence[path] = expected

    env = q.stage_environment(original)
    source = Path('/usr/src')
    head = subprocess.check_output(['git', '-C', str(source), 'rev-parse', 'HEAD'], text=True).strip()
    diff = subprocess.check_output(['git', '-C', str(source), 'diff'])
    if head != snapshot['source']['head'] or hashlib.sha256(diff).hexdigest() != snapshot['source']['diff_sha256']:
        raise ValueError('current source differs from pinned build snapshot')
    if int(args.jobs) != os.cpu_count():
        raise ValueError('all logical CPUs must be selected')

    stage_work.mkdir(mode=0o700)
    result = {
        'result': 'RUNNING',
        'scope': 'Recovered world plus matching normal kernel staged through maintained targets; not booted, installed, published or runtime-qualified',
        'world_result': 'RECOVERED_WORLD_COMPLETION_NOT_BOOTED',
        'kernel_result': 'BUILD_PASS_NOT_BOOTED',
        'source_head': head,
        'source_diff_sha256': hashlib.sha256(diff).hexdigest(),
        'configuration_origin': str(original),
        'world_build': str(world),
        'kernel_build': str(kernel),
        'jobs': int(args.jobs),
        'inputs_sha256': evidence,
        'commands': [],
    }
    save = lambda: (stage_work / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    save()
    base = ['env', 'MAKEOBJDIRPREFIX=/usr/obj', 'make', '-C', str(source), '-j' + str(args.jobs),
            'KERNCONF=GENERIC', 'WSTAGEDIR=' + str(stage_work / 'worldstage'),
            'KSTAGEDIR=' + str(stage_work / 'kernelstage'), 'CAPIMAGE_SIGNING_MODE=unsigned',
            'CAPIMAGE_SIGNING_KEY=', 'CAPIMAGE_REQUIRE_SIGNATURES=no']
    try:
        for target in STAGE_TARGETS:
            q.assert_stable(snapshot, q.source_state())
            for path, expected in evidence.items():
                if sha(path) != expected:
                    raise ValueError('stage input drift: ' + path)
            command = base + [target]
            result['commands'].append(command)
            save()
            with (stage_work / (target + '.log')).open('wb') as log:
                subprocess.run(command, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)
        q.assert_stable(snapshot, q.source_state())
        staged_kernel = stage_work / 'kernelstage/kernel/boot/kernel/kernel'
        kernel_sha = sha(staged_kernel)
        if kernel_sha != kernel_proof['kernel_sha256']:
            raise ValueError('staged kernel differs from matching qualified kernel')
        for path, expected in evidence.items():
            if sha(path) != expected:
                raise ValueError('stage input drift after targets: ' + path)
        result.update(result='STAGED_NOT_AUDITED', staged_kernel_sha256=kernel_sha,
                      world_root=str(stage_work / 'worldstage'),
                      kernel_root=str(stage_work / 'kernelstage/kernel'),
                      world_metalog_sha256=sha(stage_work / 'worldstage/METALOG'),
                      kernel_metalog_sha256=sha(stage_work / 'kernelstage/kernel.meta'))
    except Exception as error:
        result.update(result='FAIL', error=repr(error))
    save()
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('snapshot', 'world-result', 'kernel-build', 'recovery-evaluator',
                 'recovery-lineage', 'recovery-validator', 'recovery-policy', 'work'):
        p.add_argument('--' + name, type=Path, required=True)
    for name in ('snapshot-sha256', 'world-sha256', 'evaluator-sha256',
                 'lineage-sha256', 'validator-sha256', 'policy-sha256',
                 'qualifier-sha256'):
        p.add_argument('--' + name, required=True)
    p.add_argument('--jobs', required=True)
    args = p.parse_args()
    try:
        result = validate_and_stage(args)
    except Exception as error:
        result = {'result': 'REJECTED_BEFORE_STAGING', 'error': repr(error)}
    print(json.dumps(result, indent=2))
    return int(result['result'] not in ('STAGED_NOT_AUDITED',))


if __name__ == '__main__':
    raise SystemExit(main())
