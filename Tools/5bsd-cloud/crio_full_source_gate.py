"""Full vendored source and actual Go/Ginkgo result gates; no native execution on import."""
import hashlib,json,os,re,subprocess
from pathlib import Path

def sha(p):
 with Path(p).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def tree(root):
 root=Path(root); result={}
 for base,dirs,files in os.walk(root,followlinks=False):
  kept=[]
  for d in sorted(dirs):
   p=Path(base)/d
   if d=='.git':continue
   if p.is_symlink():
    if p.parent==root and d==root.name and p.resolve()==root.resolve():continue
    if not p.resolve().is_relative_to(root.resolve()):raise ValueError('external source symlink')
    result[str(p.relative_to(root))]={'symlink':os.readlink(p)}
   else:kept.append(d)
  dirs[:]=kept
  for name in sorted(files):
   p=Path(base)/name
   if name.endswith(('.orig','.rej')):continue
   if p.is_symlink():
    if not p.resolve().is_relative_to(root.resolve()):raise ValueError('external source symlink')
    result[str(p.relative_to(root))]={'symlink':os.readlink(p)}
   else:result[str(p.relative_to(root))]=sha(p)
 return result

def verify_source(root,record):
 actual=tree(root)
 if actual!=record['source_files']:raise ValueError('full source input mismatch')
 for name in ('go.mod','go.sum','vendor/modules.txt'):
  if name not in actual:raise ValueError('missing real module input '+name)
 for name in ('go.work','go.work.sum'):
  if (name in actual)!=record['workspace_presence'][name]:raise ValueError('workspace resolution drift')

def verify_go(path,package,required):
 events=[json.loads(x) for x in Path(path).read_text().splitlines() if x.strip()]
 if any(e.get('Action')=='fail' for e in events):raise ValueError('Go failure')
 if not any(e.get('Package')==package and e.get('Action')=='pass' and not e.get('Test') for e in events):raise ValueError('package did not pass')
 for name in required:
  rows=[e for e in events if e.get('Package')==package and e.get('Test')==name]
  if not any(e.get('Action')=='run' for e in rows) or not any(e.get('Action')=='pass' for e in rows) or any(e.get('Action')=='skip' for e in rows):raise ValueError('missing executed Go PASS: '+name)

def verify_ginkgo(path,required):
 reports=json.loads(Path(path).read_text())
 if not isinstance(reports,list) or not reports or any(not r.get('SuiteSucceeded') for r in reports):raise ValueError('Ginkgo suite failure')
 specs=[s for r in reports for s in r.get('SpecReports',[])]
 for hierarchy,leaf in required:
  rows=[s for s in specs if hierarchy in (s.get('ContainerHierarchyTexts') or []) and s.get('LeafNodeText')==leaf]
  if len(rows)!=1 or rows[0].get('State')!='passed':raise ValueError('missing executed Ginkgo PASS: '+hierarchy+' / '+leaf)

def verify_revision(record, expected_revision):
 if type(expected_revision) is not int or expected_revision < 0 or type(record.get('revision')) is not int or record['revision'] != expected_revision:
  raise ValueError('candidate revision does not match port revision')
 if record.get('status') != 'SOURCE_ONLY_NOT_COMPILED_NOT_RUN':raise ValueError('unexpected candidate status')

def verify_tiers(tiers):
 if not isinstance(tiers,list) or not tiers:raise ValueError('nonempty qualification tiers required')
 names=set()
 for tier in tiers:
  if not isinstance(tier,dict):raise ValueError('invalid qualification tier')
  name=tier.get('name')
  if not isinstance(name,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]*',name) or name in names:raise ValueError('invalid or duplicate tier name')
  names.add(name)
  for key in ('package','target','run'):
   if not isinstance(tier.get(key),str) or not tier[key].strip():raise ValueError('invalid tier '+key)
  tests=tier.get('required_tests')
  if not isinstance(tests,list) or not tests or any(not isinstance(x,str) or not x.strip() for x in tests) or len(set(tests))!=len(tests):raise ValueError('named Go tests required')
  if 'extra_tags' in tier and tier['extra_tags'] != ['criostats_test']:raise ValueError('unsupported extra tags')
  if 'ginkgo' in tier:
   specs=tier['ginkgo']
   if not isinstance(specs,list) or not specs or any(not isinstance(x,list) or len(x)!=2 or any(not isinstance(y,str) or not y.strip() for y in x) for x in specs):raise ValueError('named Ginkgo specs required')
   if len({tuple(x) for x in specs})!=len(specs) or not isinstance(tier.get('focus'),str) or not tier['focus'].strip():raise ValueError('invalid Ginkgo qualification tier')

def qualify(source,work,env,cpus,record_path,expected_hash,expected_revision):
 record_path=Path(record_path)
 if sha(record_path)!=expected_hash:raise ValueError('review record hash mismatch')
 record=json.loads(record_path.read_text())
 verify_revision(record,expected_revision)
 source=Path(source);work=Path(work)
 verify_source(source,record)
 verify_tiers(record.get('tiers'))
 commands=[]
 test_env=dict(env,CGO_ENABLED='1',GOOS='freebsd',GOTOOLCHAIN='local',GOPROXY='off',GOSUMDB='off',GOWORK='off',GOMAXPROCS=str(cpus),GOCACHE=str(work/'go-cache'),GOTMPDIR=str(work/'go-tmp'))
 for key in ('GOCACHE','GOTMPDIR'):Path(test_env[key]).mkdir(exist_ok=True)
 for tier in record['tiers']:
  verify_source(source,record)
  log=work/(tier['name']+'.go.json'); ginkgo=work/(tier['name']+'.ginkgo.json')
  tags=['test','containers_image_openpgp','containers_image_ostree_stub'] + tier.get('extra_tags',[])
  command=['nice','-n','20','/usr/local/bin/go126','test','-mod=vendor','-trimpath','-count=1','-json','-p',str(cpus),'-tags='+','.join(tags),'-run',tier['run'],tier['target']]
  if tier.get('ginkgo'):command+=['-args','-ginkgo.focus='+tier['focus'],'-ginkgo.json-report='+str(ginkgo)]
  with log.open('xb') as out, (work/(tier['name']+'.stderr')).open('xb') as err:
   subprocess.run(command,cwd=source,env=test_env,stdout=out,stderr=err,check=True)
  verify_source(source,record)
  verify_go(log,tier['package'],tier['required_tests'])
  if tier.get('ginkgo'):verify_ginkgo(ginkgo,tier['ginkgo'])
  commands.append({'command':command,'log_sha256':sha(log),'stderr_sha256':sha(work/(tier['name']+'.stderr')),'ginkgo_report_sha256':sha(ginkgo) if tier.get('ginkgo') else None,'required_tests':tier['required_tests'],'required_specs':tier.get('ginkgo',[]),'result':'PASS'})
 if sha(record_path)!=expected_hash:raise ValueError('review record changed')
 return commands
