--- oslo_messaging/tests/drivers/test_amqpdriver.py.orig
+++ oslo_messaging/tests/drivers/test_amqpdriver.py
@@ -125,6 +125,7 @@
             '424242 0 0'
         )
         with (
+            mock.patch.object(amqpdriver.sys, 'platform', 'linux'),
             mock.patch.object(amqpdriver.os, 'getpgrp', return_value=7),
             mock.patch('builtins.open', mock.mock_open(read_data=stat)),
         ):
@@ -132,6 +133,53 @@
         self.assertEqual(7, pg)
         self.assertEqual(424242, start_time)
 
+    def _identity_without_procfs(self, created, booted):
+        with (
+            mock.patch.object(amqpdriver.sys, 'platform', 'freebsd16'),
+            mock.patch.object(amqpdriver.os, 'getpgrp', return_value=7),
+            mock.patch.object(amqpdriver, 'psutil') as psutil,
+        ):
+            psutil.Process.return_value.create_time.return_value = created
+            psutil.boot_time.return_value = booted
+            identity = amqpdriver.QManager._service_identity()
+        psutil.Process.assert_called_once_with(7)
+        return identity
+
+    def test_service_identity_without_procfs(self):
+        self.assertEqual(
+            (7, 500), self._identity_without_procfs(1500.25, 1000.0)
+        )
+
+    def test_clock_change_without_procfs_does_not_reset_counter(self):
+        # Both times come from the wall clock and the boot time is cut to whole
+        # seconds: booted at 1000.0, which a clock change makes 4000.9.
+        qm = self._make_qmanager()
+        before = self._identity_without_procfs(1500.95, 1000.0)
+        after = self._identity_without_procfs(4501.85, 4000.0)
+        restarted = self._identity_without_procfs(4510.0, 4000.0)
+        with mock.patch.object(amqpdriver.sys, 'platform', 'freebsd16'):
+            names = []
+            for identity in (before, after, restarted):
+                with mock.patch.object(
+                    qm, '_service_identity', return_value=identity
+                ):
+                    names.append(qm.get())
+        self.assertEqual(
+            ['host:conductor:1', 'host:conductor:2', 'host:conductor:1'],
+            names,
+        )
+
+    def test_counter_is_kept_beside_the_lock_without_dev_shm(self):
+        with mock.patch.object(amqpdriver.sys, 'platform', 'freebsd16'):
+            qm = amqpdriver.QManager(hostname='host', processname='conductor')
+        self.assertEqual(
+            os.path.join(
+                lockutils.CONF.oslo_concurrency.lock_path,
+                'host_conductor_qmanager',
+            ),
+            qm.file_name,
+        )
+
     def test_service_identity_falls_back_to_pid_when_pgrp_zero(self):
         # crun edge case (https://github.com/containers/crun/issues/1642):
         # os.getpgrp() returns 0 and /proc/0 does not exist, so the start_time
@@ -143,6 +191,7 @@
             '2 0 424242 0 0'
         )
         with (
+            mock.patch.object(amqpdriver.sys, 'platform', 'linux'),
             mock.patch.object(amqpdriver.os, 'getpgrp', return_value=0),
             mock.patch.object(amqpdriver.os, 'getpid', return_value=123),
             mock.patch('builtins.open', mock.mock_open(read_data=stat)),
