#!/usr/local/bin/python3.12
"""Collect an identity-pinned native/Linux static CSI PV lifecycle run.

This is an explicit mutating lab tool. It creates one uniquely named static
PV/PVC and two pods, writes through the native pod, reads and extends the same
file through a Linux pod, deletes both pods, and checks worker mount inventory.
It never deletes the retained PV/PVC or backing CSI volume. Any ambiguous or
timed-out operation preserves evidence and requires manual inspection.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import stat
import subprocess
import sys
import time
import uuid
from pathlib import Path

from csi_pv_evidence import EvidenceError, parse_mounts, validate, write_result

DRIVER = 'hostpath.csi.k8s.io'
IMAGE = re.compile(r'\S+@sha256:[0-9a-f]{64}\Z')
ROOT = Path('/usr/obj')


class Stop(RuntimeError):
    pass


class Collector:
    def __init__(self, a, *, command=subprocess.run, clock=time.monotonic,
                 sleeper=time.sleep, budget=2100):
        self.a, self.command, self.clock, self.sleeper = a, command, clock, sleeper
        self.deadline = clock() + budget
        self.calls = []
        self.kbase = ['kubectl', '--kubeconfig', str(a.kubeconfig), '--context', a.context,
                      '--request-timeout=15s']
        self.sshbase = ['/usr/bin/ssh', '-F', '/dev/null', '-T', '-o', 'BatchMode=yes',
            '-o', 'IdentitiesOnly=yes', '-o', 'GlobalKnownHostsFile=/dev/null',
            '-o', 'StrictHostKeyChecking=yes', '-o', 'ConnectTimeout=10',
            '-o', 'ServerAliveInterval=10', '-o', 'ServerAliveCountMax=2',
            '-o', 'LogLevel=ERROR', '-o', 'UserKnownHostsFile='+str(a.worker_known_hosts),
            '-i', str(a.ssh_key), '-p', str(a.worker_port)]

    def remaining(self, cap):
        left = self.deadline - self.clock()
        if left <= 0:
            raise Stop('global CSI qualification deadline expired; inspect before retry')
        return min(float(cap), left)

    def run(self, argv, *, data=None):
        timeout = self.remaining(30)
        try:
            result = self.command(argv, input=data, text=True, capture_output=True,
                                  timeout=timeout, check=False)
        except subprocess.TimeoutExpired as exc:
            raise Stop('command timed out; remote operation may continue: '+shlex.join(argv)) from exc
        self.calls.append({'argv': argv, 'returncode': result.returncode})
        if result.returncode != 0:
            raise Stop('command failed ('+str(result.returncode)+'): '+shlex.join(argv)+
                       ': '+(result.stderr or '')[-1200:])
        return result.stdout

    def kubectl(self, *args, data=None):
        return self.run(self.kbase + list(args), data=data)

    def get(self, kind, name=None, namespace=False):
        args = (['-n', self.a.namespace] if namespace else []) + ['get', kind]
        if name:
            args.append(name)
        args += ['-o', 'json']
        try:
            return json.loads(self.kubectl(*args))
        except json.JSONDecodeError as exc:
            raise Stop('kubectl returned malformed JSON for get '+kind) from exc

    def worker(self, command):
        return self.run(self.sshbase + [f'{self.a.worker_user}@{self.a.worker_host}',
                                        shlex.join(command)])

    def identity_preflight(self):
        a = self.a
        cluster = self.get('namespace', 'kube-system')
        namespace = self.get('namespace', a.namespace)
        node = self.get('node', a.node)
        need(cluster.get('metadata', {}).get('uid') == a.cluster_anchor_uid,
             'kube-system namespace anchor UID mismatch')
        need(namespace.get('metadata', {}).get('uid') == a.namespace_uid, 'namespace UID mismatch')
        nmeta, nstatus = node.get('metadata', {}), node.get('status', {})
        need(nmeta.get('uid') == a.node_uid, 'worker Node UID mismatch')
        need(nmeta.get('labels', {}).get('kubernetes.io/hostname') == a.node,
             'worker hostname label mismatch')
        need(nmeta.get('labels', {}).get('kubernetes.io/os') == 'freebsd',
             'selected Kubernetes node is not labeled FreeBSD')
        need(any(c.get('type') == 'Ready' and c.get('status') == 'True'
                 for c in nstatus.get('conditions', [])), 'worker Node is not Ready')
        driver = self.get('csidriver', DRIVER)
        need(driver.get('spec', {}).get('attachRequired') is False,
             'CSIDriver attachRequired policy mismatch')
        csinode = self.get('csinode', a.node)
        need(any(d.get('name') == DRIVER for d in csinode.get('spec', {}).get('drivers', [])),
             'CSINode does not register hostpath driver')
        marker = self.worker(['cat', '/etc/5bsd-cloud-lab-id']).strip()
        need(marker == a.lab_id, 'worker disposable-lab marker mismatch')
        hostname = self.worker(['hostname', '-s']).strip()
        need(hostname == a.worker_hostname, 'SSH worker hostname mismatch')
        osname = self.worker(['uname', '-s']).strip()
        need(osname == 'FreeBSD', 'SSH endpoint is not the expected native 5BSD worker')
        source = '/var/db/csi-hostpath/' + a.volume_id
        self.worker(['test', '-d', source])
        self.worker(['test', '-S', '/var/lib/kubelet/plugins/hostpath.csi.k8s.io/csi.sock'])
        return {'cluster_anchor_uid': a.cluster_anchor_uid, 'namespace': a.namespace,
            'namespace_uid': a.namespace_uid, 'node_name': a.node, 'node_uid': a.node_uid,
            'driver': DRIVER, 'volume_id': a.volume_id, 'pv_name': a.pv_name,
            'pv_uid': None, 'pvc_uid': None}

    def assert_lab_identity(self):
        a = self.a
        need(self.get('namespace','kube-system').get('metadata',{}).get('uid') == a.cluster_anchor_uid,
             'cluster identity changed during run')
        need(self.get('namespace',a.namespace).get('metadata',{}).get('uid') == a.namespace_uid,
             'namespace identity changed during run')
        node = self.get('node',a.node)
        need(node.get('metadata',{}).get('uid') == a.node_uid and
             node.get('metadata',{}).get('labels',{}).get('kubernetes.io/os') == 'freebsd' and
             any(c.get('type') == 'Ready' and c.get('status') == 'True'
                 for c in node.get('status',{}).get('conditions',[])),
             'worker identity/readiness changed during run')

    def assert_absent(self, kind, name, namespace=False):
        try:
            self.get(kind, name, namespace)
        except Stop as exc:
            if 'NotFound' in str(exc) or 'not found' in str(exc).lower():
                return
            raise
        raise Stop(f'refusing to reuse existing {kind} {name}')

    def mount_snapshot(self, pod_uid=None):
        raw = self.worker(['mount', '-p'])
        rows = parse_mounts(raw)
        pv = self.a.pv_name
        target_prefix = '/var/lib/kubelet/pods/'
        target_suffix = '/volumes/kubernetes.io~csi/' + pv + '/mount'
        volume_source = '/var/db/csi-hostpath/' + self.a.volume_id
        matches = [row for row in rows if row[0] == volume_source or
                   (row[1].startswith(target_prefix) and row[1].endswith(target_suffix))]
        if pod_uid is not None:
            target = f'{target_prefix}{pod_uid}{target_suffix}'
            matching_target = [row for row in rows if row[1] == target]
            need(len(matching_target) == 1, 'expected one live CSI mount for pod')
            need(matching_target[0][0] == volume_source and matching_target[0][2] == 'nullfs',
                 'live CSI mount source/fstype mismatch')
        return raw, matches

    def pod_manifest(self, kind, image, nonce):
        name = self.a.pv_name + '-' + kind
        return {'apiVersion':'v1', 'kind':'Pod',
            'metadata':{'name':name, 'namespace':self.a.namespace},
            'spec':{'nodeName':self.a.node, 'restartPolicy':'Never',
                'activeDeadlineSeconds':600,
                'containers':[{'name':'probe', 'image':image, 'imagePullPolicy':'Never',
                    'command':['/probe','serve'], 'volumeMounts':[{'name':'data','mountPath':'/data'}]}],
                'volumes':[{'name':'data','persistentVolumeClaim':{'claimName':self.a.pv_name}}]}}

    def create(self, item):
        self.assert_lab_identity()
        return json.loads(self.kubectl('create','-f','-','-o','json', data=json.dumps(item)))

    def wait_ready(self, name, uid):
        while True:
            pod = self.get('pod', name, True)
            need(pod.get('metadata', {}).get('uid') == uid, 'Pod UID changed')
            states = pod.get('status', {}).get('containerStatuses', [])
            ready = any(x.get('type') == 'Ready' and x.get('status') == 'True'
                        for x in pod.get('status', {}).get('conditions', []))
            if ready and len(states) == 1 and states[0].get('ready') is True:
                need(pod.get('spec', {}).get('nodeName') == self.a.node, 'Pod scheduled to wrong node')
                declared = pod.get('spec', {}).get('containers', [])
                need(len(declared) == 1 and IMAGE.fullmatch(declared[0].get('image','')),
                     'Pod image is not immutable/digest-pinned')
                runtime = states[0].get('imageID', '')
                need(('sha256:'+declared[0]['image'].rsplit('sha256:',1)[1]) in runtime,
                     'runtime image ID differs from declared digest')
                return pod
            self.sleeper(self.remaining(2))

    def exec_probe(self, pod, *args):
        return self.kubectl('-n',self.a.namespace,'exec',pod,'--','/probe',*args)

    def delete_pod_and_wait_unpublish(self, name, uid):
        self.assert_lab_identity()
        self.kubectl('-n',self.a.namespace,'delete','pod',name,'--wait=true','--timeout=120s')
        while True:
            try:
                self.get('pod', name, True)
            except Stop as exc:
                if 'NotFound' in str(exc) or 'not found' in str(exc).lower():
                    break
                raise
            self.sleeper(self.remaining(2))
        raw, matches = self.mount_snapshot()
        expected = f'/var/lib/kubelet/pods/{uid}/volumes/kubernetes.io~csi/{self.a.pv_name}/mount'
        need(not any(row[1] == expected for row in matches), 'CSI publish mount remains after pod deletion')
        return raw, matches

    def collect(self, base):
        a = self.a
        identity = self.identity_preflight()
        # Check both names before any mutation. Create the claim first, then
        # bind the PV claimRef to its returned UID so a racing same-name claim
        # cannot capture the retained volume.
        self.assert_absent('pv', a.pv_name)
        self.assert_absent('pvc', a.pv_name, True)
        pv = {'apiVersion':'v1','kind':'PersistentVolume','metadata':{'name':a.pv_name},
            'spec':{'capacity':{'storage':'1Mi'},'accessModes':['ReadWriteOnce'],
                'persistentVolumeReclaimPolicy':'Retain','storageClassName':'','volumeMode':'Filesystem',
                'claimRef':{'namespace':a.namespace,'name':a.pv_name},
                'nodeAffinity':{'required':{'nodeSelectorTerms':[{'matchExpressions':[
                    {'key':'kubernetes.io/hostname','operator':'In','values':[a.node]}]}]}},
                'csi':{'driver':DRIVER,'volumeHandle':a.volume_id,'fsType':'nullfs'}}}
        pvc = {'apiVersion':'v1','kind':'PersistentVolumeClaim','metadata':{'name':a.pv_name,'namespace':a.namespace},
            'spec':{'accessModes':['ReadWriteOnce'],'resources':{'requests':{'storage':'1Mi'}},
                'storageClassName':'','volumeName':a.pv_name}}
        record = dict(base, collection_result='RUNNING', identity=identity,
            state_dir='/var/db/csi-hostpath', nonce='nonce-'+uuid.uuid4().hex,
            registration={'csidriver_present':True,'attach_required':False,
                'csinode_name':a.node,'csinode_driver_present':True,'plugin_socket_ready':True},
            pods=[], cleanup={'native_pod_deleted':False,'linux_pod_deleted':False,
                'pvc_retained':True,'pv_reclaim_policy':'Retain','remaining_csi_mounts':None})
        save_record(a.evidence_output, record)
        created_pvc = self.create(pvc)
        identity['pvc_uid'] = created_pvc['metadata']['uid']
        pv['spec']['claimRef']['uid'] = identity['pvc_uid']
        save_record(a.evidence_output, record)
        created_pv = self.create(pv); identity['pv_uid'] = created_pv['metadata']['uid']; save_record(a.evidence_output, record)
        # The static PV must bind only to the UID created by this run.
        bound_pv = self.get('pv', a.pv_name); bound_pvc = self.get('pvc', a.pv_name, True)
        need(bound_pv.get('status', {}).get('phase') == 'Bound' and
             bound_pvc.get('status', {}).get('phase') == 'Bound', 'static PV/PVC did not bind')
        need(bound_pv.get('spec', {}).get('claimRef', {}).get('uid') == identity['pvc_uid'],
             'PVC bind UID mismatch')
        need(bound_pvc.get('metadata',{}).get('uid') == identity['pvc_uid'] and
             bound_pvc.get('spec',{}).get('volumeName') == a.pv_name and
             bound_pv.get('spec',{}).get('csi',{}).get('driver') == DRIVER and
             bound_pv.get('spec',{}).get('csi',{}).get('volumeHandle') == a.volume_id,
             'observed PVC/PV CSI binding differs from requested identities')
        record['binding']={'pv_phase':'Bound','pvc_phase':'Bound','pv_uid':identity['pv_uid'],
            'pvc_uid':identity['pvc_uid'],'volume_name':a.pv_name,
            'claim_ref_uid':identity['pvc_uid'],'csi_driver':DRIVER,'volume_handle':a.volume_id}
        for kind, image in (('native',a.native_image),('linux',a.linux_image)):
            manifest = self.pod_manifest(kind,image,record['nonce'])
            pod = self.create(manifest); name=pod['metadata']['name']; uid=pod['metadata']['uid']
            pod = self.wait_ready(name, uid)
            declared = pod['spec']['containers'][0]['image']; runtime=pod['status']['containerStatuses'][0]['imageID']
            logs=self.kubectl('-n',a.namespace,'logs',name)
            expected_os='freebsd' if kind=='native' else 'linux'
            need(('probe serving os='+expected_os+' ') in logs, f'{kind} probe OS report mismatch')
            mount_text, _ = self.mount_snapshot(uid)
            # Reuse the same strict parser as the final offline acceptance gate.
            from csi_pv_evidence import verify_pod_mount
            mount_info=verify_pod_mount(mount_text,state_dir=record['state_dir'],
                volume_id=a.volume_id,pod_uid=uid,pv_name=a.pv_name)
            if kind == 'native':
                self.exec_probe(name,'write','/data/proof',record['nonce'])
                written=record['nonce']; readback=self.exec_probe(name,'read','/data/proof')
                readback=readback[:-1] if readback.endswith('\n') else readback
                need(readback==record['nonce'],'native PV write/read mismatch')
            else:
                readback=self.exec_probe(name,'read','/data/proof')
                readback=readback[:-1] if readback.endswith('\n') else readback
                need(readback==record['nonce'],'Linux pod did not read native PV data')
                self.exec_probe(name,'write','/data/proof',record['nonce']+'-linux')
                after=self.exec_probe(name,'read','/data/proof')
                after=after[:-1] if after.endswith('\n') else after
                need(after==record['nonce']+'-linux','Linux PV write/read mismatch')
                written=record['nonce']+'-linux'
            snapshot={'kind':kind,'pod_uid':uid,'node_name':a.node,'node_uid':a.node_uid,
                'image':declared,'runtime_image_id':runtime,'ready':True,
                'write_value':written,'read_value':readback if kind=='native' else record['nonce'],
                'mount_snapshot':mount_text,
                'mount_snapshot_sha256':hashlib.sha256(mount_text.encode()).hexdigest(),
                'mount':mount_info}
            if kind=='linux':snapshot['read_after_write']=after
            record['pods'].append(snapshot);save_record(a.evidence_output,record)
            _, remaining = self.delete_pod_and_wait_unpublish(name, uid)
            record['cleanup'][kind+'_pod_deleted']=True
            record['cleanup']['remaining_csi_mounts']=[{'source':r[0],'target':r[1],'fstype':r[2]} for r in remaining]
            need(not remaining,'CSI source or PV target still mounted after pod deletion')
            save_record(a.evidence_output,record)
        # Re-read objects after both pods to ensure retention and identity held.
        final_pv=self.get('pv',a.pv_name);final_pvc=self.get('pvc',a.pv_name,True)
        need(final_pv.get('metadata',{}).get('uid')==identity['pv_uid'] and
             final_pvc.get('metadata',{}).get('uid')==identity['pvc_uid'], 'PV/PVC UID changed')
        need(final_pv.get('spec',{}).get('persistentVolumeReclaimPolicy')=='Retain',
             'PV reclaim policy changed')
        record['cleanup']['pvc_retained']=True;record['cleanup']['pv_reclaim_policy']='Retain'
        record['collection_result']='PASS'
        save_record(a.evidence_output,record)
        return record


def need(ok, message):
    if not ok:
        raise Stop(message)


def save_record(path, record):
    # Exclusive-create once; later updates use the held path only after lstat.
    if not path.exists():
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,'O_NOFOLLOW',0),0o600)
    else:
        st=path.lstat();need(st.st_nlink==1 and stat.S_ISREG(st.st_mode),'unsafe evidence output replacement')
        fd=os.open(path,os.O_WRONLY|os.O_TRUNC|getattr(os,'O_NOFOLLOW',0))
    try:
        raw=(json.dumps(record,indent=2)+'\n').encode();view=memoryview(raw)
        while view:
            n=os.write(fd,view);need(n>0,'short evidence write');view=view[n:]
        os.fsync(fd)
    finally: os.close(fd)


def parse_args(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--kubeconfig',type=Path,required=True);p.add_argument('--context',required=True)
    p.add_argument('--namespace',required=True)
    p.add_argument('--system-namespace-uid',dest='cluster_anchor_uid',required=True)
    p.add_argument('--namespace-uid',required=True);p.add_argument('--node',required=True)
    p.add_argument('--node-uid',required=True);p.add_argument('--worker-hostname',required=True)
    p.add_argument('--worker-host',required=True);p.add_argument('--worker-port',type=int,required=True)
    p.add_argument('--worker-user',default='root');p.add_argument('--worker-known-hosts',type=Path,required=True)
    p.add_argument('--ssh-key',type=Path,required=True);p.add_argument('--lab-id',required=True)
    p.add_argument('--volume-id',required=True);p.add_argument('--pv-name',required=True)
    p.add_argument('--native-image',required=True);p.add_argument('--linux-image',required=True)
    p.add_argument('--package',type=Path,required=True);p.add_argument('--guest-test',type=Path,required=True)
    p.add_argument('--guest-test-result',type=Path,required=True);p.add_argument('--port-result',type=Path,required=True)
    p.add_argument('--evidence-output',type=Path,required=True);p.add_argument('--verified-output',type=Path,required=True)
    p.add_argument('--deadline-seconds',type=int,default=2100)
    return p.parse_args(argv)


def main(argv=None, *, command=subprocess.run, clock=time.monotonic, sleeper=time.sleep):
    a=parse_args(argv)
    paths=[a.kubeconfig,a.worker_known_hosts,a.ssh_key,a.package,a.guest_test,
           a.guest_test_result,a.port_result,a.evidence_output,a.verified_output]
    need(all(x.is_absolute() and x.resolve().is_relative_to(ROOT) for x in paths),
         'all inputs/outputs must be absolute paths under /usr/obj')
    need(a.evidence_output != a.verified_output and not a.evidence_output.exists() and
         not a.verified_output.exists(),'outputs must be distinct and new')
    need(1 <= a.worker_port <= 65535 and a.deadline_seconds > 0,'invalid endpoint/deadline')
    need(a.volume_id not in ('','.','..') and '/' not in a.volume_id,'invalid pre-created CSI volume ID')
    need(bool(re.fullmatch(r'[a-z0-9]([-a-z0-9]*[a-z0-9])?',a.pv_name)),'invalid PV name')
    need(IMAGE.fullmatch(a.native_image) and IMAGE.fullmatch(a.linux_image),
         'both workload images must be digest-pinned')
    st=a.ssh_key.stat();need(st.st_uid==os.geteuid() and (st.st_mode&0o777)==0o600,
         'SSH key must be owned by caller and mode 0600')
    need(a.worker_known_hosts.is_file() and a.worker_known_hosts.stat().st_size>0,
         'pinned worker known_hosts file required')
    base={'schema':'5bsd-csi-pv-evidence/v1','collection_result':'NOT_STARTED',
        'artifacts':{'package_sha256':hashlib.sha256(a.package.read_bytes()).hexdigest(),
            'guest_test_sha256':hashlib.sha256(a.guest_test.read_bytes()).hexdigest(),
            'guest_test_result_sha256':hashlib.sha256(a.guest_test_result.read_bytes()).hexdigest(),
            'port_result_sha256':hashlib.sha256(a.port_result.read_bytes()).hexdigest()},
        'nonce':None,'pods':[]}
    try:
        collector=Collector(a,command=command,clock=clock,sleeper=sleeper,budget=a.deadline_seconds)
        record=collector.collect(base)
        validated=validate(record,package=a.package,guest_test=a.guest_test,
            guest_test_result=a.guest_test_result,port_result=a.port_result)
        write_result(a.verified_output,validated)
        return 0
    except Exception as error:
        if not a.evidence_output.exists():
            try:save_record(a.evidence_output,dict(base,collection_result='FAIL',error=str(error)))
            except Exception:pass
        else:
            try:
                record=json.loads(a.evidence_output.read_text());record['collection_result']='FAIL_INSPECT_BEFORE_RETRY';record['error']=str(error);save_record(a.evidence_output,record)
            except Exception:pass
        try:write_result(a.verified_output,{'result':'FAIL','error':str(error),
            'scope':'collector failed or timed out; inspect evidence and remote state before retry'})
        except Exception:pass
        print('CSI collection failed closed:',error,file=sys.stderr)
        return 1


if __name__=='__main__':
    raise SystemExit(main())
