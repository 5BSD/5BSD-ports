#!/usr/bin/env python3.12
"""Build deterministic OCI workload fixtures for native and Linux testing."""
import argparse,gzip,hashlib,io,json,os,re,subprocess,tarfile
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--work',type=Path,required=True)
p.add_argument('--with-nnp',action='store_true',help='include ordinary and setuid privilege probes for disposable security tests')
p.add_argument('--with-udp',action='store_true',help='include static UDP/TCP service fixture and run its offline Go tests')
a=p.parse_args(); work=a.work.resolve()
if not work.is_relative_to('/usr/obj') or work.exists(): p.error('--work must be a new directory under /usr/obj')
work.mkdir(parents=True)

def atomic_json(path, value):
 temporary=path.with_name(path.name+'.tmp')
 temporary.write_text(json.dumps(value,indent=2)+'\n')
 temporary.replace(path)

record={'state':'RUNNING','commands':[]}
def persist(): atomic_json(work/'build.json',record)
def execute(command,env=None):
 index=len(record['commands'])
 entry={'argv':command,'stdout':f'{index:03d}.stdout','stderr':f'{index:03d}.stderr','exit':None}
 if env is not None: entry['env']={k:env[k] for k in ('CGO_ENABLED','GOARCH','GOOS','GOTOOLCHAIN','GOCACHE') if k in env}
 record['commands'].append(entry); persist()
 try:
  with (work/entry['stdout']).open('wb') as out, (work/entry['stderr']).open('wb') as err:
   completed=subprocess.run(command,env=env,stdout=out,stderr=err,check=False)
  entry['exit']=completed.returncode; persist()
  if completed.returncode: raise subprocess.CalledProcessError(completed.returncode,command)
 except BaseException as error:
  entry['error']=str(error); persist(); raise
 return (work/entry['stdout']).read_text()

UDP_TESTS = {
 'TestUDPReplyAndSourceTuple', 'TestWrongPeerCurrentTokenFailsBothExpectations',
 'TestOldTokenIgnored', 'TestUnexpectedLimitStructured', 'TestTimeoutAndSocketErrors',
 'TestUDPWriteAndDeadlineErrors', 'TestPersistentJSONSequence',
 'TestFailedProbeContinuesAndSummaryFails', 'TestInputAndEmptyCannotPass',
 'TestTokenFailureNoTraffic', 'TestAddressAndRequestValidation', 'TestTCPEchoExactAndBounded',
 'TestPersistentTCPUsesOneConnectionAndMonotonicSequence',
 'TestPersistentTCPBrokenStreamStopsWithoutReconnect',
 'TestPersistentTCPEchoRetainsByteAndHardDeadlineBounds',
 'TestPersistentTCPIdleRefreshNeverExtendsHardLifetime',
}

def udp_test_inventory(path):
 text=path.read_text()
 names=re.findall(r'^func (Test\w+)\(t \*testing\.T\) \{',text,re.M)
 declarations=re.findall(r'^func (Test\w+)\(',text,re.M)
 if len(names)!=16 or len(set(names))!=16 or set(names)!=UDP_TESTS or declarations!=names:
  raise RuntimeError('UDP fixture test declarations differ from reviewed16 inventory')
 return {'package':'command-line-arguments','required_tests':sorted(UDP_TESTS),
         'test_source_sha256':hashlib.sha256(path.read_bytes()).hexdigest()}

