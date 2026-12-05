"""Offline mutations for the live CSI PV evidence acceptance gate."""
import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from csi_pv_evidence import EvidenceError, sha256_file, validate, write_result


class CSIPVEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.package = root / 'driver.pkg'
        self.guest = root / 'csi-guest.test'
        self.guest_result = root / 'guest-test-result.json'
        self.result = root / 'port-result.json'
        self.package.write_bytes(b'current driver package')
        self.guest.write_bytes(b'current guest test')
        cases = ['TestFreeBSDCSIGuestFilesystemLifecycle',
            'TestFreeBSDCSIGuestOccupiedTargetRefusal',
            'TestFreeBSDCSIGuestOrphanPublicationRecovery',
            'TestFreeBSDCSIGuestUnpublishPreservesUnexpectedContents']
        self.guest_result.write_text(json.dumps({'schema':'5bsd-csi-guest-test-result/v1',
            'result':'PASS','binary_sha256':sha256_file(self.guest),
            'passed_cases':cases,'failed_cases':[],'skipped_cases':[]}))
        self.result.write_text(json.dumps({'result':'BUILD_TEST_PACKAGE_PASS_NOT_GUEST_TESTED',
            'packages':{'driver.pkg':sha256_file(self.package)},
            'ports':{'csi-driver-host-path':{'guest_binary':{
                'sha256':sha256_file(self.guest),'executed':False}}}}))
        volume, pv = 'vol-123', 'pv-static-123'
        source = '/var/db/csi-hostpath/' + volume
        self.evidence = {
            'schema': '5bsd-csi-pv-evidence/v1',
            'collection_result': 'PASS',
            'artifacts': {
                'package_sha256': sha256_file(self.package),
                'guest_test_sha256': sha256_file(self.guest),
                'guest_test_result_sha256': sha256_file(self.guest_result),
                'port_result_sha256': sha256_file(self.result),
            },
            'identity': {
                'cluster_anchor_uid': 'system-namespace-uid', 'namespace': 'csi-lab',
                'namespace_uid': 'namespace-uid', 'node_name': 'worker-5bsd',
                'node_uid': 'node-uid', 'driver': 'hostpath.csi.k8s.io',
                'volume_id': volume, 'pv_name': pv, 'pv_uid': 'pv-uid',
                'pvc_uid': 'pvc-uid',
            },
            'state_dir': '/var/db/csi-hostpath', 'nonce': 'nonce-unique-abc',
            'registration': {'csidriver_present': True, 'attach_required': False,
                'csinode_name': 'worker-5bsd', 'csinode_driver_present': True,
                'plugin_socket_ready': True},
            'binding': {'pv_phase': 'Bound', 'pvc_phase': 'Bound',
                'pv_uid': 'pv-uid', 'pvc_uid': 'pvc-uid', 'volume_name': pv,
                'claim_ref_uid': 'pvc-uid', 'csi_driver': 'hostpath.csi.k8s.io',
                'volume_handle': volume},
            'pods': [],
            'cleanup': {'native_pod_deleted': True, 'linux_pod_deleted': True,
                'pvc_retained': True, 'pv_reclaim_policy': 'Retain',
                'remaining_csi_mounts': []},
        }
        for kind, uid, image, written, read in (
            ('native', 'native-pod-uid', 'registry/native@sha256:' + 'a' * 64,
             'nonce-unique-abc', 'nonce-unique-abc'),
            ('linux', 'linux-pod-uid', 'registry/linux@sha256:' + 'b' * 64,
             'nonce-unique-abc-linux', 'nonce-unique-abc'),
        ):
            target = f'/var/lib/kubelet/pods/{uid}/volumes/kubernetes.io~csi/{pv}/mount'
            snapshot = f'{source}\t{target}\tnullfs\trw\t0\t0\n'
            pod = {'kind': kind, 'pod_uid': uid, 'node_name': 'worker-5bsd',
                'node_uid': 'node-uid', 'image': image,
                'runtime_image_id': 'docker-pullable://' + image,
                'ready': True, 'write_value': written, 'read_value': read,
                'mount_snapshot': snapshot,
                'mount_snapshot_sha256': hashlib.sha256(snapshot.encode()).hexdigest()}
            if kind == 'linux':
                pod['read_after_write'] = 'nonce-unique-abc-linux'
            self.evidence['pods'].append(pod)

    def verify(self, evidence=None, **paths):
        selected = self.evidence if evidence is None else evidence
        return validate(selected, package=paths.get('package', self.package),
                        guest_test=paths.get('guest_test', self.guest),
                        guest_test_result=paths.get('guest_test_result', self.guest_result),
                        port_result=paths.get('port_result', self.result))

    def test_valid_native_then_linux_static_pv(self):
        result = self.verify()
        self.assertEqual(result['result'], 'PASS_LIVE_STATIC_PV_IO_AND_UNPUBLISH_EVIDENCE')
        self.assertEqual(len(result['verified_mounts']), 2)

    def test_artifact_hash_must_match_exact_package_binary_and_receipt(self):
        for key, path in (('package_sha256', self.package),
                          ('guest_test_sha256', self.guest),
                          ('guest_test_result_sha256', self.guest_result),
                          ('port_result_sha256', self.result)):
            with self.subTest(key=key):
                altered = copy.deepcopy(self.evidence)
                altered['artifacts'][key] = '0' * 64
                with self.assertRaises(EvidenceError):
                    self.verify(altered)
                other = Path(self.temp.name) / (key + '.wrong')
                other.write_bytes(b'wrong artifact')
                kw = {'package': self.package, 'guest_test': self.guest,
                      'guest_test_result': self.guest_result,
                      'port_result': self.result}
                kw[{'package_sha256':'package','guest_test_sha256':'guest_test',
                    'guest_test_result_sha256':'guest_test_result',
                    'port_result_sha256':'port_result'}[key]] = other
                with self.assertRaises(EvidenceError):
                    self.verify(self.evidence, **kw)

    def test_rejects_wrong_order_or_unregistered_node(self):
        for mutation in (
            lambda e: e['pods'].reverse(),
            lambda e: e['registration'].__setitem__('csinode_name', 'other'),
            lambda e: e['registration'].__setitem__('plugin_socket_ready', False),
            lambda e: e['identity'].__setitem__('driver', 'other.csi'),
        ):
            evidence = copy.deepcopy(self.evidence)
            mutation(evidence)
            with self.assertRaises(EvidenceError):
                self.verify(evidence)

    def test_rejects_wrong_pv_pvc_or_volume_identity(self):
        for field, value in (('pv_uid', 'other'), ('pvc_uid', 'other'),
                             ('volume_handle', 'other'), ('claim_ref_uid', 'other'),
                             ('pv_phase', 'Released'), ('pvc_phase', 'Pending')):
            evidence = copy.deepcopy(self.evidence)
            target = evidence['identity'] if field in ('pv_uid', 'pvc_uid') else evidence['binding']
            target[field] = value
            with self.subTest(field=field), self.assertRaises(EvidenceError):
                self.verify(evidence)

    def test_rejects_cross_runtime_data_or_node_mismatch(self):
        for field, value in (('node_uid', 'other'), ('read_value', 'wrong'),
                             ('runtime_image_id', ''), ('image', 'registry/native:latest'),
                             ('ready', False)):
            evidence = copy.deepcopy(self.evidence)
            evidence['pods'][1][field] = value
            with self.subTest(field=field), self.assertRaises(EvidenceError):
                self.verify(evidence)

    def test_rejects_missing_ambiguous_wrong_or_stale_mount(self):
        cases = []
        missing = copy.deepcopy(self.evidence)
        missing['pods'][0]['mount_snapshot'] = ''
        cases.append(missing)
        ambiguous = copy.deepcopy(self.evidence)
        ambiguous['pods'][0]['mount_snapshot'] *= 2
        ambiguous['pods'][0]['mount_snapshot_sha256'] = hashlib.sha256(
            ambiguous['pods'][0]['mount_snapshot'].encode()).hexdigest()
        cases.append(ambiguous)
        wrong_source = copy.deepcopy(self.evidence)
        wrong_source['pods'][0]['mount_snapshot'] = wrong_source['pods'][0]['mount_snapshot'].replace(
            '/var/db/csi-hostpath/vol-123', '/tmp/unrelated')
        wrong_source['pods'][0]['mount_snapshot_sha256'] = hashlib.sha256(
            wrong_source['pods'][0]['mount_snapshot'].encode()).hexdigest()
        cases.append(wrong_source)
        stale = copy.deepcopy(self.evidence)
        stale['cleanup']['remaining_csi_mounts'] = ['/var/lib/kubelet/pods/stale/...']
        cases.append(stale)
        for evidence in cases:
            with self.assertRaises(EvidenceError):
                self.verify(evidence)

    def test_rejects_incomplete_cleanup_and_non_persistent_claim(self):
        for key, value in (('native_pod_deleted', False), ('linux_pod_deleted', False),
                           ('pvc_retained', False), ('pv_reclaim_policy', 'Delete')):
            evidence = copy.deepcopy(self.evidence)
            evidence['cleanup'][key] = value
            with self.subTest(key=key), self.assertRaises(EvidenceError):
                self.verify(evidence)

    def test_mount_snapshot_hash_is_checked(self):
        evidence = copy.deepcopy(self.evidence)
        evidence['pods'][0]['mount_snapshot'] += '/tamper\n'
        with self.assertRaises(EvidenceError):
            self.verify(evidence)

    def test_malformed_shapes_normalize_to_evidence_error(self):
        for evidence in ([], {'artifacts': []}, {'schema': '5bsd-csi-pv-evidence/v1',
                'artifacts': self.evidence['artifacts'], 'identity': None}):
            with self.subTest(evidence=evidence), self.assertRaises(EvidenceError):
                self.verify(evidence)

    def test_result_is_durable_exclusive_and_confined(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); destination = root / 'result.json'
            write_result(destination, {'result': 'FAIL'}, root_path=root)
            self.assertEqual(destination.read_text(), '{\n  "result": "FAIL"\n}\n')
            with self.assertRaises(FileExistsError):
                write_result(destination, {'result': 'PASS'}, root_path=root)
            outside = Path(temp).parent / (Path(temp).name + '-outside')
            outside.mkdir()
            self.addCleanup(outside.rmdir)
            with self.assertRaises(EvidenceError):
                write_result(outside / 'escape.json', {}, root_path=root)


if __name__ == '__main__':
    unittest.main()
