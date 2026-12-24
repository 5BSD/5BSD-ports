#!/usr/bin/env python3.12
"""Read selected UFS metadata using only fsdb -r inode/ls commands."""
import argparse
import grp
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import pwd
import re
import stat
import subprocess

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--image-work',type=Path,required=True)
p.add_argument('--mode-review',type=Path,required=True)
p.add_argument('--work',type=Path,required=True)
a=p.parse_args()
w=a.work.resolve();image=a.image_work.resolve()
if w.exists() or not all(x.is_relative_to('/usr/obj') for x in (w,image,a.mode_review.resolve())):p.error('new private work under /usr/obj required')
os.umask(0o077);w.mkdir(mode=0o700)
(w/'checker.py').write_bytes(Path(__file__).read_bytes())
def sha(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
proof=json.loads((image/'inputs.json').read_text())
if proof['result']!='IMAGE_BUILT_NOT_BOOTED' or sha(image/'image.mtree')!=proof['manifest_sha256']:raise ValueError('image manifest proof mismatch')
spec=importlib.util.spec_from_file_location('metadata','/usr/src/tools/build/bazel/directory_metadata.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
entries=dict(m.records((image/'image.mtree').read_text()))
command=proof['commands'][0]
userdb=Path(command[command.index('-N')+1]).resolve()
if not userdb.is_relative_to('/usr/obj'):raise ValueError('unexpected target user database')
users={parts[0]:int(parts[2]) for line in (userdb/'master.passwd').read_text().splitlines() if line and not line.startswith('#') for parts in [line.split(':')]}
groups={parts[0]:int(parts[2]) for line in (userdb/'group').read_text().splitlines() if line and not line.startswith('#') for parts in [line.split(':')]}
selected={x['path'] for x in json.loads(a.mode_review.read_text())['differences']}
selected.update('./'+x for x in proof['overlays'])
selected.update(['.','./root/.ssh','./rescue/sh','./rescue/ls'])
cache={};observations=[];failures=[];r={'result':'RUNNING','scope':'Selected actual UFS inode type/mode/owner/group/flags and rescue hardlink checks; not file-content, GPT, boot or runtime qualification','inputs_sha256':{'manifest':sha(image/'image.mtree'),'mode_review':sha(a.mode_review),'checker':sha(Path(__file__))}}
def inspect(inode):
    if inode not in cache:
        proc=subprocess.run(['fsdb','-r',str(image/'root.ufs')],input=f'inode {inode}\nls\nquit\n',text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=120)
        text=proc.stdout;(w/f'inode-{inode}.log').write_text(text)
        if proc.returncode or 'requires write access' in text or 'command failed' in text:raise ValueError('fsdb read failed')
        blocks=re.findall(r'I=(\d+) MODE=([0-7]+) SIZE=(\d+).*?(?:OWNER=(\S+)|OWNUID=(\d+)) (?:GRP=(\S+)|GID=(\d+)) LINKCNT=(\d+) FLAGS=(\S+)',text,re.S)
        matching=[x for x in blocks if int(x[0])==inode]
        if not matching:raise ValueError('inode output missing')
        b=matching[-1]
        metadata={'inode':inode,'mode':int(b[1],8),'uid':pwd.getpwnam(b[3]).pw_uid if b[3] else int(b[4]),'gid':grp.getgrnam(b[5]).gr_gid if b[5] else int(b[6]),'nlink':int(b[7]),'flags':int(b[8],0)}
        children={name:int(ino) for ino,name in re.findall(r"slot \d+ off \d+ ino (\d+) reclen \d+: [^,]+, `([^']+)'",text)}
        cache[inode]=(metadata,children)
    return cache[inode]
try:
    # ls on a regular inode is rejected; request only print there instead.
    for logical in sorted(selected):
        inode=2
        for part in PurePosixPath(logical).parts:
            inode=inspect(inode)[1][part]
        attrs=entries[logical]
        if attrs['type']=='file':
            proc=subprocess.run(['fsdb','-r',str(image/'root.ufs')],input=f'inode {inode}\nquit\n',text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=120)
            text=proc.stdout;(w/f'file-{inode}.log').write_text(text)
            blocks=re.findall(r'I=(\d+) MODE=([0-7]+) SIZE=(\d+).*?(?:OWNER=(\S+)|OWNUID=(\d+)) (?:GRP=(\S+)|GID=(\d+)) LINKCNT=(\d+) FLAGS=(\S+)',text,re.S)
            b=[x for x in blocks if int(x[0])==inode][-1]
            actual={'inode':inode,'mode':int(b[1],8),'uid':pwd.getpwnam(b[3]).pw_uid if b[3] else int(b[4]),'gid':grp.getgrnam(b[5]).gr_gid if b[5] else int(b[6]),'nlink':int(b[7]),'flags':int(b[8],0)}
            if proc.returncode or 'command failed' in text:raise ValueError('fsdb file read failed')
        else:actual=inspect(inode)[0]
        flags=0
        for flag in attrs.get('flags','none').split(','):
            flags|={'none':0,'schg':stat.SF_IMMUTABLE,'uchg':stat.UF_IMMUTABLE}[flag]
        expected={'mode':int(attrs['mode'],8)|{'dir':stat.S_IFDIR,'file':stat.S_IFREG}[attrs['type']],'uid':users[attrs['uname']],'gid':groups[attrs['gname']],'flags':flags}
        ok=all(actual[k]==v for k,v in expected.items())
        observations.append({'path':logical,'actual':actual,'expected':expected,'pass':ok})
        if not ok:failures.append(logical)
    rescue=[x['actual']['inode'] for x in observations if x['path'] in ('./rescue/sh','./rescue/ls')]
    if len(rescue)!=2 or rescue[0]!=rescue[1]:failures.append('rescue hardlink identity')
    r.update(result='PASS' if not failures else 'FAIL',checked=len(observations),failures=failures,observations=observations)
except Exception as error:r.update(result='FAIL',error=type(error).__name__+': '+str(error),observations=observations)
(w/'result.json').write_text(json.dumps(r,indent=2)+'\n')
print(json.dumps({k:v for k,v in r.items() if k!='observations'},indent=2))
raise SystemExit(r['result']!='PASS')
