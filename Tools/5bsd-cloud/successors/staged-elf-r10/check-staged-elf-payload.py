#!/usr/bin/env python3.12
"""Recheck full format2 staged ELF inventory/provenance before assembly.
Explicit legacy mode checks pair hashes only; no runtime or verified-boot claim.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def inventory_module():
    spec = importlib.util.spec_from_file_location('stage_inventory', Path(__file__).with_name('audit-staged-elf.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check_hashes(values):
    if not isinstance(values, dict) or not values:
        raise ValueError('nonempty provenance map required')
    for name, expected in values.items():
        path = Path(name)
        if not path.is_absolute() or digest(path) != expected:
            raise ValueError('provenance changed: ' + name)


def check_full(root, data):
    module = inventory_module()
    roots = {'world': root / 'worldstage', 'kernel': root / 'kernelstage/kernel'}
    if data.get('kind') not in roots:
        raise ValueError('unsupported full inventory kind')
    stage = roots[data['kind']]
    if stage.is_symlink() or stage.resolve(strict=True) != stage or data.get('stage') != str(stage):
        raise ValueError('exact complete stage root required')
    before = data.get('inventory')
    if not isinstance(before, dict) or not before or module.inventory(stage) != before:
        raise ValueError('full staged inventory changed')
    if data.get('errors') != []: raise ValueError('format2 errors must be empty list')
    check_hashes(data.get('inputs_sha256'))
    checker_path = Path('/usr/src/tools/build/bazel/elf-debug-check.py')
    if (data.get('checker_path') != str(checker_path) or
            data.get('checker_sha256') != digest(checker_path) or
            data['inputs_sha256'].get(str(checker_path)) != data['checker_sha256']):
        raise ValueError('required maintained ELF checker provenance missing/mismatched')
    metalog = root / ('worldstage/METALOG' if data['kind'] == 'world' else 'kernelstage/kernel.meta')
    if str(metalog) not in data['inputs_sha256']: raise ValueError('stage metadata provenance missing')
    # Audit producer identity must be one of its recorded inputs, and match
    # this consumer's maintained inventory implementation, not external code.
    helper = Path(module.__file__).with_name('gtest_build_evidence.py')
    if data['inputs_sha256'].get(str(helper)) != digest(helper):
        raise ValueError('compiler evidence helper identity mismatch')
    producer = Path(module.__file__)
    if (not Path(data.get('producer_path', '')).is_absolute() or
            data.get('producer_sha256') != digest(producer) or
            data['inputs_sha256'].get(data.get('producer_path')) != data['producer_sha256']):
        raise ValueError('producer/inventory implementation identity mismatch')
    for prefix in ('retain_policy', 'unsplit_policy', 'alias_policy', 'copy_policy'):
        if prefix + '_sha256' in data or prefix + '_path' in data:
            check_hashes({data[prefix + '_path']: data[prefix + '_sha256']})
    elfs = {n for n, v in before.items() if v.get('elf')}
    debug = {n for n in elfs if n.startswith('/usr/lib/debug/')}
    runtime = elfs - debug
    pairs, unsplit = data['pairs'], data.get('unsplit', {})
    if 'unsplit_policy_path' in data and json.loads(Path(data['unsplit_policy_path']).read_text()) != data.get('unsplit_policy'):
        raise ValueError('external unsplit policy differs from recorded policy')
    if set(pairs) & set(unsplit) or set(pairs) | set(unsplit) != runtime:
        raise ValueError('runtime ELF classification incomplete/overlapping')
    aliases, alias_policy = data.get('aliases', {}), data.get('alias_policy', {})
    if 'alias_policy_path' in data and json.loads(Path(data['alias_policy_path']).read_text()) != alias_policy:
        raise ValueError('external alias policy differs from recorded policy')
    if set(aliases) != set(alias_policy) or not set(aliases) <= set(pairs):
        raise ValueError('alias policy/coverage mismatch')
    for name, relation in aliases.items():
        actual = module.classify_alias(name, stage, before, alias_policy[name], data['kind'], Path('/usr/src'))
        if actual != relation: raise ValueError('alias identity/source changed')
        if relation['canonical'] in aliases or relation['canonical'] in unsplit:
            raise ValueError('alias chain/unsplit canonical forbidden')
        if '/usr/lib/debug' + name + '.debug' in debug:
            raise ValueError('unnecessary alias policy')
    copies, copy_policy = data.get('copies', {}), data.get('copy_policy', {})
    if set(copies) != set(copy_policy) or not set(copies) <= set(pairs) or set(copies) & set(aliases):
        raise ValueError('copied output policy/coverage mismatch')
    if 'copy_policy_path' in data and json.loads(Path(data['copy_policy_path']).read_text()) != copy_policy:
        raise ValueError('external copy policy differs from recorded policy')
    for name, relation in copies.items():
        actual = module.classify_copy(name, stage, before, copy_policy[name], data['kind'], Path('/usr/src'))
        if actual != relation: raise ValueError('copied output source/identity changed')
        if relation['canonical'] in aliases or relation['canonical'] in copies or relation['canonical'] in unsplit:
            raise ValueError('copied output chain forbidden')
        policy = data.get('retain_policy', {}).get(name, {})
        if policy.get('sha256') != before[name]['sha256'] or not policy.get('reason'):
            raise ValueError('copied output retained policy missing')
        if '/usr/lib/debug' + name + '.debug' in debug:
            raise ValueError('unnecessary copied output policy')
    used = set()
    for name, pair in pairs.items():
        binary = stage / name[1:]
        if pair.get('binary') != str(binary) or pair.get('binary_sha256') != before[name]['sha256'] or pair.get('status') != 'passed':
            raise ValueError('pair runtime identity mismatch')
        canonical = aliases.get(name, copies.get(name, {})).get('canonical', name)
        declared = '/usr/lib/debug' + canonical + '.debug'
        if pair.get('declared_debug') != declared or declared not in debug or pair.get('declared_debug_sha256') != before[declared]['sha256']:
            raise ValueError('declared debug identity mismatch')
        linked = Path(pair['debug'])
        if linked.parent != (stage / declared[1:]).parent:
            raise ValueError('debug partner outside expected directory')
        logical = '/' + linked.relative_to(stage).as_posix()
        if logical not in debug or pair.get('debug_sha256') != before[logical]['sha256'] or before[logical]['sha256'] != before[declared]['sha256']:
            raise ValueError('debug identity mismatch')
        used.update((declared, logical))
    if used != debug:
        raise ValueError('debug coverage incomplete')
    if any(module.UNSPLIT_CATALOG.get(n, {}).get('classification') == 'googletest-no-debug-default' for n in unsplit):
        module.verify_gtest_proof(data.get('gtest_proof'), stage)
    for name, row in unsplit.items():
        if name in module.UNSPLIT_CATALOG:
            rule = module.UNSPLIT_CATALOG[name]
            policy = data.get('unsplit_policy', {}).get(name, {})
            if policy.get('sha256') != row.get('sha256') or policy.get('classification') != row.get('classification') or policy.get('reason') != row.get('reason'):
                raise ValueError('extra unsplit policy binding mismatch')
            if rule['classification'] == 'googletest-no-debug-default' and policy.get('build_program') != Path(name).name:
                raise ValueError('extra unsplit configuration policy mismatch')
            if (data['kind'] != 'world' or row.get('classification') != rule['classification']
                    or row.get('sha256') != before[name]['sha256'] or not row.get('reason')
                    or (row.get('elf_class'), row.get('machine'), row.get('elf_type')) != (rule.get('elf_class', 2), rule.get('machine', 62), rule['elf_type'])):
                raise ValueError('extra unsplit payload/type/classification mismatch')
            expected = {str(Path('/usr/src')/n):h for n,h in rule['sources'].items()}
            if row.get('source_sha256') != expected: raise ValueError('extra unsplit source catalog mismatch')
            check_hashes(expected)
            if type(row.get('embedded_debug_observed')) is not bool or (rule['classification'] != 'dtrace-link-input' and row['embedded_debug_observed']):
                raise ValueError('extra unsplit debug observation mismatch')
            if rule['classification'] == 'googletest-no-debug-default' and row.get('build_program') != Path(name).name:
                raise ValueError('googletest configuration mismatch')
            continue
        if row.get('classification') != 'csu-link-input' or row.get('sha256') != before[name]['sha256']:
            raise ValueError('unsplit payload/classification mismatch')
        check_hashes(row.get('source_sha256'))
        expected_sources = {str(Path('/usr/src') / n): h for n, h in module.CSU_SOURCES.items()}
        if row['source_sha256'] != expected_sources: raise ValueError('CSU source catalog mismatch')
        if data['kind'] != 'world' or Path(name).parent.as_posix() not in ('/usr/lib', '/usr/lib32') or Path(name).name not in module.CSU_OBJECTS:
            raise ValueError('CSU classification path/kind mismatch')
    return {str(stage / n[1:]): v['sha256'] for n, v in before.items() if v['type'] == 'file'}


def verify(root, audits, allow_legacy=False, single_root=False):
    root = root.resolve(strict=True)
    checked, records = {}, {}
    kinds = set()
    if not audits: raise ValueError("audit set empty")
    for audit in audits:
        audit = audit.resolve(strict=True)
        if not audit.is_relative_to(root): raise ValueError('audit outside staged root')
        if str(audit) in records: raise ValueError('duplicate canonical audit receipt')
        raw = audit.read_bytes()
        data = json.loads(raw)
        if data.get('status') != 'passed' or data.get('errors') or not data.get('pairs'):
            raise ValueError('nonempty error-free passing ELF audit required')
        version = data.get('format', 1)
        if type(version) is not int or version not in (1, 2): raise ValueError('unsupported audit schema')
        scope = ('single-root-inventory-and-provenance' if single_root else 'full-inventory-and-provenance') if version == 2 else 'legacy-pair-hashes-only'
        if version == 2:
            if data.get('kind') in kinds: raise ValueError('duplicate audit kind')
            kinds.add(data.get('kind'))
            checked.update(check_full(root, data))
        else:
            if not allow_legacy: raise ValueError('legacy audit requires explicit limited-scope opt-in')
            for logical, pair in data['pairs'].items():
                for field in ('binary', 'debug'):
                    path = Path(pair[field]).resolve(strict=True)
                    if not path.is_relative_to(root): raise ValueError('payload outside stage: ' + logical)
                    checked[str(path)] = digest(path)
                    if checked[str(path)] != pair[field + '_sha256']: raise ValueError('payload hash mismatch: ' + logical)
        if audit.read_bytes() != raw: raise ValueError('audit changed during verification')
        records[str(audit)] = {'sha256': hashlib.sha256(raw).hexdigest(), 'pairs': len(data['pairs']), 'scope': scope, 'kind': data.get('kind')}
    if not single_root and not allow_legacy and (kinds != {"world", "kernel"} or len(records) != 2):
        raise ValueError("complete stage requires exactly one world and one kernel audit")
    return records, checked


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage', type=Path, required=True)
    parser.add_argument('--audit', type=Path, action='append', required=True)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--allow-legacy-pairs', action='store_true')
    args = parser.parse_args()
    root, work = args.stage.resolve(), args.work.resolve()
    if not root.is_dir() or work.exists() or not all(p.is_relative_to('/usr/obj') for p in (root, work)):
        parser.error('existing stage and new work under /usr/obj required')
    os.umask(0o077)
    work.mkdir(mode=0o700)
    (work / 'checker.py').write_bytes(Path(__file__).read_bytes())
    inventory_source = Path(__file__).with_name('audit-staged-elf.py')
    (work / 'audit-staged-elf.py').write_bytes(inventory_source.read_bytes())
    result = {'result': 'RUNNING', 'scope': __doc__, 'stage': str(root),
              'checker_sha256': digest(Path(__file__)),
              'inventory_implementation_sha256': digest(inventory_source)}
    try:
        records, checked = verify(root, args.audit, args.allow_legacy_pairs)
        report = work / 'files-sha256.json'
        report.write_text(json.dumps(checked, indent=2) + '\n')
        result.update(result='PASS', audits=records, unique_files=len(checked),
                      full_coverage_verified=len(records) == 2 and {r['kind'] for r in records.values()} == {'world', 'kernel'} and all(r['scope'] == 'full-inventory-and-provenance' for r in records.values()),
                      files_report_sha256=digest(report))
    except Exception as error:
        result.update(result='FAIL', error=type(error).__name__ + ': ' + str(error))
    (work / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))
    return int(result['result'] != 'PASS')


if __name__ == '__main__':
    raise SystemExit(main())
