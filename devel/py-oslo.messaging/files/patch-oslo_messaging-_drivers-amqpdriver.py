--- oslo_messaging/_drivers/amqpdriver.py.orig
+++ oslo_messaging/_drivers/amqpdriver.py
@@ -15,11 +15,14 @@
 import logging
 import os
 import queue
+import sys
+import tempfile
 import threading
 import time
 import uuid
 
 import cachetools
+import psutil
 from oslo_concurrency import lockutils
 from oslo_utils import eventletutils
 from oslo_utils import timeutils
@@ -60,9 +63,17 @@
         self.hostname = hostname
         self.processname = processname
         # This is where the counter is kept
-        self.file_name = '/dev/shm/{}_{}_qmanager'.format(  # nosec
+        # /dev/shm is a Linux tmpfs; on FreeBSD it is absent or a read-only
+        # devfs directory.  Keep the counter beside the external lock that
+        # serializes access to it (lock_path is required for that lock).
+        if sys.platform.startswith('linux'):
+            shm_dir = '/dev/shm'  # nosec
+        else:
+            shm_dir = (lockutils.CONF.oslo_concurrency.lock_path or
+                       tempfile.gettempdir())
+        self.file_name = os.path.join(shm_dir, '{}_{}_qmanager'.format(
             self.hostname,
-            self.processname)
+            self.processname))
         # We use the process group to restart the counter on service restart
         self.pg = os.getpgrp()
 
@@ -76,8 +87,15 @@
         # container runtime (default for podman), see issue for more details:
         # https://github.com/containers/crun/issues/1642
         proc_id = self.pg or os.getpid()
-        with open(f'/proc/{proc_id}/stat') as f:
-            self.start_time = int(f.read().split()[21])
+        if sys.platform.startswith('linux'):
+            with open(f'/proc/{proc_id}/stat') as f:
+                self.start_time = int(f.read().split()[21])
+        else:
+            # No Linux procfs (FreeBSD): psutil reads the start time from
+            # the kern.proc sysctl.  The value is only compared with itself,
+            # so its unit (microseconds here, jiffies above) does not matter.
+            self.start_time = int(
+                psutil.Process(proc_id).create_time() * 1000000)
 
     def get(self):
         lock_name = 'oslo_read_shm_{}_{}'.format(
