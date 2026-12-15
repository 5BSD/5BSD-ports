--- tests/test_bsd.py.before
+++ tests/test_bsd.py
@@ -108,16 +108,24 @@
             free = int(free) * 1024
             return dev, total, used, free
 
+        checked = 0
         for part in psutil.disk_partitions(all=False):
+            # Anonymous 5BSD mounts have no path suitable for statvfs.
+            if not os.path.isabs(part.mountpoint):
+                continue
+            checked += 1
             usage = psutil.disk_usage(part.mountpoint)
             dev, total, used, free = df(part.mountpoint)
             assert part.device == dev
-            assert usage.total == total
+            # Pooled filesystems may report a changing total as space is
+            # consumed or released between these two snapshots.
+            assert abs(usage.total - total) <= 10 * 1024 * 1024
             # 10 MB tolerance
             if abs(usage.free - free) > 10 * 1024 * 1024:
                 return pytest.fail(f"psutil={usage.free}, df={free}")
             if abs(usage.used - used) > 10 * 1024 * 1024:
                 return pytest.fail(f"psutil={usage.used}, df={used}")
+        assert checked, "no addressable disk partitions were tested"
 
     @pytest.mark.skipif(
         not shutil.which("sysctl"), reason="sysctl cmd not available"
@@ -261,24 +269,44 @@
         return total, used, free
 
     def test_cpu_frequency_against_sysctl(self):
-        # Currently only cpu 0 is frequency is supported in FreeBSD
-        # All other cores use the same frequency.
         sensor = "dev.cpu.0.freq"
         try:
-            sysctl_result = int(sysctl(sensor))
-        except RuntimeError:
+            # Frequency can change between reads and CPUs need not match.
+            # Compare CPU 0 against bracketing kernel samples instead of
+            # comparing a system-wide average to one instantaneous sample.
+            for _ in range(5):
+                before = int(sysctl(sensor))
+                frequencies = psutil.cpu_freq(percpu=True)
+                after = int(sysctl(sensor))
+                if not frequencies:
+                    pytest.fail("kernel exposes CPU 0 frequency but psutil does not")
+                current = frequencies[0].current
+                if min(before, after) <= current <= max(before, after):
+                    break
+                if before == after:
+                    assert current == before
+            else:
+                return pytest.skip("CPU frequency changed during measurement")
+        except RuntimeError as err:
+            if "unknown oid" not in str(err):
+                raise
             return pytest.skip("frequencies not supported by kernel")
-        assert psutil.cpu_freq().current == sysctl_result
 
         sensor = "dev.cpu.0.freq_levels"
-        sysctl_result = sysctl(sensor)
+        try:
+            sysctl_result = sysctl(sensor)
+        except RuntimeError as err:
+            if "unknown oid" not in str(err):
+                raise
+            assert frequencies[0].min == frequencies[0].max == 0.0
+            return
         # sysctl returns a string of the format:
         # <freq_level_1>/<voltage_level_1> <freq_level_2>/<voltage_level_2>...
         # Ordered highest available to lowest available.
         max_freq = int(sysctl_result.split()[0].split("/")[0])
         min_freq = int(sysctl_result.split()[-1].split("/")[0])
-        assert psutil.cpu_freq().max == max_freq
-        assert psutil.cpu_freq().min == min_freq
+        assert frequencies[0].max == max_freq
+        assert frequencies[0].min == min_freq
 
     # --- virtual_memory(); tests against sysctl
 
@@ -299,7 +327,13 @@
 
     @retry_on_failure()
     def test_vmem_cached(self):
-        syst = sysctl("vm.stats.vm.v_cache_count") * PAGESIZE
+        try:
+            syst = sysctl("vm.stats.vm.v_cache_count") * PAGESIZE
+        except RuntimeError as err:
+            if "unknown oid" not in str(err):
+                raise
+            assert psutil.virtual_memory().cached == 0
+            return
         assert abs(psutil.virtual_memory().cached - syst) < TOLERANCE_SYS_MEM
 
     @retry_on_failure()
@@ -475,11 +509,17 @@
             )
 
             sensor = f"dev.cpu.{cpu}.coretemp.tjmax"
-            sysctl_result = int(float(sysctl(sensor)[:-1]))
-            assert (
-                psutil.sensors_temperatures()["coretemp"][cpu].high
-                == sysctl_result
-            )
+            try:
+                sysctl_result = int(float(sysctl(sensor)[:-1]))
+            except RuntimeError as err:
+                if "unknown oid" not in str(err):
+                    raise
+                assert psutil.sensors_temperatures()["coretemp"][cpu].high is None
+            else:
+                assert (
+                    psutil.sensors_temperatures()["coretemp"][cpu].high
+                    == sysctl_result
+                )
 
 
 # =====================================================================
