import hashlib
import datetime as dt
import ipaddress
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
import importlib.util
import io
import json
import os
from pathlib import Path
import tarfile
import tempfile
import sys
from unittest.mock import patch
import subprocess
import unittest

HERE=Path(__file__).parent
spec=importlib.util.spec_from_file_location('deploy',HERE/'deploy-native-control-config.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)

class ArchiveValidation(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)/'config'; self.root.mkdir(mode=0o700)
        self.names=['etc/rc.conf.d/etcd36','etc/rc.conf.d/kube_apiserver',
                    'etc/rc.conf.d/kube_controller_manager','etc/rc.conf.d/kube_scheduler',
                    'usr/local/etc/etcd/etcd.yaml','usr/local/etc/kubernetes/admin.conf',
                    'usr/local/etc/kubernetes/pki/ca.crt','usr/local/etc/kubernetes/pki/apiserver.crt',
                    'usr/local/etc/kubernetes/pki/etcd/ca.crt',
                    'usr/local/etc/kubernetes/pki/etcd/healthcheck-client.crt',
                    'usr/local/etc/kubernetes/pki/etcd/healthcheck-client.key']
        self.archive()
    def archive(self, mutate=None):
        files={n:hashlib.sha256(n.encode()).hexdigest() for n in self.names}
        stream=io.BytesIO()
        with tarfile.open(fileobj=stream,mode='w') as tar:
            for n in self.names:
                m=tarfile.TarInfo(n); data=n.encode(); m.mode=0o600; m.size=len(data); m.uid=m.gid=0
                if mutate: m,data=mutate(m,data)
                if m: tar.addfile(m,io.BytesIO(data) if m.isfile() else None)
        payload=stream.getvalue(); (self.root/'configuration.tar').write_bytes(payload)
        report={'result':'PREPARED','archive_sha256':hashlib.sha256(payload).hexdigest(),'file_sha256':files}
        (self.root/'result.json').write_text(json.dumps(report))
        for f in self.root.iterdir(): f.chmod(0o600)
    def test_valid(self):
        data, files, _ = module.validate(self.root)
        self.assertEqual(set(files),set(self.names));self.assertGreater(len(data),0)
    def test_archive_digest(self):
        with (self.root/'configuration.tar').open('ab') as f:f.write(b'tampered')
        with self.assertRaisesRegex(ValueError,'archive digest'):module.validate(self.root)
    def test_unsafe_members(self):
        def changes(m,data,scenario):
            if m.name!=self.names[0]:return m,data
            if scenario=='missing':return None,data
            if scenario=='link':m.type=tarfile.SYMTYPE;m.linkname='/etc/passwd';m.size=0
            if scenario=='mode':m.mode=0o644
            if scenario=='owner':m.uid=1
            if scenario=='content':data=b'X'*len(data)
            if scenario=='path':m.name='../../etc/passwd'
            return m,data
        for scenario in ('missing','link','mode','owner','content','path'):
            with self.subTest(scenario=scenario):
                self.archive(lambda m,d:changes(m,d,scenario))
                with self.assertRaises(ValueError):module.validate(self.root)
    def test_etcd_health_credentials_required(self):
        self.names.remove('usr/local/etc/kubernetes/pki/etcd/healthcheck-client.key'); self.archive()
        with self.assertRaisesRegex(ValueError,'missing required'): module.validate(self.root)
    def test_public_inputs_refused(self):
        (self.root/'configuration.tar').chmod(0o644)
        with self.assertRaisesRegex(ValueError,'private'):module.validate(self.root)



class CertificatePreflight(unittest.TestCase):
    def certificates(self, expired=False, address='172.30.56.1'):
        key=ec.generate_private_key(ec.SECP256R1()); now=dt.datetime.now(dt.timezone.utc)
        name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'test-ca')])
        ca=(x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(now-dt.timedelta(days=2)).not_valid_after(now+dt.timedelta(days=2))
            .add_extension(x509.BasicConstraints(ca=True,path_length=None),True).sign(key,hashes.SHA256()))
        end=now-dt.timedelta(minutes=1) if expired else now+dt.timedelta(days=1)
        leaf=(x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'api')]))
              .issuer_name(name).public_key(key.public_key()).serial_number(2)
              .not_valid_before(now-dt.timedelta(days=1)).not_valid_after(end)
              .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(address))]),False)
              .sign(key,hashes.SHA256()))
        stream=io.BytesIO()
        with tarfile.open(fileobj=stream,mode='w') as tar:
            for name,cert in [('ca.crt',ca),('apiserver.crt',leaf)]:
                data=cert.public_bytes(serialization.Encoding.PEM)
                member=tarfile.TarInfo('usr/local/etc/kubernetes/pki/'+name);member.size=len(data)
                tar.addfile(member,io.BytesIO(data))
        return stream.getvalue()
    def test_valid_certificates_and_failures(self):
        module.check_api_certificates(self.certificates())
        for options in ({'expired':True},{'address':'172.30.56.99'}):
            with self.subTest(options=options),self.assertRaises(subprocess.CalledProcessError):
                module.check_api_certificates(self.certificates(**options))

