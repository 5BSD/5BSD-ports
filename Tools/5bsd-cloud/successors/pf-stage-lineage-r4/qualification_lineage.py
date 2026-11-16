#!/usr/bin/env python3.12
"""Explicit post-build qualifier transition; no historical evidence rewriting."""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path
import subprocess
import types

LIMIT = 128 * 1024 * 1024
SCOPE = 'POST_BUILD_STAGE_PREPARE_ONLY'
PAIR_CHECKER = Path('/usr/src/tools/build/bazel/elf-debug-check.py')

def read(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError('regular nonsymlink input required: ' + str(path))
    with path.open('rb') as f: data = f.read(LIMIT + 1)
    if len(data) > LIMIT: raise ValueError('oversized input: ' + str(path))
    return data

def sha(data): return hashlib.sha256(data).hexdigest()
def digest(path):
    path=Path(path)
    if path.is_symlink() or not path.is_file(): raise ValueError('regular nonsymlink input required: '+str(path))
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''): h.update(block)
    return h.hexdigest()
def decoded(path, expected=None):
    data = read(path)
    if expected is not None and sha(data) != expected: raise ValueError('input digest mismatch: ' + str(path))
    return json.loads(data)

def load_pinned(path, expected):
    path = Path(path); data = read(path)
    if sha(data) != expected: raise ValueError('tool digest mismatch: ' + str(path))
    module = types.ModuleType('qualified_predecessor')
    module.__file__ = str(path)
    exec(compile(data, str(path), 'exec'), module.__dict__)
    return module

def pin(inputs, path, expected=None):
    path = str(Path(path).absolute()); value = digest(path)
    if expected is not None and value != expected: raise ValueError('pin differs: ' + path)
    if path in inputs and inputs[path] != value: raise ValueError('input changed while pinning: ' + path)
    inputs[path] = value
    return path

def check_inputs(inputs):
    for path, expected in inputs.items():
        if digest(path) != expected: raise ValueError('transition input drift: ' + path)

def build_proofs(old, snapshot, world, kernel, validator=None):
    validator = validator or old
    if world.resolve() == kernel.resolve(): raise ValueError('distinct build directories required')
    proofs = []
    for path, kind in ((world, 'world'), (kernel, 'kernel')):
        if decoded(path/'result.json').get('result') == 'RECOVERED_WORLD_COMPLETION_NOT_BOOTED':
            import recovered_build
            proofs.append(recovered_build.validate(path,kind,snapshot))
        else: proofs.append(validator.validate_build_receipt(path,kind,snapshot))
    if proofs[0]['frontend_run'] == proofs[1]['frontend_run']: raise ValueError('distinct frontend runs required')
    for name in ('src.conf', 'make.conf', 'src-env.conf'):
        if read(world / name) != read(kernel / name): raise ValueError('world/kernel configuration differs')
    old.assert_stable(snapshot, old.source_state())
    return proofs

def completion_lines(path, kind):
    """Stream large logs; only bounded complete frontend records reach parser."""
    path=Path(path)
    if path.is_symlink() or not path.is_file(): raise ValueError('regular frontend log required')
    prefix=('complete action='+kind+' ').encode()
    matches=[]
    with path.open('rb') as stream:
        while True:
            line=stream.readline(65537)
            if not line: break
            oversized=len(line)>65536
            while line and not line.endswith(b'\n') and len(line)>=65537:
                line=stream.readline(65537)
            if oversized: continue
            if line.startswith(prefix):
                matches.append(line.decode('utf-8'))
                if len(matches)>2: raise ValueError('ambiguous frontend completion records')
    return ''.join(matches)


