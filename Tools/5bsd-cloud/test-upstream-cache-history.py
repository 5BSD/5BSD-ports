#!/usr/bin/env python3.12
"""Exercise actual Git history retention without network or changing real caches."""
import importlib.util
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('upstream',Path(__file__).with_name('check-upstreams.py'))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
run=subprocess.run
def git(*args):
 return run(['git',*map(str,args)],check=True,capture_output=True,text=True).stdout.strip()
with tempfile.TemporaryDirectory(prefix='5bsd-upstream-history-') as tmp:
 root=Path(tmp);source=root/'source';source.mkdir()
 git('init','-b','main',source)
 heads=[]
 for i in range(3):
  (source/'file').write_text(str(i))
  git('-C',source,'add','file')
  git('-C',source,'-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-m',str(i))
  heads.append(git('-C',source,'rev-parse','HEAD'))
 url='https://github.com/fixture/history.git';local=source.as_uri()
 record={'name':'fixture','url':url,'ref':'refs/heads/main','commit':heads[0]}
 def local_run(command,*args,**kwargs):
  return run([local if x==url else x for x in command],*args,**kwargs)
 # Existing complete cache must retain its reachable parents after refresh.
 existing=root/'existing';existing.mkdir()
 git('clone','--bare',local,existing/'fixture.git')
 with patch.object(m.subprocess,'run',side_effect=local_run):
  result=m.check(record,existing)
 assert result['observed']==heads[-1] and result['status']=='UPDATE_AVAILABLE'
 assert git('-C',existing/'fixture.git','rev-list','--count',heads[-1])=='3', 'refresh truncated existing ancestry'
 assert not (existing/'fixture.git/shallow').exists()
 # Fresh caches may use the bounded initial fetch.
 fresh=root/'fresh';fresh.mkdir()
 with patch.object(m.subprocess,'run',side_effect=local_run):
  result=m.check(record,fresh)
 assert result['observed']==heads[-1]
 assert git('-C',fresh/'fixture.git','rev-list','--count',heads[-1])=='1'
 assert (fresh/'fixture.git/shallow').is_file()
 spec=importlib.util.spec_from_file_location('releases',Path(__file__).with_name('check-releases.py'))
 releases=importlib.util.module_from_spec(spec);spec.loader.exec_module(releases)
 git('-C',source,'tag','v1.0.0',heads[0]);git('-C',source,'tag','v1.0.1',heads[-1])
 record={'name':'fixture','url':url,'baseline':'v1.0.0','pinned_baseline_commit':heads[0]}
 for name,complete in [('release-existing',True),('release-fresh',False)]:
  cache=root/name;cache.mkdir();repo=cache/'fixture-releases.git'
  if complete:git('clone','--bare',local,repo)
  with patch.object(releases.subprocess,'run',side_effect=local_run):
   result=releases.check(record,cache)
  assert result['latest_commit']==heads[-1]
  assert git('-C',repo,'rev-list','--count',heads[-1])==('3' if complete else '1')
  assert (repo/'shallow').exists()!=complete
print('PASS: branch and release refresh preserve existing ancestry; fresh fetches remain bounded')
