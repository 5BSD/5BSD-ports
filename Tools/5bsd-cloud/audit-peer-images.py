#!/usr/bin/env python3.12
"""Audit published peer probe images against their recorded build identities."""
import argparse,json,hashlib,re,urllib.request
from pathlib import Path
parser=argparse.ArgumentParser(description='Verify published native/Linux peer probe image identities without changing a guest.')
parser.add_argument('--work',type=Path,required=True)
parser.add_argument('--probe-build',type=Path,required=True)
parser.add_argument('--registry-port',type=int,default=25007)
a=parser.parse_args();p=a.work.resolve();build=a.probe_build.resolve()
if p.exists() or not p.is_relative_to('/usr/obj') or not build.is_relative_to('/usr/obj') or not 1024<=a.registry_port<=65535:parser.error('new /usr/obj work, recorded probe build and unprivileged loopback registry port required')
p.mkdir(mode=0o700)
proof=json.loads((build/'images.json').read_text());r={'result':'RUNNING','images':{},'build_report_sha256':hashlib.sha256((build/'images.json').read_bytes()).hexdigest()}
try:
 for abi,name in [('freebsd','native-probe'),('linux','linux-probe')]:
  digest=proof[abi]['manifest'];assert re.fullmatch('sha256:[a-f0-9]{64}',digest);base='http://127.0.0.1:'+str(a.registry_port)+'/v2/5bsd/'+name
  req=urllib.request.Request(base+'/manifests/'+digest,headers={'Accept':'application/vnd.oci.image.manifest.v1+json'})
  raw=urllib.request.urlopen(req,timeout=30).read();assert 'sha256:'+hashlib.sha256(raw).hexdigest()==digest
  (p/(abi+'-manifest.json')).write_bytes(raw);manifest=json.loads(raw)
  cd=manifest['config']['digest'];assert re.fullmatch('sha256:[a-f0-9]{64}',cd);cfgraw=urllib.request.urlopen(base+'/blobs/'+cd,timeout=30).read();assert 'sha256:'+hashlib.sha256(cfgraw).hexdigest()==cd
  (p/(abi+'-config.json')).write_bytes(cfgraw);cfg=json.loads(cfgraw);assert cfg['os']==abi and cfg['architecture']=='amd64'
  assert hashlib.sha256((build/('probe-'+abi)).read_bytes()).hexdigest()==proof[abi]['binary_sha256']
  r['images'][abi]={'reference':'127.0.0.1:5000/5bsd/'+name+'@'+digest,'manifest_digest':digest,'config_digest':cd,'binary_sha256':proof[abi]['binary_sha256'],'os':abi}
 r['result']='PASS'
except Exception as e:r.update(result='FAIL',error=repr(e))
(p/'result.json').write_text(json.dumps(r,indent=2)+'\n');print(json.dumps(r,indent=2));raise SystemExit(r['result']!='PASS')
