#!/usr/bin/env python3.12
"""Copy verified staged base payloads for a lab image, retaining NO_ROOT metadata."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path,PurePosixPath
import shutil
import stat

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--candidate',type=Path,required=True)
p.add_argument('--elf-audit',type=Path,required=True)
p.add_argument('--source',type=Path,default=Path('/usr/src'))
p.add_argument('--work',type=Path,required=True)
a=p.parse_args();w=a.work.resolve()
if w.exists() or not all(x.resolve().is_relative_to('/usr/obj') for x in (a.candidate,a.elf_audit,w)):
    p.error('existing proofs and new work directory under /usr/obj required')
def digest(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
candidate=json.loads(a.candidate.read_text());proof=json.loads(a.elf_audit.read_text())
if candidate['result']!='CANDIDATE_INPUTS_VERIFIED' or proof['result']!='PASS':p.error('passing input audits required')
for name,expected in candidate['inputs_sha256'].items():
    if digest(Path(name))!=expected:p.error('candidate input changed: '+name)
file_report=a.elf_audit.parent/'files-sha256.json'
if digest(file_report)!=proof['files_report_sha256']:p.error('ELF file report changed')
known=json.loads(file_report.read_text())
helper=a.source.resolve()/'tools/build/bazel/directory_metadata.py';spec=importlib.util.spec_from_file_location('metadata',helper);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
world=Path(candidate['world_root']).resolve();kernel=Path(candidate['kernel_root']).resolve()
if not all(x.is_relative_to('/usr/obj') for x in (world,kernel)):p.error('staged inputs must be under /usr/obj')
selections=[(world,world/'METALOG'),(kernel,kernel.parent/'kernel.meta')]
entries={};origins={}
for root,metalog in selections:
    for logical,attrs in m.records(metalog.read_text()):
        path=PurePosixPath(logical)
        if path.is_absolute() or '..' in path.parts or any(c.isspace() or c=='\\' for c in logical):p.error('unsupported payload path')
        if attrs.get('type') not in ('file','link','dir'):p.error('unsupported payload type')
        if logical in entries and origins[logical]!=root and entries[logical]!=attrs:p.error('conflicting world/kernel payload: '+logical)
        entries[logical]=attrs;origins[logical]=root
expected_bytes=sum(int(x.get('size',0)) for x in entries.values())
if shutil.disk_usage(w.parent).free < expected_bytes*2+1024**3:p.error('insufficient copy/image headroom')
os.umask(0o077);w.mkdir(mode=0o700);out=w/'root';out.mkdir(mode=0o700)
(w/'prepare.py').write_bytes(Path(__file__).read_bytes())
r={'result':'RUNNING','preparer_sha256':digest(Path(__file__)),'scope':'Private copy of recorded same-source base payload with intended METALOG; not installation, publication, boot, signatures or runtime qualification','source_commit':candidate['source_commit'],'inputs_sha256':{'candidate':digest(a.candidate),'elf_audit':digest(a.elf_audit),'parser':digest(helper)},'copied_files':0,'hardlink_aliases':0,'symlinks':0,'directories':0}
def save():(w/'result.json').write_text(json.dumps(r,indent=2)+'\n')
save();hashes={};inodes={}
try:
    for logical,attrs in sorted(entries.items(),key=lambda x:(len(PurePosixPath(x[0]).parts),x[0])):
        src=origins[logical]/logical;dst=out/logical
        if logical!='.' and not src.parent.resolve().is_relative_to(origins[logical]):raise ValueError('source parent escapes stage: '+logical)
        if logical!='.' and not dst.parent.resolve().is_relative_to(out):raise ValueError('output parent escapes private root: '+logical)
        st=src.lstat();kind=attrs['type']
        if kind=='dir':
            if not stat.S_ISDIR(st.st_mode):raise ValueError('directory type changed: '+logical)
            dst.mkdir(mode=0o755,exist_ok=True);r['directories']+=1;continue
        if not dst.parent.is_dir() or dst.parent.is_symlink():raise ValueError('missing/unsafe output parent: '+logical)
        if kind=='link':
            if not stat.S_ISLNK(st.st_mode) or os.readlink(src)!=attrs['link']:raise ValueError('link changed: '+logical)
            os.symlink(attrs['link'],dst);r['symlinks']+=1;continue
        if not stat.S_ISREG(st.st_mode) or ('size' in attrs and st.st_size!=int(attrs['size'])):raise ValueError('file changed: '+logical)
        key=(st.st_dev,st.st_ino);policy=tuple(attrs.get(x,'') for x in ('uname','gname','mode','flags'))
        if key in inodes:
            first,old_policy,checksum=inodes[key]
            if policy!=old_policy:raise ValueError('hardlink metadata conflict: '+logical)
            os.link(first,dst);r['hardlink_aliases']+=1
        else:
            shutil.copyfile(src,dst);dst.chmod(int(attrs.get('mode','0644'),8)&0o777);checksum=digest(dst)
            after=src.stat()
            if (after.st_ino,after.st_size,after.st_mtime_ns)!=(st.st_ino,st.st_size,st.st_mtime_ns):raise ValueError('source changed during copy: '+logical)
            inodes[key]=(dst,policy,checksum);r['copied_files']+=1
        expected=known.get(str(src.resolve()))
        if expected is not None and checksum!=expected:raise ValueError('recorded ELF payload hash changed: '+logical)
        hashes[logical]=checksum
        if (r['copied_files']+r['hardlink_aliases'])%1000==0:save()
    lines=['#mtree 2.0']
    for logical,attrs in sorted(entries.items()):
        lines.append(logical+' '+ ' '.join(k+'='+v for k,v in attrs.items()))
    (w/'base.mtree').write_text('\n'.join(lines)+'\n')
    (w/'files-sha256.json').write_text(json.dumps(hashes,indent=2)+'\n')
    r.update(result='PREPARED_NOT_BOOTED',metalog_sha256=digest(w/'base.mtree'),payload_hashes_sha256=digest(w/'files-sha256.json'),ownership_and_modes='Must be applied from base.mtree by image construction; host staging ownership/modes are not the image policy')
except Exception as e:r.update(result='FAIL',error=type(e).__name__+': '+str(e))
finally:save()
print(json.dumps(r,indent=2));raise SystemExit(r['result']!='PREPARED_NOT_BOOTED')
