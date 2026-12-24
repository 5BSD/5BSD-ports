#!/usr/bin/env python3.12
"""Offline evidence and generated-transaction tests; no SSH or guest calls."""
import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

spec=importlib.util.spec_from_file_location('deployer',Path(__file__).with_name('deploy-kubelet-package-lab.py'))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
UPDATER=Path(__file__).with_name('update-kubelet-lab.py')
C={'hostuuid':'host-uuid','hostname':'worker','node':'worker','node_uid':'node-uuid',
 'current_binary_sha256':hashlib.sha256(b'old').hexdigest(),'current_binary_version':'Kubernetes v1.36.1-5bsd.1',
 'crio_binary_sha256':'c'*64,'kubectl_sha256':'d'*64,'kubectl_path':'/usr/local/bin/kubectl',
 'child_command':'/usr/local/bin/kubelet --config=/var/db/kubelet/config.yaml',
 'worker':{'port':22247,'key':'/usr/obj/key','known_hosts':'/usr/obj/known'},
 'control_plane':{'port':22245,'key':'/usr/obj/key2','known_hosts':'/usr/obj/known2','user':'tester','machine_id':'e'*32},
 'topology_mode':'unavailable','expected_counts':{'machine_cpu_cores':2,'machine_cpu_physical_cores':2,'machine_cpu_sockets':0}}
PROOF={'binary_sha256':hashlib.sha256(b'new').hexdigest(),'rc_sha256':'f'*64}


