#!/usr/bin/env python3.12
"""Prepare private lab PKI with native kubeadm; never start or join a cluster."""
import argparse,hashlib,json,os,stat,subprocess
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--work',type=Path,required=True);p.add_argument('--kubeadm',type=Path,required=True);p.add_argument('--sha256',required=True)
a=p.parse_args();w=a.work.resolve();binary=a.kubeadm.resolve()
if w.exists() or not all(x.is_relative_to('/usr/obj') for x in (w,binary)):p.error('new work and existing binary under /usr/obj required')
sha=lambda f:hashlib.sha256(f.read_bytes()).hexdigest()
if sha(binary)!=a.sha256:p.error('kubeadm identity mismatch')
os.umask(0o077);w.mkdir();pki=w/'pki';configs=w/'kubeconfig';pki.mkdir();configs.mkdir()
init={'apiVersion':'kubeadm.k8s.io/v1beta4','kind':'InitConfiguration','localAPIEndpoint':{'advertiseAddress':'172.30.56.1','bindPort':6443},'nodeRegistration':{'name':'5bsd-native-control-plane','criSocket':'unix:///var/run/crio/crio.sock'}}
cluster={'apiVersion':'kubeadm.k8s.io/v1beta4','kind':'ClusterConfiguration','kubernetesVersion':'v1.36.1','controlPlaneEndpoint':'172.30.56.1:6443','certificatesDir':str(pki),'networking':{'serviceSubnet':'10.97.0.0/24','podSubnet':'10.245.0.0/16','dnsDomain':'cluster.local'},'apiServer':{'certSANs':['172.30.56.1','127.0.0.1','5bsd-native-control-plane']},'encryptionAlgorithm':'ECDSA-P256','certificateValidityPeriod':'24h0m0s','caCertificateValidityPeriod':'48h0m0s'}
config=w/'kubeadm.yaml';config.write_text(json.dumps(init,indent=2)+'\n---\n'+json.dumps(cluster,indent=2)+'\n')
r={'result':'PREPARING','scope':'Offline native kubeadm PKI/config generation only; no service, worker join, rotation or conformance acceptance','kubeadm_sha256':sha(binary),'commands':[]}
def save():(w/'result.json').write_text(json.dumps(r,indent=2)+'\n')
def run(label,args):
 r['commands'].append(args);save()
 with (w/(label+'.log')).open('w') as out:z=subprocess.run(args,stdout=out,stderr=subprocess.STDOUT,timeout=180)
 if z.returncode:raise RuntimeError(label+' exited '+str(z.returncode))
save()
try:
 run('validate',[str(binary),'config','validate','--config',str(config)])
 run('certificates',[str(binary),'init','phase','certs','all','--config',str(config)])
 run('kubeconfig',[str(binary),'init','phase','kubeconfig','all','--config',str(config),'--kubeconfig-dir',str(configs)])
 # Public certificates can be inspected; never print private keys or configs.
 for name,ca in [('apiserver','ca'),('apiserver-kubelet-client','ca'),('front-proxy-client','front-proxy-ca'),('etcd/server','etcd/ca'),('etcd/peer','etcd/ca'),('etcd/healthcheck-client','etcd/ca'),('apiserver-etcd-client','etcd/ca')]:
  run('verify-'+name.replace('/','-'),['openssl','verify','-CAfile',str(pki/(ca+'.crt')),str(pki/(name+'.crt'))])
 run('api-certificate',['openssl','x509','-in',str(pki/'apiserver.crt'),'-noout','-ext','subjectAltName'])
 if 'IP Address:172.30.56.1' not in (w/'api-certificate.log').read_text():raise ValueError('API certificate missing advertised IP SAN')
 expected={'admin.conf','super-admin.conf','kubelet.conf','controller-manager.conf','scheduler.conf'}
 if {x.name for x in configs.iterdir()}!=expected:raise ValueError('unexpected kubeconfig set')
 for f in [*pki.rglob('*.key'),*configs.iterdir()]:
  if stat.S_IMODE(f.stat().st_mode)&0o077:raise ValueError('credential mode: '+f.name)
 r.update(result='PREPARED',credential_file_hashes={str(f.relative_to(w)):sha(f) for f in [*pki.rglob('*'),*configs.iterdir()] if f.is_file()},config_sha256=sha(config),note='Private CA keys remain in this mode-0700 staging directory. Deployment must preserve permissions and rewrite host-only certificatesDir in the guest kubeadm configuration.')
except Exception as e:r.update(result='FAIL',error=str(e))
save();print(json.dumps({k:v for k,v in r.items() if k not in ('commands','credential_file_hashes')},indent=2));raise SystemExit(r['result']!='PREPARED')
