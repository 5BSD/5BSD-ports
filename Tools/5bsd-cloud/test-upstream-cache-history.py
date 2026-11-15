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
 # Pin, reviewed head and every observation must survive FETCH_HEAD replacement
 # and garbage collection, including a force-pushed upstream branch.
 record={'name':'fixture','url':url,'ref':'refs/heads/main','commit':heads[0], 'reviewed_head':heads[1]}
 with patch.object(m.subprocess,'run',side_effect=local_run):
  first=m.check(record,fresh)
 assert first['cached_commits']=={'pin':heads[0],'observed':heads[-1],'reviewed':heads[1]}
 git('-C',source,'checkout','--orphan','replacement')
 (source/'file').write_text('unrelated replacement')
 git('-C',source,'add','file')
 git('-C',source,'-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-m','replacement')
 replacement=git('-C',source,'rev-parse','HEAD')
 git('-C',source,'update-ref','refs/heads/main',replacement)
 with patch.object(m.subprocess,'run',side_effect=local_run):
  second=m.check(record,fresh)
 assert second['observed']==replacement
 git('-C',fresh/'fixture.git','gc','--prune=now')
 for label,commit in [('pin',heads[0]),('reviewed',heads[1]),('observed',heads[-1]),('observed',replacement)]:
  assert git('-C',fresh/'fixture.git','rev-parse','refs/5bsd/'+label+'/'+commit+'^{commit}')==commit
 assert second['compatibility']=='NOT_TESTED' and second['ancestry']=='NOT_ASSESSED'
 # A tag-object hash must never be accepted as a pinned commit hash.
 git('-C',source,'-c','user.name=Fixture','-c','user.email=fixture@example.invalid','tag','-a','annotated','-m','tag object')
 tag_object=git('-C',source,'rev-parse','refs/tags/annotated')
 invalid=dict(record,commit=tag_object)
 with patch.object(m.subprocess,'run',side_effect=local_run):
  try:m.check(invalid,fresh)
  except ValueError as error:assert 'differs from selected commit' in str(error)
  else:raise AssertionError('tag object accepted as exact commit')
 # Refuse an existing non-bare cache before fetching into its working tree.
 normal=root/'normal';normal.mkdir()
 git('clone',local,normal/'fixture.git')
 with patch.object(m.subprocess,'run',side_effect=local_run):
  try:m.check(record,normal)
  except ValueError as error:assert 'bare repository' in str(error)
  else:raise AssertionError('non-bare cache accepted')

print('PASS: existing history retained; fresh fetch bounded; pinned/reviewed/observed commits survive refresh, force-push and GC')
