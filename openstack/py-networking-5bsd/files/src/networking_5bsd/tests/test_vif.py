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

import unittest
from unittest import mock

from os_vif import exception
from os_vif import objects
from os_vif.objects import base as osv_base
from os_vif.objects import instance_info

from networking_5bsd import vif as bsd


class BsdPluginTestCase(unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.networkcmp = mock.Mock()
        self.plugin = bsd.BsdPlugin(None, self.networkcmp)
        self.vif = bsd.VIFBsdTap(
            id="a8b3fb7d-7c9a-4c68-a593-dfb0f553d77f",
            address="fa:16:3e:00:00:01", vif_name="", plug_gen=0,
            plugin="bsd")
        self.instance = instance_info.InstanceInfo(
            uuid="c0a8018b-2a7c-4c40-8a32-2e9a3be9b3d3", name="guest",
            project_id="project")

    def test_describe(self):
        info = self.plugin.describe()
        self.assertEqual("bsd", info.plugin_name)
        self.assertEqual([bsd.VIFBsdTap.__name__],
                         [vif.vif_object_name for vif in info.vif_info])
        self.assertEqual("1.0", info.vif_info[0].min_version)
        self.assertEqual(bsd.VIFBsdTap.VERSION,
                         info.vif_info[0].max_version)

    def test_vif_is_a_registered_os_vif_object(self):
        # As nova sends it from the conductor to nova-compute.
        primitive = self.vif.obj_to_primitive()
        self.assertEqual("os_vif", primitive["versioned_object.namespace"])
        self.assertEqual(bsd.VIFBsdTap.__name__,
                         primitive["versioned_object.name"])
        copy = osv_base.VersionedObject.obj_from_primitive(primitive)
        self.assertIsInstance(copy, bsd.VIFBsdTap)
        self.assertEqual(self.vif.id, copy.id)
        self.assertEqual(0, copy.plug_gen)

    def test_plug_persists_broker_state(self):
        self.networkcmp.plug.return_value = ("tap0123456789a", 17)
        self.plugin.plug(self.vif, self.instance)
        self.assertEqual("tap0123456789a", self.vif.vif_name)
        self.assertEqual(17, self.vif.plug_gen)
        self.assertEqual(1, self.networkcmp.plug.call_count)

    def test_missing_library_does_not_stop_other_plugins(self):
        with mock.patch.object(bsd.ctypes, "CDLL",
                               side_effect=OSError("not found")):
            plugin = bsd.BsdPlugin(None)
        self.assertEqual("bsd", plugin.describe().plugin_name)
        with self.assertRaisesRegex(exception.PlugException, "not found"):
            plugin.plug(self.vif, self.instance)
        self.vif.vif_name = "tap0123456789a"
        self.vif.plug_gen = 17
        self.assertRaises(exception.UnplugException,
                          plugin.unplug, self.vif, self.instance)

    def test_plug_rejects_invalid_broker_device_names(self):
        for devname in ("tap", "tap/../x", "tap name", "tapé"):
            with self.subTest(devname=devname):
                self.networkcmp.plug.return_value = (devname, 17)
                self.assertRaises(exception.PlugException,
                                  self.plugin.plug, self.vif, self.instance)

    def test_retry_reuses_request_id(self):
        self.networkcmp.plug.return_value = ("tap0123456789a", 17)
        self.plugin.plug(self.vif, self.instance)
        first = self.networkcmp.plug.call_args.args[0]
        self.plugin.plug(self.vif, self.instance)
        second = self.networkcmp.plug.call_args.args[0]
        self.assertEqual(first, second)

    def test_unplug_uses_fenced_generation(self):
        self.vif.vif_name = "tap0123456789a"
        self.vif.plug_gen = 17
        self.plugin.unplug(self.vif, self.instance)
        self.assertEqual((mock.ANY, str(self.vif.id), 17),
                         self.networkcmp.unplug.call_args.args)

    def test_unplug_of_a_preserved_port_removes_the_device(self):
        self.vif.vif_name = "tap0123456789a"
        self.vif.plug_gen = 17
        self.vif.preserve_on_delete = True
        self.plugin.unplug(self.vif, self.instance)
        self.networkcmp.unplug.assert_called_once()

    def test_unplug_skips_preplug_object(self):
        self.plugin.unplug(self.vif, self.instance)
        self.networkcmp.unplug.assert_not_called()

    def test_unplug_rejects_incomplete_broker_state(self):
        self.vif.vif_name = "tap0123456789a"
        self.assertRaises(exception.UnplugException,
                          self.plugin.unplug, self.vif, self.instance)


if __name__ == "__main__":
    unittest.main()
