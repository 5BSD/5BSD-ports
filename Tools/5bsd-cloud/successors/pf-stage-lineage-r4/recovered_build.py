"""Explicit trusted-local world completion recovery; never rewrites failed receipt."""
import json
import os
from pathlib import Path
import re
import shutil
import qualification_lineage as l

KIND='RECOVERED_WORLD_COMPLETION_NOT_BOOTED'
FRONTEND=Path('/usr/obj/usr/src/amd64.amd64/usr.sbin/bsd-build/build-bsd')
# Exact helper identities used by the already-reviewed recovery-r2 proof.
# The current successor re-evaluates the same proof fields, while retaining
# and rechecking these original helper pins in the transition chain.
LEGACY_HELPERS={
 '/usr/obj/5BSD-kubernetes-upstream/pf-k1-qualification-r2/recovery-r2/recovered_build.py': '555742dda99e29baa655fb0a8d17383f8d9d509e0e13f42bf237445bf3a8c88e',
 '/usr/obj/5BSD-kubernetes-upstream/pf-k1-qualification-r2/recovery-r2/qualification_lineage.py': '8469dde7ba3d6ab3311d00cecaf119865e864fa72c2b2581eca7feef4ead2513',
}


def evaluate(original, snapshot_path, validator_path, validator_sha, policy_path, policy_sha):
    original=Path(original);snapshot_path=Path(snapshot_path)
    policy=l.decoded(policy_path,policy_sha)
    if policy.get('format')!=1 or policy.get('scope')!='TRUSTED_LOCAL_FRONTEND_SELF_REBUILD':raise ValueError('explicit reviewed self-rebuild policy required')
    pins={};l.pin(pins,Path(__file__));l.pin(pins,Path(l.__file__));l.pin(pins,policy_path,policy_sha);l.pin(pins,validator_path,validator_sha);l.pin(pins,snapshot_path)
    if (policy.get('snapshot_path') != str(snapshot_path.absolute()) or
            policy.get('snapshot_sha256') != l.digest(snapshot_path) or
            policy.get('original_build') != str(original.absolute()) or
            policy.get('attempt_sha256') != l.digest(original/'build-attempt.json')):
        raise ValueError('reviewed original snapshot/build/attempt identity mismatch')
    snapshot=l.decoded(snapshot_path,policy['snapshot_sha256'])
    if snapshot.get('result') != 'SOURCE_SNAPSHOT': raise ValueError('original source snapshot required')
    validator=l.load_pinned(validator_path,validator_sha)
    validator.assert_stable(snapshot,validator.source_state())
    for name in ('result.json','build-attempt.json','exit-status','frontend-plan.jsonl','frontend.log','source-head','source.diff','local_delivery_test.sh','src.conf','make.conf','src-env.conf'):
        l.pin(pins,original/name)
    failure=l.decoded(original/'result.json');attempt=l.decoded(original/'build-attempt.json')
    if failure!={'result':'FAIL','mode':'build-record','error':'ValueError: missing or ambiguous frontend completion record'}:raise ValueError('not exact parser-only terminal failure')
    if attempt.get('result')!='NOT_COMPLETED' or (original/'exit-status').read_text().strip()!='0':raise ValueError('completed frontend exit0 required')
    if (original/'source-head').read_text().strip()!=snapshot['source']['head'] or l.digest(original/'source.diff')!=snapshot['source']['diff_sha256']:raise ValueError('original source recording mismatch')
    if (original/'local_delivery_test.sh').read_bytes()!=Path('/usr/src/tests/sys/netpfil/pf/openbsd/local_delivery_test.sh').read_bytes():raise ValueError('original local test mismatch')
    jobs=attempt['jobs']
    if jobs!=os.cpu_count():raise ValueError('all logical CPUs required')
    command=[str(FRONTEND),'world','--jobs','auto','--kernel','GENERIC','--build-profile','development','--signing','unsigned','--src-conf',str(original/'src.conf'),'--make-conf',str(original/'make.conf'),'--src-env-conf',str(original/'src-env.conf')]
    if attempt['command']!=command or attempt['plan_command']!=[command[0],'plan',*command[1:],'--format','json']:raise ValueError('original command mismatch')
    records=[json.loads(line) for line in (original/'frontend-plan.jsonl').read_text().splitlines()]
    # This recovery path validates a preserved legacy attempt whose frontend
    # predates source-provenance plan steps. Keep its one-step schema explicit;
    # new build records use validator.check_plan's provenance-aware schema.
    steps=[r for r in records if r.get('record')=='step']
    requests=[r for r in records if r.get('record')=='request']
    if (len(requests)!=1 or requests[0].get('action')!='world' or
        requests[0].get('jobs')!=jobs or requests[0].get('kernel')!='GENERIC' or
        requests[0].get('target')!='amd64' or requests[0].get('target_arch')!='amd64' or
        requests[0].get('build_profile')!='development' or requests[0].get('signing')!='unsigned' or
        len(steps)!=1 or steps[0].get('name')!='buildworld'):
        raise ValueError('legacy frontend plan mismatch')
    argv=steps[0]['argv']
    if ('MAKEOBJDIRPREFIX=/usr/obj' not in argv or '-C' not in argv or
        argv[argv.index('-C')+1]!='/usr/src' or 'TARGET=amd64' not in argv or
        'TARGET_ARCH=amd64' not in argv or argv.count('-j')!=1 or
        argv[argv.index('-j')+1]!=str(jobs) or argv[-1]!='buildworld'):
        raise ValueError('legacy frontend build plan mismatch')
    for variable,name in [('SRCCONF','src.conf'),('__MAKE_CONF','make.conf'),('SRC_ENV_CONF','src-env.conf')]:
        if variable+'='+str(original/name) not in argv:raise ValueError('plan config mismatch')
    inputs=attempt['inputs_sha256'];receipt_path=Path(policy['frontend_receipt'])
    required={str(FRONTEND),str(receipt_path),str(policy['predecessor']),*[str(original/n) for n in ('src.conf','make.conf','src-env.conf')]}
    if set(inputs)!=required or inputs[str(policy['predecessor'])]!=snapshot['tool_sha256']:raise ValueError('original input set mismatch')
    if policy.get('frontend')!=str(FRONTEND) or inputs[str(FRONTEND)]!=policy.get('before_sha256') or l.digest(FRONTEND)!=policy.get('after_sha256') or policy['before_sha256']==policy['after_sha256']:raise ValueError('reviewed exact frontend replacement mismatch')
    for path,expected in inputs.items():
        if path!=str(FRONTEND):l.pin(pins,path,expected)
    l.pin(pins,FRONTEND,policy['after_sha256'])
    receipt=l.decoded(receipt_path,inputs[str(receipt_path)])
    if receipt.get('result')!='BUILT_NOT_INSTALLED' or receipt.get('exit_code')!=0 or receipt.get('logical_cpus')!=jobs or receipt.get('binary_path')!=str(FRONTEND) or receipt.get('binary_sha256')!=policy['before_sha256']:raise ValueError('original frontend receipt mismatch')
    source=Path('/usr/src/usr.sbin/bsd-build')
    current={str(p):l.digest(p) for p in source.rglob('*') if p.is_file() and not p.is_symlink()}
    if receipt.get('source_inputs')!=current:raise ValueError('frontend source lineage drift')
    expected_commands=[['nice','-n','20','make','-C',str(source),'-j',str(jobs),target] for target in ('obj','all')]
    if receipt.get('commands')!=expected_commands or set(receipt.get('logs',{}))!={'obj.log','all.log'}:raise ValueError('original frontend build commands/logs incomplete')
    for name,expected in receipt['logs'].items():l.pin(pins,receipt_path.parent/name,expected)
    for path,expected in current.items():l.pin(pins,path,expected)
    run,step=validator.frontend_completion(l.completion_lines(original/'frontend.log','world'),'world')
    l.pin(pins,run/'status');l.pin(pins,step)
    # Exact reviewed complete log identity, and concrete selected command lines.
    if l.digest(step)!=policy.get('step_sha256'):raise ValueError('reviewed world step log mismatch')
    wanted=policy.get('output_lines',{})
    if set(wanted)!={'compile','link','debug','strip'}:raise ValueError('all self-rebuild command roles required')
    selected={}
    with step.open() as stream:
        for number,line in enumerate(stream,1):
            for role,record in wanted.items():
                if number==record['line']:
                    if l.sha(line.encode())!=record['sha256']:raise ValueError('self-rebuild line differs')
                    selected[role]=line.rstrip('\n')
    if set(selected)!=set(wanted):raise ValueError('self-rebuild evidence missing')
    if (' -c /usr/src/usr.sbin/bsd-build/build-bsd.c -o build-bsd.pieo' not in selected['compile'] or
        ' -o build-bsd.full build-bsd.pieo ' not in selected['link'] or
        selected['debug']!='objcopy --only-keep-debug build-bsd.full build-bsd.debug' or
        re.fullmatch(r'objcopy --strip-debug --add-gnu-debuglink=build-bsd.debug +build-bsd.full build-bsd',selected['strip']) is None):raise ValueError('self-rebuild command semantics mismatch')
    outputs=policy.get('outputs_sha256',{})
    if set(outputs)!={str(FRONTEND),str(FRONTEND)+'.full',str(FRONTEND)+'.debug',str(FRONTEND)+'.pieo'}:raise ValueError('exact frontend outputs required')
    for path,expected in outputs.items():l.pin(pins,path,expected)
    validator.assert_stable(snapshot,validator.source_state());l.check_inputs(pins)
    return {'result':KIND,'kind':'world','source_stable':True,'source_snapshot':snapshot,'source_head':snapshot['source']['head'],'source_diff_sha256':snapshot['source']['diff_sha256'],'jobs':jobs,
        'original_build':str(original),'snapshot_path':str(snapshot_path),'validator_path':str(validator_path),'validator_sha256':validator_sha,'policy_path':str(policy_path),'policy_sha256':policy_sha,
        'frontend_run':str(run),'frontend_log_sha256':l.digest(original/'frontend.log'),'frontend_status_sha256':l.digest(run/'status'),'frontend_step_sha256':l.digest(step),'inputs_sha256':pins,
        'self_rebuild':{'before_sha256':policy['before_sha256'],'after_sha256':policy['after_sha256'],'commands':selected},
        'scope':'Trusted local completion with explicit frontend output replacement; NOT all original inputs unchanged, execution inode attestation, boot or publication'}


