import importlib.util
import subprocess
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from pathlib import Path

spec = importlib.util.spec_from_file_location('worker_dns', Path(__file__).with_name('check-worker-dns.py'))
dns = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dns)

class DNSAnswerTest(unittest.TestCase):
    def check(self, records, expected=True, name='svc.cluster.local'):
        self.assertEqual(dns.answer_matches(records, name, '10.96.0.10'), expected)

    def test_real_answer_and_case_and_trailing_dot(self):
        self.check(';; ANSWER SECTION:\nSVC.cluster.local. 30 IN A 10.96.0.10\n;; AUTHORITY SECTION:\n', name='svc.cluster.local.')

    def test_additional_and_authority_rejected(self):
        for section in ('ADDITIONAL', 'AUTHORITY'):
            with self.subTest(section=section):
                self.check(f';; ANSWER SECTION:\n;; {section} SECTION:\nsvc.cluster.local. 30 IN A 10.96.0.10\n', False)

    def test_wrong_owner_type_class_address_and_ttl_rejected(self):
        for record in ('other.cluster.local. 30 IN A 10.96.0.10',
                       'svc.cluster.local. 30 IN AAAA 10.96.0.10',
                       'svc.cluster.local. 30 CH A 10.96.0.10',
                       'svc.cluster.local. 30 IN A 10.96.0.11',
                       'svc.cluster.local. nope IN A 10.96.0.10'):
            with self.subTest(record=record):
                self.check(';; ANSWER SECTION:\n' + record + '\n', False)

    def test_no_section_rejected(self):
        self.check('svc.cluster.local. 30 IN A 10.96.0.10\n', False)

    def test_cname_target_answer_does_not_match_original_owner(self):
        self.check(';; ANSWER SECTION:\nsvc.cluster.local. 30 IN CNAME target.cluster.local.\ntarget.cluster.local. 30 IN A 10.96.0.10\n', False)

    def test_multiple_answers(self):
        self.check(';; ANSWER SECTION:\nsvc.cluster.local. 30 IN A 10.96.0.11\nsvc.cluster.local. 30 IN A 10.96.0.10\n')

class RunnerTest(unittest.TestCase):
    def run_case(self, response, code=0, address='10.96.0.10'):
        args = ['dns', '--worker', '/usr/obj/lab', '--key', '/usr/obj/key',
                '--ssh-port', '2222', '--server', '10.96.0.10',
                '--name', 'svc.cluster.local', '--expected-address', address,
                '--output', '/usr/obj/test-not-created-dns.json']
        result = SimpleNamespace(returncode=code, stdout=response, stderr='')
        with patch('sys.argv', args), patch.object(dns.subprocess, 'run', return_value=result) as run, \
             patch.object(dns.Path, 'exists', return_value=False), \
             patch.object(dns.Path, 'write_text'), patch('builtins.print'):
            with self.assertRaises(SystemExit) as exc:
                dns.main()
        return exc.exception.code, run

    def test_udp_tcp_both_required(self):
        header = ';; ->>HEADER<<- opcode: QUERY, rcode: NOERROR, id: 1\n'
        answer = ';; ANSWER SECTION:\nsvc.cluster.local. 30 IN A 10.96.0.10\n'
        code, run = self.run_case(header + answer)
        self.assertFalse(code)
        self.assertEqual(run.call_count, 2)
        self.assertIn(' -t ', ' ' + run.call_args_list[1].args[0][-1] + ' ')
        self.assertTrue(self.run_case(header + answer, code=1)[0])
        self.assertTrue(self.run_case('rcode: NOERROR\n' + answer)[0])
        self.assertTrue(self.run_case(header + ';; ADDITIONAL SECTION:\nsvc.cluster.local. 30 IN A 10.96.0.10\n')[0])

    def test_mixed_udp_tcp_outcomes_and_timeout(self):
        header = ';; ->>HEADER<<- opcode: QUERY, rcode: NOERROR, id: 1\n'
        answer = ';; ANSWER SECTION:\nsvc.cluster.local. 30 IN A 10.96.0.10\n'
        ok = SimpleNamespace(returncode=0, stdout=header+answer, stderr='')
        bad = SimpleNamespace(returncode=1, stdout='', stderr='query failed')
        timed_out = subprocess.TimeoutExpired(cmd='ssh', timeout=45)
        args = ['dns', '--worker', '/usr/obj/lab', '--key', '/usr/obj/key', '--ssh-port', '2222', '--server', '10.96.0.10', '--name', 'svc.cluster.local', '--expected-address', '10.96.0.10', '--output', '/usr/obj/test-not-created-dns.json']
        for responses, results in (([ok, bad], ['PASS','FAIL']), ([bad, ok], ['FAIL','PASS']), ([timed_out, ok], ['FAIL','PASS']), ([ok, timed_out], ['PASS','FAIL'])):
            with self.subTest(results=results), patch('sys.argv', args), patch.object(dns.subprocess, 'run', side_effect=responses) as run, patch.object(dns.Path, 'exists', return_value=False), patch.object(dns.Path, 'write_text') as write, patch('builtins.print'):
                with self.assertRaises(SystemExit) as exc: dns.main()
                self.assertEqual(exc.exception.code, 1)
                self.assertEqual(run.call_count, 2)
                import json
                receipt = json.loads(write.call_args.args[0])
                self.assertEqual([c['result'] for c in receipt['cases']], results)
                self.assertEqual(receipt['result'], 'FAIL')
                if timed_out in responses:
                    failed = receipt['cases'][results.index('FAIL')]
                    self.assertIn('timeout', failed['error'])

    def test_ipv6_expected_rejected_before_ssh(self):
        code, run = self.run_case('', address='2001:db8::1')
        self.assertEqual(code, 2)
        run.assert_not_called()

if __name__ == '__main__':
    unittest.main()
