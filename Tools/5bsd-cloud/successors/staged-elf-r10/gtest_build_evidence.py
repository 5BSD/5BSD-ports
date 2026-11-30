"""Trusted-local compiler-log evidence; never a replacement for stage lineage."""
import hashlib
import json
from pathlib import Path
import shlex

MAX_LOG = 128 * 1024 * 1024

def digest(data):
    return hashlib.sha256(data).hexdigest()

def pinned(path, expected, maximum=MAX_LOG):
    path = Path(path)
    with path.open('rb') as f:
        raw = f.read(maximum + 1)
    if len(raw) > maximum or digest(raw) != expected:
        raise ValueError('evidence size/hash mismatch: ' + str(path))
    return raw

def command_record(command, programs):
    args = shlex.split(command)
    if not args or args[0] != 'c++' or args.count('-o') != 1:
        raise ValueError('not a complete compiler command')
    if any('@' in a or '\n' in a or a in (';', '&&', '|') for a in args):
        raise ValueError('indirect compiler arguments unsupported')
    output = args[args.index('-o') + 1]
    debug = [a for a in args if a.startswith('-g')]
    if debug != ['-g0']:
        raise ValueError('effective debug flags are not exact -g0')
    if '-c' in args:
        if args.count('-c') != 1 or not output.endswith(('.pieo', '.o')):
            raise ValueError('compile output mismatch')
        source = args[args.index('-c') + 1]
        if not source.startswith('/usr/src/contrib/googletest/') or not source.endswith('.cc'):
            raise ValueError('compile source outside googletest')
        matches = [p for p in programs if '-MF.depend.' + p + '.' + output in args]
        if len(matches) != 1 or '-MT' + output not in args:
            raise ValueError('ambiguous dependency/object identity')
        return matches[0], 'compile', {'object': output, 'source': source, 'command': command}
    if output not in programs:
        raise ValueError('link target outside catalog')
    objects = [a for a in args if a.endswith(('.pieo', '.o'))]
    if not objects or len(set(objects)) != len(objects) or any('/' in x for x in objects):
        raise ValueError('link object set unsupported')
    return output, 'link', {'objects': objects, 'command': command}

def collect(log_path, log_sha256, programs, review=None):
    raw = pinned(log_path, log_sha256)
    lines = raw.splitlines(keepends=True)
    commands = []
    consumed = set()
    if review is not None:
        if review.get('log_sha256') != log_sha256 or review.get('log') != str(log_path):
            raise ValueError('review belongs to different log')
        for entry in review['entries']:
            first, last, cut = entry['first'], entry['last'], entry['prefix_bytes']
            if (type(first) is not int or type(last) is not int or type(cut) is not int
                    or not 1 <= first < last <= len(lines) or last - first > 64
                    or set(range(first, last + 1)) & consumed):
                raise ValueError('ambiguous fragment coordinates')
            span = b''.join(lines[first-1:last])
            head, tail = lines[first-1], lines[last-1]
            if (digest(span) != entry['raw_sha256'] or cut != head.find(b'--- all_subdir_')
                    or not head.startswith(b'c++ ') or not tail.endswith(b'\n')):
                raise ValueError('fragment raw span mismatch')
            joined = head[:cut] + tail[:-1]
            if digest(joined) != entry['command_sha256'] or joined.decode() != entry['command']:
                raise ValueError('fragment command mismatch/omitted bytes')
            p, kind, row = command_record(joined.decode(), programs)
            if p != entry['program']:
                raise ValueError('fragment program mismatch')
            row.update(first=first, last=last, raw_span=span.decode(), raw_sha256=digest(span), reconstructed=True)
            commands.append((p, kind, row))
            consumed.update((first, last))
    for n, line in enumerate(lines, 1):
        if n in consumed or not line.startswith(b'c++ ') or b'--- ' in line:
            continue
        # Select only commands naming an exact catalog output/dependency before parsing.
        text = line.decode().rstrip('\n')
        if not any(' -o '+p+' ' in text or text.endswith(' -o '+p)
                   or '-MF.depend.'+p+'.' in text for p in programs):
            continue
        p, kind, row = command_record(text, programs)
        row.update(first=n, last=n, raw_span=line.decode(), raw_sha256=digest(line), reconstructed=False)
        commands.append((p, kind, row))
    result = {p: {'compile': [], 'link': []} for p in programs}
    for p, kind, row in commands:
        result[p][kind].append(row)
    for p, rows in result.items():
        objects = [r['object'] for r in rows['compile']]
        if len(rows['link']) != 1 or len(set(objects)) != len(objects) or set(objects) != set(rows['link'][0]['objects']):
            raise ValueError('missing/duplicate compile/link coverage: '+p)
    return result

