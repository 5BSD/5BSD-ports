import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import yaml

HERE=Path(__file__).parent

class ConfigGuards(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.d=Path(self.tmp.name)
  self.pki=self.d/'pki';self.pki.mkdir();(self.pki/'pki').mkdir();(self.pki/'pki/ca.crt').write_text('synthetic credential\n')
  self.fixtures=self.d/'fixtures';self.fixtures.mkdir()
  commands={
   'kube-apiserver':['--authorization-mode=Node,RBAC','--enable-bootstrap-token-auth=true','--enable-admission-plugins=NodeRestriction','--client-ca-file=/usr/local/etc/kubernetes/pki/ca.crt','--etcd-servers=https://127.0.0.1:2379','--service-cluster-ip-range=10.97.0.0/24'],
   'kube-controller-manager':['--leader-elect=true'], 'kube-scheduler':['--leader-elect=true'],
   'etcd':['--cert-file=server.crt','--key-file=server.key','--client-cert-auth=true','--trusted-ca-file=ca.crt','--peer-cert-file=peer.crt','--peer-key-file=peer.key','--peer-client-cert-auth=true','--peer-trusted-ca-file=ca.crt']}
  for name,flags in commands.items():
   (self.fixtures/(name+'.yaml')).write_text(yaml.safe_dump({'spec':{'containers':[{'command':[name]+flags}]}}))
  (self.pki/'kubeadm.yaml').write_text('apiVersion: kubeadm.k8s.io/v1beta4\nkind: InitConfiguration\n---\napiVersion: kubeadm.k8s.io/v1beta4\nkind: ClusterConfiguration\n')
  self.fake=self.d/'fake-kubeadm';self.fake.write_text('''#!/usr/local/bin/python3.12
import os,pathlib,yaml
src=pathlib.Path(os.environ['FIXTURES']); dest=pathlib.Path(os.environ['KUBEADM_INIT_DRYRUN_DIR'])
for f in src.glob('*.yaml'):
 doc=yaml.safe_load(f.read_text()); args=doc['spec']['containers'][0]['command']; mode=os.environ.get('MUTATION','')
 if f.name=='kube-apiserver.yaml':
  if mode=='authorization': args[:]=[('--authorization-mode=AlwaysAllow' if x.startswith('--authorization-mode=') else x) for x in args]
  if mode=='admission': args[:]=[('--enable-admission-plugins=Other' if x.startswith('--enable-admission-plugins=') else x) for x in args]
  if mode=='duplicate': args.append(args[1])
  if mode=='two-containers': doc['spec']['containers'].append(doc['spec']['containers'][0])
 if f.name=='etcd.yaml' and mode=='etcd-auth': args[:]=[('--client-cert-auth=false' if x.startswith('--client-cert-auth=') else x) for x in args]
 (dest/f.name).write_text(yaml.safe_dump(doc))
''');self.fake.chmod(0o700)
  sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
  required = ['kubeconfig/admin.conf', 'kubeconfig/controller-manager.conf', 'kubeconfig/kubelet.conf', 'kubeconfig/scheduler.conf', 'kubeconfig/super-admin.conf', 'pki/apiserver-etcd-client.crt', 'pki/apiserver-etcd-client.key', 'pki/apiserver-kubelet-client.crt', 'pki/apiserver-kubelet-client.key', 'pki/apiserver.crt', 'pki/apiserver.key', 'pki/ca.crt', 'pki/ca.key', 'pki/etcd/ca.crt', 'pki/etcd/ca.key', 'pki/etcd/healthcheck-client.crt', 'pki/etcd/healthcheck-client.key', 'pki/etcd/peer.crt', 'pki/etcd/peer.key', 'pki/etcd/server.crt', 'pki/etcd/server.key', 'pki/front-proxy-ca.crt', 'pki/front-proxy-ca.key', 'pki/front-proxy-client.crt', 'pki/front-proxy-client.key', 'pki/sa.key', 'pki/sa.pub']
  for name in required:
   path=self.pki/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('synthetic '+name+'\n')
  (self.pki/'result.json').write_text(json.dumps({'result':'PREPARED','kubeadm_sha256':sha(self.fake),'config_sha256':sha(self.pki/'kubeadm.yaml'),'credential_file_hashes':{name:sha(self.pki/name) for name in required}}))
  # Restrict the fixture runner to this temporary root while leaving every guard intact.
  self.runner=self.d/'runner.py';self.runner.write_text((HERE/'prepare-native-control-config.py').read_text().replace("is_relative_to('/usr/obj')",'is_relative_to('+repr(str(self.d))+')'))
 def run_case(self,mode,opt):
  work=self.d/(mode+('-opt' if opt else '-normal'));env={**os.environ,'FIXTURES':str(self.fixtures),'MUTATION':mode}
  args=[sys.executable]+(['-O'] if opt else [])+[str(self.runner),'--work',str(work),'--pki',str(self.pki),'--kubeadm',str(self.fake)]
  run=subprocess.run(args,env=env,text=True,capture_output=True,timeout=20)
  return run,json.loads((work/'result.json').read_text())
 def test_preflight_rejects_tampered_config_and_paths(self):
  report_path=self.pki/'result.json'; original=report_path.read_text()
  config=self.pki/'kubeadm.yaml'; orig_config=config.read_text()
  for scenario in ('config','traversal','destination-collision'):
   for opt in (False,True):
    with self.subTest(scenario=scenario,opt=opt):
     report=json.loads(original);config.write_text(orig_config)
     if scenario=='config':config.write_text(orig_config+'# tampered\n')
     elif scenario=='traversal':report['credential_file_hashes']['pki/../../escape']='0'*64
     else:
      f=self.pki/'kubeconfig/sub/admin.conf';f.parent.mkdir(parents=True,exist_ok=True);f.write_text('synthetic')
      g=self.pki/'kubeconfig/admin.conf';g.write_text('synthetic')
      digest=hashlib.sha256(f.read_bytes()).hexdigest()
      report['credential_file_hashes']['kubeconfig/sub/admin.conf']=digest
      report['credential_file_hashes']['kubeconfig/admin.conf']=digest
     report_path.write_text(json.dumps(report))
     work=self.d/(scenario+str(opt))
     args=[sys.executable]+(['-O'] if opt else [])+[str(self.runner),'--work',str(work),'--pki',str(self.pki),'--kubeadm',str(self.fake)]
     run=subprocess.run(args,text=True,capture_output=True,timeout=20)
     self.assertNotEqual(run.returncode,0)
     self.assertFalse(work.exists())
     if scenario=='destination-collision':self.assertIn('duplicate credential destination',run.stderr)
  report_path.write_text(original);config.write_text(orig_config)
 def test_good_manifests(self):
  for opt in (False,True):
   with self.subTest(opt=opt):
    run,result=self.run_case('good',opt);self.assertEqual(run.returncode,0,run.stderr);self.assertEqual(result['result'],'PREPARED')
 def test_malicious_manifests_rejected(self):
  for mode in ('authorization','admission','duplicate','two-containers','etcd-auth'):
   for opt in (False,True):
    with self.subTest(mode=mode,opt=opt):
     run,result=self.run_case(mode,opt);self.assertNotEqual(run.returncode,0);self.assertEqual(result['result'],'FAIL')

 def test_every_producer_credential_required(self):
  report_path=self.pki/'result.json'; original=report_path.read_text(); report=json.loads(original)
  for name in sorted(report['credential_file_hashes']):
   with self.subTest(missing=name):
    reduced=json.loads(original); del reduced['credential_file_hashes'][name];report_path.write_text(json.dumps(reduced))
    for opt in ([], ['-O']):
     args=[sys.executable,*opt,str(self.runner),'--work',str(self.d/'missing-output'),'--pki',str(self.pki),'--kubeadm',str(self.fake)]
     run=subprocess.run(args,text=True,capture_output=True,timeout=20)
     self.assertNotEqual(run.returncode,0);self.assertIn('missing required',run.stderr);self.assertFalse((self.d/'missing-output').exists())
  report_path.write_text(original)

if __name__=='__main__':unittest.main()
