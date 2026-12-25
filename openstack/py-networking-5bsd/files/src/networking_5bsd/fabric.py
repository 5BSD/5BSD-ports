# Copyright (c) 2026 5BSD Foundation
# Licensed under the Apache License, Version 2.0.

"""Typed Python access to the 5BSD libnetworkcmp Fabric client ABI.

This module deliberately has no command execution or socket-path fallback.
The native client resolves the caller's SwitchBoard-injected Fabric session.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import errno
import ipaddress
import os
import socket
import threading
from dataclasses import dataclass

from oslo_log import log as logging

LOG = logging.getLogger(__name__)


FABRIC_FEATURE_VLAN = 0x01
FABRIC_FEATURE_FLAT = 0x02
FABRIC_FEATURE_LOCAL = 0x04
FABRIC_FEATURE_MAC_SPOOF = 0x08
FABRIC_FEATURE_ARP_SPA = 0x10
FABRIC_FEATURE_MIGRATION = 0x20

NETWORK_FLAT = 1
NETWORK_VLAN = 2
NETWORK_LOCAL = 3
ISOLATION_VNET = 1
ISOLATION_RDOMAIN = 2
PORT_ACTIVE = 1
PORT_STANDBY = 2
PORT_QUARANTINED = 1
PORT_BOUND = 2
PORT_FAILED = 3
EVENT_PORT_PLUGGED = 1
EVENT_PORT_UNPLUGGED = 2
EVENT_PORT_DATA_OPENED = 3
EVENT_PORT_DATA_CLOSED = 4
EVENT_PORT_FAILED = 5
EVENT_NETWORK_FAILED = 6
EVENT_RECONCILED = 7
EVENT_PORT_BOUND = 8


class _Physnet(ctypes.Structure):
    _fields_ = [("name", ctypes.c_char * 32),
                ("vlan_min", ctypes.c_uint16),
                ("vlan_max", ctypes.c_uint16)]


class _Info(ctypes.Structure):
    _fields_ = [("features", ctypes.c_uint32),
                ("nphysnets", ctypes.c_size_t),
                ("physnets", _Physnet * 16)]


class _Port(ctypes.Structure):
    _fields_ = [("state", ctypes.c_int),
                ("plug_gen", ctypes.c_uint64),
                ("binding_gen", ctypes.c_uint64),
                ("port_gen", ctypes.c_uint64),
                ("error", ctypes.c_int)]


class _SnapshotNetwork(ctypes.Structure):
    _fields_ = [("net_id", ctypes.c_char * 37),
                ("net_gen", ctypes.c_uint64), ("type", ctypes.c_int),
                ("physnet", ctypes.c_char * 32),
                ("segmentation_id", ctypes.c_uint16),
                ("mtu", ctypes.c_uint16), ("isolation", ctypes.c_int),
                ("error", ctypes.c_int)]


class _SnapshotPort(ctypes.Structure):
    _fields_ = [("port_id", ctypes.c_char * 37),
                ("net_id", ctypes.c_char * 37),
                ("instance_uuid", ctypes.c_char * 37),
                ("state", ctypes.c_int), ("plug_gen", ctypes.c_uint64),
                ("binding_gen", ctypes.c_uint64),
                ("port_gen", ctypes.c_uint64), ("error", ctypes.c_int)]


class _Snapshot(ctypes.Structure):
    _fields_ = [("snapshot_id", ctypes.c_uint64),
                ("high_watermark", ctypes.c_uint64),
                ("nnetworks", ctypes.c_size_t), ("nports", ctypes.c_size_t),
                ("networks", ctypes.POINTER(_SnapshotNetwork)),
                ("ports", ctypes.POINTER(_SnapshotPort))]


class _Event(ctypes.Structure):
    _fields_ = [("sequence", ctypes.c_uint64),
                ("actor_imageid", ctypes.c_uint64), ("kind", ctypes.c_int),
                ("port_id", ctypes.c_char * 37),
                ("net_id", ctypes.c_char * 37),
                ("plug_gen", ctypes.c_uint64),
                ("binding_gen", ctypes.c_uint64),
                ("port_gen", ctypes.c_uint64),
                ("error", ctypes.c_int)]


class _IPAddress(ctypes.Structure):
    _fields_ = [("family", ctypes.c_uint8),
                ("prefix", ctypes.c_uint8),
                ("address", ctypes.c_uint8 * 16)]


class _AllowedPair(ctypes.Structure):
    _fields_ = [("address", _IPAddress), ("mac", ctypes.c_char * 18)]


class _SecurityRule(ctypes.Structure):
    _fields_ = [("direction", ctypes.c_uint8),
                ("ethertype", ctypes.c_uint8),
                ("protocol", ctypes.c_uint8),
                ("port_min", ctypes.c_uint16),
                ("port_max", ctypes.c_uint16),
                ("remote_prefix", ctypes.c_char * 65),
                ("remote_group_id", ctypes.c_char * 37)]


class _Policy(ctypes.Structure):
    _fields_ = [("mac", ctypes.c_char * 18),
                ("fixed_ips", ctypes.POINTER(_IPAddress)),
                ("nfixed_ips", ctypes.c_size_t),
                ("allowed_pairs", ctypes.POINTER(_AllowedPair)),
                ("nallowed_pairs", ctypes.c_size_t),
                ("security_rules", ctypes.POINTER(_SecurityRule)),
                ("nsecurity_rules", ctypes.c_size_t),
                ("port_security", ctypes.c_bool),
                ("role", ctypes.c_int),
                ("admin_up", ctypes.c_bool)]


@dataclass(frozen=True)
class Physnet:
    name: str
    vlan_min: int
    vlan_max: int


@dataclass(frozen=True)
class ProtocolInfo:
    features: int
    physnets: tuple[Physnet, ...]


@dataclass(frozen=True)
class PortState:
    state: int
    plug_gen: int
    binding_gen: int
    port_gen: int
    error: int


@dataclass(frozen=True)
class FabricEvent:
    sequence: int
    actor_imageid: int
    kind: int
    port_id: str
    net_id: str
    plug_gen: int
    binding_gen: int
    port_gen: int
    error: int


@dataclass(frozen=True)
class SnapshotNetwork:
    net_id: str
    net_gen: int
    type: int
    physnet: str
    segmentation_id: int
    mtu: int
    isolation: int
    error: int


@dataclass(frozen=True)
class SnapshotPort:
    port_id: str
    net_id: str
    instance_uuid: str
    state: int
    plug_gen: int
    binding_gen: int
    port_gen: int
    error: int


@dataclass(frozen=True)
class FabricSnapshot:
    snapshot_id: int
    high_watermark: int
    networks: tuple[SnapshotNetwork, ...]
    ports: tuple[SnapshotPort, ...]


def _cstring(value: str, field: str, maximum: int) -> bytes:
    if not isinstance(value, str):
        raise TypeError(f"{field} must be text")
    try:
        encoded = value.encode("ascii")
    except UnicodeEncodeError as exc:
        raise ValueError(f"{field} must be ASCII") from exc
    if not encoded or len(encoded) > maximum or b"\0" in encoded:
        raise ValueError(f"invalid {field}")
    return encoded


def _ip_address(value: str, *, host_only=False):
    if not isinstance(value, str):
        raise TypeError("IP address must be text")
    try:
        if "/" in value:
            network = ipaddress.ip_network(value, strict=False)
            address, prefix = network.network_address, network.prefixlen
        else:
            address = ipaddress.ip_address(value)
            prefix = address.max_prefixlen
    except ValueError as exc:
        raise ValueError(f"invalid IP address: {value!r}") from exc
    if host_only and prefix != address.max_prefixlen:
        raise ValueError("fixed IP must identify one host")
    packed = address.packed + bytes(16 - len(address.packed))
    return _IPAddress(1 if address.version == 4 else 2, prefix,
                      (ctypes.c_uint8 * 16).from_buffer_copy(packed))


def _mac(value):
    encoded = _cstring(value, "MAC address", 17)
    parts = encoded.split(b":")
    if (len(parts) != 6 or any(len(part) != 2 for part in parts) or
            any(any(byte not in b"0123456789abcdefABCDEF" for byte in part)
                for part in parts)):
        raise ValueError("invalid MAC address")
    return encoded.lower()


class UnsupportedRule(ValueError):
    """A valid Neutron rule that the Fabric ABI cannot express."""


def _protocol_number(value):
    if value is None or value == "":
        return 0
    if type(value) is int and 1 <= value <= 255:
        return value
    if isinstance(value, str) and value.isascii() and value.isdigit():
        # The Fabric uses 0 for "any"; Neutron's "0" is IP protocol 0.
        if not 1 <= int(value) <= 255:
            raise UnsupportedRule(f"IP protocol {value}")
        return int(value)
    if isinstance(value, str):
        aliases = {"icmpv6": 58, "ipv6-icmp": 58}
        try:
            number = aliases.get(value.lower()) or \
                socket.getprotobyname(value.lower())
        except OSError as exc:
            raise UnsupportedRule(f"IP protocol {value}") from exc
        if number == 0:
            raise UnsupportedRule(f"IP protocol {value}")
        return number
    raise ValueError("invalid IP protocol")


_ICMP = (1, 58)
_TCP_UDP = (6, 17)
_RULE_REMOTE_PREFIX = {"ingress": "source_ip_prefix",
                       "egress": "dest_ip_prefix"}
_RULE_LOCAL_PREFIX = {"ingress": "dest_ip_prefix",
                      "egress": "source_ip_prefix"}


def _security_rule(item):
    """Convert one Neutron rule exactly, or raise UnsupportedRule."""
    if not isinstance(item, dict):
        raise ValueError("security rule must be a mapping")
    direction = {"ingress": 1, "egress": 2}.get(item.get("direction"))
    ethertype = {"IPv4": 1, "IPv6": 2}.get(item.get("ethertype"))
    if direction is None or ethertype is None:
        raise ValueError("unsupported security rule direction or ethertype")
    if (item.get("source_port_range_min") is not None or
            item.get("source_port_range_max") is not None):
        raise UnsupportedRule("source port or ICMP type selector")
    if item.get(_RULE_LOCAL_PREFIX[item["direction"]]):
        raise UnsupportedRule("local address selector")
    if item.get("remote_address_group_id"):
        raise UnsupportedRule("remote address group")

    protocol = _protocol_number(item.get("protocol"))
    minimum = item.get("port_range_min")
    maximum = item.get("port_range_max")
    if minimum is None and maximum is None:
        minimum = maximum = 0
    elif protocol in _ICMP:
        # Neutron stores the ICMP type and code in the port range fields.
        raise UnsupportedRule("ICMP type or code selector")
    elif protocol not in _TCP_UDP:
        raise UnsupportedRule("port range on a protocol other than TCP or UDP")
    elif (type(minimum) is not int or type(maximum) is not int or
            not 1 <= minimum <= maximum <= 65535):
        raise UnsupportedRule("port range outside 1-65535")

    remote_prefix = (item.get("remote_ip_prefix") or
                     item.get(_RULE_REMOTE_PREFIX[item["direction"]]) or "")
    remote_group = item.get("remote_group_id") or ""
    if remote_prefix and remote_group:
        raise ValueError("security rule has two remote selectors")
    if not remote_prefix and not remote_group:
        remote_prefix = "0.0.0.0/0" if ethertype == 1 else "::/0"
    if remote_prefix:
        try:
            network = ipaddress.ip_network(remote_prefix, strict=False)
        except ValueError as exc:
            raise ValueError("invalid remote IP prefix") from exc
        if network.version != (4 if ethertype == 1 else 6):
            raise ValueError("remote prefix does not match ethertype")
        remote_prefix = str(network)
    return _SecurityRule(
        direction, ethertype, protocol, minimum, maximum,
        _cstring(remote_prefix, "remote prefix", 64) if remote_prefix else b"",
        _cstring(remote_group, "remote security group UUID", 36)
        if remote_group else b"")


def _policy_from_neutron(value):
    """Marshal Neutron's current port details to libnetworkcmp's typed policy."""
    if not isinstance(value, dict):
        raise TypeError("port policy must be a mapping")
    mac = _mac(value.get("mac_address"))
    fixed_values = value.get("fixed_ips", ())
    pair_values = value.get("allowed_address_pairs", ())
    rule_values = value.get("security_group_rules", ())
    if not all(isinstance(items, (list, tuple)) for items in
               (fixed_values, pair_values, rule_values)):
        raise ValueError("port policy arrays must be lists")
    if len(fixed_values) > 64 or len(pair_values) > 64 or len(rule_values) > 256:
        raise ValueError("port policy exceeds Fabric limits")

    fixed = (_IPAddress * len(fixed_values))(*[
        _ip_address(item["ip_address"], host_only=True)
        if isinstance(item, dict) else _ip_address(item, host_only=True)
        for item in fixed_values])
    pairs = (_AllowedPair * len(pair_values))()
    for index, item in enumerate(pair_values):
        if not isinstance(item, dict):
            raise ValueError("allowed address pair must be a mapping")
        address = item.get("ip_address")
        pair_mac = _mac(item.get("mac_address"))
        pairs[index] = _AllowedPair(_ip_address(address), pair_mac)

    # Neutron rules only allow traffic, so a rule the Fabric cannot express is
    # left out: the port gets less than was asked for, never more.
    native_rules = []
    for item in rule_values:
        try:
            native_rules.append(_security_rule(item))
        except UnsupportedRule as exc:
            LOG.warning("Security group rule not applied: %s", exc)
    rules = (_SecurityRule * len(native_rules))(*native_rules)

    port_security = value.get("port_security_enabled", True)
    admin_up = value.get("admin_state_up", True)
    if type(port_security) is not bool or type(admin_up) is not bool:
        raise ValueError("port state flags must be booleans")
    role = value.get("role", "ACTIVE")
    if role not in ("ACTIVE", "STANDBY"):
        raise ValueError("invalid binding role")
    policy = _Policy(
        mac,
        fixed if len(fixed_values) else ctypes.POINTER(_IPAddress)(),
        len(fixed_values),
        pairs if len(pair_values) else ctypes.POINTER(_AllowedPair)(),
        len(pair_values),
        rules if len(rules) else ctypes.POINTER(_SecurityRule)(),
        len(rules), port_security,
        PORT_ACTIVE if role == "ACTIVE" else PORT_STANDBY, admin_up)
    return policy, (fixed, pairs, rules)


def _configure(lib):
    """Declare the stable C ABI, also allowing fake libraries in unit tests."""
    specs = {
        "networkcmp_fabric_client_open": (ctypes.c_int,
                                          [ctypes.POINTER(ctypes.c_void_p)]),
        "networkcmp_fabric_client_close": (None, [ctypes.c_void_p]),
        "networkcmp_fabric_client_info": (ctypes.POINTER(_Info),
                                          [ctypes.c_void_p]),
        "networkcmp_fabric_ensure_network": (ctypes.c_int,
            [ctypes.c_void_p, ctypes.c_uint64, ctypes.c_char_p,
             ctypes.c_int, ctypes.c_char_p, ctypes.c_uint16,
             ctypes.c_uint16, ctypes.c_int, ctypes.POINTER(ctypes.c_uint64)]),
        "networkcmp_fabric_delete_network": (ctypes.c_int,
            [ctypes.c_void_p, ctypes.c_uint64, ctypes.c_char_p,
             ctypes.c_uint64]),
        "networkcmp_fabric_bind_port": (ctypes.c_int,
            [ctypes.c_void_p, ctypes.c_uint64, ctypes.c_char_p,
             ctypes.c_char_p, ctypes.c_uint64, ctypes.POINTER(_Policy),
             ctypes.POINTER(ctypes.c_uint64)]),
        "networkcmp_fabric_unbind_port": (ctypes.c_int,
            [ctypes.c_void_p, ctypes.c_uint64, ctypes.c_char_p,
             ctypes.c_uint64]),
        "networkcmp_fabric_update_remote_group": (ctypes.c_int,
            [ctypes.c_void_p, ctypes.c_uint64, ctypes.c_char_p,
             ctypes.POINTER(_IPAddress), ctypes.c_size_t]),
        "networkcmp_fabric_get_port": (ctypes.c_int,
            [ctypes.c_void_p, ctypes.c_uint64, ctypes.c_char_p,
             ctypes.POINTER(_Port)]),
        "networkcmp_fabric_snapshot": (ctypes.c_int,
            [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_size_t,
             ctypes.POINTER(ctypes.POINTER(_Snapshot))]),
        "networkcmp_fabric_snapshot_free": (None,
            [ctypes.POINTER(_Snapshot)]),
        "networkcmp_fabric_watch": (ctypes.c_int,
            [ctypes.c_void_p, ctypes.c_uint64, ctypes.c_uint32,
             ctypes.c_size_t, ctypes.POINTER(_Event),
             ctypes.POINTER(ctypes.c_size_t), ctypes.POINTER(ctypes.c_uint64)]),
        "networkcmp_fabric_update_port_policy": (ctypes.c_int,
            [ctypes.c_void_p, ctypes.c_uint64, ctypes.c_char_p,
             ctypes.c_uint64, ctypes.POINTER(_Policy),
             ctypes.POINTER(ctypes.c_uint64)]),
    }
    for name, (restype, argtypes) in specs.items():
        function = getattr(lib, name)
        function.restype = restype
        function.argtypes = argtypes
    return lib


class _RequestIds:
    """Shared allocation for this process's Fabric clients, across reconnects."""

    def __init__(self):
        self._lock = threading.Lock()
        self._next = 1

    def claim(self, request_id=None):
        if request_id is not None:
            _uint(request_id, "request ID")
            if request_id == 0:
                raise ValueError("request ID must be nonzero")
        with self._lock:
            if request_id is None:
                if self._next > 0xFFFFFFFFFFFFFFFF:
                    raise OSError(errno.EOVERFLOW, "Fabric request IDs exhausted")
                request_id = self._next
            # An explicit ID may be a retry. Reserve its high watermark so
            # automatic allocation cannot later reuse it for another request.
            self._next = max(self._next, request_id + 1)
            return request_id