def udp_test_gate(raw):
 states={};started=False;finished=False
 for line in raw.splitlines():
  try: event=json.loads(line)
  except (ValueError,TypeError) as error: raise RuntimeError('invalid Go test JSON') from error
  if not isinstance(event,dict) or event.get('Package')!='command-line-arguments':
   raise RuntimeError('unexpected Go test package/event')
  action,test=event.get('Action'),event.get('Test')
  if finished: raise RuntimeError('Go events after package completion')
  if action in ('fail','skip'): raise RuntimeError('Go test/package failed or skipped')
  if test is not None:
   if not isinstance(test,str) or test.split('/')[0] not in UDP_TESTS or not started:
    raise RuntimeError('unreviewed test or test before package start')
   if action=='run':
    if test in states: raise RuntimeError('duplicate test run')
    states[test]='running'
   elif action=='pass':
    if states.get(test)!='running': raise RuntimeError('test pass without unique run')
    states[test]='passed'
   elif action in ('output','pause','cont'):
    if states.get(test) not in ('running','passed'): raise RuntimeError('event for unstarted test')
   else: raise RuntimeError('unknown test action')
  elif action=='start':
   if started: raise RuntimeError('duplicate package start')
   started=True
  elif action=='pass':
   if not started: raise RuntimeError('package pass without start')
   finished=True
  elif action=='output':
   if not started: raise RuntimeError('package output before start')
  else: raise RuntimeError('unknown package action')
 if not finished or {n for n in states if '/' not in n}!=UDP_TESTS or any(v!='passed' for v in states.values()):
  raise RuntimeError('missing required test execution or incomplete package/tests')
 return {'result':'PASS','package':'command-line-arguments','required_tests':sorted(UDP_TESTS),
         'executed_tests':sorted(states),'top_level_count':16,'subtest_count':sum('/' in n for n in states)}