def create_transition(snapshot_path, predecessor, successor, successor_sha256, world, kernel, validator_path=None, validator_sha256=None):
    snapshot_path, predecessor, successor, world, kernel = map(Path,
        (snapshot_path, predecessor, successor, world, kernel))
    if not isinstance(successor_sha256,str) or re.fullmatch(r'[0-9a-f]{64}',successor_sha256) is None:
        raise ValueError('explicit reviewed successor digest required')
    inputs = {}
    pin(inputs, snapshot_path); snapshot = decoded(snapshot_path, inputs[str(snapshot_path.absolute())])
    if snapshot.get('result') != 'SOURCE_SNAPSHOT': raise ValueError('original source snapshot required')
    pin(inputs, predecessor, snapshot['tool_sha256'])
    pin(inputs, successor, successor_sha256)
    pin(inputs, Path(__file__))
    pin(inputs, successor.with_name('stage-matching-build.py'))
    # Pin immutable evidence BEFORE invoking its validators, then check again.
    for directory in (world, kernel):
        for name in ('result.json','exit-status','frontend.log','src.conf','make.conf','src-env.conf'):
            pin(inputs, directory / name)
    old = load_pinned(predecessor, snapshot['tool_sha256'])
    validator = old
    if validator_path is not None:
        pin(inputs,validator_path,validator_sha256)
        pin(inputs,Path(__file__).with_name('recovered_build.py'))
        validator=load_pinned(validator_path,validator_sha256)
    elif any(decoded(p/'result.json').get('result')=='RECOVERED_WORLD_COMPLETION_NOT_BOOTED' for p in (world,kernel)):
        raise ValueError('explicit amended validator required for recovery')
    proofs = build_proofs(old, snapshot, world, kernel,validator)
    for directory, proof in zip((world,kernel),proofs):
        for path, expected in proof['inputs_sha256'].items(): pin(inputs, path, expected)
        pin(inputs, Path(proof['frontend_run']) / 'status', proof['frontend_status_sha256'])
        # Original completion parser selects the exact step file, never guessed.
        run, step = validator.frontend_completion(completion_lines(directory / 'frontend.log', proof['kind']), proof['kind'])
        pin(inputs, step, proof['frontend_step_sha256'])
    result = {'format':1,'result':'QUALIFIER_TRANSITION_VALIDATED','scope':SCOPE,
        'snapshot_path':str(snapshot_path.absolute()),'source_snapshot':snapshot,
        'predecessor':str(predecessor.absolute()),'successor':str(successor.absolute()),
        'adapter':str(Path(__file__).absolute()),'world':str(world.absolute()),'kernel':str(kernel.absolute()),
        'inputs_sha256':inputs}
    if validator_path is not None:
        result['completion_validator']={'path':str(Path(validator_path).absolute()),'sha256':validator_sha256}
    check_inputs(inputs)
    build_proofs(old, snapshot, world, kernel,validator)
    check_inputs(inputs)
    return result

def validate_transition(path, expected, snapshot, successor, world, kernel):
    path=Path(path); data=read(path)
    if sha(data)!=expected: raise ValueError('transition receipt digest mismatch')
    value=json.loads(data)
    if value.get('format')!=1 or value.get('result')!='QUALIFIER_TRANSITION_VALIDATED' or value.get('scope')!=SCOPE:
        raise ValueError('unsupported transition')
    if value.get('source_snapshot')!=snapshot: raise ValueError('original snapshot changed')
    for key, supplied in [('successor',successor),('world',world),('kernel',kernel),('adapter',Path(__file__))]:
        if value.get(key)!=str(Path(supplied).absolute()): raise ValueError('transition '+key+' mismatch')
    inputs=value['inputs_sha256']
    required=[value[k] for k in ('snapshot_path','predecessor','successor','adapter')]
    required += [str(Path(successor).with_name('stage-matching-build.py').absolute())]
    required += [str(Path(value[k])/n) for k in ('world','kernel') for n in ('result.json','exit-status','frontend.log','src.conf','make.conf','src-env.conf')]
    if any(p not in inputs for p in required): raise ValueError('incomplete transition pins')
    if inputs[value['predecessor']]!=snapshot.get('tool_sha256'): raise ValueError('predecessor not bound to original snapshot')
    check_inputs(inputs)
    if decoded(value['snapshot_path'],inputs[value['snapshot_path']])!=snapshot: raise ValueError('original snapshot bytes differ')
    old=load_pinned(value['predecessor'],snapshot['tool_sha256'])
    validator=old
    if 'completion_validator' in value:
        amended=value['completion_validator']
        if inputs.get(amended['path'])!=amended['sha256'] or str(Path(__file__).with_name('recovered_build.py').absolute()) not in inputs:raise ValueError('amended validator provenance missing')
        validator=load_pinned(amended['path'],amended['sha256'])
    elif any(decoded(Path(p)/'result.json').get('result')=='RECOVERED_WORLD_COMPLETION_NOT_BOOTED' for p in (world,kernel)):
        raise ValueError('explicit amended validator required for recovery')
    build_proofs(old,snapshot,Path(world),Path(kernel),validator)
    check_inputs(inputs)
    return value

