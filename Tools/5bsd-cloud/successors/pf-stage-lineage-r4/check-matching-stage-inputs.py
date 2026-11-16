#!/usr/bin/env python3.12
"""Validate private matching development stage records before image preparation."""
import argparse
import hashlib
import json
import os
from pathlib import Path


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--stage', type=Path, required=True)
    p.add_argument('--work', type=Path, required=True)
    a = p.parse_args()
    stage, work = a.stage.resolve(), a.work.resolve()
    if work.exists() or not all(x.is_relative_to('/usr/obj') for x in (stage, work)):
        p.error('existing stage and new work under /usr/obj required')
    os.umask(0o077)
    work.mkdir(mode=0o700)
    (work/'checker.py').write_bytes(Path(__file__).read_bytes())
    result = {'result': 'RUNNING', 'scope': 'Matching build/stage records and selected critical files; separate full ELF payload audit and guest qualification required',
              'inputs_sha256': {}, 'verified_files': {}}
    def record(path):
        result['inputs_sha256'][str(path)] = digest(path)
    try:
        record(stage/'result.json')
        staged = json.loads((stage/'result.json').read_text())
        if staged['result'] != 'STAGED_NOT_AUDITED':
            raise ValueError('completed matching stage required')
        for kind, meta, field in [('world', stage/'worldstage/METALOG', 'world_metalog_sha256'),
                                  ('kernel', stage/'kernelstage/kernel.meta', 'kernel_metalog_sha256')]:
            if digest(meta) != staged[field]:
                raise ValueError('stage metadata changed')
            record(meta)
            build = Path(staged[kind+'_build']).resolve()
            if not build.is_relative_to('/usr/obj'):
                raise ValueError('build record outside /usr/obj')
            proof = json.loads((build/'result.json').read_text())
            recovered = proof.get('result') == 'RECOVERED_WORLD_COMPLETION_NOT_BOOTED'
            if recovered:
                from recovered_build import validate
                proof = validate(build, kind, proof['source_snapshot'])
            if ((not recovered and proof['result'] != 'BUILD_PASS_NOT_BOOTED') or not proof['source_stable'] or
                    proof['source_head'] != staged['source_commit'] or
                    proof['source_diff_sha256'] != staged['source_diff_sha256'] or
                    (build/'exit-status').read_text().strip() != '0' or
                    (build/'source-head').read_text().strip() != staged['source_commit'] or
                    digest(build/'source.diff') != staged['source_diff_sha256']):
                raise ValueError('build source/completion record mismatch')
            for name in ('result.json', 'exit-status', 'source-head', 'source.diff', 'local_delivery_test.sh'):
                record(build/name)
        roots = {'world': stage/'worldstage', 'kernel': stage/'kernelstage/kernel'}
        selections = {'world': ['/bin/sh', '/bin/pwait', '/lib/libc.so.7', '/lib/libsys.so.7',
                                '/libexec/ld-elf.so.1', '/usr/bin/env', '/usr/bin/limits', '/usr/sbin/daemon', '/usr/sbin/sshd'],
                      'kernel': ['/boot/kernel/kernel', '/boot/kernel/linux64.ko', '/boot/kernel/linux_common.ko',
                                 '/boot/kernel/pf.ko', '/boot/kernel/if_bridge.ko', '/boot/kernel/if_epair.ko']}
        for kind in roots:
            if Path(staged[kind+'_root']).resolve() != roots[kind]:
                raise ValueError('unexpected staged root')
            path = stage/(kind+'-debug-audit.json')
            audit = json.loads(path.read_text())
            if audit['status'] != 'passed' or audit['errors']:
                raise ValueError('passing debug audit required')
            record(path)
            for logical in selections[kind]:
                pair = audit['pairs'][logical]
                binary = Path(pair['binary']).resolve(strict=True)
                if not binary.is_relative_to(roots[kind]) or digest(binary) != pair['binary_sha256']:
                    raise ValueError('critical binary changed: '+logical)
                result['verified_files'][logical] = {'path': str(binary), 'sha256': digest(binary)}
        if digest(roots['kernel']/'boot/kernel/kernel') != staged['kernel_sha256']:
            raise ValueError('staged kernel changed')
        test = roots['world']/'usr/tests/sys/netpfil/pf/openbsd/local_delivery_test'
        expected_test = b'#! /usr/libexec/atf-sh\n' + (Path(staged['kernel_build'])/'local_delivery_test.sh').read_bytes()
        if test.read_bytes() != expected_test:
            raise ValueError('staged PF test differs from build snapshot')
        record(test)
        result.update(result='CANDIDATE_INPUTS_VERIFIED', source_commit=staged['source_commit'],
                      source_diff_sha256=staged['source_diff_sha256'],
                      world_root=str(roots['world']), kernel_root=str(roots['kernel']),
                      limitations=['Unsigned development stage; no publication or verified boot',
                                   'Selected critical files only; consume full ELF payload audit separately',
                                   'No guest boot or runtime qualification'])
    except Exception as error:
        result.update(result='FAIL', error=type(error).__name__+': '+str(error))
    (work/'result.json').write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k not in ('inputs_sha256','verified_files')}, indent=2))
    return int(result['result'] != 'CANDIDATE_INPUTS_VERIFIED')


if __name__ == '__main__':
    raise SystemExit(main())
