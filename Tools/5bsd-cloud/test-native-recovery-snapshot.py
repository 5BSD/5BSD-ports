import ast
import copy
from pathlib import Path
import unittest

source = Path(__file__).with_name('check-native-control-recovery.py').read_text()
module = ast.parse(source)
functions = [n for n in module.body if isinstance(n, ast.FunctionDef) and n.name in ('linux_node_ready', 'controlled_by', 'deployment_workload_ready')]
space = {}
exec(compile(ast.Module(body=functions, type_ignores=[]), 'runner.py', 'exec'), space)
check = space['deployment_workload_ready']

class SnapshotReadiness(unittest.TestCase):
    def test_duplicate_ready_conditions_rejected(self):
        self.pods['items'][0]['status']['conditions'].append({'type':'Ready','status':'False'})
        self.assertFalse(self.verify())
    def test_missing_or_false_ready_rejected(self):
        for conditions in ([], [{'type':'Ready','status':'False'}]):
            with self.subTest(conditions=conditions):
                self.pods['items'][0]['status']['conditions']=conditions
                self.assertFalse(self.verify())

    def test_deleting_pod_rejected(self):
        self.pods['items'][0]['metadata']['deletionTimestamp']='2026-01-01T00:00:00Z'
        self.assertFalse(self.verify())


    def setUp(self):
        self.dep = {'metadata': {'namespace': 'ns', 'uid': 'dep', 'generation': 3}, 'spec': {'replicas': 2}, 'status': {'observedGeneration': 3, 'availableReplicas': 2, 'updatedReplicas': 2}}
        self.rs = {'apiVersion': 'apps/v1', 'kind': 'ReplicaSetList', 'items': [{'metadata': {'namespace': 'ns', 'uid': 'rs', 'ownerReferences': [{'apiVersion': 'apps/v1', 'kind': 'Deployment', 'uid': 'dep', 'controller': True}]}}]}
        pod = {'metadata': {'namespace': 'ns', 'uid': 'pod1', 'ownerReferences': [{'apiVersion': 'apps/v1', 'kind': 'ReplicaSet', 'uid': 'rs', 'controller': True}]}, 'spec': {'nodeName': 'linux', 'containers': [{'name': 'web'}]}, 'status': {'phase': 'Running', 'conditions': [{'type': 'Ready', 'status': 'True'}], 'containerStatuses': [{'name': 'web', 'ready': True, 'containerID': 'containerd://abc', 'restartCount': 0}]}}
        self.pods = {'apiVersion': 'v1', 'kind': 'PodList', 'items': [pod, copy.deepcopy(pod)]}
        self.pods['items'][1]['metadata']['uid'] = 'pod2'
    def verify(self):
        return check(self.dep, self.rs, self.pods, 'ns', 'linux')
    def test_valid(self): self.assertTrue(self.verify())
    def test_unrelated_replicaset(self):
        self.rs['items'][0]['metadata']['ownerReferences'][0]['uid'] = 'other'
        self.assertFalse(self.verify())
    def test_unrelated_pod(self):
        self.pods['items'][0]['metadata']['ownerReferences'][0]['uid'] = 'other'
        self.assertFalse(self.verify())
    def test_non_controller(self):
        self.rs['items'][0]['metadata']['ownerReferences'][0]['controller'] = False
        self.assertFalse(self.verify())
    def test_wrong_node(self):
        self.pods['items'][0]['spec']['nodeName'] = '5bsd'
        self.assertFalse(self.verify())
    def test_wrong_namespace(self):
        self.pods['items'][0]['metadata']['namespace'] = 'other'
        self.assertFalse(self.verify())
    def test_stale_deployment(self):
        self.dep['status']['observedGeneration'] = 2
        self.assertFalse(self.verify())
    def test_old_replicas(self):
        self.dep['status']['updatedReplicas'] = 1
        self.assertFalse(self.verify())
    def test_missing_container_status(self):
        self.pods['items'][0]['status']['containerStatuses'] = []
        self.assertFalse(self.verify())
    def test_container_unready(self):
        self.pods['items'][0]['status']['containerStatuses'][0]['ready'] = False
        self.assertFalse(self.verify())
    def test_duplicate_pod_identity(self):
        self.pods['items'][1]['metadata']['uid'] = 'pod1'
        self.assertFalse(self.verify())
    def test_wrong_container_identity(self):
        self.pods['items'][0]['status']['containerStatuses'][0]['name'] = 'other'
        self.assertFalse(self.verify())
    def test_terminal_pod(self):
        self.pods['items'][0]['status']['phase'] = 'Succeeded'
        self.assertFalse(self.verify())

    def test_list_continuation_rejected(self):
        self.rs['metadata'] = {'continue': 'next-page'}
        self.assertFalse(self.verify())
    def test_wrong_list_kind_rejected(self):
        self.pods['kind'] = 'NodeList'
        self.assertFalse(self.verify())
    def test_multiple_controller_refs_rejected(self):
        self.pods['items'][0]['metadata']['ownerReferences'].append({'apiVersion': 'apps/v1', 'kind': 'ReplicaSet', 'uid': 'other', 'controller': True})
        self.assertFalse(self.verify())
    def test_non_boolean_container_ready_rejected(self):
        self.pods['items'][0]['status']['containerStatuses'][0]['ready'] = 'True'
        self.assertFalse(self.verify())

class LinuxNodeReadiness(unittest.TestCase):
    def setUp(self):
        self.node = {'apiVersion': 'v1', 'kind': 'Node', 'metadata': {'name': 'linux', 'uid': 'node', 'labels': {'kubernetes.io/os': 'linux'}}, 'status': {'nodeInfo': {'operatingSystem': 'linux'}, 'conditions': [{'type': 'Ready', 'status': 'True'}]}}
    def verify(self): return space['linux_node_ready'](self.node, 'linux')
    def test_valid(self): self.assertTrue(self.verify())
    def test_wrong_reported_os(self):
        self.node['status']['nodeInfo']['operatingSystem'] = 'freebsd'
        self.assertFalse(self.verify())
    def test_wrong_scheduling_label(self):
        self.node['metadata']['labels']['kubernetes.io/os'] = 'freebsd'
        self.assertFalse(self.verify())
    def test_missing_uid(self):
        self.node['metadata']['uid'] = ''
        self.assertFalse(self.verify())
    def test_wrong_name(self):
        self.node['metadata']['name'] = 'other'
        self.assertFalse(self.verify())
    def test_not_ready(self):
        self.node['status']['conditions'][0]['status'] = 'False'
        self.assertFalse(self.verify())
    def test_conflicting_ready(self):
        self.node['status']['conditions'].append({'type': 'Ready', 'status': 'False'})
        self.assertFalse(self.verify())
    def test_deleting_node(self):
        self.node['metadata']['deletionTimestamp'] = '2026-11-26T00:00:00Z'
        self.assertFalse(self.verify())

if __name__ == '__main__': unittest.main()
