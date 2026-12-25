--- os_ken/lib/ovs/vsctl.py.orig
+++ os_ken/lib/ovs/vsctl.py
@@ -812,7 +812,7 @@
         column_schema = ovsrec_row._table.columns[column]
         datum = ovs.db.data.Datum.from_json(
             column_schema.type, value_json, self.symtab)
-        return datum.to_python(ovs.db.idl._uuid_to_row)
+        return datum.to_python(ovsrec_row._uuid_to_row)
 
     def set_column(self, ovsrec_row, column, value_json):
         column_schema = ovsrec_row._table.columns[column]
@@ -861,7 +861,7 @@
         else:
             values = getattr(ovsrec_row, column, None)
             default = ovs.db.data.Datum.default(column_schema.type)
-            default = default.to_python(ovs.db.idl._uuid_to_row).to_json()
+            default = default.to_python(ovsrec_row._uuid_to_row).to_json()
             if values == datum:
                 setattr(ovsrec_row, column, default)
 
@@ -2142,7 +2142,7 @@
         column, value_json = column_value
         column_schema = ovsrec_row._table.columns[column]
         value = ovs.db.data.Datum.from_json(
-            column_schema.type, value_json).to_python(ovs.db.idl._uuid_to_row)
+            column_schema.type, value_json).to_python(ovsrec_row._uuid_to_row)
         datum = getattr(ovsrec_row, column)
         if column_schema.type.is_map():
             for k, v in value.items():
@@ -2349,7 +2349,7 @@
         # assuming that default datum is empty.
         default_datum = ovs.db.data.Datum.default(column_schema.type)
         setattr(ovsrec_row, column,
-                default_datum.to_python(ovs.db.idl._uuid_to_row))
+                default_datum.to_python(ovsrec_row._uuid_to_row))
         ctx.invalidate_cache()
 
     def _cmd_clear(self, ctx, command):
--- os_ken/tests/unit/lib/test_vsctl.py.orig
+++ os_ken/tests/unit/lib/test_vsctl.py
@@ -0,0 +1,49 @@
+import unittest
+
+import ovs.db.idl
+from ovs.db import data
+
+from os_ken.lib.ovs import vsctl
+
+SCHEMA = {
+    'name': 'Open_vSwitch', 'version': '1.0.0', 'tables': {
+        'Bridge': {'columns': {
+            'name': {'type': 'string'},
+            'ports': {'type': {'key': {'type': 'uuid', 'refTable': 'Port'},
+                               'min': 0, 'max': 'unlimited'}}}},
+        'Port': {'columns': {'name': {'type': 'string'}}}}}
+
+
+class TestVSCtlRows(unittest.TestCase):
+    """UUIDs in a column become the rows that they refer to."""
+
+    def setUp(self):
+        helper = ovs.db.idl.SchemaHelper(None, SCHEMA)
+        helper.register_all()
+        # The connection is only opened by run(), which is never called.
+        idl = ovs.db.idl.Idl('tcp:127.0.0.1:1', helper)
+        self.addCleanup(idl.close)
+        self.port = self._row(idl, 'Port', '1' * 8 + '-0000' * 3 + '-' +
+                              '0' * 12)
+        self.bridge = self._row(idl, 'Bridge', '2' * 8 + '-0000' * 3 + '-' +
+                                '0' * 12)
+        self.context = object.__new__(vsctl.VSCtlContext)
+        self.context.symtab = None
+
+    @staticmethod
+    def _row(idl, name, uuid):
+        table = idl.tables[name]
+        uuid = ovs.ovsuuid.from_string(uuid)
+        row = ovs.db.idl.Row(idl, table, uuid, {
+            column: data.Datum.default(schema.type)
+            for column, schema in table.columns.items()})
+        table.rows[uuid] = row
+        return row
+
+    def test_pre_mod_column_resolves_references(self):
+        self.assertEqual([self.port], self.context._pre_mod_column(
+            self.bridge, 'ports', ['uuid', str(self.port.uuid)]))
+
+    def test_pre_mod_column_plain_value(self):
+        self.assertEqual('br0', self.context._pre_mod_column(
+            self.bridge, 'name', 'br0'))