def materialize(work, **kwargs):
    work=Path(work)
    if work.exists():raise ValueError('fresh recovered directory required')
    result=evaluate(**kwargs)
    work.mkdir(mode=0o700)
    original=Path(kwargs['original'])
    for name in ('exit-status','frontend.log','source-head','source.diff','local_delivery_test.sh','src.conf','make.conf','src-env.conf'):
        shutil.copyfile(original/name,work/name)
        if l.digest(work/name)!=l.digest(original/name):raise ValueError('recovery copy drift')
    l.check_inputs(result['inputs_sha256'])
    (work/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    return result


def validate(path, kind, snapshot):
    path=Path(path);data=l.decoded(path/'result.json')
    if kind!='world' or data.get('result')!=KIND or data.get('source_snapshot')!=snapshot:raise ValueError('explicit recovered world required')
    expected=evaluate(data['original_build'],data['snapshot_path'],data['validator_path'],data['validator_sha256'],data['policy_path'],data['policy_sha256'])
    recorded_inputs=data.get('inputs_sha256')
    expected_inputs=expected.get('inputs_sha256')
    if not isinstance(recorded_inputs,dict) or not isinstance(expected_inputs,dict):raise ValueError('recovered completion input pins missing')
    helper_names={'recovered_build.py','qualification_lineage.py'}
    recorded_helpers={name:sha for name,sha in recorded_inputs.items() if Path(name).name in helper_names}
    expected_helpers={name:sha for name,sha in expected_inputs.items() if Path(name).name in helper_names}
    if recorded_helpers not in (expected_helpers,LEGACY_HELPERS):raise ValueError('recovered proof helper lineage mismatch')
    recorded_external={name:sha for name,sha in recorded_inputs.items() if Path(name).name not in helper_names}
    expected_external={name:sha for name,sha in expected_inputs.items() if Path(name).name not in helper_names}
    if recorded_external!=expected_external:raise ValueError('recovered completion input set changed')
    if any(l.digest(name)!=sha for name,sha in recorded_inputs.items()):raise ValueError('recovered completion input drift')
    comparable=dict(data);comparable.pop('inputs_sha256')
    expected_comparable=dict(expected);expected_comparable.pop('inputs_sha256')
    if comparable!=expected_comparable:raise ValueError('recovered completion proof changed')
    for name in ('exit-status','frontend.log','source-head','source.diff','local_delivery_test.sh','src.conf','make.conf','src-env.conf'):
        if l.digest(path/name)!=l.digest(Path(data['original_build'])/name):raise ValueError('recovery copy changed')
    return data

FRONTEND_KIND='IMMUTABLE_FRONTEND_FROM_RECOVERED_WORLD'

def frontend_receipt(recovery_path, recovery_sha256, binary):
    recovery_path=Path(recovery_path);binary=Path(binary)
    proof=l.decoded(recovery_path,recovery_sha256)
    validate(recovery_path.parent,'world',proof['source_snapshot'])
    if binary.is_symlink() or not binary.is_file() or not binary.resolve().is_relative_to('/usr/obj') or binary.resolve()==FRONTEND:
        raise ValueError('separate regular immutable frontend copy under /usr/obj required')
    copied=binary.stat();original_stat=FRONTEND.stat()
    if copied.st_nlink != 1 or (copied.st_dev,copied.st_ino)==(original_stat.st_dev,original_stat.st_ino):
        raise ValueError('independent single-link frontend copy required')
    if binary.stat().st_mode & 0o222 or not os.access(binary,os.X_OK):raise ValueError('nonwritable executable copy required')
    expected=proof['self_rebuild']['after_sha256']
    if l.digest(binary)!=expected or l.digest(FRONTEND)!=expected:raise ValueError('world frontend copy identity mismatch')
    return {'result':FRONTEND_KIND,'recovered_world':str(recovery_path),'recovered_world_sha256':recovery_sha256,
        'original_object_path':str(FRONTEND),'binary_path':str(binary),'binary_sha256':expected,
        'source_snapshot':proof['source_snapshot'],'scope':'Copied world output for kernel invocation; not standalone obj/all frontend build'}


def check_frontend(path, binary, snapshot):
    data=l.decoded(path)
    if data.get('result')!=FRONTEND_KIND or data.get('source_snapshot')!=snapshot:raise ValueError('recovered frontend/source mismatch')
    expected=frontend_receipt(data['recovered_world'],data['recovered_world_sha256'],Path(binary))
    if data!=expected:raise ValueError('immutable frontend receipt mismatch')
    return data


def main():
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=('recover-world','frontend-copy-receipt'))
    for name in ('work','original','snapshot','validator','policy','recovery','binary'):
        parser.add_argument('--'+name,type=Path,required=name=='work')
    for name in ('validator-sha256','policy-sha256','recovery-sha256'):parser.add_argument('--'+name)
    a=parser.parse_args();work=a.work.resolve()
    for name in ('work','original','snapshot','validator','policy','recovery','binary'):
        value=getattr(a,name)
        if value is not None and not value.resolve().is_relative_to('/usr/obj'):parser.error('evidence paths must be under /usr/obj')
    if work.exists():parser.error('fresh evidence directory required')
    try:
        if a.mode=='recover-world':
            result=materialize(work,original=a.original,snapshot_path=a.snapshot,validator_path=a.validator,validator_sha=a.validator_sha256,policy_path=a.policy,policy_sha=a.policy_sha256)
        else:
            result=frontend_receipt(a.recovery,a.recovery_sha256,a.binary)
            work.mkdir(mode=0o700);(work/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    except Exception as error:
        work.mkdir(mode=0o700,exist_ok=True)
        result={'result':'FAIL','mode':a.mode,'error':repr(error)}
        (work/'failure.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2));return int(result['result']=='FAIL')

if __name__=='__main__':raise SystemExit(main())
