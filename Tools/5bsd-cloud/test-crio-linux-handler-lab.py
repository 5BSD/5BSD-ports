import importlib.util,json,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('lab',Path(__file__).with_name('qualify-crio-linux-handler-lab.py'));m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
BASE='''[crio]
root="/var/db/containers/storage"
storage_driver="vfs"
[crio.runtime]
default_runtime="ocijail"
[crio.runtime.runtimes.ocijail]
runtime_path="/usr/local/bin/ocijail"
runtime_root="/var/run/ocijail"
[crio.image]
pause_image="registry/pause@sha256:0000000000000000000000000000000000000000000000000000000000000000"
'''
class Safety(unittest.TestCase):
 def lab(self,path):return m.Lab({'key':'key','known_hosts':'hosts','ssh_port':22250},path)
 def test_dedicated_config_preserves_every_default_value(self):
  before=m.tomllib.loads(BASE)
  for drift in (False,True):
   after=m.tomllib.loads(m.config_with_handler(BASE,'qual-linux-r1',drift));policy=after['crio']['runtime']['runtimes'].pop('qual-linux-r1')
   self.assertEqual(after,before);self.assertEqual(policy['required_image_os'],'linux')
  with self.assertRaises(ValueError):m.config_with_handler(BASE,'ocijail')
  with self.assertRaises(ValueError):m.config_with_handler(m.config_with_handler(BASE,'qual-linux-r1'),'qual-linux-r1')
 def test_only_requested_persisted_image_field_changes(self):
  original={'annotations':{'io.kubernetes.cri-o.ContainerType':'container','io.kubernetes.cri-o.ImageRef':'a'*64,'user':'preserved'},'root':{'path':'owned'}}
  for kind in ('missing-id','missing-image','wrong-image'):
   got=json.loads(m.mutate_owned_spec(json.dumps(original),kind,'b'*64));self.assertEqual(got['root'],original['root']);self.assertEqual(got['annotations']['user'],'preserved')
   if kind=='missing-id':self.assertNotIn('io.kubernetes.cri-o.ImageRef',got['annotations'])
   else:self.assertEqual(got['annotations']['io.kubernetes.cri-o.ImageRef'],'0'*64 if kind=='missing-image' else 'b'*64)
  original['annotations']['io.kubernetes.cri-o.ContainerType']='sandbox'
  with self.assertRaises(ValueError):m.mutate_owned_spec(json.dumps(original),'wrong-image','b'*64)
 def test_timeout_or_unrelated_error_cannot_satisfy_expected_rejection(self):
  with tempfile.TemporaryDirectory() as d:
   lab=self.lab(Path(d))
   for result in ({'error':'required image but deadline','code':'DeadlineExceeded'},{'error':'unrelated failure','code':'Unknown'},{'response':{}}):
    with patch.object(lab,'run',return_value=json.dumps(result).encode()):
     with self.assertRaises(ValueError):lab.rpc('StartContainer',{},'required image')
   with patch.object(lab,'run',return_value=b'{"error":"required image mismatch","code":"Unknown"}'):
    self.assertEqual(lab.rpc('StartContainer',{},'required image')['code'],'Unknown')
 def test_foreign_workload_prevents_cleanup_before_any_rpc(self):
  with tempfile.TemporaryDirectory() as d:
   lab=self.lab(Path(d))
   with patch.object(lab,'identity'),patch.object(lab,'ids',return_value=({'foreign'},set())),patch.object(lab,'rpc') as rpc:
    with self.assertRaises(ValueError):lab.cleanup()
    rpc.assert_not_called()
 def test_ssh_timeout_is_not_retried(self):
  with tempfile.TemporaryDirectory() as d:
   lab=self.lab(Path(d))
   with patch.object(m.subprocess,'run',side_effect=subprocess.TimeoutExpired('ssh',660)) as run:
    with self.assertRaises(subprocess.TimeoutExpired):lab.rpc('CreateContainer',{})
    self.assertEqual(run.call_count,1)
   self.assertEqual(json.loads((Path(d)/'result.json').read_text())['last_command'],'0001')
 def test_rejection_checks_retained_storage_and_jail_identity(self):
  with tempfile.TemporaryDirectory() as d:
   lab=self.lab(Path(d))
   with patch.object(lab,'storage_snapshot',side_effect=[['owned'],['owned','foreign']]),patch.object(lab,'rpc',return_value={'error':'expected'}):
    with self.assertRaises(ValueError):lab.start('a'*64,'expected')
 def test_intervening_owned_spec_change_blocks_mutation_and_restore(self):
  import hashlib
  with tempfile.TemporaryDirectory() as d:
   lab=self.lab(Path(d));cid='a'*64;lab.owned_containers.add(cid)
   path='/var/db/containers/storage/vfs-containers/'+cid+'/userdata/config.json'
   for restoring in (False,True):
    lab.backups={path:{'modified_sha256':hashlib.sha256(b'expected').hexdigest()}} if restoring else {}
    lab.prepared_specs={path:hashlib.sha256(b'expected').hexdigest()}
    with patch.object(lab,'guard_owned'),patch.object(lab,'run',side_effect=[b'',b'',b'external change']),patch.object(lab,'upload') as upload:
     with self.assertRaisesRegex(ValueError,'changed'):lab.restart('config',{path:b'new'})
     upload.assert_not_called()
class BuildSafety(unittest.TestCase):
 def setUp(self):
  spec=importlib.util.spec_from_file_location('probe_builder',Path(__file__).with_name('build-cri-policy-probe.py'));self.b=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.b)
 def test_environment_cannot_inherit_architecture_or_compiler_injection(self):
  inherited={'HOME':'/home/test','GOARCH':'386','GOFLAGS':'-overlay=evil','GOENV':'/evil','CC':'evil','CGO_CFLAGS':'-include evil','LD_PRELOAD':'evil','GOAMD64':'v4','GOTOOLCHAIN':'evil','GOWORK':'/evil'}
  env=self.b.build_env(inherited,Path('/usr/obj/test'),'amd64',8)
  self.assertEqual(env['GOARCH'],'amd64');self.assertEqual(env['GOFLAGS'],'');self.assertEqual(env['GOENV'],'off');self.assertEqual(env['CC'],'/usr/bin/cc')
  for key in ('CGO_CFLAGS','LD_PRELOAD','GOAMD64'):self.assertNotIn(key,env)
  self.assertEqual(self.b.native_arch('aarch64'),'arm64')
  with self.assertRaises(ValueError):self.b.native_arch('i386')
 def test_actual_binary_header_must_match_native_guest(self):
  import struct
  with tempfile.TemporaryDirectory() as d:
   path=Path(d)/'probe'
   header=bytearray(20);header[:7]=b'\x7fELF\x02\x01\x01';struct.pack_into('<HH',header,16,2,62);path.write_bytes(header)
   self.assertEqual(self.b.verify_elf(path,'amd64')['machine'],62)
   with self.assertRaises(ValueError):self.b.verify_elf(path,'arm64')
   path.write_bytes(b'#!/bin/sh')
   with self.assertRaises(ValueError):self.b.verify_elf(path,'amd64')
if __name__=='__main__':unittest.main()
