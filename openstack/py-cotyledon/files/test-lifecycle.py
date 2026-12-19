#!/usr/bin/env python3
"""Exercise a cotyledon manager and its workers in an isolated session.

Workers report start, reload and terminate on an inherited pipe (each
report is one write smaller than PIPE_BUF, so reports never interleave).
The test waits with kqueue on that pipe and on the manager's exit, so it
never sleeps or guesses a deadline: a manager that dies early ends the wait
with a failure, and the run deadline of the caller bounds a hang."""
import os
import select
import signal
import subprocess
import sys


def manager(fd):
    import cotyledon

    def record(event):
        os.write(fd, f"{event} {os.getpid()}\n".encode())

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


class Events:
    def __init__(self, fd, pid):
        self.fd = fd
        self.pid = pid
        self.entries = []
        self.buffer = b""
        self.exited = False
        self.kq = select.kqueue()
        self.kq.control([
            select.kevent(fd, select.KQ_FILTER_READ, select.KQ_EV_ADD),
            select.kevent(pid, select.KQ_FILTER_PROC, select.KQ_EV_ADD,
                          select.KQ_NOTE_EXIT),
        ], 0, None)

    def _read(self):
        data = os.read(self.fd, 4096)
        self.buffer += data
        *lines, self.buffer = self.buffer.split(b"\n")
        self.entries += [line.decode().split() for line in lines]
        return data

    def wait_for(self, predicate):
        while not predicate(self.entries):
            if self.exited:
                raise RuntimeError(f"manager exited early: {self.entries}")
            for event in self.kq.control(None, 2, None):
                if event.filter == select.KQ_FILTER_READ:
                    self._read()
                else:
                    self.exited = True
        return self.entries

    def wait_exit(self):
        while not self.exited:
            for event in self.kq.control(None, 2, None):
                if event.filter == select.KQ_FILTER_READ:
                    self._read()
                else:
                    self.exited = True
        # Workers have been reaped by the manager: drain what they wrote.
        os.set_blocking(self.fd, False)
        try:
            while self._read():
                pass
        except BlockingIOError:
            pass


def main():
    r, w = os.pipe()
    # The manager is a session/group leader.  Keep its PID reserved until
    # cleanup is complete, even if it exits early, so killpg cannot address
    # a subsequently recycled process group.
    process = subprocess.Popen(
        [sys.executable, __file__, "manager", str(w)],
        start_new_session=True, pass_fds=[w],
    )
    os.close(w)

    def status():
        return os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)

    events = Events(r, process.pid)
    try:
        entries = events.wait_for(lambda e: sum(x[0] == "start" for x in e) == 2)
        original = {int(x[1]) for x in entries if x[0] == "start"}
        assert len(original) == 2
        os.kill(process.pid, signal.SIGHUP)
        events.wait_for(lambda e: {int(x[1]) for x in e if x[0] == "reload"} == original)
        os.kill(next(iter(original)), signal.SIGTERM)
        entries = events.wait_for(lambda e: len({int(x[1]) for x in e if x[0] == "start"}) == 3)
        replacement = {int(x[1]) for x in entries if x[0] == "start"} - original
        assert len(replacement) == 1
        os.kill(process.pid, signal.SIGTERM)
        events.wait_exit()
        st = status()
        assert st is not None and st.si_code == os.CLD_EXITED and st.si_status == 0, st
        terminated = {int(x[1]) for x in events.entries if x[0] == "terminate"}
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
        process.wait()


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "manager":
        manager(int(sys.argv[2]))
    else:
        main()
