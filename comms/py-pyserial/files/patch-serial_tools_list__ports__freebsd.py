--- serial/tools/list_ports_freebsd.py.orig
+++ serial/tools/list_ports_freebsd.py
@@ -1,7 +1,7 @@
 #!/usr/bin/env python
 #
 # This is a module that gathers a list of serial ports including details on
-# GNU/Linux systems.
+# FreeBSD systems.
 #
 # This file is part of pySerial. https://github.com/pyserial/pyserial
 # (C) 2011-2015 Chris Liechti <cliechti@gmx.net>
@@ -12,58 +12,71 @@
 
 import glob
 import os
-
+import shlex
 import subprocess
 
 from serial.tools import list_ports_common
 
+
 class DevInfo(list_ports_common.ListPortInfo):
-    def __init__(self, line):
+    def __init__(self, line, device=None):
         self.props = {}
-        for n, i in enumerate(line.split()):
-            if n == 0:
-                self.description = i
-                continue
-            f = i.split('=', maxsplit=1)
-            if len(f) == 2:
-                self.props[f[0]] = f[1]
-            else:
-                self.props[f[0]] = True
-        self.device = "/dev/cua" + self.props["ttyname"]
-        if "vendor" in self.props:
-            self.vid = int(self.props["vendor"], 16)
-            self.manufacturer = self.vid
-        if "product" in self.props:
-            self.pid = int(self.props["product"], 16)
-        if "sernum" in self.props:
-            self.serial_number = self.props["sernum"]
-        if "ugen" in self.props:
-            self.location = self.props["ugen"]
-            self.subsystem = "usb"
+        try:
+            fields = shlex.split(line)
+        except ValueError:
+            fields = line.split()
+        description = fields[0] if fields else 'n/a'
+        for item in fields[1:]:
+            key, sep, value = item.partition('=')
+            self.props[key] = value if sep else True
+        if device is None:
+            device = '/dev/cua' + self.props['ttyname']
+        super(DevInfo, self).__init__(device)
+        self.description = description
+        if 'vendor' in self.props:
+            self.vid = int(self.props['vendor'], 16)
+        if 'product' in self.props:
+            self.pid = int(self.props['product'], 16)
+        if 'sernum' in self.props:
+            self.serial_number = self.props['sernum']
+        if 'ugen' in self.props:
+            self.location = self.props['ugen']
+            self.subsystem = 'usb'
             self.apply_usb_info()
         else:
-            self.subsystem = "uart"
+            self.subsystem = 'uart'
             self.hwid = self.description
 
     def usb_description(self):
-        return self.props["ugen"]
+        return self.props['ugen']
 
+
 def comports(include_links=False):
-    x = subprocess.run(["/usr/sbin/devinfo", "-rv"], capture_output=True)
+    devices = sorted(path for path in glob.glob('/dev/cua*')
+                     if not path.endswith(('.init', '.lock')))
     seen = set()
-    for line in x.stdout.decode('utf-8').split('\n'):
-        if "ttyname" in line:
-            d = DevInfo(line)
-            seen.add(d.device)
-            yield d
-    for fn in sorted(glob.glob("/dev/cua*[!.init][!.lock]")):
-        if fn not in seen:
-            d = DevInfo(fn[5:] + " ttyname=" + fn[8:])
-            seen.add(d.device)
-            yield d
-
-# - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - -
-# test
-if __name__ == '__main__':
-    for info in sorted(comports()):
-        print("{0}: {0.subsystem}".format(info))
+    try:
+        result = subprocess.run(['/usr/sbin/devinfo', '-rv'], capture_output=True)
+        lines = result.stdout.decode('utf-8', errors='replace').splitlines()
+    except OSError:
+        lines = []
+    for line in lines:
+        if 'ttyname=' not in line:
+            continue
+        info = DevInfo(line)
+        base = info.device
+        for path in devices:
+            suffix = path[len(base):] if path.startswith(base) else ''
+            if path != base and not (suffix.startswith('.') and suffix[1:].isdigit()):
+                continue
+            if path not in seen:
+                seen.add(path)
+                yield DevInfo(line, path)
+    for path in devices:
+        if path not in seen:
+            seen.add(path)
+            yield DevInfo(os.path.basename(path) + ' ttyname=' + path[8:], path)
+    if include_links:
+        for path in list_ports_common.list_links(devices):
+            if path not in seen:
+                yield list_ports_common.ListPortInfo(path)
