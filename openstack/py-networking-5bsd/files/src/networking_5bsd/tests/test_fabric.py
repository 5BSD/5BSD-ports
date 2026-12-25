"""Unprivileged tests for libnetworkcmp Fabric policy marshalling."""

import errno
from concurrent.futures import ThreadPoolExecutor
import ctypes
import threading
import unittest
from unittest import mock

from networking_5bsd.fabric import (
    PORT_ACTIVE,
    NETWORK_LOCAL,
    _Info,
    _Policy,
    FabricClient,
    _Event,
    _Snapshot,
    _SnapshotNetwork,
    _SnapshotPort,
    _policy_from_neutron,
    _uint,
    _RequestIds,
)


class FakeFunction:
    def __init__(self, function):
        self.function = function
        self.argtypes = None
        self.restype = None

    def __call__(self, *args):
        return self.function(*args)


class FakeLibrary:
    def __init__(self):
        self.info = _Info()
        self.info.features = 0x3F
        self.info.nphysnets = 0
        self.request_ids = []
        self.capture = _Snapshot(snapshot_id=1, high_watermark=12)
        self.networkcmp_fabric_snapshot = FakeFunction(self._snapshot)
        self.networkcmp_fabric_snapshot_free = FakeFunction(lambda _p: None)
        self.networkcmp_fabric_client_open = FakeFunction(self._open)
        self.networkcmp_fabric_client_close = FakeFunction(lambda _client: None)
        self.networkcmp_fabric_client_info = FakeFunction(
            lambda _client: ctypes.pointer(self.info))
        self.networkcmp_fabric_ensure_network = FakeFunction(self._ensure)
        self.networkcmp_fabric_delete_network = FakeFunction(lambda *_args: 0)
        self.networkcmp_fabric_bind_port = FakeFunction(lambda *_args: 0)
        self.networkcmp_fabric_unbind_port = FakeFunction(lambda *_args: 0)
        self.networkcmp_fabric_update_remote_group = FakeFunction(
            lambda *_args: 0)
        self.networkcmp_fabric_get_port = FakeFunction(lambda *_args: 0)
        self.networkcmp_fabric_watch = FakeFunction(self._watch)
        self.networkcmp_fabric_update_port_policy = FakeFunction(
            lambda *_args: 0)

    def _snapshot(self, _client, _max_networks, _max_ports, output):
        ctypes.cast(output, ctypes.POINTER(ctypes.POINTER(_Snapshot)))[0] =             ctypes.pointer(self.capture)
        return 0

    @staticmethod
    def _open(client_pointer):
        ctypes.cast(client_pointer, ctypes.POINTER(ctypes.c_void_p))[0] = \
            ctypes.c_void_p(123)
        return 0

    def _ensure(self, _client, request_id, _net_id, _type, _physnet,
                _segmentation_id, _mtu, _isolation, generation_pointer):
        self.request_ids.append(request_id)
        ctypes.cast(generation_pointer,
                    ctypes.POINTER(ctypes.c_uint64))[0] = 44
        return 0

    @staticmethod
    def _watch(_client, after, _timeout, maximum, events, count, watermark):
        if after == 0:
            ctypes.cast(watermark, ctypes.POINTER(ctypes.c_uint64))[0] = 12
            ctypes.cast(count, ctypes.POINTER(ctypes.c_size_t))[0] = 0
            return 0
        if maximum < 1:
            ctypes.set_errno(22)
            return -1
        event = ctypes.cast(events, ctypes.POINTER(_Event))[0]
        event.sequence = 12
        event.actor_imageid = 42
        event.kind = 7
        event.port_id = b""
        event.net_id = b""
        ctypes.cast(count, ctypes.POINTER(ctypes.c_size_t))[0] = 1
        ctypes.cast(watermark, ctypes.POINTER(ctypes.c_uint64))[0] = 12
        return 0


