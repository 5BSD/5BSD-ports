#!/usr/local/bin/python3.12
"""Revalidate and bind a recovered-world stage result for staged audits.

This emits only STAGE_WRAPPER_PASS. The raw recovered world and kernel retain
their distinct RECOVERED_WORLD_COMPLETION_NOT_BOOTED and BUILD_PASS_NOT_BOOTED
states. It does not audit ELF coverage, boot, publish, install, or qualify a VM.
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
STAGER = HERE / 'stage-recovered-world.py'
QUALIFIER = HERE / 'qualify-pf-conditional-lab.py'


def digest(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError('regular nonsymlink evidence required: ' + str(path))
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def load(name, path, expected):
    path = Path(path).resolve(strict=True)
    if digest(path) != expected:
        raise ValueError('tool pin mismatch: ' + str(path))
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def bind(args):
    stager = load('recovered_stage_validator', STAGER, args.stager_sha256)
    snapshot, recovered = stager.validate_recovery(
        args.snapshot, args.snapshot_sha256, args.world_result, args.world_sha256,
        args.recovery_evaluator, args.evaluator_sha256, args.recovery_lineage,
        args.lineage_sha256, args.recovery_validator, args.validator_sha256,
        args.recovery_policy, args.policy_sha256)
    world = Path(args.world_result).resolve().parent
    kernel = Path(args.kernel_build).resolve()
    raw_path = Path(args.stage_result).resolve(strict=True)
    raw = json.loads(raw_path.read_bytes())
    work = Path(args.work).resolve()
    paths = (world, kernel, raw_path, work)
    if not all(path.is_relative_to('/usr/obj') for path in paths) or work.exists():
        raise ValueError('existing evidence and fresh work under /usr/obj required')
    if raw.get('result') != 'STAGED_NOT_AUDITED':
        raise ValueError('successful raw stage required')
    if (raw.get('world_result') != 'RECOVERED_WORLD_COMPLETION_NOT_BOOTED' or
            raw.get('kernel_result') != 'BUILD_PASS_NOT_BOOTED' or
            raw.get('world_build') != str(world) or raw.get('kernel_build') != str(kernel) or
            raw.get('source_snapshot') is not None):
        raise ValueError('raw stage/build identity mismatch')

    q = load('maintained_stage_qualifier', QUALIFIER, args.qualifier_sha256)
    if snapshot.get('tool_sha256') != args.qualifier_sha256:
        raise ValueError('maintained qualifier differs from frozen source snapshot')
    q.assert_stable(snapshot, q.source_state())
    kernel_proof = stager.validate_kernel_receipt(kernel, snapshot, args.recovery_validator, q)
    if (recovered.get('source_head') != kernel_proof.get('source_head') or
            recovered.get('source_diff_sha256') != kernel_proof.get('source_diff_sha256')):
        raise ValueError('world/kernel source identity mismatch')
    original = Path(recovered['original_build']).resolve(strict=True)
    stager.validate_config_origins(recovered, original, world, kernel, kernel_proof)

    expected_roots = {
        'world_root': raw_path.parent / 'worldstage',
        'kernel_root': raw_path.parent / 'kernelstage/kernel',
    }
    for name, path in expected_roots.items():
        if Path(raw.get(name, '')).resolve() != path.resolve(strict=True):
            raise ValueError('unexpected staged root: ' + name)
    if raw.get('source_head') != snapshot['source']['head'] or raw.get('source_diff_sha256') != snapshot['source']['diff_sha256']:
        raise ValueError('stage source identity mismatch')
    if raw.get('jobs') != os.cpu_count():
        raise ValueError('all logical CPUs must be selected')
    if raw.get('staged_kernel_sha256') != kernel_proof.get('kernel_sha256'):
        raise ValueError('staged kernel does not match qualified kernel')
    if digest(expected_roots['world_root'] / 'METALOG') != raw.get('world_metalog_sha256'):
        raise ValueError('world stage metadata changed')
    if digest(raw_path.parent / 'kernelstage/kernel.meta') != raw.get('kernel_metalog_sha256'):
        raise ValueError('kernel stage metadata changed')
    if digest(expected_roots['kernel_root'] / 'boot/kernel/kernel') != kernel_proof['kernel_sha256']:
        raise ValueError('staged kernel payload changed')

    required_targets = ('stage-packages-world', 'stage-packages-kernel')
    commands = raw.get('commands', [])
    if tuple(command[-1] for command in commands) != required_targets:
        raise ValueError('maintained world-then-kernel targets required')

    evidence = dict(raw.get('inputs_sha256', {}))
    evidence[str(STAGER)] = digest(STAGER)
    evidence[str(QUALIFIER)] = args.qualifier_sha256
    for target in required_targets:
        log = raw_path.parent / (target + '.log')
        evidence[str(log)] = digest(log)
    evidence[str(Path(__file__).resolve())] = digest(Path(__file__).resolve())
    for path, expected in evidence.items():
        if digest(path) != expected:
            raise ValueError('stage input changed: ' + path)
    evidence[str(raw_path)] = digest(raw_path)
    evidence[str(Path(args.world_result).resolve())] = args.world_sha256
    for path, expected in evidence.items():
        if digest(path) != expected:
            raise ValueError('stage evidence changed during binding: ' + path)
    q.assert_stable(snapshot, q.source_state())

    work.mkdir(mode=0o700)
    (work / 'wrapper.py').write_bytes(Path(__file__).read_bytes())
    result = {
        'result': 'STAGE_WRAPPER_PASS',
        'scope': 'Recovered-world stage inputs revalidated and raw stage bound; ELF audit, boot and runtime qualification remain required',
        'source_snapshot': snapshot,
        'inputs_sha256': evidence,
        'stage_result_path': str(raw_path),
        'stage_result_sha256': digest(raw_path),
        'stage_root': str(raw_path.parent),
        'world_result': 'RECOVERED_WORLD_COMPLETION_NOT_BOOTED',
        'kernel_result': 'BUILD_PASS_NOT_BOOTED',
    }
    output = work / 'result.json'
    output.write_text(json.dumps(result, indent=2) + '\n')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('snapshot', 'world-result', 'kernel-build', 'stage-result',
                 'recovery-evaluator', 'recovery-lineage', 'recovery-validator',
                 'recovery-policy', 'work'):
        parser.add_argument('--' + name, type=Path, required=True)
    for name in ('snapshot-sha256', 'world-sha256', 'evaluator-sha256',
                 'lineage-sha256', 'validator-sha256', 'policy-sha256',
                 'qualifier-sha256', 'stager-sha256'):
        parser.add_argument('--' + name, required=True)
    args = parser.parse_args()
    try:
        result = bind(args)
    except Exception as error:
        result = {'result': 'REJECTED_BEFORE_BINDING', 'error': repr(error)}
    print(json.dumps(result, indent=2))
    return int(result.get('result') != 'STAGE_WRAPPER_PASS')


if __name__ == '__main__':
    raise SystemExit(main())
