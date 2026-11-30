#!/usr/bin/env python3.12
"""Stage completed same-source development builds using maintained /usr/src targets.
No compilation, repository publication, host installation or verified-boot claim.
"""
import argparse, hashlib, json, os, subprocess
from pathlib import Path


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def make_base(source, work, jobs):
    return ['env','MAKEOBJDIRPREFIX=/usr/obj','make','-C',str(source),'-j'+str(jobs),
            'DTRACE=/usr/sbin/dtrace','KERNCONF=GENERIC',
            'WSTAGEDIR='+str(work/'worldstage'),'KSTAGEDIR='+str(work/'kernelstage'),
            'CAPIMAGE_SIGNING_MODE=unsigned','CAPIMAGE_SIGNING_KEY=','CAPIMAGE_REQUIRE_SIGNATURES=no']


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('world-build','kernel-build','work'):
        p.add_argument('--'+name,type=Path,required=True)
    a=p.parse_args(); world=a.world_build.resolve(); kernel=a.kernel_build.resolve(); work=a.work.resolve()
    if work.exists() or not all(x.is_relative_to('/usr/obj') for x in (world,kernel,work)):
        p.error('existing build records and new work under /usr/obj required')
    source=Path('/usr/src')
    def git(*args):return subprocess.check_output(['git','-C',str(source),*args])
    head=git('rev-parse','HEAD').decode().strip(); delta=git('diff')
    for build in (world,kernel):
        if not (build/'exit-status').is_file() or (build/'exit-status').read_text().strip()!='0':
            p.error('completed successful build required: '+str(build))
        if (build/'source-head').read_text().strip()!=head or (build/'source.diff').read_bytes()!=delta:
            p.error('source changed since build start: '+str(build))
    proof=json.loads((kernel/'result.json').read_text())
    binary=Path('/usr/obj/usr/src/amd64.amd64/sys/GENERIC/kernel')
    if (proof['result']!='BUILD_PASS_NOT_BOOTED' or digest(binary)!=proof['kernel_sha256']
            or proof['source_head']!=head or proof['source_diff_sha256']!=hashlib.sha256(delta).hexdigest()):
        p.error('completed kernel binary proof mismatch')
    test=source/'tests/sys/netpfil/pf/openbsd/local_delivery_test.sh'
    if test.read_bytes()!=(kernel/'local_delivery_test.sh').read_bytes():
        p.error('untracked PF test changed since kernel qualification inputs')
    dtrace=Path('/usr/sbin/dtrace')
    if not dtrace.is_file() or not os.access(dtrace,os.X_OK): p.error('native DTrace tool required: '+str(dtrace))
    dtrace_sha=digest(dtrace)
    jobs=int(subprocess.check_output(['sysctl','-n','hw.ncpu']))
    os.umask(0o077);work.mkdir(mode=0o700)
    (work/'stager.py').write_bytes(Path(__file__).read_bytes())
    r={'result':'RUNNING','scope':'Private unsigned development world/kernel stage; not publication, guest boot, verified boot or runtime qualification',
       'source_commit':head,'source_diff_sha256':hashlib.sha256(delta).hexdigest(),'jobs':jobs,
       'dtrace_path':str(dtrace),'dtrace_sha256':dtrace_sha,
       'world_build':str(world),'kernel_build':str(kernel),'commands':[]}
    def save():(work/'result.json').write_text(json.dumps(r,indent=2)+'\n')
    save()
    try:
        base=make_base(source,work,jobs)
        for target in ('stage-packages-world','stage-packages-kernel'):
            if git('rev-parse','HEAD').decode().strip()!=head or git('diff')!=delta:
                raise ValueError('source changed before staging')
            cmd=base+[target];r['commands'].append(cmd);save()
            with (work/(target+'.log')).open('wb') as log:
                subprocess.run(cmd,stdout=log,stderr=subprocess.STDOUT,check=True)
        if git('rev-parse','HEAD').decode().strip()!=head or git('diff')!=delta or test.read_bytes()!=(kernel/'local_delivery_test.sh').read_bytes():
            raise ValueError('source changed during staging')
        if digest(dtrace)!=dtrace_sha:
            raise ValueError('native DTrace tool changed during staging')
        r['stage_logs_sha256']={target:digest(work/(target+'.log')) for target in ('stage-packages-world','stage-packages-kernel')}
        staged=work/'kernelstage/kernel/boot/kernel/kernel'
        if digest(staged)!=proof['kernel_sha256']:
            raise ValueError('staged kernel differs from qualified build')
        r.update(result='STAGED_NOT_AUDITED',world_root=str(work/'worldstage'),kernel_root=str(work/'kernelstage/kernel'),
                 kernel_sha256=digest(staged),world_metalog_sha256=digest(work/'worldstage/METALOG'),
                 kernel_metalog_sha256=digest(work/'kernelstage/kernel.meta'))
    except Exception as e:r.update(result='FAIL',error=repr(e))
    save();print(json.dumps(r,indent=2));return int(r['result']!='STAGED_NOT_AUDITED')

if __name__=='__main__':raise SystemExit(main())
