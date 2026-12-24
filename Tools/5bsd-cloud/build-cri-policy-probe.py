#!/usr/bin/env python3.12
"""Build only the native lab CRI client, inside an externally serialized slot."""
import argparse,hashlib,json,os,shutil,struct,subprocess,sys
from pathlib import Path

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def native_arch(machine):
 if machine not in ('amd64','aarch64'):raise ValueError('unsupported native machine architecture')
 return {'amd64':'amd64','aarch64':'arm64'}[machine]

def build_env(inherited,work,architecture,cpus):
 # Do not inherit compiler/toolchain injection, per-user Go configuration,
 # workspace resolution, GOFLAGS, GOARCH or architecture feature overrides.
 env={k:inherited[k] for k in ('HOME','USER','LOGNAME','LANG','TZ') if k in inherited}
 env.update(PATH='/usr/bin:/bin:/usr/local/bin',CGO_ENABLED='1',CC='/usr/bin/cc',CXX='/usr/bin/c++',GOOS='freebsd',GOARCH=architecture,GOENV='off',GOFLAGS='',GOTOOLCHAIN='local',GOPROXY='off',GOSUMDB='off',GOWORK='off',GOCACHE=str(work/'cache'),GOTMPDIR=str(work/'tmp'),TMPDIR=str(work/'tmp'),GOMAXPROCS=str(cpus))
 return env

def verify_elf(path,architecture):
 with Path(path).open('rb') as f:header=f.read(20)
 if len(header)!=20 or header[:7]!=b'\x7fELF\x02\x01\x01':raise ValueError('probe is not ELF64 little endian')
 kind,machine=struct.unpack_from('<HH',header,16)
 if kind not in (2,3) or machine!={'amd64':62,'arm64':183}[architecture]:raise ValueError('probe ELF architecture mismatch')
 return {'class':64,'byte_order':'little','machine':machine,'type':kind}

def main():
 p=argparse.ArgumentParser(description=__doc__)
 for key in ('tools','ports','source','build-item','probe-source','work'):p.add_argument('--'+key,type=Path,required=True)
 p.add_argument('--probe-source-sha256',required=True);a=p.parse_args()
 for key in ('tools','ports','source','build_item','probe_source','work'):setattr(a,key,getattr(a,key).resolve())
 if a.work.exists() or not a.work.resolve().is_relative_to('/usr/obj'):p.error('new /usr/obj work required')
 if sha(a.probe_source)!=a.probe_source_sha256:p.error('reviewed probe source mismatch')
 sys.path.insert(0,str(a.tools.resolve()))
 from crio_build_provenance import verify_crio_build
 from crio_full_source_gate import verify_source
 item=json.loads(a.build_item.read_text());proof=verify_crio_build(item,a.ports/'sysutils/cri-o');record=json.loads(Path(item['candidate_record']).read_text())
 verify_source(a.source,record)
 cpus=int(subprocess.check_output(['sysctl','-n','hw.ncpu']))
 if subprocess.check_output(['uname','-s']).strip()!=b'FreeBSD':p.error('native FreeBSD required')
 os.umask(0o077);a.work.mkdir();shutil.copyfile(a.probe_source,a.work/'probe.go')
 for name in ('cache','tmp'):(a.work/name).mkdir()
 architecture=native_arch(subprocess.check_output(['sysctl','-n','hw.machine_arch'],text=True).strip())
 out=a.work/'cri-policy-probe';env=build_env(os.environ,a.work,architecture,cpus)
 command=['nice','-n','20','/usr/local/bin/go126','build','-mod=vendor','-trimpath','-p',str(cpus),'-o',str(out),str(a.work/'probe.go')]
 if subprocess.check_output(['/usr/local/bin/go126','env','GOARCH'],env=env,text=True).strip()!=architecture:raise ValueError('Go architecture differs from native host')
 pinned={str(path):sha(path) for path in [Path(__file__),a.probe_source,a.build_item,Path(item['candidate_record']),Path(item['build_report']),a.tools/'crio_build_provenance.py',a.tools/'crio_full_source_gate.py',Path('/usr/local/bin/go126'),Path('/usr/bin/cc'),Path('/usr/bin/c++')]}
 result={'environment':env,'architecture':architecture,'builder_sha256':sha(__file__),'input_sha256':pinned,'result':'BUILDING','command':command,'logical_cpus':cpus,'source_sha256':a.probe_source_sha256,'candidate_record_sha256':proof['candidate_record_sha256'],'crio_build_report_sha256':proof['build_report_sha256']}
 report=a.work/'result.json';report.write_text(json.dumps(result,indent=2)+'\n')
 try:
  with (a.work/'build.log').open('xb') as log:subprocess.run(command,cwd=a.source,env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
  verify_source(a.source,record)
  if sha(a.probe_source)!=a.probe_source_sha256 or sha(a.work/'probe.go')!=a.probe_source_sha256:raise ValueError('probe source changed')
  if any(sha(path)!=expected for path,expected in pinned.items()):raise ValueError('probe build inputs changed')
  elf=verify_elf(out,architecture)
  result.update(result='BUILT_NOT_RUN',elf=elf,binary=str(out),binary_sha256=sha(out),build_log_sha256=sha(a.work/'build.log'))
 except Exception as e:result.update(result='FAIL',error=type(e).__name__+': '+str(e))
 report.write_text(json.dumps(result,indent=2)+'\n');return result['result']!='BUILT_NOT_RUN'
if __name__=='__main__':raise SystemExit(main())
