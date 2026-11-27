#!/usr/bin/env python3.12
"""Regression checks for stale CRI-O work reuse and changing port inputs."""
import contextlib
import importlib.util
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
spec = importlib.util.spec_from_file_location('builder', here / 'build-crio-package.py')
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)

class ProvenanceTests(unittest.TestCase):
    def test_changed_added_and_removed_patch_detected(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); (root / 'files').mkdir()
            (root / 'Makefile').write_text('PORTNAME=cri-o\n')
            p = root / 'files/patch-procfs'; p.write_text('before')
            before = builder.inputs(root)
            p.write_text('after'); self.assertNotEqual(before, builder.inputs(root))
            p.write_text('before'); self.assertEqual(before, builder.inputs(root))
            p.unlink(); self.assertNotEqual(before, builder.inputs(root))
            p.write_text('before'); (root / 'files/patch-new').write_text('new')
            self.assertNotEqual(before, builder.inputs(root))

    def test_existing_work_rejected_before_build(self):
        # /usr/obj itself is guaranteed to exist; guard must precede mkdir/make.
        argv = ['builder', '--ports', '/usr/obj', '--database', '/usr/obj',
                '--work', '/usr/obj', '--distdir', '/usr/obj', '--candidate-record', '/usr/obj/unused-record',
                '--candidate-record-sha256', '0' * 64]
        with patch.object(sys, 'argv', argv), patch.object(builder.subprocess, 'run') as run, patch.object(builder.subprocess, 'check_output') as output, contextlib.redirect_stderr(io.StringIO()) as errors:
            with self.assertRaises(SystemExit) as error: builder.main()
            self.assertEqual(error.exception.code, 2)
            self.assertIn("new work directory and private package database required", errors.getvalue())
            run.assert_not_called(); output.assert_not_called()

    def test_outside_object_root_rejected(self):
        argv = ['builder', '--ports', '/tmp', '--database', '/usr/obj',
                '--work', '/usr/obj/new-uncreated-test', '--distdir', '/usr/obj', '--candidate-record',
                '/usr/obj/unused-record', '--candidate-record-sha256', '0' * 64]
        with patch.object(sys, 'argv', argv), patch.object(builder.subprocess, 'run') as run, contextlib.redirect_stderr(io.StringIO()) as errors:
            with self.assertRaises(SystemExit) as error: builder.main()
            self.assertEqual(error.exception.code, 2)
            self.assertIn("all paths must be under /usr/obj", errors.getvalue())
            run.assert_not_called()

if __name__ == '__main__': unittest.main()