_request_ids = _RequestIds()


def _reset_request_ids_after_fork():
    global _request_ids
    # The child has a distinct kernel uniqueid and a fresh journal. Replace
    # the lock too: another parent thread could have held the inherited lock.
    _request_ids = _RequestIds()


os.register_at_fork(after_in_child=_reset_request_ids_after_fork)


class FabricClient:
    """Single-process request-ID and errno-safe wrapper around libnetworkcmp."""

    def __init__(self, library=None):
        if library is None:
            soname = ctypes.util.find_library("networkcmp") or \
                "libnetworkcmp.so.1"
            try:
                library = ctypes.CDLL(soname, use_errno=True)
            except OSError:
                if soname == "libnetworkcmp.so":
                    raise
                library = ctypes.CDLL("libnetworkcmp.so", use_errno=True)
        self._lib = _configure(library)
        self._client = ctypes.c_void_p()
        if self._lib.networkcmp_fabric_client_open(
                ctypes.byref(self._client)) != 0:
            self._raise_errno("open Fabric client")
        if not self._client:
            raise OSError(errno.EPROTO, "libnetworkcmp returned a null client")
        self._lock = threading.Lock()
        self._closed = False
        self._owner_pid = os.getpid()
        try:
            self.info = self._read_info()
        except Exception:
            self.close()
            raise

    def _raise_errno(self, operation):
        code = ctypes.get_errno() or errno.EIO
        raise OSError(code, f"{operation}: {code}")

    def _check_owner(self):
        # Check before acquiring any possibly inherited client lock.
        if os.getpid() != self._owner_pid:
            raise OSError(errno.ECHILD, "Fabric client cannot be used after fork")

    def new_request_id(self):
        """Allocate an ID shared across client instances; retain it for retries."""
        self._check_owner()
        with self._lock:
            if self._closed:
                raise OSError(errno.EBADF, "Fabric client is closed")
            return _request_ids.claim()

    def _request_id(self, request_id):
        if request_id is None:
            return self.new_request_id()
        self._check_owner()
        with self._lock:
            if self._closed:
                raise OSError(errno.EBADF, "Fabric client is closed")
            return _request_ids.claim(request_id)

    def _read_info(self):
        pointer = self._lib.networkcmp_fabric_client_info(self._client)
        if not pointer:
            self._raise_errno("read Fabric protocol info")
        value = pointer.contents
        feature_mask = (FABRIC_FEATURE_VLAN | FABRIC_FEATURE_FLAT |
                        FABRIC_FEATURE_LOCAL | FABRIC_FEATURE_MAC_SPOOF |
                        FABRIC_FEATURE_ARP_SPA | FABRIC_FEATURE_MIGRATION)
        if value.nphysnets > 16 or value.features & ~feature_mask:
            raise OSError(errno.EPROTO, "invalid Fabric physnet count")
        physnets = []
        for item in value.physnets[:value.nphysnets]:
            try:
                name = item.name.decode("ascii")
            except UnicodeDecodeError as exc:
                raise OSError(errno.EPROTO, "invalid Fabric physnet name") from exc
            if not name or (item.vlan_min == 0) != (item.vlan_max == 0):
                raise OSError(errno.EPROTO, "invalid Fabric physnet limits")
            if item.vlan_min and not 1 <= item.vlan_min <= item.vlan_max <= 4094:
                raise OSError(errno.EPROTO, "invalid Fabric VLAN range")
            physnets.append(Physnet(name, item.vlan_min, item.vlan_max))
        return ProtocolInfo(value.features, tuple(physnets))

    def ensure_network(self, net_id, network_type, physnet="", segmentation_id=0,
                       mtu=1500, isolation=ISOLATION_VNET, request_id=None):
        _uint(network_type, "network type", 3)
        _uint(segmentation_id, "segmentation ID", 65535)
        _uint(mtu, "MTU", 65535)
        _uint(isolation, "isolation", 2)
        net_id = _cstring(net_id, "network UUID", 36)
        physnet = b"" if network_type == NETWORK_LOCAL else _cstring(
            physnet, "physnet", 31)
        net_gen = ctypes.c_uint64()
        request_id = self._request_id(request_id)
        if self._lib.networkcmp_fabric_ensure_network(
                self._client, request_id, net_id, network_type, physnet,
                segmentation_id, mtu, isolation, ctypes.byref(net_gen)) == -1:
            self._raise_errno("EnsureNetwork")
        if net_gen.value == 0:
            raise OSError(errno.EPROTO, "EnsureNetwork returned zero generation")
        return net_gen.value

    def delete_network(self, net_id, net_gen, request_id=None):
        _uint(net_gen, "network generation")
        if self._lib.networkcmp_fabric_delete_network(
                self._client, self._request_id(request_id),
                _cstring(net_id, "network UUID", 36), net_gen) == -1:
            self._raise_errno("DeleteNetwork")

    def bind_port(self, port_id, net_id, binding_gen, policy, request_id=None):
        _uint(binding_gen, "binding generation")
        policy, keepalive = _policy_from_neutron(policy)
        port_gen = ctypes.c_uint64()
        if self._lib.networkcmp_fabric_bind_port(
                self._client, self._request_id(request_id),
                _cstring(port_id, "port UUID", 36),
                _cstring(net_id, "network UUID", 36), binding_gen,
                ctypes.byref(policy), ctypes.byref(port_gen)) == -1:
            self._raise_errno("BindPort")
        # Keep the arrays referenced by policy alive for the complete C call.
        del keepalive
        if port_gen.value == 0:
            raise OSError(errno.EPROTO, "BindPort returned zero generation")
        return port_gen.value

    def unbind_port(self, port_id, port_gen, request_id=None):
        _uint(port_gen, "port generation")
        if self._lib.networkcmp_fabric_unbind_port(
                self._client, self._request_id(request_id),
                _cstring(port_id, "port UUID", 36), port_gen) == -1:
            self._raise_errno("UnbindPort")

    def update_remote_group(self, group_id, prefixes, request_id=None):
        if not isinstance(prefixes, (list, tuple)) or len(prefixes) > 256:
            raise ValueError("invalid remote group prefix list")
        values = (_IPAddress * len(prefixes))(*[
            _ip_address(prefix) for prefix in prefixes])
        pointer = values if prefixes else ctypes.POINTER(_IPAddress)()
        if self._lib.networkcmp_fabric_update_remote_group(
                self._client, self._request_id(request_id),
                _cstring(group_id, "security group UUID", 36), pointer,
                len(prefixes)) == -1:
            self._raise_errno("UpdateRemoteGroup")

    def update_port_policy(self, port_id, port_gen, policy, request_id=None):
        _uint(port_gen, "port generation")
        native_policy, keepalive = _policy_from_neutron(policy)
        new_port_gen = ctypes.c_uint64()
        if self._lib.networkcmp_fabric_update_port_policy(
                self._client, self._request_id(request_id),
                _cstring(port_id, "port UUID", 36), port_gen,
                ctypes.byref(native_policy), ctypes.byref(new_port_gen)) == -1:
            self._raise_errno("UpdatePortPolicy")
        del keepalive
        if new_port_gen.value == 0:
            raise OSError(errno.EPROTO,
                          "UpdatePortPolicy returned zero generation")
        return new_port_gen.value

    def get_port(self, port_id, request_id=None):
        port = _Port()
        if self._lib.networkcmp_fabric_get_port(
                self._client, self._request_id(request_id),
                _cstring(port_id, "port UUID", 36), ctypes.byref(port)) == -1:
            self._raise_errno("GetPort")
        return PortState(port.state, port.plug_gen, port.binding_gen,
                         port.port_gen, port.error)

    def snapshot(self, *, max_networks=256, max_ports=1024):
        """Copy a complete native capture; never expose its owned pointers."""
        size_max = ctypes.c_size_t(-1).value
        _uint(max_networks, "Snapshot network limit", size_max)
        _uint(max_ports, "Snapshot port limit", size_max)
        with self._lock:
            if self._closed:
                raise OSError(errno.EBADF, "Fabric client is closed")
            if os.getpid() != self._owner_pid:
                raise OSError(errno.ECHILD,
                              "Fabric client cannot be used after fork")
            pointer = ctypes.POINTER(_Snapshot)()
            if self._lib.networkcmp_fabric_snapshot(
                    self._client, max_networks, max_ports,
                    ctypes.byref(pointer)) == -1:
                self._raise_errno("Snapshot Fabric")
            if not pointer:
                raise OSError(errno.EPROTO, "Fabric Snapshot is null")
            try:
                capture = pointer.contents
                if (not capture.snapshot_id or not capture.high_watermark or
                        capture.nnetworks > max_networks or
                        capture.nports > max_ports or
                        (capture.nnetworks and not capture.networks) or
                        (capture.nports and not capture.ports)):
                    raise OSError(errno.EPROTO, "Invalid Fabric Snapshot")
                networks = tuple(SnapshotNetwork(
                    item.net_id.decode("ascii"), item.net_gen, item.type,
                    item.physnet.decode("ascii"), item.segmentation_id,
                    item.mtu, item.isolation, item.error)
                    for item in capture.networks[:capture.nnetworks])
                ports = tuple(SnapshotPort(
                    item.port_id.decode("ascii"), item.net_id.decode("ascii"),
                    item.instance_uuid.decode("ascii"), item.state,
                    item.plug_gen, item.binding_gen, item.port_gen, item.error)
                    for item in capture.ports[:capture.nports])
                return FabricSnapshot(capture.snapshot_id,
                                      capture.high_watermark, networks, ports)
            except UnicodeDecodeError as exc:
                raise OSError(errno.EPROTO,
                              "Fabric Snapshot contains invalid text") from exc
            finally:
                self._lib.networkcmp_fabric_snapshot_free(pointer)

    def watch(self, after_sequence=0, *, timeout_ms=25000, max_events=64):
        """Return ordered Fabric events after a cursor and its high watermark."""
        _uint(after_sequence, "Fabric event cursor")
        _uint(timeout_ms, "Fabric watch timeout", 0xFFFFFFFF)
        if type(max_events) is not int or not 1 <= max_events <= 64:
            raise ValueError("max_events must be between 1 and 64")
        values = (_Event * max_events)()
        count = ctypes.c_size_t()
        watermark = ctypes.c_uint64()
        if self._lib.networkcmp_fabric_watch(
                self._client, after_sequence, timeout_ms, max_events,
                values, ctypes.byref(count), ctypes.byref(watermark)) == -1:
            self._raise_errno("Watch Fabric")
        if count.value > max_events:
            raise OSError(errno.EPROTO, "Fabric Watch returned too many events")
        events = []
        previous = after_sequence
        for item in values[:count.value]:
            if (item.sequence <= previous or item.sequence > watermark.value or
                    item.kind not in range(EVENT_PORT_PLUGGED,
                                           EVENT_PORT_BOUND + 1) or
                    item.error < 0 or item.error > 4095):
                raise OSError(errno.EPROTO, "Fabric Watch returned invalid event")
            previous = item.sequence
            try:
                port_id = item.port_id.decode("ascii")
                net_id = item.net_id.decode("ascii")
            except UnicodeDecodeError as exc:
                raise OSError(errno.EPROTO, "Fabric Watch returned invalid ID") from exc
            events.append(FabricEvent(
                item.sequence, item.actor_imageid, item.kind, port_id, net_id,
                item.plug_gen, item.binding_gen, item.port_gen, item.error))
        return tuple(events), watermark.value

    def close(self):
        with self._lock:
            if not self._closed:
                self._closed = True
                self._lib.networkcmp_fabric_client_close(self._client)
                self._client = ctypes.c_void_p()

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()


def _uint(value, field, maximum=0xFFFFFFFFFFFFFFFF):
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError(f"invalid {field}")
    return value
