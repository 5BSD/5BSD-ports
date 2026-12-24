#!/usr/bin/env python3.12
"""Compiler wrapper for an explicit isolated native qualification build only."""
import hashlib,importlib.util,json,os,re,shlex,subprocess,sys,uuid
from pathlib import Path
def publish(source,directory,digest):
    directory=Path(directory);directory.mkdir(exist_ok=True)
    temporary=directory/('.tmp-'+uuid.uuid4().hex);final=directory/digest
    try:
        with temporary.open('xb') as dst,Path(source).open('rb') as src:
            import shutil;shutil.copyfileobj(src,dst)
        with temporary.open('rb') as stream:
            if hashlib.file_digest(stream,'sha256').hexdigest()!=digest:raise ValueError('input changed while archiving')
        try:os.link(temporary,final)
        except FileExistsError:pass
        with final.open('rb') as stream:
            if hashlib.file_digest(stream,'sha256').hexdigest()!=digest:raise ValueError('archive identity changed')
        return final
    finally:temporary.unlink(missing_ok=True)


def classify(args):
    if '-' in args and ('-xc' in args or '-x' in args):return 'probe'
    if '-o' in args and args[args.index('-o')+1]=='/dev/null' and '-' in args:return 'probe'
    if '-c' in args:return 'compile'
    if '-E' in args or args in (['--version'],['-v'],['-dumpmachine'],['-print-resource-dir']):return 'probe'
    return 'link'

