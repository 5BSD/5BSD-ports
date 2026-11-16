#!/usr/bin/env python3.12
import importlib.util
import json
from pathlib import Path
import shlex
import subprocess
import tempfile
from types import SimpleNamespace
import unittest

HERE=Path(__file__).resolve().parent

def load(name,file):
 spec=importlib.util.spec_from_file_location(name,HERE/file)
 module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module

g=load('g','proxy-integrated-gates.py')
b=load('b','build-kube-proxy-package.py')
n=load('n','proxy-native-provenance.py')

class Tests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.root=Path(self.tmp.name);self.args=SimpleNamespace()
  for name,(tier,relative,_,_) in g.TIERS.items():
   directory=self.root/'source'/relative;directory.mkdir(parents=True,exist_ok=True)
   file=directory/'fixture.go';file.write_text('package fixture\n')
   required=b.P1_TESTS|n.NATIVE_TESTS|g.load_gate().NATIVE_REQUIRED
   if name=='pf-nocgo':required=(required-g.load_gate().NATIVE_REQUIRED)|{'TestUDPUnsupportedNativePathsFailClosed'}
   if name=='app':required=g.APP_REQUIRED
   record=self.root/(name+'.json')
   record.write_text(json.dumps({'schema':1,'tier':tier,'go_files':{'fixture.go':g.sha(file)},'required_tests':sorted(required)}))
   setattr(self.args,name.replace('-','_')+'_review',record)
   setattr(self.args,name.replace('-','_')+'_review_sha256',g.sha(record))
 def specs(self):return g.review_specs(self.args,True,b.P1_TESTS,n.NATIVE_TESTS)
 def change(self,name,change):
  key=name.replace('-','_');path=getattr(self.args,key+'_review');data=json.loads(path.read_text());change(data);path.write_text(json.dumps(data));setattr(self.args,key+'_review_sha256',g.sha(path))
 def test_exact_sources_and_extra_source_rejection(self):
  specs=self.specs();g.verify_sources(self.root/'source',specs)
  (self.root/'source/pkg/proxy/pf/extra.go').write_text('package fixture\n')
  with self.assertRaises(ValueError):g.verify_sources(self.root/'source',specs)
 def test_missing_wrong_tier_and_hash(self):
  for key in ('pf_cgo','pf_nocgo','app'):
   original=getattr(self.args,key+'_review_sha256');setattr(self.args,key+'_review_sha256',None)
   with self.assertRaises(ValueError):self.specs()
   setattr(self.args,key+'_review_sha256',original)
  self.change('app',lambda x:x.update(tier='freebsd-cgo'))
  with self.assertRaises(ValueError):self.specs()
  self.change('app',lambda x:x.update(tier='freebsd-app'))
  self.args.app_review_sha256='0'*64
  with self.assertRaises(ValueError):self.specs()
 def test_missing_malformed_required_and_legacy_reject(self):
  self.change('app',lambda x:x.update(required_tests=['TestPFUDPCleanupRequiresNodeCIDRWatchdog']))
  with self.assertRaises(ValueError):self.specs()
  self.change('app',lambda x:x.update(required_tests=[{}]))
  with self.assertRaises(ValueError):self.specs()
  with self.assertRaises(ValueError):g.review_specs(self.args,False,set(),set())
  self.assertEqual(g.review_specs(SimpleNamespace(),False,set(),set()),{})
 def test_review_and_source_drift(self):
  specs=self.specs();self.args.app_review.write_text('{}')
  with self.assertRaises(ValueError):g.verify_sources(self.root/'source',specs)
 def test_real_clean_environment_tier_override(self):
  spec=self.specs()['pf-nocgo']
  base=['make','GO_ENV=CGO_ENABLED=1 CGO_ENABLED=1 GOOS=linux GOMAXPROCS=1 CC=/pinned/wrapper FIVEBSD_NATIVE_CC_CONFIG=/private/config GOCACHE=/private/cache GOTMPDIR=/private/tmp','GO_BUILDFLAGS=-v','CGO_ENABLED=1']
  argv=g.tier_make(base,spec,16)
  fields=shlex.split(next(a[7:] for a in argv if a.startswith('GO_ENV=')))
  self.assertEqual(sum(f.startswith('CGO_ENABLED=') for f in fields),1)
  observed=subprocess.check_output(['/usr/bin/env','-i',*fields,'/usr/bin/env'],text=True)
  for line in ('CGO_ENABLED=0','GOOS=freebsd','GOMAXPROCS=16','CC=/pinned/wrapper','GOTMPDIR=/private/tmp','FIVEBSD_NATIVE_CC_CONFIG=/private/config'):
   self.assertIn(line,observed.splitlines())
  self.assertIn('GO_BUILDFLAGS=-v',argv)
  expanded='/usr/bin/env -i '+' '.join(fields)+' go test -json -mod=vendor -count=1 -p=16 ./pkg/proxy/pf'
  g.verify_expanded(expanded,spec,16)
  with self.assertRaises(ValueError):g.verify_expanded(expanded.replace('-json',''),spec,16)
  with self.assertRaises(ValueError):g.tier_make(['make'],spec,16)
 def test_workspace_mutation_addition_and_removal(self):
  root=self.root/'module';(root/'vendor').mkdir(parents=True)
  for name in ('go.mod','go.sum','vendor/modules.txt'):(root/name).write_text('fixture')
  initial=g.module_identity(root);g.verify_module_identity(root,initial)
  (root/'go.work').write_text('workspace')
  with self.assertRaises(ValueError):g.verify_module_identity(root,initial)
  for name in ('go.work','go.work.sum'):
   (root/name).write_text('original')
  pinned=g.module_identity(root)
  for name in ('go.work','go.work.sum'):
   (root/name).write_text('changed')
   with self.assertRaises(ValueError):g.verify_module_identity(root,pinned)
   (root/name).write_text('original')
   (root/name).unlink()
   with self.assertRaises(ValueError):g.verify_module_identity(root,pinned)
   (root/name).write_text('original')
  g.verify_module_identity(root,pinned)
 def test_actual_named_test_evidence_required(self):
  package=b.PF_PACKAGE
  def event(action,test=None,pkg=package):return json.dumps(dict(Action=action,Package=pkg,**({'Test':test} if test else {})))
  good='\n'.join([event('run','TestOne'),event('pass','TestOne'),event('pass')])
  self.assertEqual(b.verify_go_tests(good,required={'TestOne'}),['TestOne'])
  for log in ('',event('pass'),good.replace(package,'wrong/package'),good.replace('"pass", "Package":','"skip", "Package":',1),good.rsplit('\n',1)[0]):
   with self.assertRaises(ValueError):b.verify_go_tests(log,required={'TestOne'})
  with self.assertRaises(ValueError):b.verify_go_tests(good,required={'TestOne','TestMissing'})

if __name__=='__main__':unittest.main()
