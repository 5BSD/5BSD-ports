"""compare.py DIR: run all tests with /usr/local/bin/ocijail, where none may
fail, and with DIR/ocijail-old if it is there, and show the differences."""
import glob
import os
import re
import subprocess
import sys
import tempfile
import time

D = sys.argv[1]
TEMP = os.path.realpath(tempfile.gettempdir()) + "/tmp"


def sh(*args):
    return subprocess.run(args, capture_output=True, text=True, errors="replace")


def reap():
    # This is run with with_subreaper: a process which a test did not wait for
    # becomes our child, and its jail is dying until somebody waits for it
    end = time.monotonic() + 30
    while True:
        try:
            while os.waitpid(-1, os.WNOHANG)[0]:
                pass
        except ChildProcessError:
            pass
        left = [line for line in
                sh("jls", "-d", "-q", "dying", "jid", "name").stdout.splitlines()
                if line.startswith("true ") and " ocijail_test_" in line]
        if not left:
            return
        if time.monotonic() > end:
            sys.exit("\n".join(["dying jails:", *left, sh(
                "ps", "-axwwo", "pid,ppid,jid,stat,wchan,command").stdout]))
        time.sleep(0.05)


def clean():
    # The old binary may leave anything behind
    for jail in sh("jls", "name").stdout.split():
        sh("jail", "-r", jail)
    for line in reversed(sh("mount", "-p").stdout.splitlines()):
        path = line.split()[1]
        if path.startswith((TEMP, "/var/run/ocijail/")):
            sh("umount", "-f", path)
    left = [m for m in sh("mount", "-p").stdout.split()
            if m.startswith((TEMP, "/var/run/ocijail/"))]
    assert not left, left
    reap()
    sh("rm", "-rf", "/var/run/ocijail", *glob.glob(TEMP + "*"))


def run(name, binary):
    work = "/root/tests-" + name
    os.makedirs(work + "/ocijail")
    os.symlink(binary, work + "/ocijail/ocijail")
    subprocess.run(["tar", "-xf", D + "/tests.tar", "-C", work], check=True)
    result = {}
    for test in "create_test", "exec_test", "run_test", "rdom_test":
        log = work + "/" + test + ".log"
        with open(log, "w") as f:
            try:
                subprocess.run(
                    [D + "/with_subreaper", sys.executable, "test/" + test + ".py", "-v"],
                    cwd=work, stdin=subprocess.DEVNULL, stdout=f, stderr=f,
                    timeout=300)
            except subprocess.TimeoutExpired:
                # The old binary can lock itself up when a hook uses it
                result[test] = "timeout"
                clean()
        reap()
        with open(log, errors="replace") as f:
            out = f.read()
        for t in re.finditer(r"^(test_\w+) \(", out, re.M):
            result.setdefault(test + "." + t[1], "ok")
        for t in re.finditer(r"^(?:FAIL|ERROR): (\w+)", out, re.M):
            result[test + "." + t[1]] = "failed"
        ran = re.search(r"^Ran \d+ tests?.*", out, re.M)
        print(name, test, ran[0] if ran else "DID NOT END",
              "skipped:", re.findall(r"skipped '([^']*)'", out), flush=True)
        if not ran:
            result.setdefault(test, "failed")
        if name == "new" and any(v != "ok" for v in result.values()):
            print("\n".join(out.splitlines()[-150:]), flush=True)
    clean()
    return result


new = run("new", "/usr/local/bin/ocijail")
if os.path.exists(D + "/ocijail-old"):
    old = run("old", D + "/ocijail-old")
    for test in sorted(new.keys() | old.keys()):
        if old.get(test.partition(".")[0]) == "timeout" and test not in old:
            continue  # it did not get that far
        if old.get(test) != new.get(test):
            print("DIFFERENT", test, "old:", old.get(test), "new:", new.get(test))
bad = [t for t, result in new.items() if result != "ok"]
print("COMPARE new:", len(new), "wrong:", bad)
sys.exit(bool(bad) or len(new) < 100)
