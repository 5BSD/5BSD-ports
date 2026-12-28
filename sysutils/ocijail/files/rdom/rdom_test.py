#! /usr/bin/env python

# These need root and a kernel with rdom(4), and an ocijail with HAVE_RDOM.

import concurrent.futures
import contextlib
import fcntl
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest

import run_test

cmd = run_test.cmd

def sysctl(name):
    out = subprocess.run(["sysctl", "-n", name], capture_output=True, text=True)
    return int(out.stdout or 0)

CPU_BANDWIDTH = 0x1
MEMORY = 0x4
CPU_NESTED = 0x8

def needs(bits):
    return unittest.skipUnless(
        sysctl("kern.rdom.features") & bits == bits,
        f"needs {bits:#x} in kern.rdom.features")

class test_rdom(run_test.test_run):
    @classmethod
    def setUpClass(cls):
        # Not to count what the tests before this left to be cleaned up
        cls.wait(lambda: not cls.dying())
        cls.domains = sysctl("kern.rdom.count")

    @classmethod
    def tearDownClass(cls):
        # The kernel lets go of a jail, and then of its domain, some time
        # after the last process is gone. In the end none may be left.
        cls.wait(lambda: sysctl("kern.rdom.count") == cls.domains)

    @classmethod
    def wait(cls, condition):
        end = time.monotonic() + 30
        while not condition():
            if time.monotonic() > end:
                ps = subprocess.run(
                    args=["ps", "-axwwo", "pid,ppid,jid,stat,command"],
                    capture_output=True, text=True)
                raise AssertionError(
                    f"{sysctl('kern.rdom.count')} domains, "
                    f"{getattr(cls, 'domains', 'not yet known')} before\n"
                    f"domains: {cls.sweep('--dry-run')}\n"
                    f"dying jails: {cls.dying()}\n"
                    f"processes: {ps.stdout}")
            time.sleep(0.01)

    @staticmethod
    def dying():
        "The jails of tests which the kernel has not let go of, with domain"
        out = subprocess.run(
            args=["jls", "-d", "-q", "dying", "jid", "rdom_id", "name"],
            check=True, capture_output=True, text=True).stdout
        jails = [line.split(" ", 3) for line in out.splitlines()]
        return [f"jid {jid} rdom_id {rdom_id} {name}"
                for dying, jid, rdom_id, name in jails
                if dying == "true" and name.startswith("ocijail_test_")]

    def tearDown(self):
        super().tearDown()
        # Whatever happened, no container leaves a domain behind
        self.assertNotIn(self.container_id, self.sweep("--dry-run"))

    def sleeper(self, **resources):
        c = self.config()
        c["process"]["args"] = ["sleep", "60"]
        c["linux"] = {"resources": resources}
        return c

    def resources(self, id=None):
        out = subprocess.run(
            args=[cmd, "resources", id or self.container_id],
            check=True, capture_output=True).stdout
        return json.loads(out)

    def limit(self, resources):
        return resources["cpu"]["quota_us"], resources["cpu"]["period_us"]

    @staticmethod
    def sweep(*args):
        out = subprocess.run(
            args=[cmd, "rdom", "sweep", *args],
            check=True, capture_output=True).stdout
        return {entry["key_path"].rpartition("/")[2]: entry["action"]
                for entry in json.loads(out)["entries"]}

    def kill(self, sig):
        subprocess.run([cmd, "kill", self.container_id, sig], check=True)

    def test_domain(self):
        self.create_with_config(self.sleeper())
        res = self.resources()
        self.assertEqual(res["source"], "live")
        self.assertEqual(self.limit(res), (-1, 0))
        self.assertEqual(res["memory"]["limit"], -1)
        self.assertEqual(res["memory"]["oomerr"], 0)
        out = subprocess.run(
            args=["jls", "-j", self.container_id, "rdom_id"],
            check=True, capture_output=True, text=True).stdout
        self.assertEqual(int(out), res["chain"][0]["id"])
        self.assertEqual(res["chain"][0]["members"], 1)

    @needs(CPU_BANDWIDTH)
    def test_cpu_quota(self):
        def usage(cpu):
            c = self.sleeper(cpu=cpu)
            c["process"]["args"] = ["sh", "-c", "while :; do :; done"]
            self.create_with_config(c)
            self.start()
            # Measure what the kernel gave to it between two points in time
            start = time.monotonic()
            before = self.resources()
            time.sleep(3)
            after = self.resources()
            elapsed = time.monotonic() - start
            self.kill("KILL")
            self.delete()
            return after, (after["cpu"]["usage_ns"] -
                           before["cpu"]["usage_ns"]) / 1e9 / elapsed

        res, share = usage({"quota": 10000, "period": 100000})
        self.assertEqual(self.limit(res), (10000, 100000))
        self.assertGreater(res["cpu"]["nr_throttled"], 0)
        self.assertLess(share, 0.2)
        # This one is large enough not to matter
        res, share = usage({"quota": 2**62, "period": 100000})
        self.assertEqual(res["cpu"]["nr_throttled"], 0)
        self.assertGreater(share, 0.2)

    @needs(CPU_BANDWIDTH)
    def test_cpu_limits(self):
        # The default period is the one of Linux
        self.create_with_config(self.sleeper(cpu={"quota": 50000}))
        self.assertEqual(self.limit(self.resources()), (50000, 100000))
        self.delete()
        for cpu in [
                {"quota": 999, "period": 100000},
                {"quota": 5000, "period": 999},
                {"quota": 5000, "period": 1000001},
                {"quota": 5000, "period": 2**63 - 1}]:
            ret, _, _ = self.run_with_config(
                self.sleeper(cpu=cpu), expected_ret=1)
            self.assertEqual(ret, 1)

    @needs(CPU_BANDWIDTH)
    def test_update(self):
        self.create_with_config(
            self.sleeper(cpu={"quota": 50000, "period": 100000}))
        id = self.resources()["chain"][0]["id"]
        def check(resources, returncode, limit):
            res = self.update(resources)
            self.assertEqual(res.returncode, returncode)
            res = self.resources()
            self.assertEqual(res["chain"][0]["id"], id)
            self.assertEqual(self.limit(res), limit)
        check({"cpu": {"quota": 20000}}, 0, (20000, 100000))
        self.start()
        check({"cpu": {"period": 200000}}, 0, (20000, 200000))
        check({"cpu": {"period": 1}}, 1, (20000, 200000))
        # This is found out after the quota was changed
        check({"cpu": {"quota": 30000, "cpus": str(os.cpu_count())}},
              1, (20000, 200000))
        check({}, 0, (20000, 200000))
        check({"cpu": {"quota": -1}}, 0, (-1, 0))
        check({"cpu": {"quota": 10000}}, 0, (10000, 200000))
        self.kill("KILL")

    @unittest.skipUnless(sysctl("kern.racct.enable"), "needs kern.racct.enable=1")
    def test_pids(self):
        # This is still up to rctl
        rules = lambda: run_test.rctl_rules(f"jail:{self.container_id}")
        limit = f"jail:{self.container_id}:maxproc:deny="
        self.create_with_config(self.sleeper(
            pids={"limit": 10}, cpu={"quota": 50000}))
        self.assertEqual(rules(), [limit + "10"])
        self.assertEqual(self.update({"pids": {"limit": 20}}).returncode, 0)
        self.assertEqual(rules(), [limit + "20"])
        self.assertEqual(self.limit(self.resources()), (50000, 100000))
        self.delete()
        self.assertEqual(rules(), [])

    def test_swap(self):
        # CRI-O always has both, and memory.swap is not more of a limit than
        # memory.limit
        for swap, refused in (64 << 20, "memory.limit"), (1 << 20, "memory.swap"):
            c = self.sleeper(memory={"limit": 64 << 20, "swap": swap})
            with tempfile.TemporaryDirectory() as bundle_dir:
                with open(os.path.join(bundle_dir, "config.json"), "w") as f:
                    json.dump(c, f)
                res = subprocess.run(
                    args=[
                        cmd, "--limit-policy=refuse", "--testing=validation",
                        "create", "--bundle", bundle_dir, "my_id"],
                    capture_output=True, text=True)
            if swap >= 64 << 20 and sysctl("kern.rdom.features") & MEMORY:
                self.assertEqual(res.returncode, 0)
            else:
                self.assertEqual(res.returncode, 1)
                self.assertIn(refused, res.stderr)

    @needs(MEMORY)
    @unittest.skipIf(sysctl("vm.nswapdev"), "needs a system without swap")
    def test_memory(self):
        c = self.sleeper(memory={"limit": 64 << 20})
        c["process"]["args"] = [
            sys.executable, "-c", "b = bytearray(256 << 20)"]
        pid = self.create_with_config(c)
        bundle = self.bundle()
        self.assertEqual(self.resources()["memory"]["limit"], 64 << 20)
        self.start()
        _, status = os.waitpid(pid, 0)
        self.assertNotEqual(status, 0)
        subprocess.run(args=[cmd, "state", self.container_id], check=True,
                       stdout=subprocess.DEVNULL)
        with open(os.path.join(bundle, "rdom-final.json")) as f:
            self.assertTrue(json.load(f)["memory_evidence"])
        self.assertTrue(os.path.exists(os.path.join(bundle, "oom")))

    @needs(MEMORY)
    @unittest.skipIf(sysctl("vm.nswapdev"), "needs a system without swap")
    def test_update_memory(self):
        c = self.sleeper(memory={"limit": 128 << 20})
        c["process"]["args"] = [
            sys.executable, "-c",
            "import time; b = bytearray(64 << 20); time.sleep(60)"]
        self.create_with_config(c)
        self.start()
        while self.resources()["memory"]["committed"] < 64 << 20:
            time.sleep(0.1)
        # Less than it has
        res = self.update({"memory": {"limit": 16 << 20}})
        self.assertEqual(res.returncode, 1)
        self.assertIn("are in use", res.stderr)
        self.assertEqual(self.resources()["memory"]["limit"], 128 << 20)
        res = self.update({"memory": {"limit": 256 << 20}})
        self.assertEqual(res.returncode, 0)
        self.assertEqual(self.resources()["memory"]["limit"], 256 << 20)
        self.kill("KILL")

    @needs(CPU_BANDWIDTH | CPU_NESTED)
    def test_child(self):
        # Like the pods of CRI-O
        self.create_with_config(
            self.sleeper(cpu={"quota": 80000, "period": 100000}))
        parent, self.container_id = self.container_id, self.container_id + "_1"
        try:
            c = self.sleeper(cpu={"quota": 20000, "period": 100000})
            c["annotations"] = {"org.freebsd.parentJail": parent}
            self.create_with_config(c)
            res = self.resources()
            self.assertEqual([self.limit(d) for d in res["chain"]],
                             [(20000, 100000), (80000, 100000)])
            self.assertEqual(self.sweep()[parent], "skipped")
            self.delete()
        finally:
            self.delete(False)
            self.container_id = parent
        self.assertEqual(self.limit(self.resources()), (80000, 100000))

    def test_long_name(self):
        # Longer than the name of a domain can be
        self.container_id += "x" * 80
        self.create_with_config(self.sleeper())
        self.assertEqual(self.resources()["source"], "live")
        self.assertNotIn("retired", self.sweep().values())
        self.delete()

    def lose_state(self):
        "Create a container and forget it"
        pid = self.create_with_config(self.sleeper(cpu={"quota": 50000}))
        subprocess.run(["jail", "-r", self.container_id], check=True)
        subprocess.run(
            ["rm", "-r", os.path.join("/var/run/ocijail", self.container_id)],
            check=True)
        os.waitpid(pid, 0)

    @needs(CPU_BANDWIDTH)
    def test_sweep(self):
        self.create_with_config(self.sleeper())
        self.assertEqual(self.sweep()[self.container_id], "skipped")
        self.delete()
        self.assertNotIn(self.container_id, self.sweep("--dry-run"))
        self.lose_state()
        self.assertEqual(
            self.sweep("--keep", self.container_id)[self.container_id], "kept")
        for _ in range(2):
            self.assertEqual(
                self.sweep("--dry-run")[self.container_id], "retired")
        self.assertEqual(self.sweep()[self.container_id], "retired")
        self.assertEqual(self.sweep().get(self.container_id), None)

    @needs(CPU_BANDWIDTH)
    def test_lost_state(self):
        # A new container doesn't inherit anything
        self.lose_state()
        self.create_with_config(self.sleeper())
        self.assertEqual(self.limit(self.resources()), (-1, 0))

    def test_other_root(self):
        # Each state database has its own domains
        self.create_with_config(self.sleeper())
        with tempfile.TemporaryDirectory() as root:
            out = subprocess.run(
                args=[cmd, "--root", root, "rdom", "sweep"],
                check=True, capture_output=True).stdout
            self.assertEqual(json.loads(out)["entries"], [])
        self.assertEqual(self.resources()["source"], "live")

    def in_root(self, root, *args):
        "Run a command, whose output is only of interest if it fails"
        with tempfile.TemporaryFile(mode="w+") as err:
            ret = subprocess.run(
                args=[cmd, "--root", root, *args], stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=err)
            err.seek(0)
            self.assertEqual(ret.returncode, 0, f"{args[0]}: {err.read()}")

    @contextlib.contextmanager
    def container_in_root(self, root, id):
        "Create a container which is gone afterwards, whatever happened"
        pid = self.create_in_root(root, id)
        try:
            yield pid
        finally:
            subprocess.run(["jail", "-r", id], stderr=subprocess.DEVNULL)
            os.waitpid(pid, 0)

    def create_in_root(self, root, id):
        with tempfile.TemporaryDirectory() as bundle_dir:
            with open(os.path.join(bundle_dir, "config.json"), "w") as f:
                json.dump(self.sleeper(), f)
            pid_file = os.path.join(bundle_dir, "pid")
            self.in_root(root, "create", "--pid-file", pid_file,
                         "--bundle", bundle_dir, id)
            with open(pid_file) as f:
                return int(f.read())

    def life_in_root(self, root, id):
        with self.container_in_root(root, id):
            out = subprocess.run(
                args=[cmd, "--root", root, "resources", id],
                check=True, capture_output=True).stdout
            self.assertEqual(json.loads(out)["source"], "live")
            self.in_root(root, "delete", id)

    def test_temporary_roots(self):
        # The domain of a state database goes with the last container
        for _ in range(50):
            with tempfile.TemporaryDirectory() as root:
                self.life_in_root(root, self.container_id)
        self.wait(lambda: sysctl("kern.rdom.count") == self.domains)

    def test_many_roots_and_few_domains(self):
        # No container at all can be created if there are too many domains
        name = "kern.rdom.max_per_uid"
        old = sysctl(name)
        ret = subprocess.run(
            args=["sysctl", f"{name}={self.domains + 6}"],
            capture_output=True, text=True)
        if ret.returncode != 0:
            self.skipTest(f"{name} can't be set here: {ret.stderr.strip()}")
        try:
            for i in range(20):
                with self.subTest(i=i), \
                     tempfile.TemporaryDirectory() as root:
                    self.life_in_root(root, self.container_id)
                self.wait(lambda: not self.dying())
        finally:
            subprocess.run(["sysctl", f"{name}={old}"], check=True)

    def test_lost_roots(self):
        # sweep also works if the state database is not there any more
        for _ in range(3):
            with tempfile.TemporaryDirectory() as root, \
                 self.container_in_root(root, self.container_id):
                pass
            self.assertGreaterEqual(
                sysctl("kern.rdom.count"), self.domains + 2)
            self.in_root(root, "rdom", "sweep")
            self.assertFalse(os.path.exists(root))
            self.wait(lambda: sysctl("kern.rdom.count") == self.domains)

    def test_concurrent_create_delete_of_domains(self):
        # The domain of a new container is not lost with that of the state
        # database when the last of the others is deleted
        with tempfile.TemporaryDirectory() as root, \
             concurrent.futures.ThreadPoolExecutor() as threads:
            def repeat(id):
                for _ in range(50):
                    self.life_in_root(root, id)
            for res in [
                    threads.submit(repeat, f"{self.container_id}_{i}")
                    for i in range(3)]:
                res.result()
        self.wait(lambda: sysctl("kern.rdom.count") == self.domains)

    def test_delete_while_creating(self):
        # The same, but certain to happen: we are the one who creates
        with tempfile.TemporaryDirectory() as root, \
             self.container_in_root(root, self.container_id):
            fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
            try:
                fcntl.flock(fd, fcntl.LOCK_SH)
                with subprocess.Popen(
                        args=[cmd, "--root", root, "delete",
                              self.container_id]) as proc:
                    self.wait_for_channel(proc, "lockf")
                    fcntl.flock(fd, fcntl.LOCK_UN)
                    self.assertEqual(proc.wait(), 0)
            finally:
                os.close(fd)
        self.wait(lambda: sysctl("kern.rdom.count") == self.domains)

    def test_interrupted_create(self):
        c = self.sleeper()
        c["hooks"] = {"createRuntime": [
            {"path": "/bin/sh", "args": ["sh", "-c", "kill -9 $PPID"]}]}
        with tempfile.TemporaryDirectory() as bundle_dir:
            with open(os.path.join(bundle_dir, "config.json"), "w") as f:
                json.dump(c, f)
            res = subprocess.run(
                args=[cmd, "create", "--bundle", bundle_dir, self.container_id],
                stdout=subprocess.DEVNULL)
            self.assertEqual(res.returncode, -signal.SIGKILL)
            self.assertEqual(self.sweep()[self.container_id], "skipped")
            self.delete()
            self.assertNotIn(self.container_id, self.sweep())

    def bundle(self):
        with open(os.path.join(
                "/var/run/ocijail", self.container_id, "state.json")) as f:
            return json.load(f)["bundle"]

    def test_stopped(self):
        for sig in None, "TERM":
            pid = self.create_with_config(self.sleeper())
            final = os.path.join(self.bundle(), "rdom-final.json")
            self.start()
            subprocess.run([cmd, "state", self.container_id], check=True,
                           stdout=subprocess.DEVNULL)
            self.assertFalse(os.path.exists(final))
            self.kill("0")
            if sig:
                self.kill(sig)
                self.kill("KILL")
            else:
                os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
            subprocess.run([cmd, "state", self.container_id], check=True,
                           stdout=subprocess.DEVNULL)
            with open(final) as f:
                res = json.load(f)
            self.assertEqual(res["source"], "live")
            self.assertFalse(res["memory_evidence"])
            if sig:
                self.assertEqual(res["stop_requested"]["signal"], signal.SIGTERM)
            else:
                self.assertIsNone(res["stop_requested"])
            self.delete()

    def test_features(self):
        out = subprocess.run([cmd, "features"], check=True, capture_output=True)
        res = json.loads(json.loads(out.stdout)["annotations"]
                         ["io.5bsd.resources.rdom"])
        self.assertEqual(res["version"], 1)
        self.assertEqual(res["kernel_features"], sysctl("kern.rdom.features"))
        self.assertEqual("cpu.quota" in res["enforce"],
                         bool(res["kernel_features"] & CPU_BANDWIDTH))

def load_tests(loader, standard_tests, pattern):
    # Not those which are inherited
    return unittest.TestSuite(
        test_rdom(name) for name in vars(test_rdom) if name.startswith("test_"))

if __name__ == "__main__":
    unittest.main()
