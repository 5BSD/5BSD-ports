#!/usr/bin/env python3.12
"""Prepare (never start) a private, disposable native API + etcd test bundle."""
import argparse,hashlib,json,os,re,shutil,subprocess,tarfile
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
for n in ['work','ports','api-proof','etcd-proof']:p.add_argument('--'+n,type=Path,required=True)
p.add_argument('--controllers',action='store_true',help='include native controller-manager and scheduler integration')
a=p.parse_args();w=a.work.resolve();ports=a.ports.resolve()
if w.exists() or not all(x.resolve().is_relative_to('/usr/obj') for x in [a.work,a.ports,a.api_proof,a.etcd_proof]):p.error('new work and inputs under /usr/obj required')
if not re.fullmatch('native-api-[a-z0-9-]{1,40}',w.name):p.error('work basename must be native-api- followed by lowercase letters/digits/hyphens')
os.umask(0o077);w.mkdir();payload=w/'payload';payload.mkdir();pki=w/'pki';pki.mkdir()
r={'result':'PREPARING','scope':'offline native API/etcd fixture preparation only; no daemon, guest transfer, runtime test, scheduling, controller, worker join or conformance qualification'}
def save():(w/'result.json').write_text(json.dumps(r,indent=2)+'\n')
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def run(args,env=None):
 with (w/'prepare.log').open('a') as log:
  code=subprocess.call(args,stdout=log,stderr=subprocess.STDOUT,env=env)
 if code:raise RuntimeError('preparation command failed: '+args[0])
