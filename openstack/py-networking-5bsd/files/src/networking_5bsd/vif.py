# Copyright (c) 2026 5BSD Foundation
#
#    Licensed under the Apache License, Version 2.0 (the "License"); you may
#    not use this file except in compliance with the License. You may obtain
#    a copy of the License at
#
#         http://www.apache.org/licenses/LICENSE-2.0
#
#    Unless required by applicable law or agreed to in writing, software
#    distributed under the License is distributed on an "AS IS" BASIS, WITHOUT
#    WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the
#    License for the specific language governing permissions and limitations
#    under the License.

"""os-vif object and plugin for ports on the network fabric of 5BSD."""

from __future__ import annotations

import ctypes
import errno
import os
import secrets
import threading
from collections import OrderedDict
from typing import Any

from os_vif import exception
from os_vif import objects
from os_vif import plugin
from os_vif.objects import host_info
from os_vif.objects import vif as osv_vif
from oslo_versionedobjects import base
from oslo_versionedobjects import fields


_ROLE_ORDINARY = 0
_REQUEST_CACHE_LIMIT = 65536


def _valid_tap_name(name: object) -> bool:
    return (isinstance(name, str) and 4 <= len(name) <= 15 and
            name.startswith("tap") and name.isascii() and
            all(char.isalnum() or char in "_.-" for char in name[3:]))


@base.VersionedObjectRegistry.register
class VIFBsdTap(osv_vif.VIFBase):
    """A tap device that the network fabric of 5BSD creates and owns."""

    # Version 1.0: Initial release
    VERSION = "1.0"

    fields = {
        #: Host device chosen by the fabric; empty before the plug.
        "vif_name": fields.StringField(),

        #: Generation of the plug, which an unplug must name.
        "plug_gen": fields.IntegerField(),
    }


class _Networkcmp:
    """Thin binding to libnetworkcmp's typed Fabric client."""

    def __init__(self) -> None:
        try:
            self._lib = ctypes.CDLL("libnetworkcmp.so.1", use_errno=True)
        except OSError:
            # The platform may use an unversioned shared-library soname.
            self._lib = ctypes.CDLL("libnetworkcmp.so", use_errno=True)
        self._lib.networkcmp_fabric_client_open.argtypes = [
            ctypes.POINTER(ctypes.c_void_p)]
        self._lib.networkcmp_fabric_client_open.restype = ctypes.c_int
        self._lib.networkcmp_fabric_client_close.argtypes = [ctypes.c_void_p]
        self._lib.networkcmp_fabric_client_close.restype = None
        self._lib.networkcmp_fabric_plug_port.argtypes = [
            ctypes.c_void_p, ctypes.c_uint64, ctypes.c_char_p,
            ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint8,
            ctypes.POINTER(ctypes.c_uint64), ctypes.c_char_p]
        self._lib.networkcmp_fabric_plug_port.restype = ctypes.c_int
        self._lib.networkcmp_fabric_unplug_port.argtypes = [
            ctypes.c_void_p, ctypes.c_uint64, ctypes.c_char_p,
            ctypes.c_uint64]
        self._lib.networkcmp_fabric_unplug_port.restype = ctypes.c_int

    @staticmethod
    def _raise_errno(operation: str) -> None:
        error = ctypes.get_errno() or errno.EIO
        raise OSError(error, f"{operation}: {os.strerror(error)}")

    def _open(self) -> ctypes.c_void_p:
        client = ctypes.c_void_p()
        if self._lib.networkcmp_fabric_client_open(
                ctypes.byref(client)) == -1:
            self._raise_errno("open network fabric")
        return client

    def plug(self, request_id: int, port_id: str, instance_uuid: str,
             mac: str) -> tuple[str, int]:
        client = self._open()
        try:
            generation = ctypes.c_uint64()
            devname = ctypes.create_string_buffer(16)
            if self._lib.networkcmp_fabric_plug_port(
                    client, request_id, port_id.encode(),
                    instance_uuid.encode(), mac.encode(), _ROLE_ORDINARY,
                    ctypes.byref(generation), devname) == -1:
                self._raise_errno("plug 5BSD tap")
            return devname.value.decode("ascii"), generation.value
        finally:
            self._lib.networkcmp_fabric_client_close(client)

    def unplug(self, request_id: int, port_id: str,
               plug_gen: int) -> None:
        client = self._open()
        try:
            if self._lib.networkcmp_fabric_unplug_port(
                    client, request_id, port_id.encode(), plug_gen) == -1:
                self._raise_errno("unplug 5BSD tap")
        finally:
            self._lib.networkcmp_fabric_client_close(client)