try:
 source=Path(__file__).resolve().with_name('workload-probe.go')
 inputs=[Path(__file__).resolve(),source]
 if a.with_udp: inputs += [source.with_name(n) for n in ('udp-workload-probe.go','udp-workload-probe_test.go')]
 if a.with_nnp: inputs += [source.with_name(n) for n in ('nnp-probe.c','nnp-probe-linux.go')]
 initial={str(path):hashlib.sha256(path.read_bytes()).hexdigest() for path in inputs}
 record['inputs_sha256']=initial; persist()
 env=dict(os.environ,CGO_ENABLED='0',GOARCH='amd64',GOTOOLCHAIN='local',GOCACHE=str(work/'cache'))
 results={}
 udp_source=source.with_name('udp-workload-probe.go')
 if a.with_udp:
  host_os=execute(['go126','env','GOHOSTOS']).strip()
  inventory=udp_test_inventory(udp_source.with_name('udp-workload-probe_test.go'))
  atomic_json(work/'udp-test-inventory.json',inventory)
  record['udp_test_inventory']=inventory; persist()
  raw=execute(['nice','-n','20','go126','test','-json','-p',str(os.cpu_count()),'-count=1',str(udp_source),str(udp_source.with_name('udp-workload-probe_test.go'))],env=dict(env,GOOS=host_os))
  # execute already durably retains stdout/stderr even for a nonzero process.
  (work/'udp-tests.jsonl').write_text(raw)
  gate=udp_test_gate(raw)
  gate['stdout_sha256']=hashlib.sha256(raw.encode()).hexdigest()
  record['udp_test_gate']=gate; persist()
  results['udp_test_gate']=gate
  results['udp_tests']='PASS'
  results['udp_sources_sha256']={name:initial[str(source.with_name(name))] for name in ['udp-workload-probe.go','udp-workload-probe_test.go']}
 for target in ['freebsd','linux']:
  binary=work/('probe-'+target)
  execute(['nice','-n','20','go126','build','-p',str(os.cpu_count()),'-trimpath','-buildvcs=false','-ldflags=-buildid=','-o',str(binary),str(source)],env=dict(env,GOOS=target))
  # Go emits ELFOSABI_SYSV for Linux binaries.  FreeBSD's Linuxulator needs
  # the Linux brand before exec; the OCI config's os=linux does not brand the
  # executable inside the layer.
  if target=='linux': execute(['brandelf','-t','Linux',str(binary)])
  udp=None
  if a.with_udp:
   udp=work/('udp-probe-'+target)
   execute(['nice','-n','20','go126','build','-p',str(os.cpu_count()),'-trimpath','-buildvcs=false','-ldflags=-buildid=','-o',str(udp),str(udp_source)],env=dict(env,GOOS=target))
   if target=='linux': execute(['brandelf','-t','Linux',str(udp)])
  nnp=None
  if a.with_nnp:
   nnp=work/('nnp-'+target)
   if target=='freebsd':
    execute(['nice','-n','20','cc','-O2','-static','-Wall','-Wextra','-Werror','-o',str(nnp),str(source.with_name('nnp-probe.c'))])
   else:
    execute(['nice','-n','20','go126','build','-p',str(os.cpu_count()),'-trimpath','-buildvcs=false','-ldflags=-buildid=','-o',str(nnp),str(source.with_name('nnp-probe-linux.go'))],env=dict(env,GOOS=target))
    execute(['brandelf','-t','Linux',str(nnp)])
  tarbuf=io.BytesIO()
  with tarfile.open(fileobj=tarbuf,mode='w',format=tarfile.USTAR_FORMAT) as tar:
   for dirname in ['tmp','data','etc','dev']:
    info=tarfile.TarInfo(dirname);info.type=tarfile.DIRTYPE;info.mode=0o1777 if dirname=='tmp' else 0o755;tar.addfile(info)
   info=tarfile.TarInfo('probe');info.size=binary.stat().st_size;info.mode=0o755
   with binary.open('rb') as f: tar.addfile(info,f)
   if udp is not None:
    info=tarfile.TarInfo('udp-probe');info.size=udp.stat().st_size;info.mode=0o755
    with udp.open('rb') as f:tar.addfile(info,f)
   if nnp is not None:
    for name,mode in [('nnp',0o755),('nnp-suid',0o4755)]:
     info=tarfile.TarInfo(name);info.size=nnp.stat().st_size;info.mode=mode;info.uid=0;info.gid=0
     with nnp.open('rb') as f:tar.addfile(info,f)
  raw=tarbuf.getvalue(); compressed=gzip.compress(raw,mtime=0)
  root=work/('oci-'+target); (root/'blobs/sha256').mkdir(parents=True)
  def blob(data,media):
   digest=hashlib.sha256(data).hexdigest();(root/'blobs/sha256'/digest).write_bytes(data)
   return {'mediaType':media,'digest':'sha256:'+digest,'size':len(data)}
  def encode(data): return json.dumps(data,separators=(',',':'),sort_keys=True).encode()
  layer=blob(compressed,'application/vnd.oci.image.layer.v1.tar+gzip')
  config={'architecture':'amd64','os':target,'config':{'Cmd':['/probe','serve'],'Env':['PATH=/'],'WorkingDir':'/'},'rootfs':{'type':'layers','diff_ids':['sha256:'+hashlib.sha256(raw).hexdigest()]}}
  cfg=blob(encode(config),'application/vnd.oci.image.config.v1+json')
  manifest=blob(encode({'schemaVersion':2,'mediaType':'application/vnd.oci.image.manifest.v1+json','config':cfg,'layers':[layer]}),'application/vnd.oci.image.manifest.v1+json')
  descriptor=dict(manifest,annotations={'org.opencontainers.image.ref.name':'v1'},platform={'architecture':'amd64','os':target})
  (root/'index.json').write_bytes(encode({'schemaVersion':2,'manifests':[descriptor]}))
  (root/'oci-layout').write_bytes(encode({'imageLayoutVersion':'1.0.0'}))
  results[target]={'manifest':manifest['digest'],'binary_sha256':hashlib.sha256(binary.read_bytes()).hexdigest()}
  if udp is not None:results[target]['udp_binary_sha256']=hashlib.sha256(udp.read_bytes()).hexdigest()
  if nnp is not None:results[target]['nnp_binary_sha256']=hashlib.sha256(nnp.read_bytes()).hexdigest()
 if a.with_nnp:
  results['nnp_sources_sha256']={name:initial[str(source.with_name(name))] for name in ['nnp-probe.c','nnp-probe-linux.go']}
 results['source_sha256']=initial[str(source)]
 results['go_version']=execute(['go126','version']).strip()
 current={name:hashlib.sha256(Path(name).read_bytes()).hexdigest() for name in initial}
 if current != initial: raise RuntimeError('selected source or builder changed during build')
 results['inputs_sha256']=initial
 results['commands_record']='build.json'
 atomic_json(work/'images.json',results)
 record['state']='PASS'; persist()
 print(json.dumps(results,indent=2))
except BaseException as error:
 record['state']='FAIL'; record['error']=type(error).__name__+': '+str(error)
 (work/'images.json').unlink(missing_ok=True)
 persist()
 raise