class FabricPolicyTests(unittest.TestCase):
    def test_watch_baseline_and_reconciled_event(self):
        client = FabricClient(FakeLibrary())
        events, cursor = client.watch()
        self.assertEqual((), events)
        self.assertEqual(12, cursor)
        events, cursor = client.watch(11)
        self.assertEqual(12, events[0].sequence)
        self.assertEqual(42, events[0].actor_imageid)
        self.assertEqual(7, events[0].kind)
        self.assertEqual(12, cursor)

    def test_marshals_fixed_ips_pairs_and_default_remote_prefix(self):
        policy, keepalive = _policy_from_neutron({
            "mac_address": "fa:16:3e:00:00:01",
            "fixed_ips": [{"ip_address": "192.0.2.7"},
                          {"ip_address": "2001:db8::7"}],
            "allowed_address_pairs": [{
                "ip_address": "192.0.2.16/28",
                "mac_address": "fa:16:3e:00:00:02",
            }],
            "security_group_rules": [{
                "direction": "ingress", "ethertype": "IPv4",
                "protocol": "tcp", "port_range_min": 22,
                "port_range_max": 22,
            }],
            "port_security_enabled": True,
            "admin_state_up": True,
        })
        self.assertIsInstance(policy, _Policy)
        self.assertEqual(2, policy.nfixed_ips)
        self.assertEqual(1, policy.fixed_ips[0].family)
        self.assertEqual(32, policy.fixed_ips[0].prefix)
        self.assertEqual(2, policy.fixed_ips[1].family)
        self.assertEqual(1, policy.nallowed_pairs)
        self.assertEqual(28, policy.allowed_pairs[0].address.prefix)
        self.assertEqual(1, policy.nsecurity_rules)
        self.assertEqual(b"0.0.0.0/0", policy.security_rules[0].remote_prefix)
        self.assertEqual(6, policy.security_rules[0].protocol)
        self.assertEqual(PORT_ACTIVE, policy.role)
        self.assertEqual(3, len(keepalive))

    def test_remote_group_is_preserved_and_ipv6_default_is_typed(self):
        policy, _keepalive = _policy_from_neutron({
            "mac_address": "fa:16:3e:00:00:01",
            "security_group_rules": [
                {"direction": "egress", "ethertype": "IPv6",
                 "protocol": None},
                {"direction": "ingress", "ethertype": "IPv4",
                 "remote_group_id": "00000000-0000-0000-0000-000000000001"},
            ],
        })
        self.assertEqual(b"::/0", policy.security_rules[0].remote_prefix)
        self.assertEqual(
            b"00000000-0000-0000-0000-000000000001",
            policy.security_rules[1].remote_group_id)

    def test_rejects_malformed_policy_before_calling_native_code(self):
        cases = [
            {"mac_address": "not-a-mac"},
            {"mac_address": "fa:16:3e:00:00:01",
             "fixed_ips": ["192.0.2.0/24"]},
            {"mac_address": "fa:16:3e:00:00:01",
             "security_group_rules": [{"direction": "ingress",
                 "ethertype": "IPv4", "remote_ip_prefix": "bad"}]},
            {"mac_address": "fa:16:3e:00:00:01",
             "security_group_rules": [{"direction": "ingress",
                 "ethertype": "IPv4", "remote_ip_prefix": "2001:db8::/32"}]},
        ]
        for policy in cases:
            with self.subTest(policy=policy):
                with self.assertRaises((TypeError, ValueError)):
                    _policy_from_neutron(policy)

    def test_rule_that_cannot_be_expressed_is_left_out(self):
        # Neutron keeps the ICMP type and code in the port range fields.
        icmp = {"direction": "ingress", "ethertype": "IPv4",
                "protocol": "icmp"}
        tcp = {**icmp, "protocol": "tcp"}
        for rule in (
                {**icmp, "port_range_min": 0},
                {**icmp, "port_range_min": 0, "port_range_max": 0},
                {**icmp, "port_range_min": 8, "port_range_max": 0},
                {**icmp, "ethertype": "IPv6", "protocol": "ipv6-icmp",
                 "source_port_range_min": 134},
                {**tcp, "port_range_max": 22},
                {**tcp, "port_range_min": 0, "port_range_max": 22},
                {**tcp, "source_port_range_min": 67,
                 "source_port_range_max": 67},
                {**tcp, "dest_ip_prefix": "192.0.2.7/32"},
                {**tcp, "remote_address_group_id": "g"},
                {**tcp, "protocol": "sctp", "port_range_min": 5,
                 "port_range_max": 5},
                {**tcp, "protocol": "0"},
                {**tcp, "protocol": "ip"}):
            with self.subTest(rule=rule):
                with self.assertLogs("networking_5bsd.fabric", "WARNING"):
                    policy, _keepalive = _policy_from_neutron({
                        "mac_address": "fa:16:3e:00:00:01",
                        "security_group_rules": [rule, tcp]})
                self.assertEqual(1, policy.nsecurity_rules)
                self.assertEqual(6, policy.security_rules[0].protocol)

    def test_icmp_without_type_allows_all_icmp(self):
        policy, _keepalive = _policy_from_neutron({
            "mac_address": "fa:16:3e:00:00:01",
            "security_group_rules": [{
                "direction": "ingress", "ethertype": "IPv4",
                "protocol": "icmp", "port_range_min": None,
                "port_range_max": None}]})
        self.assertEqual(1, policy.nsecurity_rules)
        self.assertEqual(1, policy.security_rules[0].protocol)

    def test_uint_rejects_booleans_negative_and_overflow(self):
        for value in (True, -1, 0x10000000000000000, "1"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    _uint(value, "test")

    def test_request_ids_are_monotonic_and_retry_ids_can_be_reused(self):
        with mock.patch("networking_5bsd.fabric._request_ids", _RequestIds()):
            client = FabricClient(FakeLibrary())
            self.assertEqual(1, client.new_request_id())
            self.assertEqual(2, client.new_request_id())
            self.assertEqual(41, client._request_id(41))
            self.assertEqual(42, client.new_request_id())
            with self.assertRaises(ValueError):
                client._request_id(0)
            client.close()

    def test_request_id_exhaustion_preserves_retries(self):
        with mock.patch("networking_5bsd.fabric._request_ids", _RequestIds()):
            client = FabricClient(FakeLibrary())
            maximum = 0xFFFFFFFFFFFFFFFF
            self.assertEqual(maximum, client._request_id(maximum))
            with self.assertRaises(OSError) as caught:
                client.new_request_id()
            self.assertEqual(errno.EOVERFLOW, caught.exception.errno)
            self.assertEqual(maximum, client._request_id(maximum))
            client.close()
            with self.assertRaises(OSError) as caught:
                client._request_id(maximum)
            self.assertEqual(errno.EBADF, caught.exception.errno)

    def test_request_ids_survive_multiple_clients_and_reconnect(self):
        first = FabricClient(FakeLibrary())
        second = FabricClient(FakeLibrary())
        allocated = [first.new_request_id(), second.new_request_id()]
        first.close()
        reopened = FabricClient(FakeLibrary())
        allocated.append(reopened.new_request_id())
        self.assertEqual(len(allocated), len(set(allocated)))
        self.assertEqual(sorted(allocated), allocated)
        second.close()
        reopened.close()

    def test_explicit_request_id_reserves_future_automatic_ids(self):
        client = FabricClient(FakeLibrary())
        reserved = client.new_request_id() + 100
        self.assertEqual(reserved, client._request_id(reserved))
        self.assertGreater(client.new_request_id(), reserved)
        self.assertEqual(reserved, client._request_id(reserved))
        client.close()

    def test_forked_request_allocator_refuses_before_client_lock(self):
        class InheritedLock:
            def __enter__(self):
                raise AssertionError("entered inherited client lock")

            def __exit__(self, *_args):
                pass

        client = FabricClient(FakeLibrary())
        original_lock = client._lock
        client._lock = InheritedLock()
        with mock.patch("networking_5bsd.fabric.os.getpid",
                        return_value=client._owner_pid + 1):
            with self.assertRaises(OSError) as caught:
                client.new_request_id()
            self.assertEqual(errno.ECHILD, caught.exception.errno)
        client._lock = original_lock
        client.close()

    def test_concurrent_clients_share_allocator(self):
        with mock.patch("networking_5bsd.fabric._request_ids", _RequestIds()):
            clients = [FabricClient(FakeLibrary()), FabricClient(FakeLibrary())]
            barrier = threading.Barrier(len(clients))

            def allocate(client):
                # Fabric's documented per-call budget bounds this test event.
                barrier.wait(timeout=30)
                return [client.new_request_id() for _ in range(16)]

            with ThreadPoolExecutor(max_workers=len(clients)) as executor:
                results = list(executor.map(allocate, clients))
            self.assertEqual(list(range(1, 33)),
                             sorted(value for group in results for value in group))
            for client in clients:
                client.close()

    def test_after_fork_hook_replaces_allocator_and_lock(self):
        from networking_5bsd import fabric
        original = _RequestIds()
        original.claim(41)
        with mock.patch.object(fabric, "_request_ids", original):
            fabric._reset_request_ids_after_fork()
            self.assertIsNot(original, fabric._request_ids)
            self.assertIsNot(original._lock, fabric._request_ids._lock)
            self.assertEqual(1, fabric._request_ids.claim())
        self.assertEqual(42, original.claim())

    def test_client_reuses_request_id_for_idempotent_retry(self):
        library = FakeLibrary()
        client = FabricClient(library)
        self.assertEqual(44, client.ensure_network(
            "00000000-0000-0000-0000-000000000001", NETWORK_LOCAL,
            request_id=9))
        self.assertEqual(44, client.ensure_network(
            "00000000-0000-0000-0000-000000000001", NETWORK_LOCAL,
            request_id=9))
        self.assertEqual([9, 9], library.request_ids)
        client.close()


class FabricSnapshotTests(unittest.TestCase):
    def test_copies_records_before_free(self):
        lib = FakeLibrary()
        networks = (_SnapshotNetwork * 1)()
        ports = (_SnapshotPort * 1)()
        networks[0].net_id = b"00000000-0000-0000-0000-000000000001"
        networks[0].net_gen = 11
        ports[0].port_id = b"00000000-0000-0000-0000-000000000002"
        ports[0].port_gen = 22
        lib.capture = _Snapshot(1, 12, 1, 1, networks, ports)
        freed = []
        def release(_pointer):
            freed.append(True)
            networks[0].net_gen = 0
            ports[0].port_gen = 0
        lib.networkcmp_fabric_snapshot_free.function = release
        with FabricClient(lib) as client:
            result = client.snapshot()
        self.assertEqual([True], freed)
        self.assertEqual(11, result.networks[0].net_gen)
        self.assertEqual(22, result.ports[0].port_gen)
        self.assertEqual(12, result.high_watermark)

    def test_invalid_counts_and_text_free_capture(self):
        for bad_text in (False, True):
            with self.subTest(bad_text=bad_text):
                lib = FakeLibrary()
                networks = (_SnapshotNetwork * 1)()
                networks[0].net_id = b"\xff" if bad_text else b"id"
                lib.capture = _Snapshot(1, 12, 1, 0, networks, None)
                freed = mock.Mock()
                lib.networkcmp_fabric_snapshot_free.function = freed
                with FabricClient(lib) as client:
                    with self.assertRaises(OSError) as raised:
                        client.snapshot(max_networks=1 if bad_text else 0)
                self.assertEqual(errno.EPROTO, raised.exception.errno)
                freed.assert_called_once()

    def test_errno_and_closed_or_forked_client(self):
        lib = FakeLibrary()
        called = mock.Mock(return_value=-1)
        lib.networkcmp_fabric_snapshot.function = called
        with FabricClient(lib) as client:
            ctypes.set_errno(errno.E2BIG)
            with self.assertRaises(OSError) as raised:
                client.snapshot(max_ports=3)
            self.assertEqual(errno.E2BIG, raised.exception.errno)
            with mock.patch("networking_5bsd.fabric.os.getpid",
                            return_value=client._owner_pid + 1):
                with self.assertRaises(OSError) as raised:
                    client.snapshot()
                self.assertEqual(errno.ECHILD, raised.exception.errno)
        with self.assertRaises(OSError) as raised:
            client.snapshot()
        self.assertEqual(errno.EBADF, raised.exception.errno)
        called.assert_called_once()


if __name__ == "__main__":
    unittest.main()