save()
try:
 api=json.loads(a.api_proof.read_text());etcd=json.loads(a.etcd_proof.read_text())
 assert api['result']==etcd['result']=='PASS'
 r['binaries']={}
 r['controllers']=a.controllers
 r['etcd_readiness_gate']=True
 for name,port,expected in [('kube-apiserver','sysutils/kubernetes-control-plane',api['package']['binaries']['kube-apiserver']),('etcd','devel/etcd36',etcd['binaries']['etcd']['sha256'])]:
  src=ports/port/'work/stage/usr/local/bin'/name;assert sha(src)==expected,'staged binary differs from proof'
  shutil.copy2(src,payload/name);r['binaries'][name]=expected
 if a.controllers:
  for name in ['kube-controller-manager','kube-scheduler']:
   src=ports/'sysutils/kubernetes-control-plane/work/stage/usr/local/bin'/name
   expected=api['package']['binaries'][name];assert sha(src)==expected
   shutil.copy2(src,payload/name);r['binaries'][name]=expected
 for name,src in [('api-build-proof.json',a.api_proof),('etcd-build-proof.json',a.etcd_proof)]:shutil.copy2(src,w/name)
 source=Path(__file__).with_name('native-api-probe.go');shutil.copy2(source,w/source.name)
 script=Path(__file__).with_name('guest-native-api.sh');shutil.copy2(script,payload/'guest-test.sh');run(['sh','-n',str(script)])
 env=os.environ.copy();env.update(GOTOOLCHAIN='local',GOMAXPROCS=str(os.cpu_count()),CGO_ENABLED='0',GOCACHE='/usr/obj/5BSD-kubernetes-upstream/cache',GOOS='freebsd',GOARCH='amd64')
 run(['/usr/local/bin/go126','build','-p',str(os.cpu_count()),'-trimpath','-o',str(payload/'native-api-probe'),str(w/source.name)],env)
 r['binaries']['native-api-probe']=sha(payload/'native-api-probe')
 r['source_sha256']={source.name:sha(source),script.name:sha(script)}
 run(['openssl','req','-x509','-newkey','ec','-pkeyopt','ec_paramgen_curve:prime256v1','-nodes','-days','1','-sha256','-subj','/CN='+w.name+'-ca','-addext','basicConstraints=critical,CA:TRUE','-keyout',str(pki/'ca.key'),'-out',str(pki/'ca.crt')])
 shutil.copy2(pki/'ca.crt',payload/'ca.crt')
 cert_names=['server','admin','etcd-client']+(['kube-controller-manager','kube-scheduler'] if a.controllers else [])
 for serial,name in enumerate(cert_names,2):
  subject='/CN='+('system:'+name if name.startswith('kube-') else name)+('/O=system:masters' if name=='admin' else '')
  ext=pki/(name+'.ext');ext.write_text('basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage='+('serverAuth,clientAuth\nsubjectAltName=IP:127.0.0.1,DNS:kubernetes,DNS:kubernetes.default,DNS:kubernetes.default.svc\n' if name=='server' else 'clientAuth\n'))
  run(['openssl','req','-new','-newkey','ec','-pkeyopt','ec_paramgen_curve:prime256v1','-nodes','-subj',subject,'-keyout',str(pki/(name+'.key')),'-out',str(pki/(name+'.csr'))])
  run(['openssl','x509','-req','-in',str(pki/(name+'.csr')),'-CA',str(pki/'ca.crt'),'-CAkey',str(pki/'ca.key'),'-set_serial',str(serial),'-days','1','-sha256','-extfile',str(ext),'-out',str(pki/(name+'.crt'))])
  for suffix in ['key','crt']:shutil.copy2(pki/(name+'.'+suffix),payload/(name+'.'+suffix))
 if a.controllers:
  run(['openssl','req','-x509','-newkey','ec','-pkeyopt','ec_paramgen_curve:prime256v1','-nodes','-days','1','-sha256','-subj','/CN='+w.name+'-front-proxy-ca','-addext','basicConstraints=critical,CA:TRUE','-keyout',str(pki/'front-proxy-ca.key'),'-out',str(pki/'front-proxy-ca.crt')])
  run(['openssl','req','-new','-newkey','ec','-pkeyopt','ec_paramgen_curve:prime256v1','-nodes','-subj','/CN=front-proxy-client','-keyout',str(pki/'front-proxy-client.key'),'-out',str(pki/'front-proxy-client.csr')])
  (pki/'front-proxy-client.ext').write_text('basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=clientAuth\n')
  run(['openssl','x509','-req','-in',str(pki/'front-proxy-client.csr'),'-CA',str(pki/'front-proxy-ca.crt'),'-CAkey',str(pki/'front-proxy-ca.key'),'-set_serial','2','-days','1','-sha256','-extfile',str(pki/'front-proxy-client.ext'),'-out',str(pki/'front-proxy-client.crt')])
  run(['openssl','verify','-CAfile',str(pki/'front-proxy-ca.crt'),str(pki/'front-proxy-client.crt')])
  for name in ['front-proxy-ca.crt','front-proxy-client.crt','front-proxy-client.key']:shutil.copy2(pki/name,payload/name)
 run(['openssl','genpkey','-algorithm','RSA','-pkeyopt','rsa_keygen_bits:2048','-out',str(payload/'sa.key')])
 run(['openssl','pkey','-in',str(payload/'sa.key'),'-pubout','-out',str(payload/'sa.pub')])
 run(['openssl','verify','-CAfile',str(payload/'ca.crt')]+[str(payload/(n+'.crt')) for n in cert_names])
 if a.controllers:
  guest='/tmp/'+w.name
  for name in ['admin','kube-controller-manager','kube-scheduler']:
   config={'apiVersion':'v1','kind':'Config','clusters':[{'name':'fixture','cluster':{'server':'https://127.0.0.1:16443','certificate-authority':guest+'/ca.crt'}}],'users':[{'name':name,'user':{'client-certificate':guest+'/'+name+'.crt','client-key':guest+'/'+name+'.key'}}],'contexts':[{'name':'fixture','context':{'cluster':'fixture','user':name}}],'current-context':'fixture'}
   (payload/(name+'.kubeconfig')).write_text(json.dumps(config)+'\n')
 (payload/'binary-hashes.txt').write_text(''.join(h+' '+n+'\n' for n,h in r['binaries'].items()))
 archive=w/'payload.tar.gz'
 with tarfile.open(archive,'w:gz',compresslevel=1) as tar:
  for item in sorted(payload.iterdir()):
   info=tar.gettarinfo(str(item),arcname=item.name);info.uid=info.gid=0;info.uname=info.gname='root';info.mode=0o555 if item.name in r['binaries'] else 0o600
   with item.open('rb') as f:tar.addfile(info,f)
 with tarfile.open(archive) as tar:
  members=tar.getmembers();assert not any(x.name.endswith('ca.key') for x in members)
  assert all(x.uid==0 and x.gid==0 and x.mode==0o600 for x in members if x.name.endswith('.key'))
 r.update(result='PREPARED',payload_sha256=sha(archive),guest_directory='/tmp/'+w.name,logical_cpus=os.cpu_count(),runtime_test='NOT_RUN')
except Exception as e:r.update(result='FAIL',error=str(e))
finally:save()
print(json.dumps(r,indent=2));raise SystemExit(r['result']!='PREPARED')
