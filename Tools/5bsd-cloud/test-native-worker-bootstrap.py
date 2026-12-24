import datetime as dt
import hashlib
import importlib.util
import json
import ipaddress
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import yaml
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
MODULE_PATH = Path(__file__).with_name('prepare-native-worker-bootstrap.py')
spec = importlib.util.spec_from_file_location('native_worker_bootstrap', MODULE_PATH)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
ENDPOINT, FILES, prepare, read_prepared = module.ENDPOINT, module.FILES, module.prepare, module.read_prepared

class Bootstrap(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory(); self.addCleanup(self.t.cleanup)
        self.base = Path(self.t.name); self.src = self.base/'source'; self.root = self.src/'root'
        self.config = self.root/FILES[0]; self.ca = self.root/FILES[1]
        self.ca.parent.mkdir(parents=True); self.config.parent.mkdir(parents=True, exist_ok=True)
        self.docs = [{'apiVersion':'kubeadm.k8s.io/v1beta4','kind':'InitConfiguration'}, {'apiVersion':'kubeadm.k8s.io/v1beta4','kind':'ClusterConfiguration','controlPlaneEndpoint':ENDPOINT}]
        self.config.write_text(yaml.safe_dump_all(self.docs))
        k=ec.generate_private_key(ec.SECP256R1()); n=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'CA')]); now=dt.datetime.now(dt.timezone.utc)
        self.key, self.name, self.now = k, n, now
        c=x509.CertificateBuilder().subject_name(n).issuer_name(n).public_key(k.public_key()).serial_number(1).not_valid_before(now-dt.timedelta(days=1)).not_valid_after(now+dt.timedelta(days=1)).add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True).sign(k, hashes.SHA256())
        self.ca.write_bytes(c.public_bytes(serialization.Encoding.PEM))
        self.api = self.root/FILES[2]
        self.make_leaf()
        self.report()
    def make_leaf(self, *, expires=None, address='172.30.56.1', signer=None, starts=None):
        signer = signer or self.key
        cert = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'api')]))
                .issuer_name(self.name).public_key(self.key.public_key()).serial_number(2)
                .not_valid_before(starts or (self.now-dt.timedelta(days=1)))
                .not_valid_after(expires or (self.now+dt.timedelta(days=1)))
                .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(address))]), critical=False)
                .sign(signer, hashes.SHA256()))
        self.api.write_bytes(cert.public_bytes(serialization.Encoding.PEM))

    def report(self, result='PREPARED'):
        self.src.joinpath('result.json').write_text(json.dumps({'result':result,'file_sha256':{n:hashlib.sha256((self.root/n).read_bytes()).hexdigest() for n in FILES}}))
    def test_prepare_and_permissions(self):
        work=self.base/'work'; result=prepare(self.src,work)
        self.assertEqual(result['result'],'PREPARED')
        self.assertEqual(work.stat().st_mode & 0o777,0o700)
        self.assertTrue(all((p.stat().st_mode & 0o777)==0o600 for p in work.iterdir()))
        boot=list(yaml.safe_load_all((work/'bootstrap.yaml').read_text()));join=yaml.safe_load((work/'join.yaml').read_text())
        self.assertEqual(boot[0]['bootstrapTokens'][0]['token'],join['discovery']['bootstrapToken']['token'])
        self.assertEqual(join['discovery']['bootstrapToken']['caCertHashes'],[result['ca_public_key_hash']])

    def test_linux_worker_uses_explicit_cluster_node_ip(self):
        work=self.base/'work-linux'; result=prepare(self.src,work,'linux','172.30.56.2')
        join=yaml.safe_load((work/'join.yaml').read_text())
        registration=join['nodeRegistration']
        self.assertEqual(result['worker_os'],'linux')
        self.assertEqual(registration['name'],'linux-native-worker')
        self.assertEqual(registration['criSocket'],'unix:///run/containerd/containerd.sock')
        self.assertEqual(registration['kubeletExtraArgs'],[{'name':'node-ip','value':'172.30.56.2'}])
        self.assertEqual(join['patches']['directory'],'/etc/kubernetes/5bsd-lab-linux-patches')

    def test_prepare_native_5bsd_worker_join(self):
        work=self.base/'work-5bsd'; result=prepare(self.src,work,'5bsd','172.30.56.3')
        bootstrap=list(yaml.safe_load_all((work/'bootstrap.yaml').read_text()))
        join=yaml.safe_load((work/'join.yaml').read_text())
        patch=yaml.safe_load((work/'kubeletconfiguration0+merge.yaml').read_text())
        registration=join['nodeRegistration']
        token=bootstrap[0]['bootstrapTokens'][0]
        self.assertEqual(result['worker_os'],'5bsd')
        self.assertEqual(work.stat().st_mode & 0o777,0o700)
        self.assertTrue(all((p.stat().st_mode & 0o777)==0o600 for p in work.iterdir()))
        self.assertEqual(token['token'],join['discovery']['bootstrapToken']['token'])
        self.assertIn('5bsd',token['description'])
        self.assertEqual(join['discovery']['bootstrapToken']['caCertHashes'],[result['ca_public_key_hash']])
        self.assertEqual(registration['name'],'5bsd-native-worker')
        self.assertEqual(registration['criSocket'],'unix:///var/run/crio/crio.sock')
        self.assertEqual(registration['kubeletExtraArgs'],[{'name':'node-ip','value':'172.30.56.3'}])
        self.assertEqual(registration['taints'],[{'key':'5bsd.io/os','value':'freebsd','effect':'NoSchedule'}])
        self.assertEqual(join['patches']['directory'],'/usr/local/etc/kubernetes/5bsd-lab-patches')
        self.assertEqual(patch['authentication']['x509']['clientCAFile'],'/usr/local/etc/kubernetes/pki/ca.crt')
        self.assertEqual(patch['staticPodPath'],'/usr/local/etc/kubernetes/manifests')
        self.assertEqual(patch['resolvConf'],'/etc/resolv.conf')
        self.assertTrue(patch['featureGates']['PodAndContainerStatsFromCRI'])
        self.assertEqual(result['join_sha256'],hashlib.sha256((work/'join.yaml').read_bytes()).hexdigest())

    def test_5bsd_worker_address_and_name_are_validated(self):
        for node_ip,node_name in [('172.30.56.1','5bsd-native-worker'),
                                  ('127.0.0.1','5bsd-native-worker'),
                                  ('not-an-ip','5bsd-native-worker'),
                                  ('172.30.56.3','Bad_Name')]:
            with self.subTest(node_ip=node_ip,node_name=node_name), self.assertRaises(ValueError):
                prepare(self.src,self.base/('invalid-'+str(len(node_ip))+str(len(node_name))),
                        '5bsd',node_ip,node_name)
    def test_tampered_config_or_ca_rejected_even_optimized(self):
        for path in (self.config,self.ca,self.api):
            with self.subTest(path=path):
                original=path.read_bytes();path.write_bytes(original+b'tamper')
                program='import runpy; from pathlib import Path; runpy.run_path(%r)[\"read_prepared\"](Path(%r))' % (str(MODULE_PATH), str(self.src))
                for options in ([], ['-O']):
                    with self.subTest(options=options):
                        out=subprocess.run([sys.executable,*options,'-c',program],cwd=Path(__file__).parent,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
                        self.assertNotEqual(out.returncode,0)
                        self.assertIn(b'digest mismatch',out.stderr)
                path.write_bytes(original)
    def test_failed_report(self):
        self.report('FAIL')
        with self.assertRaises(ValueError): read_prepared(self.src)
    def test_endpoint_and_kind(self):
        for change in ('endpoint','kind'):
            docs=[dict(x) for x in self.docs]
            if change=='endpoint': docs[1]['controlPlaneEndpoint']='attacker:6443'
            else: docs[0]['kind']='Other'
            self.config.write_text(yaml.safe_dump_all(docs));self.report()
            with self.subTest(change=change),self.assertRaises(ValueError): read_prepared(self.src)
    def test_outside_symlink_rejected(self):
        outsider=self.base/'external';outsider.write_bytes(self.ca.read_bytes());self.ca.unlink();self.ca.symlink_to(outsider)
        with self.assertRaises(ValueError): read_prepared(self.src)
    def test_bad_ca_never_creates_output(self):
        self.ca.write_bytes(b'not a certificate');self.report();out=self.base/'out'
        with self.assertRaises(subprocess.CalledProcessError): prepare(self.src,out)
        self.assertFalse(out.exists())

    def test_api_freshness_and_identity_fail_before_output(self):
        cases = (
            {'expires': self.now - dt.timedelta(minutes=1)},
            {'expires': self.now + dt.timedelta(minutes=4)},
            {'starts': self.now + dt.timedelta(minutes=1)},
            {'address': '172.30.56.9'},
            {'signer': ec.generate_private_key(ec.SECP256R1())},
        )
        for i, case in enumerate(cases):
            with self.subTest(case=i):
                self.make_leaf(**case); self.report()
                output = self.base / ('invalid-pki-' + str(i))
                with self.assertRaises(subprocess.CalledProcessError):
                    prepare(self.src, output)
                self.assertFalse(output.exists())

    def test_expired_ca_rejected_before_output(self):
        ca = (x509.CertificateBuilder().subject_name(self.name).issuer_name(self.name)
              .public_key(self.key.public_key()).serial_number(3)
              .not_valid_before(self.now-dt.timedelta(days=2))
              .not_valid_after(self.now-dt.timedelta(days=1))
              .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
              .sign(self.key, hashes.SHA256()))
        self.ca.write_bytes(ca.public_bytes(serialization.Encoding.PEM)); self.report()
        output = self.base/'expired-ca'
        with self.assertRaises(subprocess.CalledProcessError): prepare(self.src, output)
        self.assertFalse(output.exists())

    def test_root_directory_symlink_rejected(self):
        outside=self.base/'outside';self.root.rename(outside);self.root.symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'root must not be a symlink'): read_prepared(self.src)

if __name__=='__main__': unittest.main()