def prepare_from_transition(transition, transition_sha256, stage_receipt, base, image,
        candidate, kernel_version, hostuuid, prerequisites, elf_checker, elf_checker_sha256,
        inventory_sha256, pair_checker, pair_checker_sha256, elf_work, tier='core', requested_features=None):
    value=decoded(transition,transition_sha256)
    snapshot=value['source_snapshot']
    validate_transition(transition,transition_sha256,snapshot,value['successor'],value['world'],value['kernel'])
    stage_bytes=read(stage_receipt);stage=json.loads(stage_bytes)
    lineage={'path':str(Path(transition).absolute()),'sha256':transition_sha256}
    if stage.get('qualification_lineage')!=lineage: raise ValueError('stage is not bound to transition')
    check_inputs(stage['inputs_sha256'])
    if stage['inputs_sha256'].get(lineage['path'])!=transition_sha256: raise ValueError('stage lacks transition pin')
    stage_result=Path(stage['stage_result_path'])
    if digest(stage_result)!=stage['stage_result_sha256']: raise ValueError('staged result drift')
    root=stage_result.parent.resolve()
    inventory=Path(elf_checker).with_name('audit-staged-elf.py')
    audits=[root/'world-debug-audit.json',root/'kernel-debug-audit.json']
    gate_inputs={}
    pin(gate_inputs,elf_checker,elf_checker_sha256);pin(gate_inputs,inventory,inventory_sha256)
    pin(gate_inputs,stage_result,stage['stage_result_sha256'])
    if Path(pair_checker).absolute()!=PAIR_CHECKER: raise ValueError('maintained pair checker required')
    pin(gate_inputs,pair_checker,pair_checker_sha256)
    for kind,audit in zip(('world','kernel'),audits):
        pin(gate_inputs,audit)
        record=decoded(audit,gate_inputs[str(audit)])
        if record.get('format')!=2 or record.get('kind')!=kind:
            raise ValueError('exact format2 world/kernel audit kinds required')
        if (record.get('checker_path')!=str(PAIR_CHECKER) or record.get('checker_sha256')!=pair_checker_sha256 or
            record.get('inputs_sha256',{}).get(str(PAIR_CHECKER))!=pair_checker_sha256):
            raise ValueError('reviewed pair checker provenance missing')
    command=['python3.12','-B',str(elf_checker),'--stage',str(root),
             *[arg for audit in audits for arg in ('--audit',str(audit))], '--work',str(elf_work)]
    checked=subprocess.run(command,check=True,capture_output=True,text=True)
    gate=decoded(Path(elf_work)/'result.json')
    if (gate.get('result')!='PASS' or gate.get('full_coverage_verified') is not True or
        gate.get('stage')!=str(root) or gate.get('checker_sha256')!=elf_checker_sha256 or
        gate.get('inventory_implementation_sha256')!=inventory_sha256):
        raise ValueError('full-inventory ELF result required')
    if set(gate.get('audits',{}))!=set(map(str,audits)):
        raise ValueError('both world and kernel audit coverage required')
    for audit in audits:
        item=gate['audits'][str(audit)]
        if item.get('scope')!='full-inventory-and-provenance' or item.get('sha256')!=gate_inputs[str(audit)]:
            raise ValueError('ELF audit coverage mismatch')
    pin(gate_inputs,Path(elf_work)/'files-sha256.json',gate['files_report_sha256'])
    pin(gate_inputs,Path(elf_work)/'result.json')
    check_inputs(gate_inputs)
    old=load_pinned(value['predecessor'],snapshot['tool_sha256'])
    result=old.prepare(snapshot,Path(base),Path(image),Path(candidate),Path(kernel_version),hostuuid,
                       Path(stage_receipt),tier,Path(prerequisites),requested_features)
    validate_transition(transition,transition_sha256,snapshot,value['successor'],value['world'],value['kernel'])
    check_inputs(gate_inputs)
    if read(stage_receipt)!=stage_bytes: raise ValueError('prepare stage evidence drift')
    result['qualification_lineage']=lineage
    result['lineage_stage_receipt_sha256']=sha(stage_bytes)
    result['lineage_stage_receipt_path']=str(Path(stage_receipt).absolute())
    result['elf_full_inventory_gate']={'command':command,'inputs_sha256':gate_inputs,
        'checker':str(Path(elf_checker).absolute()),'inventory':str(inventory.absolute()),
        'stage_root':str(root),'result_path':str((Path(elf_work)/'result.json').absolute()),
        'files_path':str((Path(elf_work)/'files-sha256.json').absolute()),
        'audits':list(map(str,audits)),
        'stdout':checked.stdout,'stderr':checked.stderr,
        'scope':'Full original-stage ELF inventory; assembled base payload remains bound by predecessor prepare gates'}
    return result


