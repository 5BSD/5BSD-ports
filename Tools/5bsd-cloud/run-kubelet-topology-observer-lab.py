#!/usr/bin/env python3.12
"""Prepare or execute a pinned native observer on an identified standalone VM.

No builds, runtime installation, mounts, policy changes or automatic cleanup.
Bulk provenance verification must run outside timed guest qualification.
"""
import argparse
import hashlib
import importlib.util
import inspect
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import uuid


def require(ok, message):
    if not ok:raise ValueError(message)


def sha(path):
    with Path(path).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()


def module(path, name):
    spec=importlib.util.spec_from_file_location(name,path)
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m


def hexhash(value):
    require(isinstance(value,str) and re.fullmatch('[0-9a-f]{64}',value),'explicit SHA256 required')
    return value


def verify_input_identities(pinned):
    require(all(sha(path)==digest for path,digest in pinned.items()),'input identity changed; raw evidence retained, no rerun')


def validate_guest(c):
    for field in ('hostname','hostuuid'):
        require(isinstance(c[field],str) and re.fullmatch('[A-Za-z0-9][A-Za-z0-9.-]*',c[field]),'invalid '+field)
    require(type(c['ssh_port']) is int and 1024<=c['ssh_port']<=65535,'forwarded lab port required')
    for field in ('key','known_hosts'):
        path=Path(c[field]).resolve()
        require(path.is_relative_to('/usr/obj') and path.is_file(),'pinned lab SSH file required: '+field)


def verify_build(receipt, receipt_sha, package_receipt, ports, here):
    require(sha(receipt)==hexhash(receipt_sha),'observer receipt identity differs')
    r=json.loads(receipt.read_text())
    require(r.get('result')=='BUILT_NOT_RUN','completed observer build required')
    for stage in ('checksum','patch','compile'):
        require(r.get(stage)=='PASS','missing '+stage)
        require((receipt.parent/(stage+'.log')).is_file(),'missing '+stage+' log')
    builder=here/'build-kubelet-topology-observer.py'
    deployer=here/'deploy-kubelet-package-lab.py'
    expected={str(p.resolve()) for p in (builder,deployer,here/'build-kubelet-package.py',package_receipt,ports/'Mk/Uses/go.mk',ports/'Mk/bsd.port.mk')}
    require(set(r['input_sha256'])==expected,'unexpected/missing build provenance inputs')
    for path,digest in r['input_sha256'].items():require(sha(path)==hexhash(digest),'changed build input: '+path)
    require(sha(receipt.parent/'builder.py')==sha(builder),'saved observer builder differs')
    b=module(builder,'observer_builder');d=module(deployer,'kubelet_deployer')
    proof=d.verify(package_receipt,ports)
    require(proof==r['qualified_package'],'qualified package proof differs')
    source=b.source_path(r['source'],receipt.parent)
    for name,field in [('observer.go','observer_source_sha256'),('source-manifest.json','source_manifest_sha256'),
                       ('binary-build-info.txt','binary_build_info_sha256'),('go-environment.json','go_environment_sha256'),
                       ('port-build-environment.txt','port_build_environment_sha256'),('port-compile-plan.txt','port_compile_plan_sha256')]:
        require(sha(receipt.parent/name)==hexhash(r[field]),'changed build artifact: '+name)
    require(hashlib.sha256(b.OBSERVER.encode()).hexdigest()==r['observer_source_sha256'],'observer implementation differs')
    require(b.source_manifest(source)==json.loads((receipt.parent/'source-manifest.json').read_text()),'compiled source tree changed')
    require(sha(source/'go.work')==r['workspace_sha256'],'workspace changed')
    b.validate_build_metadata((receipt.parent/'binary-build-info.txt').read_text())
    binary=Path(r['binary_path']).resolve()
    require(binary==receipt.parent/'topology-observer' and not (receipt.parent/'topology-observer').is_symlink(),'unexpected observer binary')
    require(sha(binary)==hexhash(r['binary_sha256']),'observer binary differs')
    return {'receipt_sha256':receipt_sha,'binary_path':str(binary),'binary_sha256':r['binary_sha256'],
            'package_proof':proof,'builder_sha256':sha(builder)}


