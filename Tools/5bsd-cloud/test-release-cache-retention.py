"""Actual tiny local Git repositories; no external connections or source builds."""
import importlib.util,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from datetime import datetime
s=importlib.util.spec_from_file_location('r',Path(__file__).with_name('check-releases.py'));m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
run=subprocess.run

def git(*args):return run(['git',*map(str,args)],capture_output=True,text=True,check=True).stdout.strip()
class Retention(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name);self.src=self.root/'src';self.src.mkdir();git('init','-b','main',self.src);self.heads=[]
  for i in range(3):
   (self.src/'file').write_text(str(i));git('-C',self.src,'add','file');git('-C',self.src,'-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-m',str(i));self.heads.append(git('-C',self.src,'rev-parse','HEAD'))
  git('-C',self.src,'tag','v1.0.0',self.heads[0]);git('-C',self.src,'tag','v1.0.1',self.heads[1]);self.url='https://github.com/fixture/release.git';self.cache=self.root/'cache';self.cache.mkdir();self.repo=self.cache/'fixture-releases.git';self.record={'name':'fixture','url':self.url,'baseline':'v1.0.0','pinned_baseline_commit':self.heads[0]}
 def local(self,command,*a,**kw):return run([self.src.as_uri() if x==self.url else x for x in command],*a,**kw)
 def check(self):
  with patch.object(m.subprocess,'run',side_effect=self.local):return m.check(self.record,self.cache)
 def test_moved_latest_retained_after_gc_and_legacy_refs(self):
  git('clone','--bare',self.src.as_uri(),self.repo);git('-C',self.repo,'update-ref','refs/5bsd/releases/v1.0.1',self.heads[1])
  first=self.check();git('-C',self.src,'tag','-f','v1.0.1',self.heads[2]);second=self.check();git('-C',self.repo,'gc','--prune=now')
  for r in (first,second):self.assertEqual(git('-C',self.repo,'rev-parse',r['retained_refs']['v1.0.1']),r['latest_commit'])
  self.assertEqual(git('-C',self.repo,'rev-parse','refs/5bsd/releases/v1.0.1'),self.heads[1]);self.assertEqual(git('-C',self.repo,'rev-list','--count',self.heads[2]),'3')
  self.assertLessEqual(datetime.fromisoformat(first['observation_started_at']),datetime.fromisoformat(first['observation_finished_at']))
 def test_nonbare_refused(self):
  git('clone',self.src.as_uri(),self.repo)
  with self.assertRaisesRegex(ValueError,'bare repository'):self.check()
 def test_changed_pinned_baseline_refused_before_fetch(self):
  git('-C',self.src,'tag','-f','v1.0.0',self.heads[2])
  with self.assertRaisesRegex(ValueError,'reviewed commit'):self.check()
  self.assertFalse(self.repo.exists())
 def test_fresh_bounded_snapshot_and_discovery_label(self):
  del self.record['pinned_baseline_commit'];r=self.check();self.assertEqual(r['baseline_identity'],'UNPINNED_DISCOVERY_ONLY');self.assertTrue(r['shallow_repository']);self.assertEqual(r['ancestry'],'NOT_ASSESSED');self.assertEqual(r['compatibility'],'NOT_TESTED')
 def test_replacement_objects_do_not_spoof_selected_identity(self):
  git('clone','--bare',self.src.as_uri(),self.repo);git('-C',self.repo,'replace',self.heads[1],self.heads[2]);r=self.check()
  self.assertEqual(r['latest_commit'],self.heads[1]);self.assertEqual(git('--no-replace-objects','-C',self.repo,'rev-parse',r['retained_refs']['v1.0.1']+'^{commit}'),self.heads[1])
 def test_failed_atomic_fetch_publishes_no_partial_observations(self):
  git('clone','--bare',self.src.as_uri(),self.repo)
  before=git('-C',self.repo,'for-each-ref','--format=%(refname) %(objectname)')
  def advertised_missing(command,*a,**kw):
   result=self.local(command,*a,**kw)
   if 'ls-remote' in command:
    result.stdout=result.stdout.replace(self.heads[1]+'\trefs/tags/v1.0.1','f'*40+'\trefs/tags/v1.0.1')
   return result
  with patch.object(m.subprocess,'run',side_effect=advertised_missing):
   with self.assertRaises(subprocess.CalledProcessError):m.check(self.record,self.cache)
  self.assertEqual(git('-C',self.repo,'for-each-ref','--format=%(refname) %(objectname)'),before)
  self.assertEqual(git('-C',self.repo,'for-each-ref','--format=%(refname)','refs/5bsd/release-observations'),'')
if __name__=='__main__':unittest.main()
