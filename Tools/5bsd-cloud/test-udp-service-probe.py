#!/usr/bin/env python3.12
"""Offline probe contract tests; no sockets, guest access or compilation."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import socket
import sys
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('udp_probe', Path(__file__).with_name('udp-service-probe.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class ProbeTests(unittest.TestCase):
    def invoke(self, commands, outcomes):
        class FakeSocket:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def bind(self, address): self.address = address
            def getsockname(self): return self.address
            def sendto(self, token, destination):
                self.token, self.destination = token, destination
                self.outcome = outcomes.pop(0)
            def settimeout(self, value): pass
            def recvfrom(self, length):
                if self.outcome == 'timeout': raise socket.timeout()
                if self.outcome == 'error': raise OSError(51, 'network unreachable')
                if self.outcome == 'wrong-peer':
                    return b'A ' + self.token, ('10.244.1.9', 5353)
                if self.outcome == 'old-wrong-peer':
                    self.outcome = 'timeout'
                    return b'A old-token', ('10.244.1.9', 5353)
                if self.outcome == 'flood':
                    return b'A unrelated-token', self.destination
                if self.outcome == 'delayed':
                    self.outcome = 'B'
                    return b'A old-token', self.destination
                return self.outcome.encode() + b' ' + self.token, self.destination
        output = io.StringIO()
        argv = ['probe', 'client', '--destination', '10.96.0.20', '--port', '53',
                '--source-address', '10.244.1.5', '--source-port', '41001']
        with patch.object(sys, 'argv', argv), patch.object(sys, 'stdin', io.StringIO(
                ''.join(json.dumps(c)+'\n' for c in commands))), patch.object(
                m.socket, 'socket', return_value=FakeSocket()) as create, contextlib.redirect_stdout(output):
            code = m.main()
        self.assertEqual(create.call_count, 1)
        return code, [json.loads(line) for line in output.getvalue().splitlines()]

    def test_same_tuple_across_phases_and_delayed_packet(self):
        code, records = self.invoke([
            {'phase': 'initial', 'expect': 'reply', 'tag': 'A'},
            {'phase': 'removed', 'expect': 'timeout'},
            {'phase': 'replaced', 'expect': 'reply', 'tag': 'B'}], ['A', 'timeout', 'delayed'])
        self.assertEqual(code, 0)
        self.assertEqual(records[-1]['probes'], 3)
        self.assertEqual(len({tuple(r['source']) for r in records[:-1]}), 1)
        self.assertEqual(len({r['token'] for r in records[:-1]}), 3)
        self.assertEqual(len(records[2]['ignored_datagrams']), 1)

    def test_old_endpoint_does_not_pass_replacement(self):
        code, records = self.invoke([{'phase': 'replaced', 'expect': 'reply', 'tag': 'B'}], ['A'])
        self.assertEqual(code, 1)
        self.assertEqual(records[0]['tag'], 'A')
        self.assertEqual(records[-1]['failures'], 1)

    def test_socket_error_is_not_proven_drop(self):
        code, records = self.invoke([{'phase': 'removed', 'expect': 'timeout'}], ['error'])
        self.assertEqual(code, 1)
        self.assertEqual(records[0]['observed'], 'socket_error')

    def assert_wrong_peer_fails(self, expectation):
        code, records = self.invoke([
            {'phase': 'wrong-source', 'expect': expectation, 'tag': 'A'}], ['wrong-peer'])
        self.assertEqual(code, 1)
        self.assertEqual(records[0]['result'], 'FAIL')
        self.assertEqual(records[0]['observed'], 'unexpected_reply')
        self.assertEqual(records[0]['peer'], ['10.244.1.9', 5353])
        self.assertEqual(bytes.fromhex(records[0]['payload_hex']),
                         b'A ' + records[0]['token'].encode())
        self.assertEqual(records[0]['ignored_datagrams'], [])
        self.assertEqual(records[-1]['failures'], 1)

    def test_wrong_peer_cannot_pass_timeout(self):
        self.assert_wrong_peer_fails('timeout')

    def test_wrong_peer_cannot_pass_reply(self):
        self.assert_wrong_peer_fails('reply')

    def test_old_token_wrong_peer_is_ignored(self):
        code, records = self.invoke([
            {'phase': 'old-source', 'expect': 'timeout'}], ['old-wrong-peer'])
        self.assertEqual(code, 0)
        self.assertEqual(records[0]['observed'], 'timeout')
        self.assertEqual(records[0]['ignored_datagrams'], [
            {'peer': ['10.244.1.9', 5353], 'payload_hex': b'A old-token'.hex()}])

    def test_unexpected_datagram_limit_retains_phase_and_continues(self):
        code, records = self.invoke([
            {'phase': 'flood', 'expect': 'timeout'},
            {'phase': 'recovery', 'expect': 'reply', 'tag': 'B'}], ['flood', 'B'])
        self.assertEqual(code, 1)
        self.assertEqual(records[0]['result'], 'FAIL')
        self.assertEqual(records[0]['observed'], 'unexpected_datagrams')
        self.assertEqual(len(records[0]['ignored_datagrams']), 32)
        self.assertIn('elapsed_seconds', records[0])
        self.assertEqual(records[1]['result'], 'PASS')
        self.assertEqual(records[-1]['probes'], 2)
        self.assertEqual(records[-1]['failures'], 1)

    def test_no_probes_cannot_pass(self):
        code, records = self.invoke([], [])
        self.assertEqual(code, 1)
        self.assertEqual(records[-1]['result'], 'FAIL')


if __name__ == '__main__':
    unittest.main()