def verify_oracle(preflight, summary_sha, oracle_sha, guest):
    require(sha(preflight/'summary.json')==hexhash(summary_sha),'preflight summary changed')
    summary=json.loads((preflight/'summary.json').read_text())
    require(all(summary[field]==guest[field] for field in ('hostname','hostuuid')),'preflight targets a different guest')
    require(summary['cpus']==2 and summary['mac_capability_enforce']==1,'preflight guest prerequisites differ')
    for name,digest in summary['evidence_sha256'].items():
        require(Path(name).name==name and sha(preflight/name)==hexhash(digest),'preflight raw evidence changed')
    require(sha(preflight/'oracle.json')==hexhash(oracle_sha),'independent oracle changed')
    oracle=json.loads((preflight/'oracle.json').read_text())
    require(len(oracle['online'])==2,'two-CPU oracle required')
    return oracle


def verify_collector(receipt, digest, here):
    require(sha(receipt)==hexhash(digest),'collector receipt changed')
    r=json.loads(receipt.read_text());require(r.get('result')=='PASS','collector build incomplete')
    binary=receipt.parent/'pf-state-inventory'
    for path,field in ((binary,'binary_sha256'),(receipt.parent/'pf-state-inventory.c','source_sha256'),(here/'pf-state-inventory.c','source_sha256'),(Path('/usr/include/net/pfvar.h'),'installed_pf_header_sha256')):
        require(not path.is_symlink() and sha(path)==hexhash(r[field]),'collector artifact changed: '+str(path))
    require(r['installed_pf_header_sha256']==r['source_pf_header_sha256'],'collector PF ABI header mismatch')
    return {'binary_path':str(binary),'binary_sha256':r['binary_sha256'],'pf_header_sha256':r['installed_pf_header_sha256'],'receipt_sha256':digest,'source_sha256':r['source_sha256'],
            'scope':'pinned existing collector binary/source and pfvar.h; transitive build headers not retrospectively proven'}


def verify_identity(path,digest,guest,collector):
    require(sha(path)==hexhash(digest),'kernel identity preflight changed')
    r=json.loads(path.read_text())
    require(all(r[k]==guest[k] for k in ('hostname','hostuuid')),'foreign kernel preflight')
    require(set(r['kernel'])=={'kern.version','kern.boottime','kern.bootfile'} and all(type(v) is str and v.strip() for v in r['kernel'].values()),'missing kernel identity')
    require(r['pf_header_sha256']==collector['pf_header_sha256'],'guest PF ABI header differs')
    return r


def inventory(value):
    import ipaddress
    require(type(value.get('schema_version')) is int and value['schema_version']==1 and value.get('collector')=='5bsd-pf-state-inventory-v1','inventory schema')
    require(value.get('complete') is True and value.get('atomic_with_rules') is False and value.get('clock')=='guest-monotonic','incomplete inventory')
    require(type(value.get('record_size')) is int and value['record_size']==264,'unexpected native state ABI record size')
    def integer(v,lo,hi):require(type(v) is int and lo<=v<=hi,'invalid inventory integer');return v
    def stamp(name):
        t=value[name];return (integer(t['seconds'],0,2**63-1),integer(t['nanoseconds'],0,999999999))
    require(stamp('collection_started')<=stamp('collection_finished'),'inventory clock reversed')
    require(type(value['states']) is list and len(value['states'])<65536,'invalid state count')
    out={}
    for s in value['states']:
        for name,width in (('id',16),('creator_id',8)):
            require(type(s[name]) is str and re.fullmatch('[0-9a-f]{'+str(width)+'}',s[name]) and int(s[name],16)!=0,'invalid state identity')
        identity=(s['id'],s['creator_id']);require(identity not in out,'duplicate state identity')
        require(s['direction'] in ('in','out') and type(s['interface']) is str and 0<len(s['interface'])<=16,'invalid state ownership')
        keys=[]
        for name in ('wire','stack'):
            k=s[name];family=integer(k['family'],4,6);require(family in (4,6),'unsupported key family')
            require(k['raw_family']==(2 if family==4 else 28) and type(k['raw_family']) is int,'native family differs')
            require(type(k['addresses']) is list and len(k['addresses'])==2 and type(k['ports']) is list and len(k['ports'])==2,'incomplete key')
            addresses=[]
            for address in k['addresses']:
                require(type(address) is str,'invalid address');ip=ipaddress.ip_address(address);require(ip.version==family,'address family differs');addresses.append(str(ip))
            keys.append((family,k['raw_family'],integer(k['rdomain'],0,65535),tuple(addresses),tuple(integer(v,0,65535) for v in k['ports'])))
        for field in ('age_seconds','expires_in_seconds','timeout_class'):integer(s[field],0,2**32-1)
        out[identity]=(integer(s['protocol'],0,255),s['interface'],s['direction'],tuple(keys))
    return out


