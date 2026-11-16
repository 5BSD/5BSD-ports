#!/usr/bin/env python3.12
"""Offline runner failure checks; no SSH, compiler or native observer execution."""
import ast
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

spec=importlib.util.spec_from_file_location('runner',Path(__file__).with_name('run-kubelet-topology-observer-lab.py'))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
CHECKER=Path(__file__).with_name('check-kubelet-topology-lab.py')
c=m.module(CHECKER,'checker')
ORACLE={'online':[0,1],'topology':[{'node_id':0,'cores':[{'socket_id':0,'core_id':0,'thread_ids':[0]},{'socket_id':0,'core_id':1,'thread_ids':[1]}]}]}


def states(offset=0):
 key={'family':4,'raw_family':2,'rdomain':0,'addresses':['10.0.2.2','10.0.2.15'],'ports':[12345,22]}
 return {'schema_version':1,'collector':'5bsd-pf-state-inventory-v1','complete':True,'atomic_with_rules':False,'record_size':264,'clock':'guest-monotonic','collection_started':{'seconds':10+offset,'nanoseconds':0},'collection_finished':{'seconds':10+offset,'nanoseconds':1},'states':[{'id':'0000000000000001','creator_id':'00000001','protocol':6,'direction':'in','interface':'vtnet0','wire':key,'stack':copy.deepcopy(key),'age_seconds':1,'expires_in_seconds':99,'timeout_class':1}]}


def observed():
 state=dict.fromkeys(('pf_rules','pf_nat','pf_states','pf_states_verbose','pf_anchors','pf_anchor_rules','pf_anchor_nat','pf_nested_anchors','jails'),'')
 state.update(kernel={'kern.version':'test','kern.boottime':'boot','kern.bootfile':'/boot/kernel/kernel'},crio_pid='123',crio_process='122 Wed Nov16 /usr/local/bin/crio',mounts='ufs / rw',pods=[],containers=[],file_hashes={'/usr/local/bin/crio':'a'*64})
 info={'topology':ORACLE['topology'],'num_cores':2,'num_physical_cores':2,'num_sockets':1}
 return {'result':'OBSERVATION_CAPTURED','states_before':states(),'states_after':states(1),'ssh_connection':'10.0.2.2 12345 10.0.2.15 22','observer_started':True,'observer_exit':0,'before':state,'after':copy.deepcopy(state),'machine_stdout':json.dumps(info)}

