--- oslo_messaging/_drivers/amqpdriver.py.orig
+++ oslo_messaging/_drivers/amqpdriver.py
@@ -15,11 +15,13 @@
 import logging
 import os
 import queue
+import sys
 import threading
 import time
 import uuid
 
 import cachetools
+import psutil
 from oslo_concurrency import lockutils
 from oslo_utils import eventletutils
 from oslo_utils import timeutils
@@ -61,8 +63,14 @@
         self.hostname = hostname
         self.processname = processname
         # This is where the counter is kept
-        self.file_name = (
-            f'/dev/shm/{self.hostname}_{self.processname}_qmanager'  # noqa: S108
+        if sys.platform.startswith('linux'):
+            counter_dir = '/dev/shm'  # noqa: S108
+        else:
+            # Only Linux has /dev/shm. Keep the counter beside the external
+            # lock that protects it: get() cannot run without lock_path.
+            counter_dir = lockutils.CONF.oslo_concurrency.lock_path or ''
+        self.file_name = os.path.join(
+            counter_dir, f'{self.hostname}_{self.processname}_qmanager'
         )
 
     @staticmethod
@@ -101,9 +109,23 @@
         # process gets no process group of its own, see
         # https://github.com/containers/crun/issues/1642
         proc_id = pg or os.getpid()
+        if not sys.platform.startswith('linux'):
+            # Without the Linux procfs only the wall clock start time is
+            # available, and it moves when the clock is set. Count from the
+            # boot time, which moves with it.
+            created = psutil.Process(proc_id).create_time()
+            return pg, int(created - psutil.boot_time())
         with open(f'/proc/{proc_id}/stat') as f:
             start_time = int(f.read().split()[21])
         return pg, start_time
+
+    @staticmethod
+    def _same_start_time(first, second):
+        if sys.platform.startswith('linux'):
+            return first == second
+        # The boot time is known in whole seconds only, so the start time of
+        # one process can be off by one after the clock was set.
+        return abs(first - second) <= 1
 
     def get(self):
         lock_name = f'oslo_read_shm_{self.hostname}_{self.processname}'
@@ -129,7 +151,9 @@
                 start_time = cur_start_time
 
             # Increment the counter
-            if pg == cur_pg and start_time == cur_start_time:
+            if pg == cur_pg and self._same_start_time(
+                start_time, cur_start_time
+            ):
                 counter += 1
             else:
                 # The process group is changed, or start time since system boot
