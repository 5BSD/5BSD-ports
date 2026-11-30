#!/usr/bin/env python3.12
"""Exercise malformed archives without contacting a guest."""
import io
from pathlib import Path
import tarfile
import tempfile
import unittest
from lab_evidence import read_evidence_archive, storage_workers

class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'evidence.tar'

    def archive(self, rows):
        with tarfile.open(self.path, 'w') as output:
            for name, kind, data in rows:
                member = tarfile.TarInfo(name)
                member.type = kind
                member.size = len(data) if kind == tarfile.REGTYPE else 0
                if kind in (tarfile.SYMTYPE, tarfile.LNKTYPE):
                    member.linkname = '/etc/passwd'
                output.addfile(member, io.BytesIO(data))

    def test_exact_binary_payload(self):
        self.archive([('report.json', tarfile.REGTYPE, b'{"x":1}\n'), ('run.log', tarfile.REGTYPE, b'\xff\x00\r\n')])
        self.assertEqual(read_evidence_archive(self.path, ('run.log', 'report.json')), {'report.json': b'{"x":1}\n', 'run.log': b'\xff\x00\r\n'})

    def test_missing(self):
        self.archive([('run.log', tarfile.REGTYPE, b'')])
        with self.assertRaises(ValueError):
            read_evidence_archive(self.path, ('run.log', 'report.json'))

    def test_unexpected_paths(self):
        for name in ('../run.log', '/run.log', 'nested/run.log', 'surprise'):
            with self.subTest(name=name):
                self.archive([(name, tarfile.REGTYPE, b'bad')])
                with self.assertRaises(ValueError):
                    read_evidence_archive(self.path, ('run.log',))

    def test_duplicate(self):
        self.archive([('run.log', tarfile.REGTYPE, b'first'), ('run.log', tarfile.REGTYPE, b'second')])
        with self.assertRaises(ValueError):
            read_evidence_archive(self.path, ('run.log',))

    def test_non_regular(self):
        for kind in (tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.DIRTYPE, tarfile.FIFOTYPE):
            with self.subTest(kind=kind):
                self.archive([('run.log', kind, b'')])
                with self.assertRaises(ValueError):
                    read_evidence_archive(self.path, ('run.log',))

    def test_truncated_payload(self):
        self.archive([('run.log', tarfile.REGTYPE, b'x' * 2048)])
        self.path.write_bytes(self.path.read_bytes()[:700])
        with self.assertRaises(tarfile.ReadError):
            read_evidence_archive(self.path, ('run.log',))

    def test_bad_requested_names(self):
        for names in ((), ('run.log', 'run.log'), ('../run.log',), ('/run.log',)):
            with self.subTest(names=names), self.assertRaises(ValueError):
                read_evidence_archive(self.path, names)

class PartialEvidenceTests(unittest.TestCase):
    setUp = EvidenceTests.setUp
    archive = EvidenceTests.archive

    def test_partial_missing_diagnostics(self):
        self.archive([('run.log', tarfile.REGTYPE, b'timeout output')])
        result = read_evidence_archive(self.path, ('run.log', 'report.json'), allow_missing=True)
        self.assertEqual(result, {'run.log': b'timeout output'})
        self.assertEqual(set(('run.log', 'report.json')) - set(result), {'report.json'})

    def test_partial_still_rejects_invalid_members(self):
        cases = [
            [('run.log', tarfile.REGTYPE, b'ok'), ('../escape', tarfile.REGTYPE, b'bad')],
            [('run.log', tarfile.REGTYPE, b'ok'), ('run.log', tarfile.REGTYPE, b'again')],
        ]
        cases += [[('run.log', kind, b'')] for kind in
                  (tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.DIRTYPE, tarfile.FIFOTYPE)]
        for rows in cases:
            with self.subTest(rows=rows):
                self.archive(rows)
                with self.assertRaises(ValueError):
                    read_evidence_archive(self.path, ('run.log', 'report.json'), allow_missing=True)

    def test_partial_still_rejects_truncated_payload(self):
        self.archive([('run.log', tarfile.REGTYPE, b'x' * 2048)])
        self.path.write_bytes(self.path.read_bytes()[:700])
        with self.assertRaises(tarfile.ReadError):
            read_evidence_archive(self.path, ('run.log', 'report.json'), allow_missing=True)


class StorageWorkerTests(unittest.TestCase):
    def test_workers_and_observers(self):
        processes = (
            "0 0 [kernel]\n"
            "1 0 /sbin/init\n"
            "20 1 /usr/local/bin/crio\n"
            "21 20 storage-untar / /proc/self/fd/4 (crio)\n"
            "22 20 /tmp/storage-applyLayer /storage\n"
            "23 20 storage-tar /storage\n"
            "24 1 grep storage-untar\n"
        )
        self.assertEqual([worker['pid'] for worker in storage_workers(processes)], [21, 22, 23])
        self.assertEqual(storage_workers("0 0 [kernel]\n1 0 /sbin/init\n"), [])

    def test_reject_incomplete_or_ambiguous_inventory(self):
        for processes in ("", "not ps output", "1 0 init\n1 0 storage-tar /storage\n"):
            with self.subTest(processes=processes):
                with self.assertRaises(ValueError):
                    storage_workers(processes)


if __name__ == '__main__':
    unittest.main()