class Protocol(ArchiveValidation):
    def setUp(self):
        super().setUp()
        base=self.root.parent
        self.image=base/'image'; self.image.mkdir()
        self.key=base/'key'; self.key.write_text('private test key'); self.key.chmod(0o600)
        host=b'[127.0.0.1]:25441 ssh-ed25519 AAAA\n'
        (self.image/'known_hosts').write_bytes(host)
        build={'result':'BUILT_NOT_BOOTED','known_hosts_sha256':module.digest(host),'guest_image_sha256':'abc'}
        b=json.dumps(build).encode(); (self.image/'result.json').write_bytes(b)
        launch={'known_hosts_sha256':module.digest(host),'build_report_sha256':module.digest(b),'image_sha256':'abc'}
        (self.image/'run-command.json').write_text(json.dumps(launch))
        self.work=base/'output'; self.calls=[]
        self.args=['deploy','--configuration',str(self.root),'--image',str(self.image),
                   '--key',str(self.key),'--ssh-port','25441','--work',str(self.work)]
    def run_protocol(self, fail=None):
        original=Path.is_relative_to
        def relative(path, *other):
            return True if other == ('/usr/obj',) else original(path,*other)
        def fake(args, **kw):
            assert args[args.index('-F') + 1] == '/dev/null'
            for option in ('IdentitiesOnly=yes', 'ForwardAgent=no', 'ClearAllForwardings=yes',
                           'GlobalKnownHostsFile=/dev/null', 'StrictHostKeyChecking=yes'):
                assert option in args
            command=args[-1]; self.calls.append((command, kw.get('input')))
            if fail and fail in command:
                raise subprocess.CalledProcessError(1,args)
            return subprocess.CompletedProcess(args,0,b'',b'')
        with patch.object(Path,'is_relative_to',relative),patch.object(sys,'argv',self.args),patch.object(module.subprocess,'run',fake),patch.object(module,'check_api_certificates'):
            return module.main()
    def test_ordered_protocol(self):
        self.assertEqual(self.run_protocol(),0)
        commands=[x[0] for x in self.calls]
        self.assertIn('5bsd-cloud-disposable',commands[0]); self.assertIn('cat >',commands[1])
        self.assertEqual(self.calls[1][1],(self.root/'configuration.tar').read_bytes())
        self.assertIn('tar -xpf',commands[2]); self.assertIn('sha256 -q',commands[3])
        self.assertIn('etcd36 start',commands[4]); self.assertIn('endpoint health',commands[5])
        self.assertEqual(commands[6], 'service kube_apiserver start'); self.assertIn('get --raw=/readyz',commands[7])
        self.assertIn('kube_controller_manager start',commands[8]); self.assertIn('kube_scheduler start',commands[8])
        self.assertEqual(json.loads((self.work/'result.json').read_text())['result'],'API_READY')
    def test_preflight_failure_does_not_transfer(self):
        self.assertEqual(self.run_protocol('5bsd-cloud-disposable'),1)
        self.assertEqual(len(self.calls),1)
        self.assertEqual(json.loads((self.work/'result.json').read_text())['stage'],'preflight')
    def test_failed_verification_does_not_start_services(self):
        self.assertEqual(self.run_protocol('tar -xpf'),1)
        self.assertFalse(any('etcd36 start' in c for c,_ in self.calls))
        result=json.loads((self.work/'result.json').read_text())
        self.assertEqual(result['result'],'FAIL'); self.assertEqual(result['stage'],'transfer')
    def test_launch_identity_mismatch_blocks_all_remote_commands(self):
        (self.image/'known_hosts').write_text('[127.0.0.1]:25441 ssh-ed25519 BBBB\n')
        with self.assertRaisesRegex(ValueError,'host key evidence mismatch'):self.run_protocol()
        self.assertFalse(self.work.exists());self.assertFalse(self.calls)

if __name__=='__main__':unittest.main()