def preserve_states(before,after,connection):
    import ipaddress
    b=inventory(before);a=inventory(after)
    fields=connection.split();require(len(fields)==4,'missing SSH connection identity')
    endpoints={(str(ipaddress.ip_address(fields[0])),int(fields[1])),(str(ipaddress.ip_address(fields[2])),int(fields[3]))}
    require(len(endpoints)==2 and all(1<=p<=65535 for _,p in endpoints),'invalid management tuple')
    management=[ident for ident,s in b.items() if s[0]==6 and any(set(zip(k[3],k[4]))==endpoints for k in s[3])]
    require(management,'current management SSH state missing from baseline')
    require(all(ident in a for ident in b),'baseline states disappeared; natural expiry possible, preservation inconclusive')
    require(all(a[ident]==state for ident,state in b.items()),'baseline state keys/ownership changed')
    require((before['collection_finished']['seconds'],before['collection_finished']['nanoseconds'])<=(after['collection_started']['seconds'],after['collection_started']['nanoseconds']),'inventory snapshots overlap/reverse')
    return {'baseline_count':len(b),'preserved_count':len(b),'new_identities':[list(v) for v in sorted(a.keys()-b.keys())],'management_identities':[list(v) for v in management],
            'scope':'baseline id/creator/protocol/interface/direction/both keys; lifetimes, timeout class and pfctl counters observed only; flags not exported'}


