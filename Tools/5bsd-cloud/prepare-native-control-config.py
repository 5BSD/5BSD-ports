#!/usr/bin/env python3.12
"""Prepare native rc configuration from pinned kubeadm dry-run manifests."""
import argparse, hashlib, json, os, re, shlex, subprocess, tarfile
from pathlib import Path
import yaml
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--work',type=Path,required=True)
p.add_argument('--pki',type=Path,required=True)
p.add_argument('--kubeadm',type=Path,required=True)
a=p.parse_args();w=a.work.resolve();src=a.pki.resolve();binary=a.kubeadm.resolve()
if w.exists() or not all(x.is_relative_to('/usr/obj') for x in (w,src,binary)):p.error('new work and inputs under /usr/obj required')
sha=lambda x:hashlib.sha256(x.read_bytes()).hexdigest()
rp=json.loads((src/'result.json').read_text())
if rp['result']!='PREPARED' or sha(binary)!=rp['kubeadm_sha256']:p.error('PKI/kubeadm identity mismatch')
config_bytes=(src/'kubeadm.yaml').read_bytes()
if hashlib.sha256(config_bytes).hexdigest()!=rp.get('config_sha256'):p.error('kubeadm configuration identity mismatch')
REQUIRED_CREDENTIALS = frozenset({'pki/apiserver-etcd-client.crt', 'pki/apiserver-kubelet-client.key', 'pki/front-proxy-ca.key', 'pki/etcd/peer.key', 'pki/etcd/healthcheck-client.key', 'pki/etcd/ca.crt', 'pki/etcd/peer.crt', 'pki/apiserver.crt', 'pki/front-proxy-client.crt', 'kubeconfig/admin.conf', 'pki/etcd/ca.key', 'pki/ca.key', 'pki/sa.pub', 'pki/front-proxy-ca.crt', 'kubeconfig/controller-manager.conf', 'kubeconfig/super-admin.conf', 'kubeconfig/scheduler.conf', 'kubeconfig/kubelet.conf', 'pki/etcd/healthcheck-client.crt', 'pki/apiserver-etcd-client.key', 'pki/front-proxy-client.key', 'pki/etcd/server.crt', 'pki/apiserver.key', 'pki/apiserver-kubelet-client.crt', 'pki/etcd/server.key', 'pki/sa.key', 'pki/ca.crt'})
if not isinstance(rp.get("credential_file_hashes"), dict) or not REQUIRED_CREDENTIALS.issubset(rp["credential_file_hashes"]):
 p.error("missing required native control-plane credentials")
credentials={};destinations=set()
for name,h in rp['credential_file_hashes'].items():
 path=Path(name)
 if path.is_absolute() or '..' in path.parts or len(path.parts)<2 or path.parts[0] not in ('pki','kubeconfig'):
  p.error('invalid credential path')
 dest='usr/local/etc/kubernetes/'+(name if path.parts[0]=='pki' else path.name)
 if dest in destinations:p.error('duplicate credential destination')
 destinations.add(dest)
 f=src/path
 if not f.resolve().is_relative_to(src):p.error('credential identity mismatch')
 data=f.read_bytes()
 if hashlib.sha256(data).hexdigest()!=h:p.error('credential identity mismatch')
 credentials[dest]=data
os.umask(0o077);w.mkdir();root=w/'root';root.mkdir();man=w/'manifests';man.mkdir()
r={'result':'PREPARING','scope':'Offline configuration derived from kubeadm manifests; no deployment, service startup or worker join','kubeadm_sha256':sha(binary),'pki_report_sha256':sha(src/'result.json')}
def require(ok, message):
 if not ok: raise ValueError(message)
def save():(w/'result.json').write_text(json.dumps(r,indent=2)+'\n')
def put(path,data):
 f=root/path;f.parent.mkdir(parents=True,exist_ok=True);f.write_bytes(data if isinstance(data,bytes) else data.encode());f.chmod(0o600)