class Evidence(unittest.TestCase):
 def test_config_validation(self):
  m.validate(C)
  for field,value in [('hostuuid','bad;cmd'),('current_binary_sha256','wrong'),('child_command','/usr/local/bin/kubelet'),('kubectl_path','/tmp/../bad')]:
   c=copy.deepcopy(C);c[field]=value
   with self.subTest(field=field),self.assertRaises(RuntimeError):m.validate(c)
 def test_none_config(self):
  m.none_config({'kubeletconfig':{'cpuManagerPolicy':'none','memoryManagerPolicy':'None'}})
  for field,value in [('cpuManagerPolicy','static'),('reservedSystemCPUs','0'),('topologyManagerPolicy','single-numa-node'),('cpuManagerPolicyOptions',{'full-pcpus-only':'true'})]:
   with self.subTest(field=field),self.assertRaises(RuntimeError):m.none_config({'kubeletconfig':{field:value}})
 def test_ready_is_not_identity_or_renewal(self):
  node={'metadata':{'uid':'node-uuid','name':'worker'},'status':{'nodeInfo':{'operatingSystem':'freebsd','machineID':'worker'},'conditions':[{'type':'Ready','status':'True'}]}}
  self.assertTrue(m.ready_node(node,C))
  node['metadata']['uid']='foreign'
  with self.assertRaises(RuntimeError):m.ready_node(node,C)
  self.assertFalse(m.lease_advanced('2026-11-16T01:00:00Z','2026-11-16T01:00:00Z'))
  self.assertFalse(m.lease_advanced('2026-11-16T00:59:59Z','2026-11-16T01:00:00Z'))
  self.assertTrue(m.lease_advanced('2026-11-16T01:00:00.1Z','2026-11-16T01:00:00Z'))
  with self.assertRaises(RuntimeError):m.lease_advanced('2026-11-16T01:00:01','2026-11-16T01:00:00')
 def test_counts_reject_missing_duplicate_wrong(self):
  text='\n'.join(name+'{boot_id="boot"} '+str(value) for name,value in C['expected_counts'].items())
  self.assertEqual(m.metric_counts(text,C['expected_counts']),C['expected_counts'])
  for bad in ['',text+'\nmachine_cpu_cores 2',text.replace('machine_cpu_sockets{boot_id="boot"} 0','machine_cpu_sockets 1')]:
   with self.assertRaises(RuntimeError):m.metric_counts(bad,C['expected_counts'])
 def test_template_drift_refused(self):
  base=m.updater_template(UPDATER)
  with self.assertRaises(RuntimeError):m.transaction(C,PROOF,'/tmp/5bsd-kubelet-deploy-test',base+'\n')
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'updater.py';p.write_text(UPDATER.read_text()+'\n')
   with self.assertRaises(RuntimeError):m.updater_template(p)
 def test_unqualified_receipt_refused(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'result.json'
   for receipt in [{'result':'RUNNING','package_payload':'PASS'}, {'result':'PASS','package_payload':'PASS','portrevision':6,'expected_portrevision':6}]:
    p.write_text(json.dumps(receipt))
    with self.assertRaises(RuntimeError):m.verify(p,Path('/usr/obj/ports'))
 def test_generated_shell_syntax_and_boundaries(self):
  shell=m.transaction(C,PROOF,'/tmp/5bsd-kubelet-deploy-test',m.updater_template(UPDATER))
  subprocess.run(['/bin/sh','-n'],input=shell,text=True,check=True)
  self.assertLess(shell.index('trap rollback EXIT HUP INT TERM'),shell.index('service kubelet stop\nset +e'))
  self.assertLess(shell.index('while test ! -f "$d/approved"'),shell.rindex('trap - EXIT HUP INT TERM'))
  self.assertIn('test "$(sysctl -n kern.hostuuid)" = host-uuid',shell)
  self.assertIn('ROLLBACK_SUPERVISOR_CHANGED',shell)
  self.assertNotIn('__NEW_SHA__',shell)
 def test_failure_persisted_before_rollback_wait(self):
  source=Path(m.__file__).read_text()
  failure=source.index("result.update(result='FAIL_INSPECT_BEFORE_RETRY'")
  persisted=source.index('        save()',failure)
  reject=source.index("run('worker','test -d '",failure)
  wait=source.index('process.wait(timeout=720)',failure)
  self.assertLess(persisted,reject)
  self.assertLess(persisted,wait)
 def test_transaction_lifecycle_with_mocked_guards(self):
  original=m.transaction(C,PROOF,'/tmp/5bsd-kubelet-deploy-test',m.updater_template(UPDATER))
  for case in ('success','stop','install','start','ready-rejected','missing-stage','missing-marker'):
   with self.subTest(case=case),tempfile.TemporaryDirectory() as d:
    root=Path(d)
    for name in ('usr/local/bin','tmp/5bsd-kubelet-deploy-test','tests','var/run/5bsd-kubelet-deploy.lock','bin'):(root/name).mkdir(parents=True,exist_ok=True)
    current=root/'usr/local/bin/kubelet';current.write_bytes(b'old')
    guest=root/'tmp/5bsd-kubelet-deploy-test'
    if case!='missing-stage':(guest/'new.binary').write_bytes(b'new')
    if case!='missing-marker':(root/'tests/5bsd-cloud-disposable').touch()
    (root/'running').touch()
    (guest/('rejected' if case=='ready-rejected' else 'approved')).touch()
    # Host-specific identity/hash/config/process probes are mocked explicitly;
    # the maintained stop/install/start/trap rollback and pending-Ready path run.
    start=original.index('\numask 077');end=original.index('\ntest -f /tests/5bsd-cloud-disposable',original.index("trap 'rmdir /var/run/5bsd-kubelet-deploy.lock' EXIT"))
    fake='''
d=/tmp/5bsd-kubelet-deploy-test
owned_process() { test -e "$TEST_ROOT/running"; }
preserve() { return 0; }
capture_supervisor() { return 0; }
check_supervisor() { return 0; }
'''
    shell=original[:start]+fake+original[end:]
    shell=re.sub(r'/usr/local/bin/|/tmp/5bsd-kubelet-deploy-test|/tests/|/var/run/',lambda x:str(root)+x.group(0),shell)
    (root/'bin/service').write_text('''#!/bin/sh
set -eu
if test "$2" = "$TEST_CASE" && test ! -e "$TEST_ROOT/injected"; then touch "$TEST_ROOT/injected"; exit 1; fi
case "$2" in
 onestatus) test -e "$TEST_ROOT/running";;
 stop) rm -f "$TEST_ROOT/running";;
 start) touch "$TEST_ROOT/running";;
 *) exit 70;;
esac
''')
    (root/'bin/pgrep').write_text('#!/bin/sh\ntest -e "$TEST_ROOT/running"\n')
    (root/'bin/install').write_text('#!/bin/sh\nif test "$TEST_CASE" = install; then exit 1; fi\nexec /usr/bin/install "$@"\n')
    for f in (root/'bin').iterdir():f.chmod(0o755)
    env=dict(os.environ,PATH=str(root/'bin')+':/sbin:/bin:/usr/sbin:/usr/bin',TEST_ROOT=str(root),TEST_CASE=case)
    r=subprocess.run(['/bin/sh','-s'],input=shell,text=True,capture_output=True,env=env,timeout=15)
    self.assertEqual(r.returncode==0,case=='success',(case,r.stdout,r.stderr))
    self.assertEqual(current.read_bytes(),b'new' if case=='success' else b'old')
    self.assertTrue((root/'running').exists())
    if case not in ('missing-stage','missing-marker','success'):
     self.assertIn('ROLLBACK_PROCESS_RESTORED',r.stdout)


if __name__=='__main__':unittest.main()
