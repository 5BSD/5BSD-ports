#!/usr/bin/env python3.12
"""Exercise lab base copying, deferred metadata and fail-closed input checks."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--preparer',type=Path,required=True)
p.add_argument('--work',type=Path,required=True)
a=p.parse_args();w=a.work.resolve()
if w.exists() or not w.is_relative_to('/usr/obj'):p.error('new /usr/obj work required')
os.umask(0o077);w.mkdir(mode=0o700)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
rows=[]
for case in ['metadata_and_hardlinks','tampered_payload','hardlink_policy_conflict','output_parent_escape']:
 c=w/case;c.mkdir();world=c/'world';world.mkdir();kernel=c/'kernel';kernel.mkdir();(world/'bin').mkdir();(world/'tmp').mkdir();tool=world/'bin/tool';tool.write_bytes(b'fixture');tool.chmod(0o555);os.link(tool,world/'bin/alias')
 attrs=' type=file uname=root gname=wheel mode=04555 flags=schg size=7'
 lines=['#mtree 2.0','. type=dir uname=root gname=wheel mode=0755','./bin type=dir uname=root gname=wheel mode=0755','./tmp type=dir uname=root gname=wheel mode=01777','./bin/tool'+attrs,'./bin/alias'+attrs]
 if case=='hardlink_policy_conflict':lines[-1]=lines[-1].replace('mode=04555','mode=0644')
 if case=='output_parent_escape':
  (world/'a').symlink_to(world/'bin',target_is_directory=True)
  lines+=['./a type=link uname=root gname=wheel mode=0777 link='+str(world/'bin'),'./a/tool'+attrs]
 metalog=world/'METALOG';metalog.write_text('\n'.join(lines)+'\n');km=c/'kernel.meta';km.write_text('#mtree 2.0\n')
 files=c/'files-sha256.json';files.write_text(json.dumps({str(tool):sha(tool),str(world/'bin/alias'):sha(tool)}))
 ep=c/'elf.json';ep.write_text(json.dumps({'result':'PASS','files_report_sha256':sha(files)}))
 cp=c/'candidate.json';cp.write_text(json.dumps({'result':'CANDIDATE_INPUTS_VERIFIED','inputs_sha256':{str(metalog):sha(metalog),str(km):sha(km)},'world_root':str(world),'kernel_root':str(kernel),'source_commit':'0'*40}))
 if case=='tampered_payload':tool.chmod(0o600);tool.write_bytes(b'changed')
 before=sha(tool);out=c/'output';z=subprocess.run([sys.executable,str(a.preparer),'--candidate',str(cp),'--elf-audit',str(ep),'--work',str(out)],text=True,capture_output=True,timeout=30)
 report=json.loads((out/'result.json').read_text())
 if case=='metadata_and_hardlinks':
  assert z.returncode==0 and report['result']=='PREPARED_NOT_BOOTED'
  assert (out/'root/bin/tool').stat().st_ino==(out/'root/bin/alias').stat().st_ino
  text=(out/'base.mtree').read_text();assert 'mode=04555' in text and 'mode=01777' in text and 'flags=schg' in text
  assert (out/'root/bin/tool').stat().st_ino!=tool.stat().st_ino
 else:assert z.returncode!=0 and report['result']=='FAIL', (case,report)
 assert sha(tool)==before,'source modified'
 rows.append({'case':case,'result':'PASS','preparer_result':report['result'],'error':report.get('error')})
r={'result':'PASS','scope':'Synthetic copy/metadata/error fixtures; not a base build or guest boot','preparer_sha256':sha(a.preparer),'cases':rows}
(w/'result.json').write_text(json.dumps(r,indent=2)+'\n');print(json.dumps(r,indent=2))
