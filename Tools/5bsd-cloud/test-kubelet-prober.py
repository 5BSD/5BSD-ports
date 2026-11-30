import importlib.util
import json
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('runner', Path(__file__).with_name('check-kubelet-units.py'))
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)
P = r.PROBER_PACKAGE

def events():
    result = [dict(Action='start', Package=P)]
    for name in sorted(r.PROBER_TESTS):
        result.extend([dict(Action='run', Package=P, Test=name),
                       dict(Action='pass', Package=P, Test=name)])
    result.append(dict(Action='pass', Package=P))
    return result

def verdict(rows, exit=0):
    return r.prober_execution_result('\n'.join(json.dumps(x) for x in rows), exit)

class Gate(unittest.TestCase):
    def test_actual_passing_log(self):
        p = Path('/usr/obj/5BSD-kubernetes-upstream/kubelet-r10-prober-tests-r2/tests.jsonl')
        if not p.is_file():
            self.skipTest('historical qualification artifact not present')
        result = r.prober_execution_result(p.read_text(), 0)
        self.assertEqual(result['result'], 'PASS', result)
        self.assertEqual(len(result['verified_tests']), 10)

    def test_complete(self):
        self.assertEqual(verdict(events())['result'], 'PASS')

    def test_nonzero_exit(self):
        self.assertEqual(verdict(events(), 1)['result'], 'FAIL')

    def test_malformed(self):
        self.assertEqual(r.prober_execution_result('not json', 0)['result'], 'FAIL')

    def test_missing_named(self):
        e=events(); e[1:3]=[]
        self.assertEqual(verdict(e)['result'], 'FAIL')

    def test_incomplete_started_subtest(self):
        e=events(); e.insert(-1, dict(Action='run', Package=P, Test='TestUpdates/sub'))
        self.assertEqual(verdict(e)['result'], 'FAIL')

    def test_skip_or_failure(self):
        for action in ('skip','fail'):
            e=events(); e.insert(-1, dict(Action=action, Package=P, Test='TestUpdates/sub'))
            self.assertEqual(verdict(e)['result'], 'FAIL')

    def test_unexpected_package(self):
        e=events(); e[1]['Package']='other'
        self.assertEqual(verdict(e)['result'], 'FAIL')

    def test_duplicate_and_out_of_order(self):
        for mutation in ('duplicate_run','duplicate_pass','before_start','after_pass','no_package_pass'):
            e=events()
            if mutation=='duplicate_run': e.insert(2,e[1].copy())
            if mutation=='duplicate_pass': e.insert(3,e[2].copy())
            if mutation=='before_start': e[0],e[1]=e[1],e[0]
            if mutation=='after_pass': e.append(dict(Action='output',Package=P))
            if mutation=='no_package_pass': e.pop()
            self.assertEqual(verdict(e)['result'], 'FAIL', mutation)

    def test_unknown_action(self):
        e=events(); e.insert(-1,dict(Action='bogus',Package=P))
        self.assertEqual(verdict(e)['result'], 'FAIL')

if __name__ == '__main__': unittest.main()
