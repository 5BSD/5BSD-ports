#!/usr/bin/env python3
"""Send read-only guest inventory code in memory over pinned localhost SSH."""
import argparse,base64,hashlib,ipaddress,json,os,re,shlex,subprocess,sys
from pathlib import Path

REMOTE=r'''import base64,json,subprocess,sys
try:
 envelope=json.load(sys.stdin)
 source=base64.b64decode(envelope['adapter'],validate=True)
 g={'__name__':'inventory_remote'}
 exec(compile(source,'<inventory>','exec'),g)
 cfg=g['validate_config'](envelope['guest_config'])
 def run(argv):
  result=subprocess.run(argv,text=True,capture_output=True,timeout=cfg['cri_timeout']+30)
  if result.returncode:raise RuntimeError('guest command failed')
  return result.stdout
 result=g['handle'](envelope['request'],cfg,run)
 print(json.dumps(result))
except Exception:
 print('guest inventory failed',file=sys.stderr)
 sys.exit(1)
'''

def require(v,msg):
 if not v:raise RuntimeError(msg)

def make_ssh(c):
 require(set(c)=={'user','address','port','key','known_hosts','python','sudo','timeout','adapter','adapter_sha256','guest_config'},'invalid transport config')
 require(c['address'] in ('127.0.0.1','::1'),'loopback SSH address required')
 require(re.fullmatch(r'[a-z_][a-z0-9_-]*',c['user']) is not None,'invalid SSH user')
 require(isinstance(c['port'],int) and 1<=c['port']<=65535,'invalid SSH port')
 require(isinstance(c['timeout'],int) and 1<=c['timeout']<=3600,'invalid timeout')
 require(c['sudo'] in (True,False),'invalid sudo setting')
 for field in ('key','known_hosts','adapter'):
  require(Path(c[field]).is_absolute() and Path(c[field]).is_file(),'missing or nonabsolute SSH input')
 require(Path(c['python']).is_absolute() and re.fullmatch(r'/[A-Za-z0-9_./+-]+',c['python']),'invalid remote Python path')
 require(re.fullmatch(r'[0-9a-f]{64}',c['adapter_sha256']) is not None,'invalid adapter hash')
 adapter=Path(c['adapter']).read_bytes();require(len(adapter)<=262144 and hashlib.sha256(adapter).hexdigest()==c['adapter_sha256'],'adapter hash mismatch')
 remote=(['sudo','-n'] if c['sudo'] else [])+[c['python'],'-c',REMOTE]
 args=['ssh','-F','/dev/null','-T','-o','BatchMode=yes','-o','IdentitiesOnly=yes','-o','IdentityAgent=none','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+c['known_hosts'],'-o','GlobalKnownHostsFile=/dev/null','-o','ClearAllForwardings=yes','-o','ConnectTimeout=30','-o','ServerAliveInterval=30','-o','ServerAliveCountMax=6','-i',c['key'],'-p',str(c['port']),c['user']+'@'+c['address'],shlex.join(remote)]
 return args,adapter

def invoke(c,request,runner=subprocess.run):
 require(isinstance(request,dict) and request.get('mode') in ('preflight','inspect','cleanup'),'invalid request')
 args,adapter=make_ssh(c)
 envelope={'adapter':base64.b64encode(adapter).decode('ascii'),'guest_config':c['guest_config'],'request':request}
 r=runner(args,input=json.dumps(envelope),text=True,capture_output=True,timeout=c['timeout'])
 require(r.returncode==0,'SSH or guest inventory failed; no receipt accepted')
 require(len(r.stdout)<=1048576,'inventory output too large')
 output=json.loads(r.stdout);require(isinstance(output,dict),'inventory must return a JSON object')
 return output

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--config',required=True);a=p.parse_args()
 c=json.loads(Path(a.config).read_text());request=json.load(sys.stdin);print(json.dumps(invoke(c,request)))
if __name__=='__main__':
 try:main()
 except Exception as e:print('inventory transport failed: '+str(e),file=sys.stderr);raise SystemExit(1)
