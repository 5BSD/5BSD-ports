#!/usr/bin/env python3.12
"""FoundationDB guest test helper: talks to libfdb_c directly through ctypes.

fdbtest.py [-C cluster-file] conflict            two transactions race on one key
fdbtest.py [-C cluster-file] counter             8 threads x 50 increments, none lost
fdbtest.py [-C cluster-file] write PREFIX SECONDS ACKFILE
                                  8 writers; ACKFILE gets a key only after its commit succeeded
fdbtest.py [-C cluster-file] verify ACKFILE      every key in ACKFILE has its value
"""
import ctypes as C
import hashlib
import os
import sys
import threading
import time

API = 730
NOT_COMMITTED = 1020
P, I, S = C.c_void_p, C.c_int, C.c_char_p
lib = C.CDLL("/usr/local/lib/libfdb_c.so")


def sig(name, res, *args):
    f = getattr(lib, "fdb_" + name)
    f.restype, f.argtypes = res, args
    return f


get_error = sig("get_error", S, I)
select = sig("select_api_version_impl", I, I, I)
setup = sig("setup_network", I)
run = sig("run_network", I)
stop = sig("stop_network", I)
create_db = sig("create_database", I, S, C.POINTER(P))
db_option = sig("database_set_option", I, P, I, S, I)
create_tr = sig("database_create_transaction", I, P, C.POINTER(P))
tr_destroy = sig("transaction_destroy", None, P)
tr_set = sig("transaction_set", None, P, S, I, S, I)
tr_get = sig("transaction_get", P, P, S, I, I)
tr_commit = sig("transaction_commit", P, P)
tr_on_error = sig("transaction_on_error", P, P, I)
f_block = sig("future_block_until_ready", I, P)
f_error = sig("future_get_error", I, P)
f_value = sig("future_get_value", I, P, C.POINTER(I), C.POINTER(P), C.POINTER(I))
f_destroy = sig("future_destroy", None, P)


class FDBError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(f"{code} {get_error(code).decode()}")


def check(code):
    if code:
        raise FDBError(code)


def finish(f, value=False):
    """Wait for a future, free it, return its value if one is wanted."""
    try:
        check(f_block(f))
        check(f_error(f))
        if not value:
            return None
        present, ptr, n = I(), P(), I()
        check(f_value(f, C.byref(present), C.byref(ptr), C.byref(n)))
        return C.string_at(ptr, n.value) if present.value else None
    finally:
        f_destroy(f)


class Tr:
    def __init__(self, db):
        self.p = P()
        check(create_tr(db, C.byref(self.p)))

    def __enter__(self):
        return self

    def __exit__(self, *a):
        tr_destroy(self.p)

    def get(self, k):
        return finish(tr_get(self.p, k, len(k), 0), True)

    def set(self, k, v):
        tr_set(self.p, k, len(k), v, len(v))

    def commit(self):
        finish(tr_commit(self.p))


def transact(db, fn):
    """The standard retry loop; returns only after a successful commit."""
    with Tr(db) as t:
        while True:
            try:
                r = fn(t)
                t.commit()
                return r
            except FDBError as e:
                finish(tr_on_error(t.p, e.code))  # raises if not retryable


def value_of(key):
    return hashlib.sha256(key).digest() * 16


def conflict(db):
    k = b"t/conflict"
    transact(db, lambda t: t.set(k, b"0"))
    with Tr(db) as a, Tr(db) as b:
        a.get(k), b.get(k)
        a.set(k, b"a"), b.set(k, b"b")
        a.commit()
        try:
            b.commit()
        except FDBError as e:
            assert e.code == NOT_COMMITTED, e
        else:
            raise AssertionError("both transactions committed")
    v = transact(db, lambda t: t.get(k))
    assert v == b"a", v
    print("second transaction refused, first one's value kept")


def in_threads(n, fn):
    errors = []

    def body(i):
        try:
            fn(i)
        except Exception as e:  # reported by the main thread
            errors.append(f"thread {i}: {e!r}")
    ts = [threading.Thread(target=body, args=(i,)) for i in range(n)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    return errors


def counter(db):
    k = b"t/counter"
    transact(db, lambda t: t.set(k, b"0"))

    def add(_):
        for _ in range(50):
            transact(db, lambda t: t.set(k, str(int(t.get(k)) + 1).encode()))
    errors = in_threads(8, add)
    assert not errors, errors
    v = transact(db, lambda t: t.get(k))
    print("counter", v)
    # A commit whose result is unknown is retried and may count twice, but
    # that needs a server failure, and there is none in this test.
    assert v == b"400", v


def write(db, prefix, seconds, ackfile):
    end = time.time() + float(seconds)
    lock = threading.Lock()
    acked = [0] * 8
    slowest = [0.0]
    with open(ackfile, "a") as ack:
        def loop(i):
            n = 0
            while time.time() < end:
                k = f"d/{prefix}/{i}/{n:08d}".encode()
                t0 = time.time()
                transact(db, lambda t: t.set(k, value_of(k)))
                with lock:
                    ack.write(k.decode() + "\n")
                    ack.flush()
                    slowest[0] = max(slowest[0], time.time() - t0)
                n += 1
                acked[i] = n
        errors = in_threads(8, loop)
        os.fsync(ack.fileno())
    print(f"acknowledged {sum(acked)}, longest wait {slowest[0]:.1f} s, errors {errors}")
    assert not errors and min(acked) > 0


def verify(db, ackfile):
    keys = [l.strip().encode() for l in open(ackfile) if l.strip()]
    assert keys, "nothing was acknowledged"
    bad = []
    for i in range(0, len(keys), 200):
        part = keys[i:i + 200]
        got = transact(db, lambda t: [t.get(k) for k in part])
        bad += [k for k, v in zip(part, got) if v != value_of(k)]
    print(f"checked {len(keys)}, lost or wrong {len(bad)}: {bad[:5]}")
    assert not bad


def main():
    a = sys.argv[1:]
    cluster = b"/usr/local/etc/foundationdb/fdb.cluster"
    if a[:1] == ["-C"]:
        cluster, a = a[1].encode(), a[2:]
    commands = {"conflict": conflict, "counter": counter, "write": write, "verify": verify}
    if not a or a[0] not in commands:
        sys.exit(__doc__)
    check(select(API, API))
    check(setup())
    net = threading.Thread(target=run)
    net.start()
    rc = 1
    try:
        db = P()
        check(create_db(cluster, C.byref(db)))
        # transaction_timeout (code 500): fail instead of waiting for ever.
        check(db_option(db, 500, (120000).to_bytes(8, "little"), 8))
        commands[a[0]](db, *a[1:])
        rc = 0
    except (AssertionError, FDBError) as e:
        print("FAILED:", e)
    finally:
        stop()
        net.join()
    sys.stdout.flush()
    os._exit(rc)


main()
