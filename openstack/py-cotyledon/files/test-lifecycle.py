#!/usr/bin/env python3
"""Exercise a staged cotyledon manager and its workers in an isolated session."""
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time


def manager(event_path):
    import cotyledon

    def record(event):
        with open(event_path, "a", encoding="utf-8") as stream:
            stream.write(f"{event} {os.getpid()}\n")

    class Worker(cotyledon.Service):
        def run(self):
            record("start")

        def reload(self):
            record("reload")

        def terminate(self):
            record("terminate")

    service_manager = cotyledon.ServiceManager(graceful_shutdown_timeout=3)
    service_manager.add(Worker, workers=2)
    service_manager.run()


def main():
    with tempfile.TemporaryDirectory(prefix="cotyledon-lifecycle-") as directory:
        events = Path(directory) / "events"
        # The manager is a session/group leader. Keep its PID reserved until
        # cleanup is complete, even if it exits early, so killpg cannot address
        # a subsequently recycled process group.
        process = subprocess.Popen(
            [sys.executable, __file__, "manager", str(events)],
            start_new_session=True,
        )

        def exited():
            return os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)

        def read_events():
            if not events.exists():
                return []
            return [line.split() for line in events.read_text().splitlines()]

        def wait_for(predicate):
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                entries = read_events()
                if predicate(entries):
                    return entries
                if exited() is not None:
                    raise RuntimeError(f"manager exited early: {entries}")
                time.sleep(0.05)
            raise TimeoutError(f"lifecycle event timed out: {read_events()}")

        try:
            entries = wait_for(lambda e: sum(x[0] == "start" for x in e) == 2)
            original = {int(x[1]) for x in entries if x[0] == "start"}
            assert len(original) == 2
            os.kill(process.pid, signal.SIGHUP)
            wait_for(lambda e: {int(x[1]) for x in e if x[0] == "reload"} == original)
            os.kill(next(iter(original)), signal.SIGTERM)
            entries = wait_for(lambda e: len({int(x[1]) for x in e if x[0] == "start"}) == 3)
            replacement = {int(x[1]) for x in entries if x[0] == "start"} - original
            assert len(replacement) == 1
            os.kill(process.pid, signal.SIGTERM)
            deadline = time.monotonic() + 15
            while exited() is None and time.monotonic() < deadline:
                time.sleep(0.05)
            status = exited()
            if status is None:
                raise TimeoutError("manager did not exit")
            assert status.si_code == os.CLD_EXITED and status.si_status == 0, status
            terminated = {int(x[1]) for x in read_events() if x[0] == "terminate"}
            assert terminated == original | replacement, terminated
            for pid in original | replacement:
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    continue
                raise RuntimeError(f"worker {pid} remains after manager exit")
            print("PASS: startup, reload, worker restart and graceful shutdown")
        finally:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait(timeout=5)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "manager":
        manager(sys.argv[2])
    else:
        main()
