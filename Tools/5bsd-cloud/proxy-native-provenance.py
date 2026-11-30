#!/usr/bin/env python3.12
"""Native bridge qualification support. Reads real receipts; no kernel operations."""
import hashlib,json,os,re,shlex,subprocess
from pathlib import Path

NATIVE_TESTS={
'TestUDPConditionalNetworkEncoding','TestUDPConditionalRejectsBeforeOpen',
'TestUDPConditionalLifecycle','TestUDPConditionalNoRulesExplicit','TestUDPConditionalOutcomes',
'TestUDPConditionalBoundAndCancellation','TestUDPConditionalStaleStopsBatch',
'TestUDPConditionalUnsupportedNoFallback','TestUDPConditionalZeroAddressIsExact',
'TestUDPConditionalNativeLayout'}

def require(ok,message):
    if not ok:raise ValueError(message)

def sha(p):
    with Path(p).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def objpath(p):
    p=Path(p).resolve();require(p.is_relative_to('/usr/obj'),'native input outside /usr/obj');return p

def pinned(path,digest):
    require(re.fullmatch('[0-9a-f]{64}',digest or '') is not None and sha(path)==digest,'input identity changed: '+str(path))

def verify_inputs(config,config_hash):
    pinned(config,config_hash);c=json.loads(Path(config).read_text())
    require(c.get('schema')==1,'native config schema')
    records={}
    for field in ('stage_record','candidate_record','archive_manifest'):
        path=objpath(c[field]);pinned(path,c[field+'_sha256']);records[field]=json.loads(path.read_text())
    stage=records['stage_record'];candidate=records['candidate_record'];archive=records['archive_manifest']
    require(stage.get('result')=='STAGE_WRAPPER_PASS','guarded stage incomplete')
    stage_result=objpath(stage['stage_result_path']);pinned(stage_result,stage['stage_result_sha256'])
    staged=json.loads(stage_result.read_text());require(staged.get('result')=='STAGED_NOT_AUDITED','matching stage incomplete')
    require(candidate.get('result')=='CANDIDATE_INPUTS_VERIFIED','verified matching candidate required')
    require(candidate['inputs_sha256'].get(str(stage_result))==stage['stage_result_sha256'],'candidate/stage receipt binding differs')
    for r in (stage,candidate):
        for path,digest in r['inputs_sha256'].items():pinned(objpath(path),digest)
    for v in candidate['verified_files'].values():pinned(objpath(v['path']),v['sha256'])
    root=objpath(candidate['world_root']);require(root==objpath(staged['world_root']),'world roots differ')
    require(objpath(candidate['kernel_root'])==objpath(staged['kernel_root']),'kernel roots differ')
    require(candidate['source_commit']==staged['source_commit'] and candidate['source_diff_sha256']==staged['source_diff_sha256'],'stage source identities differ')
    require(archive.get('status')=='SOURCE_CANDIDATE_NOT_BUILT','native archive schema')
    for path,digest in archive['inputs'].items():pinned(objpath(path),digest)
    header=root/'usr/include/net/pfvar.h';expected=archive['inputs'][archive['k1_header']];pinned(header,expected)
    # Inputs necessary for a native link, selected header, and actual target kernel.
    for logical in ('usr/include/sys/types.h','usr/include/sys/ioccom.h','usr/lib/crt1.o','usr/lib/crti.o','usr/lib/crtn.o','usr/lib/libc.so','lib/libc.so.7','lib/libsys.so.7','libexec/ld-elf.so.1'):
        require((root/logical).is_file(),'missing staged native input: '+logical)
    compiler=Path(c['compiler']).resolve(strict=True);pinned(compiler,c['compiler_sha256'])
    require(compiler.is_file() and os.access(compiler,os.X_OK),'compiler unavailable')
    return {'config':c,'sysroot':str(root),'header_sha256':expected,'config_sha256':config_hash,
            'archive':archive,'compiler':str(compiler),'compiler_sha256':c['compiler_sha256'],
            'scope':'matched staged inputs only; no compilation or running-kernel support established'}

def source_identity(source,proof):
    expected={Path(name).name:(name,digest) for name,digest in proof['archive']['inputs'].items() if Path(name).name in {'udp_conditional.go','udp_conditional_freebsd.go','udp_conditional_unsupported.go','udp_conditional_test.go','udp_conditional_freebsd_test.go'}}
    require(len(expected)==5,'exact five archived bridge Go files required')
    for name,(_,digest) in expected.items():pinned(Path(source)/'pkg/proxy/pf'/name,digest)
    return {str(Path(source)/'pkg/proxy/pf'/name):digest for name,(_,digest) in expected.items()}

def parse_dependencies(text):
    # clang -MD emits escaped make words. No shell evaluation or guessed include set.
    text=text.replace('\\\n',' ');require(':' in text,'dependency target missing')
    words=shlex.split(text.split(':',1)[1]);require(words,'empty dependency evidence');return words

def parse_link_trace(text,cwd=None):
    result=[]
    for line in text.splitlines():
        s=line.strip()
        if not s:continue
        # lld -t includes archive members as /path/archive.a(member.o).
        s=re.sub(r'\([^()]*\)$','',s)
        if not s.startswith('/'):
            require(cwd is not None,'relative linker trace without recorded cwd: '+line)
            s=str((Path(cwd)/s).resolve())
        if cwd is not None:require(Path(s).is_file(),'link trace is not an existing file: '+line)
        result.append(s)
    require(result,'empty linker input trace');return result

def accepted_input(path,roots):
    p=Path(path).resolve(strict=True)
    require(p.is_file() and any(p.is_relative_to(Path(root).resolve()) for root in roots),'compiler/link input outside reviewed roots: '+str(p))
    return str(p)