save()
try:
 docs=list(yaml.safe_load_all(config_bytes));require(len(docs)==2, 'expected two kubeadm documents')
 init,cluster=docs;require(cluster['kind']=='ClusterConfiguration', 'unexpected cluster configuration')
 cluster['certificatesDir']='/usr/local/etc/kubernetes/pki'
 cluster['etcd']={'local':{'dataDir':'/var/db/etcd'}}
 config=w/'kubeadm.yaml';config.write_text(yaml.safe_dump_all(docs,sort_keys=False))
 env={**os.environ,'KUBEADM_INIT_DRYRUN_DIR':str(man)}
 for phase in [('control-plane','all'),('etcd','local')]:
  with (w/(phase[0]+'.log')).open('w') as log:subprocess.run([str(binary),'init','phase',*phase,'--config',str(config),'--dry-run'],env=env,stdout=log,stderr=subprocess.STDOUT,check=True,timeout=180)
 commands={}
 for component in ['kube-apiserver','kube-controller-manager','kube-scheduler','etcd']:
  f=man/(component+'.yaml');doc=yaml.safe_load(f.read_text());containers=doc['spec']['containers'];require(len(containers)==1, 'expected one manifest container')
  cmd=containers[0]['command'];require(cmd[0]==component, 'unexpected manifest command')
  require(all(isinstance(x,str) and x.startswith('--') and '=' in x and '\n' not in x for x in cmd[1:]), 'unexpected command argument')
  flags=dict(x[2:].split('=',1) for x in cmd[1:]);require(len(flags)==len(cmd)-1, 'duplicate command flag')
  require(all(str(src) not in x and str(w) not in x for x in cmd), 'temporary path in command')
  commands[component]=cmd
  if component=='etcd':
   # Most etcd YAML keys match flags; transport security is nested.
   values={k:yaml.safe_load(v) for k,v in flags.items()}
   for prefix,section in [('', 'client-transport-security'),('peer-', 'peer-transport-security')]:
    values[section]={key:values.pop(prefix+key) for key in ['cert-file','key-file','client-cert-auth','trusted-ca-file']}
    require(values[section]['client-cert-auth'] is True, 'etcd client authentication disabled')
   # etcd v3.6 JSON unmarshalling requires integer nanoseconds here,
   # although its CLI accepts Go duration strings. Refuse unknown formats.
   duration=flags.get('watch-progress-notify-interval')
   if duration is not None:
    match=re.fullmatch(r'([0-9]+)(ns|us|ms|s|m|h)',duration)
    if not match:raise ValueError('unsupported etcd watch interval: '+duration)
    values['watch-progress-notify-interval']=int(match[1])*{'ns':1,'us':1000,'ms':1000000,'s':1000000000,'m':60000000000,'h':3600000000000}[match[2]]
   put('usr/local/etc/etcd/etcd.yaml',yaml.safe_dump(values,sort_keys=True))
   put('etc/rc.conf.d/etcd36','etcd36_enable="YES"\n')
  else:
   name=component.replace('-','_');put('etc/rc.conf.d/'+name,name+'_enable="YES"\n'+name+'_flags='+shlex.quote(shlex.join(cmd[1:]))+'\n')
 api=dict(x[2:].split('=',1) for x in commands['kube-apiserver'][1:])
 require(api['authorization-mode']=='Node,RBAC' and api['enable-bootstrap-token-auth']=='true', 'API authorization or bootstrap authentication incorrect')
 require('NodeRestriction' in api['enable-admission-plugins'].split(','), 'NodeRestriction missing')
 require(api['client-ca-file']=='/usr/local/etc/kubernetes/pki/ca.crt', 'unexpected API client CA')
 require(api['etcd-servers']=='https://127.0.0.1:2379', 'unexpected etcd endpoint')
 require(api['service-cluster-ip-range']=='10.97.0.0/24', 'unexpected service network')
 for dest,data in credentials.items():
  put(dest,data)
 put('usr/local/etc/kubernetes/kubeadm.yaml',config.read_bytes())
 for f in (root/'etc/rc.conf.d').iterdir():subprocess.run(['sh','-n',str(f)],check=True)
 files={str(f.relative_to(root)):sha(f) for f in root.rglob('*') if f.is_file()}
 archive=w/'configuration.tar'
 with tarfile.open(archive,'w') as tar:
  for name in sorted(files):
   f=root/name;info=tar.gettarinfo(str(f),arcname=name);info.uid=info.gid=0;info.uname='root';info.gname='wheel';info.mode=0o600
   with f.open('rb') as stream:tar.addfile(info,stream)
 r.update(result='PREPARED',commands=commands,file_sha256=files,archive_sha256=sha(archive),note='Private archive includes CA keys and administrator kubeconfigs; preserve mode 0600 and root ownership. Enables services only when explicitly deployed. No host configuration modified.')
except Exception as e:r.update(result='FAIL',error=str(e))
save();print(json.dumps({k:v for k,v in r.items() if k not in ('commands','file_sha256')},indent=2));raise SystemExit(r['result']!='PREPARED')