# Executed only in the selected guest, in a fresh private staging directory.
# All subprocesses below are read-only except the observer's private evidence.
REMOTE = r'''
import hashlib,json,os,signal,subprocess,sys,time
from pathlib import Path
c=json.loads(sys.argv[1]);d=Path(c['directory']);result={'result':'RUNNING','observer_started':False,'borrowed_state_version':2}
def save():
 p=d/'result.tmp';p.write_text(json.dumps(result,indent=2)+'\n');p.replace(d/'result.json')
def command(argv):
 r=subprocess.run(argv,capture_output=True,text=True,timeout=60)
 if r.returncode:
  result.setdefault('command_failures',[]).append({'argv':argv,'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr})
  raise RuntimeError(str(argv)+' exit '+str(r.returncode)+': '+r.stderr)
 return r.stdout

def absent(name):
 r=subprocess.run(['pgrep','-x',name],capture_output=True,text=True,timeout=60)
 if r.returncode!=1:raise RuntimeError(name+' must be absent, pgrep exit '+str(r.returncode))

def identity():
 if not Path('/tests/5bsd-cloud-disposable').is_file():raise RuntimeError('missing marker')
 if command(['hostname']).strip()!=c['hostname']:raise RuntimeError('hostname changed')
 if command(['sysctl','-n','kern.hostuuid']).strip()!=c['hostuuid']:raise RuntimeError('hostuuid changed')
 for key,want in [('kern.smp.cpus','2'),('kern.mac_capability_isolation.enforce','1')]:
  if command(['sysctl','-n',key]).strip()!=want:raise RuntimeError(key+' differs')
 for key,want in c['kernel'].items():
  if command(['sysctl','-n',key]).strip()!=want:raise RuntimeError(key+' changed')
 with Path('/usr/include/net/pfvar.h').open('rb') as f:
  if hashlib.file_digest(f,'sha256').hexdigest()!=c['collector']['pf_header_sha256']:raise RuntimeError('guest PF header changed')
 absent('kubelet');absent('critest')

def snapshot():
 identity()
 pid=command(['pgrep','-x','crio']).strip()
 if not pid.isdigit():raise RuntimeError('single CRI-O process required')
 state={'kernel':{key:command(['sysctl','-n',key]).strip() for key in c['kernel']},'crio_pid':pid,'crio_process':command(['ps','-p',pid,'-o','ppid=','-o','lstart=','-o','command='])}
 if not state['crio_process'].strip():raise RuntimeError('CRI-O vanished')
 queries={'pf_rules':['pfctl','-sr'],'pf_ether_rules':['pfctl','-s','ethernet'],'pf_states':['pfctl','-ss'],'pf_states_verbose':['pfctl','-ss','-vv'],'pf_anchors':['pfctl','-s','Anchors'],
          'pf_anchor_rules':['pfctl','-a','*','-sr'],'pf_anchor_ether_rules':['pfctl','-a','*','-s','ethernet'],'pf_nested_anchors':['pfctl','-a','*','-s','Anchors'],
          'jails':['jls','-n','jid','name'],'mounts':['mount','-p']}
 for name,args in queries.items():state[name]=command(args)
 for kind,args in [('pods',['pods','-q']),('containers',['ps','-a','-q'])]:
  state[kind]=sorted(command(['crictl','--timeout','30s','--runtime-endpoint','unix:///var/run/crio/crio.sock',*args]).split())
 files=[Path('/usr/local/bin/crio'),Path('/usr/local/bin/kubelet'),Path('/var/db/kubelet/config.yaml'),Path('/etc/pf.conf')]
 for directory in ('/usr/local/etc/crio','/usr/local/etc/cni/net.d','/usr/local/etc/kubernetes'):
  root=Path(directory)
  if root.is_dir():files.extend(sorted(root.rglob('*')))
  else:files.append(root)
 state['file_hashes']={}
 for path in files:
  if path.is_file():
   with path.open('rb') as f:state['file_hashes'][str(path)]=hashlib.file_digest(f,'sha256').hexdigest()
  elif not path.exists():state['file_hashes'][str(path)]='ABSENT'
 return state

try:
 if not d.is_dir() or d.is_symlink() or d.stat().st_uid!=0 or d.stat().st_mode & 0o077:raise RuntimeError('unsafe private directory')
 binary=d/'observer'
 if binary.is_symlink():raise RuntimeError('observer symlink')
 with binary.open('rb') as f:digest=hashlib.file_digest(f,'sha256').hexdigest()
 if digest!=c['binary_sha256']:raise RuntimeError('transferred binary hash differs')
 collector=d/'inventory'
 if collector.is_symlink():raise RuntimeError('collector symlink')
 with collector.open('rb') as f:
  if hashlib.file_digest(f,'sha256').hexdigest()!=c['collector']['binary_sha256']:raise RuntimeError('collector binary differs')
 collector.chmod(0o500)
 save();before=snapshot();result['before']=before;save()
 result['ssh_connection']=os.environ.get('SSH_CONNECTION','')
 result['states_before']=json.loads(command([str(collector)]));inventory(result['states_before']);save()
 binary.chmod(0o500)
 with (d/'machine.json').open('wb') as out,(d/'observer.stderr').open('wb') as err:
  process=subprocess.Popen([str(binary),'--expected-hostname',c['hostname'],'--expected-hostuuid',c['hostuuid']],stdout=out,stderr=err,start_new_session=True)
  result.update(observer_started=True,observer_pid=process.pid);save()
  try:code=process.wait(timeout=c['observer_deadline'])
  except subprocess.TimeoutExpired:
   result['observer_timeout']=True;save()
   try:os.killpg(process.pid,signal.SIGKILL)
   except ProcessLookupError:pass
   try:process.wait(timeout=30)
   except subprocess.TimeoutExpired:result['observer_cleanup']='unconfirmed';save()
   raise RuntimeError('observer deadline exceeded; no retry')
 result['observer_exit']=code
 result['machine_stdout']=(d/'machine.json').read_text()
 result['observer_stderr']=(d/'observer.stderr').read_text()
 result['states_after']=json.loads(command([str(collector)]))
 result['after']=snapshot()
 with collector.open('rb') as f:
  if hashlib.file_digest(f,'sha256').hexdigest()!=c['collector']['binary_sha256']:raise RuntimeError('collector changed')
 with binary.open('rb') as f:after_digest=hashlib.file_digest(f,'sha256').hexdigest()
 if after_digest!=c['binary_sha256']:raise RuntimeError('observer binary changed during observation')
 for key in before:
  if key not in ('pf_states','pf_states_verbose') and before[key]!=result['after'][key]:raise RuntimeError('borrowed '+key+' differs; no automatic repair')
 if code!=0:raise RuntimeError('observer nonzero exit '+str(code))
 result['state_preservation']=preserve_states(result['states_before'],result['states_after'],result['ssh_connection'])
 result['result']='OBSERVATION_CAPTURED'
except Exception as error:
 result.update(result='INCONCLUSIVE_FAILURE',error=type(error).__name__+': '+str(error))
 if 'before' in result and 'after' not in result:
  try:
   result['states_after']=json.loads(command([str(collector)]));result['after']=snapshot()
  except Exception as capture_error:result['after_capture_error']=str(capture_error)
finally:
 save();print(json.dumps(result))
'''


# Identical validation on guest and host; no independent copied parser.
REMOTE='import re\n'+inspect.getsource(require)+inspect.getsource(inventory)+inspect.getsource(preserve_states)+REMOTE

