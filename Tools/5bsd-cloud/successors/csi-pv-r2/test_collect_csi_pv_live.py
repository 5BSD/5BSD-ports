"""Mocked API/SSH qualification of the explicit CSI PV live collector."""
import hashlib
import importlib.util
import json
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

HERE=Path(__file__).parent
spec=importlib.util.spec_from_file_location('collector',HERE/'collect-csi-pv-live.py')
collector=importlib.util.module_from_spec(spec);spec.loader.exec_module(collector)
from csi_pv_evidence import GUEST_CASES, sha256_file, validate


class FakeLab:
    def __init__(self, *, bad_namespace=False):
        self.bad_namespace=bad_namespace;self.pods={};self.pv=None;self.pvc=None
        self.existing_pv=False;self.existing_pvc=False
        self.active_uid=None;self.value=None;self.created=[];self.commands=[]
        self.namespace_uid='wrong' if bad_namespace else 'namespace-uid'
        self.a=None

    def __call__(self, argv, **kw):
        self.commands.append((argv,kw))
        if argv[0]=='/usr/bin/ssh':
            remote=shlex.split(argv[-1]);cmd=remote
            if cmd[:2]==['cat','/etc/5bsd-cloud-lab-id']:out=self.a.lab_id+'\n'
            elif cmd==['hostname','-s']:out=self.a.worker_hostname+'\n'
            elif cmd==['uname','-s']:out='FreeBSD\n'
            elif cmd[:2]==['test','-d'] or cmd[:2]==['test','-S']:out=''
            elif cmd==['mount','-p']:
                if self.active_uid:
                    source='/var/db/csi-hostpath/'+self.a.volume_id
                    target=f'/var/lib/kubelet/pods/{self.active_uid}/volumes/kubernetes.io~csi/{self.a.pv_name}/mount'
                    out=f'{source}\t{target}\tnullfs\trw\t0\t0\n'
                else:out=''
            else:raise AssertionError(('unknown ssh',cmd))
            return subprocess.CompletedProcess(argv,0,out,'')
        if argv[0]!='kubectl':raise AssertionError(argv)
        i=argv.index('get') if 'get' in argv else -1
        if i>=0:
            args=argv[i+1:];kind=args[0]
            name=args[1] if len(args)>1 and args[1]!='-o' else None
            ns='-n' in argv
            if kind=='namespace' and name=='kube-system':obj={'metadata':{'uid':'system-namespace-uid'}}
            elif kind=='namespace':obj={'metadata':{'uid':self.namespace_uid}}
            elif kind=='node':obj={'metadata':{'uid':'node-uid','labels':{
                'kubernetes.io/hostname':'worker-5bsd','kubernetes.io/os':'freebsd'}},
                'status':{'conditions':[{'type':'Ready','status':'True'}]}}
            elif kind=='csidriver':obj={'spec':{'attachRequired':False}}
            elif kind=='csinode':obj={'spec':{'drivers':[{'name':'hostpath.csi.k8s.io'}]}}
            elif kind=='pv':
                if self.existing_pv:return subprocess.CompletedProcess(argv,0,json.dumps({'metadata':{'name':name}}),'')
                if not self.pv:return self.fail(argv,'Error from server (NotFound): persistentvolumes "x" not found')
                obj=self.bound_pv()
            elif kind=='pvc':
                if self.existing_pvc:return subprocess.CompletedProcess(argv,0,json.dumps({'metadata':{'name':name}}),'')
                if not self.pvc:return self.fail(argv,'Error from server (NotFound): persistentvolumeclaims "x" not found')
                obj={'metadata':{'uid':'pvc-uid'},'spec':{'volumeName':self.a.pv_name},'status':{'phase':'Bound' if self.pv else 'Pending'}}
            elif kind=='pod':
                if name not in self.pods:return self.fail(argv,'Error from server (NotFound): pods "'+str(name)+'" not found')
                obj=self.pods[name]
            else:raise AssertionError(('unknown get',args))
            return subprocess.CompletedProcess(argv,0,json.dumps(obj),'')
        if 'create' in argv:
            item=json.loads(kw['input']);kind=item['kind'];self.created.append(kind)
            if kind=='PersistentVolume':
                self.pv=item;self.pv['metadata']['uid']='pv-uid';return subprocess.CompletedProcess(argv,0,json.dumps(self.bound_pv()),'')
            if kind=='PersistentVolumeClaim':
                self.pvc=item
                obj={'metadata':{'uid':'pvc-uid'},'spec':{'volumeName':self.a.pv_name},'status':{'phase':'Bound' if self.pv else 'Pending'}}
                return subprocess.CompletedProcess(argv,0,json.dumps(obj),'')
            if kind=='Pod':
                n=item['metadata']['name'];uid='uid-'+n
                item['metadata']['uid']=uid;item['status']={'conditions':[{'type':'Ready','status':'True'}],
                    'containerStatuses':[{'ready':True,'imageID':'docker-pullable://'+item['spec']['containers'][0]['image']}]}
                self.pods[n]=item;self.active_uid=uid
                return subprocess.CompletedProcess(argv,0,json.dumps(item),'')
        if 'logs' in argv:
            name=argv[argv.index('logs')+1];kind='freebsd' if name.endswith('-native') else 'linux'
            return subprocess.CompletedProcess(argv,0,'probe serving os='+kind+' node=worker\n','')
        if 'exec' in argv:
            name=argv[argv.index('exec')+1];cmd=argv[argv.index('--')+1:]
            if cmd[:3]==['/probe','write','/data/proof']:self.value=cmd[3];out=''
            elif cmd==['/probe','read','/data/proof']:out=(self.value or '')+'\n'
            else:raise AssertionError(('unknown exec',cmd))
            return subprocess.CompletedProcess(argv,0,out,'')
        if 'delete' in argv:
            name=argv[argv.index('pod')+1];pod=self.pods.pop(name);self.active_uid=None
            return subprocess.CompletedProcess(argv,0,'pod deleted','')
        raise AssertionError(('unknown kubectl',argv))

    def bound_pv(self):
        obj=json.loads(json.dumps(self.pv));obj['status']={'phase':'Bound'}
        obj['spec']['claimRef']['uid']='pvc-uid'
        return obj

    @staticmethod
    def fail(argv,stderr):return subprocess.CompletedProcess(argv,1,'',stderr)


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);root=Path(self.temp.name)
        self.package=root/'driver.pkg';self.guest=root/'csi-guest.test';self.guest_receipt=root/'guest-result.json';self.port_result=root/'port-result.json'
        self.package.write_bytes(b'pkg');self.guest.write_bytes(b'guest-binary')
        self.guest_receipt.write_text(json.dumps({'schema':'5bsd-csi-guest-test-result/v1','result':'PASS',
            'binary_sha256':sha256_file(self.guest),'passed_cases':sorted(GUEST_CASES),
            'failed_cases':[],'skipped_cases':[]}))
        self.port_result.write_text(json.dumps({'result':'BUILD_TEST_PACKAGE_PASS_NOT_GUEST_TESTED',
            'packages':{'driver.pkg':sha256_file(self.package)},'ports':{'csi-driver-host-path':{
                'guest_binary':{'sha256':sha256_file(self.guest),'executed':False}}}}))
        self.args=SimpleNamespace(kubeconfig=root/'kubeconfig',context='admin@lab',namespace='csi-lab',
            cluster_anchor_uid='system-namespace-uid',namespace_uid='namespace-uid',node='worker-5bsd',node_uid='node-uid',
            worker_hostname='csi-worker',worker_host='127.0.0.1',worker_port=22447,worker_user='root',
            worker_known_hosts=root/'known_hosts',ssh_key=root/'id_ed25519',lab_id='lab-token',
            volume_id='volume-123',pv_name='csi-pv-test',native_image='registry/native@sha256:'+'a'*64,
            linux_image='registry/linux@sha256:'+'b'*64,evidence_output=root/'evidence.json')
        self.fake=FakeLab();self.fake.a=self.args

    def base(self):return {'schema':'5bsd-csi-pv-evidence/v1','artifacts':{'package_sha256':sha256_file(self.package),
        'guest_test_sha256':sha256_file(self.guest),'guest_test_result_sha256':sha256_file(self.guest_receipt),
        'port_result_sha256':sha256_file(self.port_result)}}

    def test_cli_system_namespace_uid_maps_to_collector_anchor(self):
        args=collector.parse_args(['--kubeconfig',str(self.args.kubeconfig),'--context','admin@lab',
            '--namespace','csi-lab','--system-namespace-uid','system-namespace-uid',
            '--namespace-uid','namespace-uid','--node','worker-5bsd','--node-uid','node-uid',
            '--worker-hostname','csi-worker','--worker-host','127.0.0.1','--worker-port','22447',
            '--worker-known-hosts',str(self.args.worker_known_hosts),'--ssh-key',str(self.args.ssh_key),
            '--lab-id','lab-token','--volume-id','volume-123','--pv-name','csi-pv-test',
            '--native-image','registry/native@sha256:'+'a'*64,
            '--linux-image','registry/linux@sha256:'+'b'*64,'--package',str(self.package),
            '--guest-test',str(self.guest),'--guest-test-result',str(self.guest_receipt),
            '--port-result',str(self.port_result),'--evidence-output',str(self.args.evidence_output),
            '--verified-output',str(Path(self.temp.name)/'verified.json')])
        fake=FakeLab();fake.a=args
        identity=collector.Collector(args,command=fake,budget=120).identity_preflight()
        self.assertEqual(args.cluster_anchor_uid,'system-namespace-uid')
        self.assertEqual(identity['cluster_anchor_uid'],'system-namespace-uid')

    def test_end_to_end_mock_kubectl_ssh_produces_verifiable_pv_receipt(self):
        c=collector.Collector(self.args,command=self.fake,budget=120)
        record=c.collect(self.base())
        verified=validate(record,package=self.package,guest_test=self.guest,
            guest_test_result=self.guest_receipt,port_result=self.port_result)
        self.assertEqual(record['collection_result'],'PASS')
        self.assertEqual([x['kind'] for x in record['pods']],['native','linux'])
        self.assertEqual(len(verified['verified_mounts']),2)
        self.assertEqual(self.fake.value,record['nonce']+'-linux')
        self.assertTrue({'PersistentVolume','PersistentVolumeClaim','Pod'} <= set(self.fake.created))
        ssh=[argv for argv,_ in self.fake.commands if argv[0]=='/usr/bin/ssh']
        self.assertTrue(ssh);self.assertTrue(all('-F' in argv and '/dev/null' in argv for argv in ssh))
        self.assertTrue(all('StrictHostKeyChecking=yes' in argv for argv in ssh))

    def test_identity_mismatch_fails_before_any_mutation(self):
        fake=FakeLab(bad_namespace=True);fake.a=self.args
        c=collector.Collector(self.args,command=fake,budget=120)
        with self.assertRaises(collector.Stop):c.collect(self.base())
        self.assertEqual(fake.created,[])

    def test_existing_pv_fails_before_any_mutation(self):
        self.fake.existing_pv=True
        with self.assertRaises(collector.Stop):
            collector.Collector(self.args,command=self.fake,budget=120).collect(self.base())
        self.assertEqual(self.fake.created,[])

    def test_existing_pvc_fails_before_any_mutation(self):
        self.fake.existing_pvc=True
        with self.assertRaises(collector.Stop):
            collector.Collector(self.args,command=self.fake,budget=120).collect(self.base())
        self.assertEqual(self.fake.created,[])

    def test_malformed_kubectl_json_fails_closed(self):
        def malformed(argv,**kw):return subprocess.CompletedProcess(argv,0,'{bad','')
        c=collector.Collector(self.args,command=malformed,budget=30)
        with self.assertRaises(collector.Stop):c.get('namespace','kube-system')

    def test_ssh_timeout_is_uncertain_and_never_retried(self):
        seen=[]
        def timeout(argv,**kw):seen.append(argv);raise subprocess.TimeoutExpired(argv,kw['timeout'])
        c=collector.Collector(self.args,command=timeout,budget=30)
        with self.assertRaisesRegex(collector.Stop,'remote operation may continue'):c.worker(['mount','-p'])
        self.assertEqual(len(seen),1)

    def test_global_deadline_caps_command_and_stops_without_call(self):
        clock=[5.0];seen=[]
        c=collector.Collector(self.args,command=lambda *a,**kw:seen.append(kw),clock=lambda:clock[0],budget=2)
        clock[0]=8.0
        with self.assertRaisesRegex(collector.Stop,'deadline expired'):c.remaining(30)
        self.assertEqual(seen,[])

    def test_wrong_mount_source_is_rejected(self):
        raw='/wrong/source\t/var/lib/kubelet/pods/x/volumes/kubernetes.io~csi/csi-pv-test/mount\tnullfs\trw\t0\t0\n'
        self.fake.active_uid='x'
        def wrong_mount(argv,**kw):
            if argv[0]=='/usr/bin/ssh' and shlex.split(argv[-1])==['mount','-p']:
                return subprocess.CompletedProcess(argv,0,raw,'')
            return self.fake(argv,**kw)
        c=collector.Collector(self.args,command=wrong_mount,budget=20)
        with self.assertRaises(collector.Stop):c.mount_snapshot('x')


if __name__=='__main__':unittest.main()
