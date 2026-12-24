#!/usr/bin/env python3.12
"""Apply maintained port patches to sparse files from isolated candidate trees.
No package build, pin update, network fetch, installation or guest execution.
"""
import argparse,hashlib,json,os,re,stat,subprocess
from pathlib import Path,PurePosixPath
p=argparse.ArgumentParser(description=__doc__)
for n in ('ports','candidate-report','work'):p.add_argument('--'+n,type=Path,required=True)
a=p.parse_args();ports=a.ports.resolve();work=a.work.resolve()
if work.exists() or not all(x.resolve().is_relative_to('/usr/obj') for x in (ports,a.candidate_report,work)):p.error('inputs and new work under /usr/obj required')
os.umask(0o077);work.mkdir();report=json.loads(a.candidate_report.read_text())
r={'result':'RUNNING','scope':'sparse source application of maintained patches/post-patch targets only; no compilation or runtime qualification','candidate_report_sha256':hashlib.sha256(a.candidate_report.read_bytes()).hexdigest(),'ports':{}}
def sha(b):return hashlib.sha256(b).hexdigest()
def save():(work/'result.json').write_text(json.dumps(r,indent=2)+'\n')
def require(condition, message):
 if not condition: raise ValueError(message)
def port_path(root, name):
 require(isinstance(name,str) and re.fullmatch(r'[A-Za-z0-9_+.-]+/[A-Za-z0-9_+.-]+',name) is not None,'invalid port name')
 parts=name.split('/')
 require(all(x not in ('.','..') for x in parts),'invalid port name')
 current=root
 for part in parts:
  current=current/part
  st=current.lstat()
  require(stat.S_ISDIR(st.st_mode) and not current.is_symlink(),'unsafe port directory')
 makefile=current/'Makefile'
 require(stat.S_ISREG(makefile.lstat().st_mode),'Makefile must be a regular file')
 files=current/'files'
 if os.path.lexists(files):require(not files.is_symlink() and files.is_dir(),'unsafe port input')
 return current

def valid(path):
 x=PurePosixPath(path)
 require(not x.is_absolute() and '..' not in x.parts and path not in ('','.','/dev/null'),'unsafe patch path')
 return path
save()
try:
 require(report['result']=='PASS','candidate report did not pass')
 for fork,row in report['forks'].items():
  preview=row['merge_preview'];require(preview['result']=='TEXTUALLY_CLEAN','candidate has unresolved textual conflicts')
  repo=Path(preview['repository']).resolve();require(repo.is_relative_to('/usr/obj'),'repository outside /usr/obj')
  git=['git','--git-dir='+str(repo)];tree=preview['tree']
  require(subprocess.check_output(git+['rev-parse',tree+'^{tree}'],text=True).strip()==tree,'candidate tree mismatch')
  for portname in row['ports']:
   port=port_path(ports,portname);scratch=work/'sources'/portname;scratch.mkdir(parents=True)
   makefile=(port/'Makefile').read_text()
   fork=row['fork_commit']
   require(isinstance(fork,str) and re.fullmatch(r'(?:[0-9a-f]{40}|[0-9a-f]{64})',fork) is not None,'invalid full fork object ID')
   require(re.search(r'^GH_TAGNAME=[ \t]*'+re.escape(fork)+r'[ \t]*$',makefile,re.M),'port source pin changed after preview')
   patches=sorted((port/'files').glob('patch-*'));paths=set()
   for patch in patches:require(not patch.is_symlink() and patch.is_file(),'unsafe patch input')
   for patch in patches:
    headers=[line[4:].split('\t',1)[0].strip() for line in patch.read_text().splitlines() if line.startswith('+++ ')]
    require(headers,'unrecognized patch: '+patch.name)
    paths.update(valid(x) for x in headers if x!='/dev/null')
   paths.update(valid(x) for x in re.findall(r'\$\{WRKSRC\}/([A-Za-z0-9_./-]+)',makefile))
   item={'candidate_tree':tree,'makefile_sha256':sha((port/'Makefile').read_bytes()),'input_sha256':{},'patch_sha256':{x.name:sha(x.read_bytes()) for x in patches}}
   for path in sorted(paths):
    entry=subprocess.check_output(git+['ls-tree','-z',tree,'--',path])
    dest=scratch/path;dest.parent.mkdir(parents=True,exist_ok=True)
    if not entry:continue
    mode,kind,rest=entry.split(b' ',2);require(mode in (b'100644',b'100755') and kind==b'blob','non-regular source')
    data=subprocess.check_output(git+['show',tree+':'+path]);dest.write_bytes(data);item['input_sha256'][path]=sha(data)
   logpath=work/'logs'/(portname+'.log');logpath.parent.mkdir(parents=True,exist_ok=True)
   with logpath.open('w') as log:
    for patch in patches:
     z=subprocess.run(['patch','--batch','--forward','-F','0','-p0','-i',str(patch)],cwd=scratch,text=True,capture_output=True)
     log.write(patch.name+'\n'+z.stdout+z.stderr);log.flush()
     require(z.returncode==0,'patch failed: '+portname+'/'+patch.name)
    if re.search(r'^post-patch:',makefile,re.M):
     z=subprocess.run(['make','-C',str(port),'post-patch','WRKSRC='+str(scratch),'GOTOOLCHAIN=local'],text=True,capture_output=True)
     log.write(z.stdout+z.stderr);log.flush();require(z.returncode==0,'post-patch failed: '+portname)
     item['post_patch']='PASS'
    else:item['post_patch']='NONE'
   item['output_sha256']={str(x.relative_to(scratch)):sha(x.read_bytes()) for x in sorted(scratch.rglob('*')) if x.is_file() and not x.name.endswith(('.orig','.bak'))}
   item['result']='PASS';r['ports'][portname]=item;save()
 r['result']='PASS'
except Exception as e:r.update(result='FAIL',error=str(e))
finally:save()
print(json.dumps({'result':r['result'],'scope':r['scope'],'error':r.get('error'),'ports':{n:{'result':d['result'],'patch_count':len(d['patch_sha256']),'post_patch':d['post_patch']} for n,d in r['ports'].items()}},indent=2));raise SystemExit(r['result']!='PASS')
