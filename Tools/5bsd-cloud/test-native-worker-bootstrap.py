import datetime as dt
import hashlib
import importlib.util
import json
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
        c=x509.CertificateBuilder().subject_name(n).issuer_name(n).public_key(k.public_key()).serial_number(1).not_valid_before(now-dt.timedelta(days=1)).not_valid_after(now+dt.timedelta(days=1)).sign(k, hashes.SHA256())
        self.ca.write_bytes(c.public_bytes(serialization.Encoding.PEM)); self.report()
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
    def test_tampered_config_or_ca_rejected_even_optimized(self):
        for path in (self.config,self.ca):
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

    def test_root_directory_symlink_rejected(self):
        outside=self.base/'outside';self.root.rename(outside);self.root.symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'root must not be a symlink'): read_prepared(self.src)

if __name__=='__main__': unittest.main()