def recheck_additive(manifest):
    lineage=manifest['qualification_lineage']
    value=decoded(lineage['path'],lineage['sha256'])
    snapshot=manifest['source_snapshot']
    validate_transition(lineage['path'],lineage['sha256'],snapshot,value['successor'],value['world'],value['kernel'])
    stage_path=Path(manifest['lineage_stage_receipt_path'])
    stage=decoded(stage_path,manifest['lineage_stage_receipt_sha256'])
    if stage.get('qualification_lineage')!=lineage: raise ValueError('stage transition changed')
    check_inputs(stage['inputs_sha256'])
    if stage['inputs_sha256'].get(lineage['path'])!=lineage['sha256']: raise ValueError('stage transition pin missing')
    stage_result=Path(stage['stage_result_path'])
    if digest(stage_result)!=stage['stage_result_sha256']: raise ValueError('stage result changed')
    root=stage_result.parent.resolve()
    gate=manifest['elf_full_inventory_gate'];pins=gate['inputs_sha256']
    checker=Path(gate['checker']);inventory=checker.with_name('audit-staged-elf.py')
    audits=[root/'world-debug-audit.json',root/'kernel-debug-audit.json']
    result_path=Path(gate['result_path']);files=result_path.with_name('files-sha256.json')
    if (gate['stage_root']!=str(root) or gate['inventory']!=str(inventory) or
        gate['files_path']!=str(files) or gate['audits']!=list(map(str,audits))):
        raise ValueError('ELF gate binding mismatch')
    expected_command=['python3.12','-B',str(checker),'--stage',str(root),
        *[arg for audit in audits for arg in ('--audit',str(audit))],'--work',str(result_path.parent)]
    if gate['command']!=expected_command: raise ValueError('unexpected ELF gate command')
    required=[checker,inventory,PAIR_CHECKER,stage_result,*audits,result_path,files]
    if any(str(p) not in pins for p in required): raise ValueError('incomplete ELF gate pins')
    check_inputs(pins)
    receipt=decoded(result_path,pins[str(result_path)])
    if (receipt.get('result')!='PASS' or receipt.get('full_coverage_verified') is not True or
        receipt.get('stage')!=str(root) or receipt.get('checker_sha256')!=pins[str(checker)] or
        receipt.get('inventory_implementation_sha256')!=pins[str(inventory)] or
        receipt.get('files_report_sha256')!=pins[str(files)]): raise ValueError('ELF receipt mismatch')
    # Execute only the already-pinned verifier; no shell/recorded arbitrary argv.
    consumer=load_pinned(checker,pins[str(checker)])
    records,current_files=consumer.verify(root,audits)
    if records!=receipt.get('audits') or current_files!=decoded(files,pins[str(files)]):
        raise ValueError('ELF current inventory/receipt mismatch')
    for kind,audit in zip(('world','kernel'),audits):
        data=decoded(audit,pins[str(audit)])
        if (data.get('format')!=2 or data.get('kind')!=kind or
            data.get('checker_path')!=str(PAIR_CHECKER) or data.get('checker_sha256')!=pins[str(PAIR_CHECKER)] or
            data.get('inputs_sha256',{}).get(str(PAIR_CHECKER))!=pins[str(PAIR_CHECKER)]):
            raise ValueError('audit provenance/kind changed')
    check_inputs(pins)
    return value