def main():
    path=Path(os.environ['FIVEBSD_NATIVE_CC_CONFIG']);raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=os.environ['FIVEBSD_NATIVE_CC_CONFIG_SHA256']:raise ValueError('compiler config changed')
    c=json.loads(raw);helper=Path(__file__).with_name('proxy-native-provenance.py')
    if hashlib.sha256(helper.read_bytes()).hexdigest()!=c['helper_sha256']:raise ValueError('compiler helper changed')
    spec=importlib.util.spec_from_file_location('native',helper);n=importlib.util.module_from_spec(spec);spec.loader.exec_module(n)
    n.pinned(__file__,c['wrapper_sha256']);n.pinned(c['compiler'],c['compiler_sha256'])
    args=sys.argv[1:];kind=classify(args);trace=Path(c['trace']);token=uuid.uuid4().hex;base=trace/token
    # Pin one sysroot; conflicting caller-supplied flags fail before compilation.
    for i,v in enumerate(args):
        if v.startswith('--sysroot='):n.require(v=='--sysroot='+c['sysroot'],'conflicting sysroot')
        if v in ('--sysroot','-isysroot'):n.require(i+1<len(args) and args[i+1]==c['sysroot'],'conflicting sysroot')
    command=[c['compiler'],'--sysroot='+c['sysroot'],*args]
    dep=base.with_suffix('.d')
    if kind=='compile':command+=['-MD','-MF',str(dep)]
    elif kind=='link':command+=['-Wl,-t']
    arguments=base.with_suffix('.argv');arguments.write_text(json.dumps(command)+'\n')
    stdout=base.with_suffix('.stdout');stderr=base.with_suffix('.stderr')
    r={'complete':False,'kind':kind,'cwd':str(Path.cwd()),'compiler':c['compiler'],'sysroot':c['sysroot'],'inputs_sha256':{},'original_inputs':{},'outputs_sha256':{}}
    def save():base.with_suffix('.json').write_text(json.dumps(r,indent=2)+'\n')
    def archive(file):
        file=Path(n.accepted_input(file,c['allowed_roots']))
        with file.open('rb') as stream:
            n.require(stream.read(8)!=b'!<thin>\n','thin archive member provenance unsupported')
        digest=n.sha(file)
        # Generated link inputs may be removed by Go after the compiler returns;
        # archive actual consumed bytes before returning, preserving original path.
        dst=publish(file,trace/'objects',digest)
        n.pinned(dst,digest);r['inputs_sha256'][str(dst)]=digest;r['original_inputs'][str(file)]={'copy':str(dst),'sha256':digest}
        if str(file) in c['baseline_inputs']:n.require(c['baseline_inputs'][str(file)]==digest,'staged/compiler input changed')
        return file
    save()
    try:
        before={}
        if kind=='compile':
            scan=[];skip=False
            for i,arg in enumerate(args):
                if skip:skip=False;continue
                if arg=='-o':skip=True;continue
                if arg=='-c' or arg.startswith('-o'):continue
                scan.append(arg)
            predep=base.with_suffix('.before.d')
            precommand=[c['compiler'],'--sysroot='+c['sysroot'],*scan,'-M','-MF',str(predep)]
            r['dependency_scan_command']=precommand
            scan_result=subprocess.run(precommand,capture_output=True)
            r['dependency_scan_exit']=scan_result.returncode
            base.with_suffix('.scan.stdout').write_bytes(scan_result.stdout);base.with_suffix('.scan.stderr').write_bytes(scan_result.stderr)
            n.require(scan_result.returncode==0,'dependency pre-scan failed')
            for file in n.parse_dependencies(predep.read_text()):
                file=archive(Path(file).absolute());before[str(file)]=n.sha(file)
        elif kind=='link':
            # Link input selection is known only after lld trace. Guard the
            # staged/compiler baseline before entry, plus explicit object files.
            for file,digest in c['baseline_inputs'].items():n.pinned(file,digest)
            for arg in args:
                if not arg.startswith('-') and Path(arg).is_file():
                    file=archive(Path(arg).absolute());before[str(file)]=n.sha(file)
        stdin=None
        if '-' in args:
            stdin=sys.stdin.buffer.read();stdin_path=base.with_suffix('.stdin');stdin_path.write_bytes(stdin)
            r['stdin_path']=str(stdin_path);r['stdin_sha256']=n.sha(stdin_path)
        with stdout.open('wb') as out,stderr.open('wb') as err:completed=subprocess.run(command,input=stdin,stdout=out,stderr=err)
        r['exit_status']=completed.returncode
        n.pinned(c['compiler'],c['compiler_sha256']);n.pinned(helper,c['helper_sha256']);n.pinned(__file__,c['wrapper_sha256'])
        sys.stdout.buffer.write(stdout.read_bytes());sys.stderr.buffer.write(stderr.read_bytes())
        if kind=='probe':
            for field,file in [('stdout',stdout),('stderr',stderr),('arguments',arguments)]:r[field+'_path']=str(file);r[field+'_sha256']=n.sha(file)
            r['complete']=True;save();return completed.returncode
        n.require(completed.returncode==0,'compiler call failed')
        paths=[]
        if kind=='compile':paths=n.parse_dependencies(dep.read_text())
        elif kind=='link':paths=n.parse_link_trace(stdout.read_text(),Path.cwd())
        else:
            # Compiler feature probes are evidence, never substitute compile/link.
            paths=[a for a in args if not a.startswith('-') and Path(a).is_file()]
        if kind=='compile':n.require({str(Path(p).resolve()) for p in paths}==set(before),'dependency set changed during compile')
        for file,digest in before.items():n.pinned(file,digest)
        for file in paths:
            file=archive(Path(file).absolute())
            if file.suffix in ('.c','.h') and file.stat().st_size<32*1024*1024:
                text=file.read_text(errors='replace')
                if 'static int udp_cond_apply' in text and 'DIOCUDPSTATECOND' in text:r['native_bridge_translation_unit']=True
        if '-o' in args:
            out=Path(args[args.index('-o')+1]).absolute()
            if str(out)!='/dev/null' and out.is_file():
                archive(out);r['outputs_sha256'][r['original_inputs'][str(out.resolve())]['copy']]=n.sha(out)
        for field,file in [('stdout',stdout),('stderr',stderr),('arguments',arguments)]:r[field+'_path']=str(file);r[field+'_sha256']=n.sha(file)
        r['auxiliary_sha256']={}
        for suffix in ('.d','.before.d','.scan.stdout','.scan.stderr','.stdin'):
            file=base.with_suffix(suffix)
            if file.exists():r['auxiliary_sha256'][str(file)]=n.sha(file)
        r['complete']=True;save();return 0
    except Exception as error:
        r['error']=str(error);save();print('native compiler provenance failure: '+str(error),file=sys.stderr);return 1
if __name__=='__main__':raise SystemExit(main())
