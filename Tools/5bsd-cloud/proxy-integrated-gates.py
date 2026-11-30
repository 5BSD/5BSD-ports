"""Externally pinned source reviews and explicit full-package test tiers."""
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import shlex

GATE_SHA256 = '5ecd17d67130d15cf1fe7881f1022f9fe76798dc7933f53bc9e1e48191bcae2c'
TIERS = {
 'pf-cgo': ('freebsd-cgo','pkg/proxy/pf','k8s.io/kubernetes/pkg/proxy/pf',1),
 'pf-nocgo': ('freebsd-nocgo','pkg/proxy/pf','k8s.io/kubernetes/pkg/proxy/pf',0),
 'app': ('freebsd-app','cmd/kube-proxy/app','k8s.io/kubernetes/cmd/kube-proxy/app',1),
}
APP_REQUIRED = {'TestPFUDPCleanupRequiresNodeCIDRWatchdog', 'TestPFUDPCleanupForwardsActualNodePodCIDRs'}

def sha(path):
 return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def load_gate():
 path=Path(__file__).with_name('pf_source_gate.py')
 if sha(path)!=GATE_SHA256:raise ValueError('reviewed source gate changed')
 spec=importlib.util.spec_from_file_location('pf_source_gate_pinned',path)
 module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
 return module

def review_specs(args,native,p1,native_tests):
 result={}
 gate=load_gate()
 for name,(tier,relative,package,cgo) in TIERS.items():
  key=name.replace('-','_')
  path=getattr(args,key+'_review',None);pin=getattr(args,key+'_review_sha256',None)
  if not native:
   if path or pin:raise ValueError('integrated review records require native candidate mode')
   continue
  if not path or not pin or not re.fullmatch('[0-9a-f]{64}',pin) or sha(path)!=pin:
   raise ValueError('missing or mismatched externally pinned '+name+' review')
  proof=json.loads(Path(path).read_text())
  if proof.get('schema')!=1 or proof.get('tier')!=tier:raise ValueError('wrong '+name+' review tier')
  floor=set(p1)|set(native_tests)
  if name=='pf-cgo':floor|=gate.NATIVE_REQUIRED
  elif name=='pf-nocgo':floor-=gate.NATIVE_REQUIRED;floor.add('TestUDPUnsupportedNativePathsFailClosed')
  else:floor=set(APP_REQUIRED)
  tests=proof.get('required_tests')
  if not isinstance(tests,list) or not tests or any(not isinstance(n,str) or not re.fullmatch('Test[A-Za-z0-9_]+',n) for n in tests) or len(tests)!=len(set(tests)) or not floor<=set(tests):
   raise ValueError('missing/invalid mandatory '+name+' test names')
  if not isinstance(proof.get('go_files'),dict) or not proof['go_files']:raise ValueError('full package source review required')
  result[name]={'tier':tier,'relative':relative,'package':package,'cgo':cgo,'record':str(Path(path).resolve()),'sha256':pin,'floor':sorted(floor),'required':sorted(tests)}
 return result

def verify_sources(source,specs):
 gate=load_gate();source=Path(source)
 for spec in specs.values():
  required=gate.verify_go_package(source/spec['relative'],spec['record'],spec['sha256'],set(spec['floor']),spec['tier'])
  if required!=set(spec['required']):raise ValueError('review test set changed')
 return {name:{'record':s['record'],'sha256':s['sha256'],'tier':s['tier'],'required_tests':s['required']} for name,s in specs.items()}

def tier_make(base,spec,cpus):
 if cpus<1:raise ValueError('positive CPU count required')
 # bmake command-line += does not append makefile defaults. Preserve the entire
 # already-resolved environment, then replace selected assignments explicitly.
 goenv=[arg[len('GO_ENV='):] for arg in base if arg.startswith('GO_ENV=')]
 if len(goenv)!=1:raise ValueError('one resolved GO_ENV required')
 fields=shlex.split(goenv[0]);updates={'CGO_ENABLED':str(spec['cgo']),'GOMAXPROCS':str(cpus),'GOOS':'freebsd'}
 fields=[f for f in fields if f.split('=',1)[0] not in updates]
 fields += [k+'='+v for k,v in updates.items()]
 clean=[a for a in base if not a.startswith(('GO_ENV=','CGO_ENABLED=','GO_TESTTARGET=','GO_TESTFLAGS='))]
 return clean+['CGO_ENABLED='+str(spec['cgo']), 'GO_ENV='+' '.join(shlex.quote(f) for f in fields),
  'GO_TESTTARGET=./'+spec['relative'], 'GO_TESTFLAGS=-json -work -buildvcs=false -mod=vendor -count=1 -p='+str(cpus)]

def verify_expanded(text,spec,cpus):
 if '/usr/bin/env -i' not in text:raise ValueError('ports clean environment missing')
 for token in ('CGO_ENABLED='+str(spec['cgo']),'GOMAXPROCS='+str(cpus),'GOOS=freebsd','-mod=vendor','-count=1','-p='+str(cpus),'./'+spec['relative']):
  if token not in text:raise ValueError('expanded tier missing '+token)
 if '-json' not in text:raise ValueError('actual Go JSON required')


def module_identity(source):
 source=Path(source); result={}
 for name in ('go.mod','go.sum','vendor/modules.txt','go.work','go.work.sum'):
  path=source/name
  if not path.exists() and not path.is_symlink() and name in ('go.work','go.work.sum'):
   result[str(path)]=None
   continue
  if not path.is_file() or path.is_symlink():raise ValueError('regular module input required: '+name)
  result[str(path)]=sha(path)
 return result

def verify_module_identity(source,expected):
 if module_identity(source)!=expected:raise ValueError('module/workspace input changed')
