#!/usr/bin/env python3.12
"""Prevent verbose request logs or SPDY fallback from being counted as WebSocket coverage."""
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('websocket_lab', Path(__file__).with_name('check-kubernetes-websocket-lab.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
RESPONSE = '''I1114 06:19:48.293445 16804 round_trippers.go:632] "Response" status="101 Switching Protocols" headers=<
    Connection: Upgrade
    Sec-Websocket-Protocol: v5.channel.k8s.io
    Upgrade: websocket
 >
'''

class TransportEvidence(unittest.TestCase):
    def test_negotiated_response(self):
        self.assertTrue(m.transport_evidence(RESPONSE)['websocket_v5_verified'])

    def test_request_headers_are_not_negotiation(self):
        self.assertFalse(m.transport_evidence(RESPONSE.replace('"Response"', '"Request"'))['websocket_v5_verified'])

    def test_missing_wrong_or_ambiguous_upgrade(self):
        for log in ('', RESPONSE.replace('101 Switching Protocols', '403 Forbidden'),
                    RESPONSE.replace('v5.channel', 'v4.channel'),
                    RESPONSE.replace('Upgrade: websocket', 'Upgrade: SPDY/3.1'),
                    RESPONSE.replace('Connection: Upgrade', 'Connection: close'),
                    RESPONSE.replace('    Sec-Websocket-Protocol: v5.channel.k8s.io\n', ''),
                    RESPONSE + RESPONSE):
            with self.subTest(log=log):
                self.assertFalse(m.transport_evidence(log)['websocket_v5_verified'])

    def test_fallback_is_not_coverage(self):
        self.assertFalse(m.transport_evidence(RESPONSE + '"RemoteCommand fallback" err="upgrade failed"')['websocket_v5_verified'])

    def test_portforward_protocol_and_fallback(self):
        protocol = 'SPDY/3.1+portforward.k8s.io'
        log = RESPONSE.replace('v5.channel.k8s.io', protocol)
        evidence = m.transport_evidence(log, protocol)
        self.assertTrue(evidence['websocket_verified'])
        self.assertFalse(evidence['websocket_v5_verified'])
        self.assertFalse(m.transport_evidence(log)['websocket_verified'])
        self.assertFalse(m.transport_evidence(RESPONSE, protocol)['websocket_verified'])
        self.assertFalse(m.transport_evidence(log + 'fallback to secondary dialer from primary dialer err: failed', protocol)['websocket_verified'])

    def test_only_upgrade_response_headers_retained(self):
        log = '"Request" headers=<\n    Authorization: Bearer private\n >\n' + RESPONSE.replace('    Connection:', '    Set-Cookie: private\n    Connection:')
        evidence = m.transport_evidence(log)
        self.assertTrue(evidence['websocket_v5_verified'])
        self.assertNotIn('private', str(evidence))
        self.assertEqual(set(evidence['responses'][0]['headers']), {'connection', 'upgrade', 'sec-websocket-protocol'})

if __name__ == '__main__':
    unittest.main()
