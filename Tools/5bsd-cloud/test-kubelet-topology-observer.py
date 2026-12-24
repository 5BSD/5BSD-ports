#!/usr/bin/env python3.12
"""Offline builder guards; no compiler or observer execution."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

spec=importlib.util.spec_from_file_location('builder',Path(__file__).with_name('build-kubelet-topology-observer.py'))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

class Builder(unittest.TestCase):
 def test_receipts_reject_unfinished_wrong_revision(self):
    with tempfile.TemporaryDirectory() as d:
      p=Path(d)/'receipt.json'
      good={'result':'PASS','package_payload':'PASS','portrevision':7,'expected_portrevision':7}
      p.write_text(json.dumps(good));m.validate_receipt(p)
      for field,value in [('result','RUNNING'),('package_payload','FAIL'),('portrevision',6),('expected_portrevision',6)]:
        p.write_text(json.dumps(dict(good,**{field:value})))
        with self.assertRaises(ValueError):m.validate_receipt(p)
 def test_source_confinement_and_native_input(self):
    with tempfile.TemporaryDirectory() as d:
      work=Path(d);source=work/'workdirs/src';source.mkdir(parents=True)
      (source/'go.mod').touch();(source/'pkg/kubelet/cadvisor').mkdir(parents=True)
      native=source/'pkg/kubelet/cadvisor/topology_native_freebsd.go';native.touch()
      self.assertEqual(m.source_path(str(source),work),source)
      for text in (str(work),str(source)+'\n/foreign'):
        with self.assertRaises(ValueError):m.source_path(text,work)
      native.unlink()
      with self.assertRaises(ValueError):m.source_path(str(source),work)
 def test_manifest_detects_changes_and_escaping_links(self):
    with tempfile.TemporaryDirectory() as d:
      source=Path(d)/'source';source.mkdir();f=source/'go.mod';f.write_text('one')
      (source/'local-link').symlink_to('go.mod')
      before=m.source_manifest(source);f.write_text('two')
      self.assertNotEqual(m.source_manifest(source),before)
      (source/'bad-link').symlink_to('/etc/passwd')
      with self.assertRaises(ValueError):m.source_manifest(source)
 def test_build_command_only_compiles(self):
    command=m.build_command(['make','-C','/usr/obj/ports/sysutils/kubelet','MAKE_JOBS_NUMBER=8'],8)
    self.assertEqual(command[:4],['nice','-n','20','make'])
    self.assertIn('do-build',command);self.assertNotIn('run',command);self.assertNotIn('test',command)
    self.assertIn('MAKE_JOBS_NUMBER=8',command)
    self.assertIn('GO_TARGET=./cmd/5bsd-topology-observer:topology-observer',command)
    self.assertNotIn('stage',command)
    self.assertNotIn('package',command)
    with self.assertRaises(ValueError):m.build_command([],0)
 def test_workspace_vendor_environment_and_native_flags(self):
    with tempfile.TemporaryDirectory() as d:
      work=Path(d);source=work/'workdirs/source';source.mkdir(parents=True)
      (source/'go.work').write_text('go 1.26.0\nuse .\n')
      text='\n'.join(['GOTOOLCHAIN=local CGO_ENABLED=1 CGO_CFLAGS="-I/usr/local/include" GO_NO_VENDOR_CHECKS=1',
                      '-buildvcs=false -mod=vendor','/usr/local/bin/go126',str(source),str(work/'workdirs/bin'),'/usr/bin/env -i'])+'\n'
      values,binary=m.port_build_inputs(text,source,work)
      self.assertEqual(binary,work/'workdirs/bin/topology-observer')
      self.assertIn('GO_NO_VENDOR_CHECKS=1',values['GO_ENV'])
      self.assertIn('CGO_CFLAGS="-I/usr/local/include"',values['GO_ENV'])
      for bad in (text.replace('GOTOOLCHAIN=local','GOTOOLCHAIN=local GOWORK=off'),
                  text.replace('-mod=vendor','-mod=mod'),text.replace('CGO_ENABLED=1','CGO_ENABLED=0'),
                  text.replace('/usr/bin/env -i','/usr/bin/env'),text.replace(str(work/'workdirs/bin'),'/tmp/foreign')):
        with self.assertRaises(ValueError):m.port_build_inputs(bad,source,work)
      (source/'go.work').unlink()
      with self.assertRaisesRegex(ValueError,'workspace missing'):m.port_build_inputs(text,source,work)
 def test_cpu_environment_mismatch_rejected(self):
    with self.assertRaises(ValueError):m.build_command(['make','MAKE_JOBS_NUMBER=1'],16)
 def test_build_metadata_rejects_non_native_or_ambiguous(self):
    text='\tbuild\tGOOS=freebsd\n\tbuild\tGOARCH=amd64\n\tbuild\tCGO_ENABLED=1\n'
    m.validate_build_metadata(text)
    for bad in ('',text.replace('freebsd','linux'),text.replace('amd64','arm64'),text.replace('CGO_ENABLED=1','CGO_ENABLED=10'),text+'\tbuild\tGOOS=freebsd\n'):
      with self.assertRaises(ValueError):m.validate_build_metadata(bad)
 def test_observer_uses_production_path_and_guards(self):
    source=m.OBSERVER
    self.assertIn('freebsd && amd64 && cgo',source)
    self.assertIn('cadvisor.New(klog.Background(), nil, "/", nil, false, false)',source)
    self.assertEqual(source.count('client.MachineInfo()'),1)
    self.assertLess(source.index('guest hostuuid differs'),source.index('client.MachineInfo()'))
    self.assertIn('two-vCPU guest required',source)
    for forbidden in ('validateFreeBSDTopology','readFreeBSDTopologySnapshot','fake','exec.Command','os.WriteFile'):
      self.assertNotIn(forbidden,source)

if __name__=='__main__':unittest.main()