class Runner(unittest.TestCase):
 def test_success_requires_full_mapping_and_state(self):
    result=observed();m.validate_observation(result,c,ORACLE)
    for kind in ('timeout','nonzero','false-exit','not-started','empty-state','changed-crio','new-jail','missing-state','count-only','wrong-mapping'):
      result=observed()
      if kind=='timeout':result['observer_timeout']=True
      elif kind=='nonzero':result['observer_exit']=1
      elif kind=='false-exit':result['observer_exit']=False
      elif kind=='not-started':result['observer_started']=False
      elif kind=='empty-state':result['before']=result['after']={}
      elif kind=='changed-crio':result['after']['crio_pid']='124'
      elif kind=='new-jail':result['after']['jails']='jid=4 name=new'
      elif kind=='missing-state':result['states_after']['states']=[]
      elif kind=='count-only':result['machine_stdout']=json.dumps({'topology':[],'num_cores':2})
      elif kind=='wrong-mapping':
        info=json.loads(result['machine_stdout']);info['topology'][0]['cores'][1]['socket_id']=1;result['machine_stdout']=json.dumps(info)
      with self.subTest(kind=kind),self.assertRaises(ValueError):m.validate_observation(result,c,ORACLE)
 def test_typed_states_ignore_lifetimes_record_new_but_preserve_identity(self):
    result=observed();a=result['states_after']['states'][0]
    a.update(age_seconds=5,expires_in_seconds=94,timeout_class=2)
    new=copy.deepcopy(a);new['id']='0000000000000002';result['states_after']['states'].append(new)
    result['after']['pf_states_verbose']='changed counters/expiry'
    m.validate_observation(result,c,ORACLE)
    self.assertEqual(result['state_preservation']['new_identities'],[['0000000000000002','00000001']])
    for field,value in [('creator_id','00000002'),('protocol',17),('direction','out'),('interface','vtnet1')]:
      r=observed();r['states_after']['states'][0][field]=value
      with self.subTest(field=field),self.assertRaises(ValueError):m.validate_observation(r,c,ORACLE)
    for which in ('wire','stack'):
      r=observed();r['states_after']['states'][0][which]['ports'][0]=54321
      with self.assertRaises(ValueError):m.validate_observation(r,c,ORACLE)
 def test_incomplete_abi_duplicate_clock_and_management_rejected(self):
    for case in ('partial','abi','duplicate','clock','management','reboot','kernel','bootfile'):
      r=observed()
      if case=='partial':r['states_before']['complete']=False
      elif case=='abi':r['states_before']['record_size']=1
      elif case=='duplicate':r['states_before']['states']*=2
      elif case=='clock':r['states_after']['collection_started']['seconds']=0
      elif case=='management':r['ssh_connection']='10.0.2.2 55555 10.0.2.15 22'
      else:r['after']['kernel'][{'reboot':'kern.boottime','kernel':'kern.version','bootfile':'kern.bootfile'}[case]]='changed'
      with self.subTest(case=case),self.assertRaises(ValueError):m.validate_observation(r,c,ORACLE)
 def test_collector_and_identity_pins(self):
    with tempfile.TemporaryDirectory() as d:
      root=Path(d);p=root/'result.json';p.write_text('{"result":"FAIL"}')
      with self.assertRaisesRegex(ValueError,'incomplete'):m.verify_collector(p,m.sha(p),root)
      with self.assertRaisesRegex(ValueError,'changed'):m.verify_collector(p,'0'*64,root)
      guest={'hostname':'guest','hostuuid':'uuid'};collector={'pf_header_sha256':'a'*64}
      r=dict(guest,kernel={'kern.version':'kernel','kern.boottime':'boot','kern.bootfile':'file'},pf_header_sha256='a'*64)
      p.write_text(json.dumps(r));self.assertEqual(m.verify_identity(p,m.sha(p),guest,collector),r)
      with self.assertRaisesRegex(ValueError,'ABI'):m.verify_identity(p,m.sha(p),guest,{'pf_header_sha256':'b'*64})
 def test_build_receipt_unfinished_changed_and_unqualified(self):
    with tempfile.TemporaryDirectory() as d:
      root=Path(d);p=root/'receipt.json';p.write_text(json.dumps({'result':'RUNNING'}))
      with self.assertRaisesRegex(ValueError,'identity'):m.verify_build(p,'0'*64,root/'pkg',root,root)
      with self.assertRaisesRegex(ValueError,'completed'):m.verify_build(p,m.sha(p),root/'pkg',root,root)
      for name in ('checksum.log','patch.log','compile.log'):(root/name).touch()
      p.write_text(json.dumps({'result':'BUILT_NOT_RUN','checksum':'PASS','patch':'PASS','compile':'FAIL'}))
      with self.assertRaisesRegex(ValueError,'compile'):m.verify_build(p,m.sha(p),root/'pkg',root,root)
      p.write_text(json.dumps({'result':'BUILT_NOT_RUN','checksum':'PASS','patch':'PASS','compile':'PASS','input_sha256':{}}))
      with self.assertRaisesRegex(ValueError,'provenance'):m.verify_build(p,m.sha(p),root/'pkg',root,root)
 def test_oracle_provenance_foreign_identity_and_raw_drift(self):
    with tempfile.TemporaryDirectory() as d:
      root=Path(d);raw=root/'ssh.stdout';raw.write_text('captured independent preflight')
      summary={'hostname':'worker','hostuuid':'uuid','cpus':2,'mac_capability_enforce':1,'evidence_sha256':{'ssh.stdout':m.sha(raw)}}
      (root/'summary.json').write_text(json.dumps(summary));(root/'oracle.json').write_text(json.dumps(ORACLE))
      sh,oh=m.sha(root/'summary.json'),m.sha(root/'oracle.json')
      guest={'hostname':'worker','hostuuid':'uuid'}
      self.assertEqual(m.verify_oracle(root,sh,oh,guest),ORACLE)
      with self.assertRaises(ValueError):m.verify_oracle(root,sh,oh,dict(guest,hostuuid='foreign'))
      raw.write_text('changed')
      with self.assertRaises(ValueError):m.verify_oracle(root,sh,oh,guest)
      raw.write_text('captured independent preflight')
      with self.assertRaisesRegex(ValueError,'oracle changed'):m.verify_oracle(root,sh,'0'*64,guest)
 def test_snapshot_readonly_inventory_and_single_process(self):
    # Execute the actual remote snapshot function with injected read-only
    # command responses and a private fixture filesystem, never native tools.
    tree=ast.parse(m.REMOTE)
    node=next(x for x in tree.body if isinstance(x,ast.FunctionDef) and x.name=='snapshot')
    with tempfile.TemporaryDirectory() as d:
      calls=[]
      def command(args):
        calls.append(args)
        if args[0]=='pgrep':return '123\n'
        if args[0]=='ps':return '122 process-start /usr/local/bin/crio\n'
        if args[0]=='mount':return 'root / ufs rw\n'
        if args[0]=='crictl':return 'b\na\n'
        return ''
      ns={'c':{'kernel':{'kern.version':'test'}},'identity':lambda:None,'command':command,'Path':lambda p:Path(d)/str(p).lstrip('/'),'hashlib':hashlib}
      exec(compile(ast.Module(body=[node],type_ignores=[]),'<remote-snapshot>','exec'),ns)
      state=ns['snapshot']();self.assertEqual(state['pods'],['a','b'])
      for args in (['pfctl','-sr'],['pfctl','-sn'],['pfctl','-ss','-vv'],['pfctl','-a','*','-sr'],['jls','-n','jid','name'],['mount','-p']):self.assertIn(args,calls)
      ns['command']=lambda args:'123\n456\n'
      with self.assertRaisesRegex(RuntimeError,'single CRI-O'):ns['snapshot']()
 def test_remote_syntax_guards_and_owned_timeout(self):
    compile(m.REMOTE,'<remote>','exec')
    self.assertLess(m.REMOTE.index("result['states_before']="),m.REMOTE.index('process=subprocess.Popen'))
    self.assertIn('start_new_session=True',m.REMOTE)
    self.assertIn('os.killpg(process.pid,signal.SIGKILL)',m.REMOTE)
    self.assertNotIn('pkill',m.REMOTE);self.assertNotIn('service ',m.REMOTE)
    self.assertIn("result.update(result='INCONCLUSIVE_FAILURE'",m.REMOTE)
    self.assertNotIn('mount -',m.REMOTE)
 def test_input_identity_drift_fails_and_preserves_raw_evidence(self):
    with tempfile.TemporaryDirectory() as d:
      root=Path(d);raw=root/'guest-result.json';raw.write_text('raw captured evidence')
      paths=[root/name for name in ('runner','checker','config','known_hosts','receipt','oracle','identity')]
      for p in paths:p.write_text('reviewed input')
      pinned={str(p):m.sha(p) for p in paths};m.verify_input_identities(pinned)
      for p in paths:
        p.write_text('changed')
        with self.subTest(path=p.name),self.assertRaisesRegex(ValueError,'identity changed'):m.verify_input_identities(pinned)
        self.assertEqual(raw.read_text(),'raw captured evidence')
        p.write_text('reviewed input')
 def test_ssh_is_pinned_and_guard_is_literal(self):
    guest={'hostname':'worker','hostuuid':'uuid','ssh_port':22250,'key':'/usr/obj/key','known_hosts':'/usr/obj/known'}
    argv=m.ssh(guest);self.assertIn('StrictHostKeyChecking=yes',argv);self.assertIn('UserKnownHostsFile=/usr/obj/known',argv)
    guard=m.guest_guard(guest)
    subprocess.run(['/bin/sh','-n'],input=guard,text=True,check=True)
    self.assertIn('test "$(sysctl -n kern.hostuuid)" = uuid',guard)
    with self.assertRaises(ValueError):m.validate_guest(dict(guest,hostname='bad;command'))

if __name__=='__main__':unittest.main()