def verify_trace_records(directory,config):
    records=sorted(Path(directory).glob('*.json'));require(records,'no actual compiler evidence')
    compiled=linked=native=0;inputs={};outputs={};runtime={}
    for path in records:
        r=json.loads(path.read_text());require(r.get('complete') is True and (r['exit_status']==0 or r['kind']=='probe'),'compiler call incomplete/failed')
        pinned(r['compiler'],config['compiler_sha256'])
        require(r['sysroot']==config['sysroot'] and r['compiler']==config['compiler'],'compiler target identity differs')
        for p,digest in r['inputs_sha256'].items():
            require(Path(p).resolve().is_relative_to(Path(directory).resolve()/'objects'),'archived compiler input escaped');pinned(p,digest);inputs[p]=digest
        for p,digest in r['outputs_sha256'].items():pinned(p,digest);outputs[p]=digest
        if 'stdin_path' in r:pinned(r['stdin_path'],r['stdin_sha256'])
        for auxiliary,digest in r.get('auxiliary_sha256',{}).items():pinned(auxiliary,digest)
        for field in ('stdout','stderr','arguments'):
            pinned(r[field+'_path'],r[field+'_sha256'])
        for original,item in r['original_inputs'].items():
            require(any(Path(original).is_relative_to(Path(root)) for root in config['allowed_roots']),'original input outside approved roots')
            pinned(item['copy'],item['sha256'])
            if original in config['baseline_inputs']:require(config['baseline_inputs'][original]==item['sha256'],'baseline input changed')
            if original==config['sysroot']+'/usr/include/net/pfvar.h':runtime['selected_header']=True
        if r['kind']=='compile':compiled+=1
        if r['kind']=='link':linked+=1
        if r.get('native_bridge_translation_unit'):native+=1
    require(compiled and linked and native,'missing actual native compile/link evidence')
    require(runtime.get('selected_header'),'selected K1 header absent from compiler dependencies')
    return {'result':'ACTUAL_NATIVE_INPUTS_VERIFIED','records':len(records),'compile_calls':compiled,'link_calls':linked,'native_translation_units':native,'inputs_sha256':inputs,'outputs_sha256':outputs,
            'limitations':['Unit tests run using recorded host runtime; staged guest runtime/kernel not qualified','Compiler flags/counts are not performance evidence']}


def configure(proof,work,wrapper):
    compiler=proof['compiler'];metadata={}
    for name,args in [('version',['--version']),('target',['-dumpmachine']),('resource',['-print-resource-dir'])]:
        metadata[name]=subprocess.check_output([compiler,*args],text=True).strip()
    require(metadata['target'].startswith('x86_64-') and 'freebsd' in metadata['target'],'amd64 FreeBSD staged compiler target required')
    goroot=subprocess.check_output(['/usr/local/bin/go126','env','GOROOT'],text=True).strip()
    # No host headers allowed; compiler builtin headers and Go cgo sources are
    # explicit exceptions whose actual consumed files are individually hashed.
    trace=Path(work)/'native-trace';trace.mkdir()
    baseline={}
    for directory in (Path(proof['sysroot'])/'usr/include',Path(proof['sysroot'])/'usr/lib',Path(proof['sysroot'])/'lib',Path(metadata['resource'])):
        require(directory.is_dir(),'native input directory missing')
        for file in sorted(directory.rglob('*')):
            if file.is_file():
                actual=file.resolve();require(actual.is_relative_to(Path(proof['sysroot'])) or actual.is_relative_to(Path(metadata['resource'])),'sysroot/compiler symlink escaped')
                baseline[str(actual)]=sha(actual)
    c={'schema':1,'compiler':compiler,'compiler_sha256':proof['compiler_sha256'],'sysroot':proof['sysroot'],
       'trace':str(trace),'allowed_roots':[proof['sysroot'],str(Path(work).resolve()),metadata['resource'],goroot],
       'metadata':metadata,'wrapper_sha256':sha(wrapper),'helper_sha256':sha(__file__),'baseline_inputs':baseline}
    path=Path(work)/'native-compiler.json';path.write_text(json.dumps(c,indent=2)+'\n')
    return c,path


def resolved_environment(base,env,work,config,config_path,wrapper):
    # Command-line += replaces make-file defaults in bmake. Resolve the current
    # port values first, then append explicit env fields to the complete value.
    def query(name):return subprocess.check_output([*base,'-V',name],env=env,text=True).strip()
    goenv=query('GO_ENV');flags=query('GO_BUILDFLAGS')
    temp=Path(work)/'native-tmp';temp.mkdir();cache=Path(work)/'native-go-cache';cache.mkdir()
    values={'CC':str(wrapper),'FIVEBSD_NATIVE_CC_CONFIG':str(config_path),'FIVEBSD_NATIVE_CC_CONFIG_SHA256':sha(config_path),'GOCACHE':str(cache),'GOTMPDIR':str(temp)}
    additions=' '.join(k+'='+shlex.quote(v) for k,v in values.items())
    result=[*base,'GO_ENV='+goenv+' '+additions,'GO_BUILDFLAGS='+flags+' -x -work']
    commands={}
    for target in ('do-build','do-test'):
        text=subprocess.check_output([*result,'-n',target],env=env,text=True)
        require('/usr/bin/env -i' in text,'expected ports clean environment contract missing')
        for k,v in values.items():require(k+'='+v in text or k+'='+shlex.quote(v) in text,'expanded '+target+' lacks '+k)
        require('--sysroot='+config['sysroot'] in text,'expanded sysroot missing')
        output=Path(work)/(target+'-expanded.txt');output.write_text(text);commands[target]={'path':str(output),'sha256':sha(output)}
    return result,{'variables':values,'commands':commands,'original_go_env':goenv,'original_go_buildflags':flags}
