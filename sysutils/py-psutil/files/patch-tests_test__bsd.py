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
@@ -227,58 +235,86 @@
     @retry_on_failure()
     def test_cpu_times(self):
         tested = []
+        p = psutil.Process(self.pid)
+        before = p.cpu_times()
         out = sh(f"procstat -r {self.pid}")
-        p = psutil.Process(self.pid)
+        after = p.cpu_times()
         for line in out.split('\n'):
             line = line.lower().strip()
             if 'user time' in line:
-                pstat_value = float('0.' + line.split()[-1].split('.')[-1])
-                psutil_value = p.cpu_times().user
-                assert pstat_value == psutil_value
-                tested.append(None)
+                field = 'user'
             elif 'system time' in line:
-                pstat_value = float('0.' + line.split()[-1].split('.')[-1])
-                psutil_value = p.cpu_times().system
-                assert pstat_value == psutil_value
-                tested.append(None)
-        if len(tested) != 2:
-            raise RuntimeError("couldn't find lines match in procstat out")
+                field = 'system'
+            else:
+                continue
+            hours, minutes, seconds = line.split()[-1].split(':')
+            pstat_value = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
+            # The process can accumulate CPU time between snapshots. Allow
+            # one microsecond for the procstat display's rounding.
+            assert getattr(before, field) - 0.000001 <= pstat_value
+            assert pstat_value <= getattr(after, field) + 0.000001
+            tested.append(field)
+        if sorted(tested) != ['system', 'user']:
+            raise RuntimeError("couldn't find user and system times in procstat output")
 
 
 @pytest.mark.skipif(not FREEBSD, reason="FREEBSD only")
 class FreeBSDSystemTestCase(PsutilTestCase):
     @staticmethod
     def parse_swapinfo():
-        # the last line is always the total
-        output = sh("swapinfo -k").splitlines()[-1]
-        parts = re.split(r'\s+', output)
-
-        if not parts:
-            raise ValueError(f"Can't parse swapinfo: {output}")
+        lines = sh("swapinfo -k").splitlines()
+        if not lines or not lines[0].split()[:2] == ['Device', '1K-blocks']:
+            raise ValueError(f"Can't parse swapinfo: {lines}")
+        # A machine without swap devices prints only the header.
+        if len(lines) == 1:
+            return 0, 0, 0
+        parts = lines[-1].split()
+        if len(parts) < 4:
+            raise ValueError(f"Can't parse swapinfo: {lines[-1]}")
 
         # the size is in 1k units, so multiply by 1024
         total, used, free = (int(p) * 1024 for p in parts[1:4])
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
 
@@ -299,7 +335,13 @@
 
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
@@ -475,11 +517,17 @@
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