def build_evidence(world_path, world_sha256, review_path, review_sha256, programs):
    """Collect reviewed completed-world commands; this does not authorize a stage."""
    world_path = Path(world_path).resolve(strict=True)
    world = json.loads(pinned(world_path, world_sha256, 4*1024*1024))
    if world.get('result') != 'RECOVERED_WORLD_COMPLETION_NOT_BOOTED' or world.get('kind') != 'world' or world.get('source_stable') is not True:
        raise ValueError('completed recovered world required')
    original = Path(world['original_build'])
    log = original / 'frontend.log'
    inputs = world['inputs_sha256']
    if inputs.get(str(log)) != world['frontend_log_sha256']:
        raise ValueError('world log binding missing')
    configs = {}
    for name in ('src.conf', 'make.conf', 'src-env.conf'):
        path = original/name
        pinned(path, inputs[str(path)], 1024*1024)
        configs[str(path)] = inputs[str(path)]
    review = json.loads(pinned(review_path, review_sha256, 1024*1024))
    rows = collect(log, world['frontend_log_sha256'], programs, review)
    sources = {}
    for row in rows.values():
        for command in row['compile']:
            path = Path(command['source'])
            sources[str(path)] = digest(path.read_bytes())
    return {'format': 1, 'scope': 'trusted-local completed compiler log; stage binding required',
            'world_path': str(world_path), 'world_sha256': world_sha256,
            'review_path': str(Path(review_path).resolve(strict=True)), 'review_sha256': review_sha256,
            'log_path': str(log), 'log_sha256': world['frontend_log_sha256'],
            'configs_sha256': configs, 'sources_sha256': sources, 'programs': rows}

def verify_evidence(evidence, stage_path, stage_sha256, root, programs):
    expected = build_evidence(evidence['world_path'], evidence['world_sha256'], evidence['review_path'], evidence['review_sha256'], programs)
    if evidence != expected:
        raise ValueError('compiler evidence differs from pinned actual inputs')
    stage = json.loads(pinned(stage_path, stage_sha256, 4*1024*1024))
    if stage.get('result') != 'STAGE_WRAPPER_PASS' or stage.get('inputs_sha256', {}).get(evidence['world_path']) != evidence['world_sha256']:
        raise ValueError('world not bound by successful stage wrapper')
    raw = json.loads(pinned(stage['stage_result_path'], stage['stage_result_sha256'], 4*1024*1024))
    if (raw.get('result') != 'STAGED_NOT_AUDITED'
            or raw.get('world_build') != str(Path(evidence['world_path']).parent)
            or raw.get('world_root') != str(Path(root).resolve(strict=True))):
        raise ValueError('raw stage world/root mismatch')
    return evidence