def verify_from_transition(manifest_path, manifest_sha256, evidence):
    raw=read(manifest_path)
    if sha(raw)!=manifest_sha256: raise ValueError('external manifest digest mismatch')
    manifest=json.loads(raw)
    expected=manifest.pop('manifest_sha256')
    if sha(json.dumps(manifest,sort_keys=True).encode())!=expected: raise ValueError('manifest changed')
    manifest['manifest_sha256']=expected
    if manifest.get('result')!='PREPARED_NOT_RUN': raise ValueError('prepared manifest required')
    value=recheck_additive(manifest)
    old=load_pinned(value['predecessor'],manifest['source_snapshot']['tool_sha256'])
    # Same gates and unchanged runtime validate used by predecessor CLI verify.
    old.assert_stable(manifest['source_snapshot'],old.source_state())
    if digest(Path(manifest['image_work'])/'run-command.json')!=manifest['launch_receipt_sha256']:
        raise ValueError('launch receipt changed')
    result=old.validate(manifest,Path(evidence))
    recheck_additive(manifest)
    old.assert_stable(manifest['source_snapshot'],old.source_state())
    if read(manifest_path)!=raw: raise ValueError('manifest drift during verify')
    result['qualification_lineage_verified']=manifest['qualification_lineage']
    result['elf_full_inventory_reverified']=True
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=['transition','stage','prepare','verify'])
    parser.add_argument('--work',type=Path,required=True)
    for key in ('snapshot','predecessor','successor','world','kernel','transition','stage-work',
                'stage-receipt','base','image','candidate','kernel-version','prerequisites',
                'elf-checker','pair-checker','elf-work','manifest','evidence','validator'):
        parser.add_argument('--'+key,type=Path)
    for key in ('successor-sha256','transition-sha256','elf-checker-sha256','inventory-sha256','pair-checker-sha256','hostuuid','manifest-sha256','validator-sha256'):
        parser.add_argument('--'+key)
    parser.add_argument('--tier',choices=['core','upstream-trans'],default='core')
    parser.add_argument('--feature',action='append',default=[])
    args=parser.parse_args()
    work=args.work.resolve()
    if not work.is_relative_to('/usr/obj') or work.exists(): parser.error('new evidence work under /usr/obj required')
    # All executable evidence inputs in the production CLI remain in /usr/obj.
    for key in ('snapshot','predecessor','successor','world','kernel','transition','stage-work',
                'stage-receipt','base','image','candidate','kernel-version','prerequisites','elf-checker','pair-checker','elf-work','manifest','evidence','validator'):
        path=getattr(args,key.replace('-','_'))
        if path is not None and not path.resolve().is_relative_to('/usr/obj') and not (key=='pair-checker' and path.absolute()==PAIR_CHECKER):
            parser.error('input outside approved roots: '+key)
    os.umask(0o077);work.mkdir(mode=0o700)
    result={'result':'FAIL','mode':args.mode}
    try:
        if args.mode=='verify':
            result=verify_from_transition(args.manifest,args.manifest_sha256,args.evidence)
        elif args.mode=='transition':
            result=create_transition(args.snapshot,args.predecessor,args.successor,args.successor_sha256,args.world,args.kernel,args.validator,args.validator_sha256)
        else:
            value=decoded(args.transition,args.transition_sha256)
            validate_transition(args.transition,args.transition_sha256,value['source_snapshot'],value['successor'],value['world'],value['kernel'])
            if args.mode=='stage':
                successor=load_pinned(value['successor'],value['inputs_sha256'][value['successor']])
                result=successor.stage_record(value['source_snapshot'],work,Path(value['world']),Path(value['kernel']),
                    args.stage_work,args.transition,args.transition_sha256)
            else:
                result=prepare_from_transition(args.transition,args.transition_sha256,args.stage_receipt,args.base,
                    args.image,args.candidate,args.kernel_version,args.hostuuid,args.prerequisites,
                    args.elf_checker,args.elf_checker_sha256,args.inventory_sha256,args.pair_checker,args.pair_checker_sha256,args.elf_work,args.tier,args.feature)
                result['manifest_sha256']=sha(json.dumps(result,sort_keys=True).encode())
                old=load_pinned(value['predecessor'],value['source_snapshot']['tool_sha256'])
                script=work/'guest-run.sh';script.write_text(old.guest_script(result));script.chmod(0o500)
    except Exception as error:
        result={'result':'FAIL','mode':args.mode,'error':type(error).__name__+': '+str(error)}
    (work/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2));return int(result['result']=='FAIL')

if __name__=='__main__': raise SystemExit(main())
