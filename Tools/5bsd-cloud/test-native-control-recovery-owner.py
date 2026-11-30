import ast
import copy
import pathlib
import unittest

source = pathlib.Path(__file__).with_name('check-native-control-recovery.py').read_text()
module = ast.parse(source)
function = next(n for n in module.body if isinstance(n, ast.FunctionDef) and n.name == 'successful_job_pod')
namespace = {}
exec(compile(ast.Module(body=[function], type_ignores=[]), 'runner.py', 'exec'), namespace)
check = namespace['successful_job_pod']

class PodIdentityTests(unittest.TestCase):
    def setUp(self):
        self.pod = {'metadata': {'name': 'proof-1', 'namespace': 'ns', 'uid': 'pod-uid', 'ownerReferences': [{'apiVersion': 'batch/v1', 'kind': 'Job', 'uid': 'job-uid', 'controller': True}]}, 'spec': {'nodeName': 'linux'}, 'status': {'phase': 'Succeeded'}}
    def verify(self):
        return check({'apiVersion':'v1','kind':'PodList','items': [self.pod]}, 'job-uid', 'ns', 'linux')
    def test_critical_checks_survive_python_optimization(self):
        self.assertFalse(any(isinstance(n, ast.Assert) for n in ast.walk(module)))
    def test_valid(self):
        self.assertEqual(self.verify(), self.pod)
    def test_other_job(self):
        self.pod['metadata']['ownerReferences'][0]['uid'] = 'old-job'
        with self.assertRaises(RuntimeError): self.verify()
    def test_non_controller_owner(self):
        self.pod['metadata']['ownerReferences'][0]['controller'] = False
        with self.assertRaises(RuntimeError): self.verify()
    def test_wrong_kind(self):
        self.pod['metadata']['ownerReferences'][0]['kind'] = 'Pod'
        with self.assertRaises(RuntimeError): self.verify()
    def test_wrong_namespace(self):
        self.pod['metadata']['namespace'] = 'other'
        with self.assertRaises(RuntimeError): self.verify()
    def test_missing_job_uid(self):
        self.pod['metadata']['ownerReferences'][0]['uid'] = ''
        with self.assertRaises(RuntimeError): check({'apiVersion':'v1','kind':'PodList','items': [self.pod]}, '', 'ns', 'linux')
    def test_missing_pod_name(self):
        del self.pod['metadata']['name']
        with self.assertRaises(RuntimeError): self.verify()
    def test_missing_uid(self):
        del self.pod['metadata']['uid']
        with self.assertRaises(RuntimeError): self.verify()
    def test_wrong_node(self):
        self.pod['spec']['nodeName'] = 'freebsd'
        with self.assertRaises(RuntimeError): self.verify()
    def test_missing_node(self):
        del self.pod['spec']['nodeName']
        with self.assertRaises(RuntimeError): self.verify()
    def test_missing_expected_node(self):
        with self.assertRaises(RuntimeError): check({'apiVersion':'v1','kind':'PodList','items': [self.pod]}, 'job-uid', 'ns', '')
    def test_running_pod(self):
        self.pod['status']['phase'] = 'Running'
        with self.assertRaises(RuntimeError): self.verify()
    def test_no_or_multiple_pods(self):
        for items in ([], [self.pod, copy.deepcopy(self.pod)]):
            with self.assertRaises(RuntimeError): check({'items': items}, 'job-uid', 'ns', 'linux')

    def test_pagination_and_type_rejected(self):
        for value in ({'items':[self.pod]}, {'apiVersion':'v1','kind':'PodList','metadata':{'continue':'next'},'items':[self.pod]}):
            with self.assertRaises(RuntimeError): check(value,'job-uid','ns','linux')
    def test_multiple_controllers_rejected(self):
        self.pod['metadata']['ownerReferences'].append({'controller':True,'kind':'Job','apiVersion':'batch/v1','uid':'other'})
        with self.assertRaises(RuntimeError): self.verify()
    def test_deleting_pod_rejected(self):
        self.pod['metadata']['deletionTimestamp']='2026-01-01T00:00:00Z'
        with self.assertRaises(RuntimeError): self.verify()

if __name__ == '__main__': unittest.main()