def verify_reused_evidence(proof, root, programs, program_paths=None):
    """Verify unchanged GoogleTest payload reuse from a previously audited stage.

    The new stage must bind its own successful world receipt and contain the
    exact same GoogleTest binaries as the previously compiler-audited stage.
    The compiler evidence is re-derived from its original log and its source
    hashes must still match the current source tree.
    """
    required = {'mode', 'prior_proof_path', 'prior_proof_sha256',
                'stage_path', 'stage_sha256', 'stage_root'}
    if not isinstance(proof, dict) or set(proof) != required or proof['mode'] != 'reuse-identical-tested-payload':
        raise ValueError('invalid reused compiler-evidence proof')
    root = Path(root).resolve(strict=True)
    if Path(proof['stage_root']).resolve(strict=True) != root:
        raise ValueError('current stage root mismatch')
    prior_proof = json.loads(pinned(proof['prior_proof_path'], proof['prior_proof_sha256'], 1024*1024))
    prior_evidence = json.loads(pinned(prior_proof['path'], prior_proof['sha256'], 4*1024*1024))
    prior_stage = json.loads(pinned(prior_proof['stage_path'], prior_proof['stage_sha256'], 4*1024*1024))
    if prior_stage.get('result') != 'STAGE_WRAPPER_PASS':
        raise ValueError('prior stage wrapper is not a pass')
    prior_raw = json.loads(pinned(prior_stage['stage_result_path'], prior_stage['stage_result_sha256'], 4*1024*1024))
    prior_root = Path(prior_raw['world_root']).resolve(strict=True)
    verify_evidence(prior_evidence, prior_proof['stage_path'], prior_proof['stage_sha256'], prior_root, programs)

    stage = json.loads(pinned(proof['stage_path'], proof['stage_sha256'], 4*1024*1024))
    if stage.get('result') != 'STAGE_WRAPPER_PASS':
        raise ValueError('current stage wrapper is not a pass')
    raw = json.loads(pinned(stage['stage_result_path'], stage['stage_result_sha256'], 4*1024*1024))
    if raw.get('result') != 'STAGED_NOT_AUDITED' or raw.get('world_root') != str(root):
        raise ValueError('current raw stage/root mismatch')
    world_path = Path(raw['world_build']) / 'result.json'
    world_sha = stage.get('inputs_sha256', {}).get(str(world_path))
    if not world_sha:
        raise ValueError('current stage does not bind its world receipt')
    world = json.loads(pinned(world_path, world_sha, 4*1024*1024))
    if world.get('result') != 'BUILD_PASS_NOT_BOOTED' or world.get('kind') != 'world' or world.get('source_stable') is not True:
        raise ValueError('current stage world receipt is not a stable build pass')
    sources = prior_evidence.get('sources_sha256', {})
    if not sources or any(digest(Path(path).read_bytes()) != value for path, value in sources.items()):
        raise ValueError('GoogleTest source changed since compiler evidence')
    prior_programs = prior_evidence.get('programs', {})
    if set(prior_programs) != set(programs):
        raise ValueError('prior compiler evidence program set mismatch')
    program_paths = program_paths or {name: '/usr/tests/' + name for name in programs}
    if set(program_paths) != set(programs):
        raise ValueError('GoogleTest staged path catalog mismatch')
    output_hashes = {}
    for program in programs:
        staged_path = program_paths[program].removeprefix('/')
        prior = prior_root / staged_path
        current = root / staged_path
        if not prior.is_file() or not current.is_file():
            raise ValueError('GoogleTest executable missing from one of the bound stages: ' + program)
        prior_hash, current_hash = digest(prior.read_bytes()), digest(current.read_bytes())
        if prior_hash != current_hash:
            raise ValueError('GoogleTest executable differs from previously audited payload: ' + program)
        output_hashes[program] = current_hash
    return {'mode': proof['mode'], 'prior_proof_sha256': proof['prior_proof_sha256'],
            'stage_sha256': proof['stage_sha256'], 'world_receipt_sha256': world_sha,
            'programs_sha256': output_hashes}

def main():
    import argparse
    import importlib.util
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--world',type=Path,required=True)
    parser.add_argument('--world-sha256',required=True)
    parser.add_argument('--review',type=Path,required=True)
    parser.add_argument('--review-sha256',required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.output.exists():parser.error('fresh output required')
    source=Path(__file__).with_name('audit-staged-elf.py')
    spec=importlib.util.spec_from_file_location('catalog',source);catalog=importlib.util.module_from_spec(spec);spec.loader.exec_module(catalog)
    programs=[Path(n).name for n,r in catalog.UNSPLIT_CATALOG.items() if r['classification']=='googletest-no-debug-default']
    result=build_evidence(args.world,args.world_sha256,args.review,args.review_sha256,programs)
    with args.output.open('x') as f:json.dump(result,f,indent=2);f.write('\n')
    print('Collected compiler evidence for',len(result['programs']),'programs; not a staged payload acceptance')
if __name__=='__main__':main()