class BsdPlugin(plugin.PluginBase):
    """Plug broker-owned taps without running a privileged helper."""

    def __init__(self, config: Any,
                 networkcmp: _Networkcmp | None = None) -> None:
        super().__init__(config)
        # Resolve the library at startup, before the service may enter
        # capability mode. os_vif.initialize() loads every plugin and lets
        # exceptions through, so a base system without the Fabric client must
        # not raise here: it would stop nova-compute for all VIF types.
        self._unavailable = ""
        if networkcmp is None:
            try:
                networkcmp = _Networkcmp()
            except (AttributeError, OSError) as exc:
                self._unavailable = f"5BSD network fabric unavailable: {exc}"
        self._networkcmp = networkcmp
        self._ids: OrderedDict[tuple[Any, ...], int] = OrderedDict()
        self._ids_lock = threading.Lock()

    def _request_id(self, key: tuple[Any, ...]) -> int:
        with self._ids_lock:
            request_id = self._ids.get(key)
            if request_id is not None:
                self._ids.move_to_end(key)
                return request_id
            request_id = secrets.randbits(64) or 1
            self._ids[key] = request_id
            if len(self._ids) > _REQUEST_CACHE_LIMIT:
                self._ids.popitem(last=False)
            return request_id

    def describe(self) -> objects.HostPluginInfo:
        return host_info.HostPluginInfo(
            plugin_name="bsd",
            vif_info=[host_info.HostVIFInfo(
                vif_object_name=VIFBsdTap.__name__,
                min_version="1.0",
                max_version=VIFBsdTap.VERSION,
                supported_port_profiles=[])])

    def plug(self, vif: objects.VIFBase,
             instance_info: objects.InstanceInfo) -> None:
        if not isinstance(vif, VIFBsdTap):
            raise exception.PlugException(vif=str(vif),
                                          err="unsupported VIF object")
        if self._networkcmp is None:
            raise exception.PlugException(vif=str(vif), err=self._unavailable)
        key = ("plug", vif.id, instance_info.uuid, vif.address)
        try:
            devname, plug_gen = self._networkcmp.plug(
                self._request_id(key), str(vif.id), str(instance_info.uuid),
                str(vif.address))
            if not _valid_tap_name(devname) or plug_gen <= 0:
                raise OSError(errno.EPROTO, "invalid broker plug result")
            vif.vif_name = devname
            vif.plug_gen = plug_gen
        except OSError as exc:
            raise exception.PlugException(vif=str(vif), err=str(exc)) from exc

    def unplug(self, vif: objects.VIFBase,
               instance_info: objects.InstanceInfo) -> None:
        if not isinstance(vif, VIFBsdTap):
            raise exception.UnplugException(vif=str(vif),
                                            err="unsupported VIF object")
        # preserve_on_delete concerns the Neutron port, not its device here.
        if not vif.vif_name and vif.plug_gen == 0:
            # Never plugged by this host.
            return
        if (not vif.vif_name or type(vif.plug_gen) is not int or
                vif.plug_gen <= 0):
            raise exception.UnplugException(
                vif=str(vif), err="incomplete broker plug state")
        if self._networkcmp is None:
            raise exception.UnplugException(vif=str(vif),
                                            err=self._unavailable)
        key = ("unplug", vif.id, vif.plug_gen)
        try:
            self._networkcmp.unplug(
                self._request_id(key), str(vif.id), vif.plug_gen)
        except OSError as exc:
            if exc.errno not in (errno.ENOENT, errno.ESTALE):
                raise exception.UnplugException(vif=str(vif),
                                                err=str(exc)) from exc
        with self._ids_lock:
            for request_key in tuple(self._ids):
                if (request_key[0] == "plug" and
                        request_key[1] == vif.id and
                        request_key[2] == instance_info.uuid):
                    del self._ids[request_key]