def ssh(c):
    return ['ssh','-T','-i',c['key'],'-o','IdentitiesOnly=yes','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes',
            '-o','UserKnownHostsFile='+c['known_hosts'],'-o','ConnectTimeout=30','-o','ServerAliveInterval=15',
            '-o','ServerAliveCountMax=4','-p',str(c['ssh_port']),'root@127.0.0.1']


def guest_guard(c):
    q=shlex.quote
    return '\n'.join(['set -eu','test -f /tests/5bsd-cloud-disposable',
      'test "$(hostname)" = '+q(c['hostname']),'test "$(sysctl -n kern.hostuuid)" = '+q(c['hostuuid']),
      'test "$(sysctl -n kern.smp.cpus)" = 2','test "$(sysctl -n kern.mac_capability_isolation.enforce)" = 1',
      'absent() { status=0; pgrep -x "$1" >/dev/null || status=$?; test "$status" = 1; }',
      'absent kubelet','absent critest']+['test "$(sysctl -n '+key+')" = '+q(value) for key,value in c.get('kernel',{}).items()])


def validate_observation(result, checker, oracle):
    require(result.get('result')=='OBSERVATION_CAPTURED','guest did not complete observation/preservation')
    require(result.get('observer_started') is True and type(result.get('observer_exit')) is int and result.get('observer_exit')==0 and not result.get('observer_timeout'),'observer did not exit successfully')
    require(result.get('borrowed_state_version')==2,'unsupported borrowed-state version; historical evidence requires its original validator')
    expected={'kernel','crio_pid','crio_process','pf_rules','pf_ether_rules','pf_states','pf_states_verbose','pf_anchors','pf_anchor_rules','pf_anchor_ether_rules','pf_nested_anchors','jails','mounts','pods','containers','file_hashes'}
    require(set(result['before'])==expected and set(result['after'])==expected,'incomplete borrowed-state evidence')
    require(isinstance(result['before']['crio_pid'],str) and result['before']['crio_pid'].isdigit() and result['before']['crio_process'].strip(),'missing CRI-O identity')
    require(result['before']['mounts'].strip() and result['before']['file_hashes'],'empty borrowed-state evidence')
    require(all(result['before'][key]==result['after'][key] for key in expected-{'pf_states','pf_states_verbose'}),'borrowed state changed')
    result['state_preservation']=preserve_states(result['states_before'],result['states_after'],result['ssh_connection'])
    return checker.topology(json.loads(result['machine_stdout']),oracle)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('ports','work','build-report','package-report','preflight','guest-config','collector-report','identity-preflight'):p.add_argument('--'+name,type=Path,required=True)
    for name in ('build-report-sha256','preflight-summary-sha256','oracle-sha256','collector-report-sha256','identity-preflight-sha256'):p.add_argument('--'+name,required=True)
    p.add_argument('--observer-deadline',type=int,default=120);p.add_argument('--ssh-deadline',type=int,default=600)
    p.add_argument('--execute',action='store_true');a=p.parse_args()
    for name in ('ports','work','build_report','package_report','preflight','guest_config','collector_report','identity_preflight'):
        value=getattr(a,name).resolve();require(value.is_relative_to('/usr/obj'),'all inputs/evidence under /usr/obj required');setattr(a,name,value)
    require(not a.work.exists(),'new host evidence directory required')
    require(10<=a.observer_deadline<=300 and a.observer_deadline+180<=a.ssh_deadline<=900,'invalid bounded deadlines')
    here=Path(__file__).resolve().parent;c=json.loads(a.guest_config.read_text());validate_guest(c)
    proof=verify_build(a.build_report,a.build_report_sha256,a.package_report,a.ports,here)
    collector=verify_collector(a.collector_report,a.collector_report_sha256,here)
    identity=verify_identity(a.identity_preflight,a.identity_preflight_sha256,c,collector)
    oracle=verify_oracle(a.preflight,a.preflight_summary_sha256,a.oracle_sha256,c)
    checker_path=here/'check-kubelet-topology-lab.py';checker=module(checker_path,'topology_checker')
    checker.mapping(oracle['topology'])
    identity_inputs=[Path(__file__),checker_path,a.guest_config,Path(c['key']),Path(c['known_hosts']),a.build_report,a.package_report,a.collector_report,a.identity_preflight,a.preflight/'summary.json',a.preflight/'oracle.json']
    identity_inputs.extend(a.preflight/name for name in json.loads((a.preflight/'summary.json').read_text())['evidence_sha256'])
    pinned={str(x):sha(x) for x in identity_inputs}
    remote='/tmp/5bsd-topology-observer-'+uuid.uuid4().hex
    config=dict(c,kernel=identity['kernel'],collector=collector,directory=remote,binary_sha256=proof['binary_sha256'],observer_deadline=a.observer_deadline)
    os.umask(0o077);a.work.mkdir();(a.work/'runner.py').write_bytes(Path(__file__).read_bytes());(a.work/'remote.py').write_text(REMOTE)
    (a.work/'remote-config.json').write_text(json.dumps(config,indent=2)+'\n')
    (a.work/'oracle.json').write_text(json.dumps(oracle,indent=2)+'\n')
    report={'result':'PREPARED','scope':'native observation and exact supplied oracle mapping; not kubelet startup/static policy/performance qualification',
            'proof':proof,'collector_proof':collector,'identity_preflight_sha256':a.identity_preflight_sha256,'oracle_sha256':a.oracle_sha256,'preflight_summary_sha256':a.preflight_summary_sha256,
            'guest_directory':remote,'input_sha256':pinned,'commands':[],'live_run_verified':False}
    def save():
        tmp=a.work/'result.tmp';tmp.write_text(json.dumps(report,indent=2)+'\n');tmp.replace(a.work/'result.json')
    def run(command,label,data=None,stdin=None):
        argv=ssh(c)+['sh -c '+shlex.quote(command)];report['commands'].append(argv);save()
        with (a.work/(label+'.stdout')).open('wb') as out,(a.work/(label+'.stderr')).open('wb') as err:
            r=subprocess.run(argv,input=data,stdin=stdin,stdout=out,stderr=err,timeout=a.ssh_deadline)
        require(r.returncode==0,label+' SSH/remote exit '+str(r.returncode))
        return (a.work/(label+'.stdout')).read_text()
    save()
    if not a.execute:print(json.dumps(report,indent=2));return 0
    try:
        verify_input_identities(pinned)
        require(verify_build(a.build_report,a.build_report_sha256,a.package_report,a.ports,here)==proof,'build inputs changed')
        verify_oracle(a.preflight,a.preflight_summary_sha256,a.oracle_sha256,c)
        require(verify_collector(a.collector_report,a.collector_report_sha256,here)==collector,'collector changed')
        verify_identity(a.identity_preflight,a.identity_preflight_sha256,c,collector)
        report['result']='RUNNING';save()
        run(guest_guard(config)+'\numask 077\nmkdir '+shlex.quote(remote),'create')
        with Path(proof['binary_path']).open('rb') as binary:
            run(guest_guard(config)+'\ntest -d '+shlex.quote(remote)+'\ntest ! -e '+shlex.quote(remote+'/observer')+'\numask 077\ncat > '+shlex.quote(remote+'/observer'),'transfer',stdin=binary)
        with Path(collector['binary_path']).open('rb') as binary:
            run(guest_guard(config)+'\ntest -d '+shlex.quote(remote)+'\ntest ! -e '+shlex.quote(remote+'/inventory')+'\numask 077\ncat > '+shlex.quote(remote+'/inventory'),'transfer-collector',stdin=binary)
        command=guest_guard(config)+'\nexec python3.12 - '+shlex.quote(json.dumps(config))
        raw=run(command,'observation',data=REMOTE.encode())
        result=json.loads(raw);(a.work/'guest-result.json').write_text(json.dumps(result,indent=2)+'\n')
        verify_input_identities(pinned)
        report['post_observation_input_identity']='PASS'
        report['mapping']=validate_observation(result,checker,oracle)
        report['state_preservation']=result['state_preservation']
        (a.work/'machine.json').write_text(result['machine_stdout']);(a.work/'observer.stderr').write_text(result['observer_stderr'])
        report.update(result='NATIVE_MAPPING_AND_BORROWED_IDENTITIES_VERIFIED',live_run_verified=True,
                      borrowed_state_verified=True,guest_artifacts_retained=True)
    except Exception as error:
        report.update(result='INCONCLUSIVE_FAILURE',error=type(error).__name__+': '+str(error),
                      guest_artifacts_retained=True,instruction='inspect exact private guest directory; no retries or global cleanup')
    save();print(json.dumps(report,indent=2));return int(report['result']!='NATIVE_MAPPING_AND_BORROWED_IDENTITIES_VERIFIED')


if __name__=='__main__':raise SystemExit(main())
