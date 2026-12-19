#!/usr/bin/env python3
"""Run an installed package's upstream unit tests against a list of
expected failures.

usage: run-unit-expected.py PACKAGE [EXPECTED_FILE]

Discovers PACKAGE.tests.unit from the installed site-packages, running from
that directory (some suites open their own files by relative path).  Every
failing or erroring test must be listed in EXPECTED_FILE (one test id per
line, '#' comments give the reason), and every listed test must still fail:
an unexpected failure or a stale entry fails the run."""
import importlib.util
import os
import sys
import unittest

package = sys.argv[1]
expected = set()
if len(sys.argv) > 2:
    with open(sys.argv[2]) as f:
        for line in f:
            line = line.split('#', 1)[0].strip()
            if line:
                expected.add(line)

spec = importlib.util.find_spec(package)
pkgdir = os.path.dirname(spec.origin)
top = os.path.dirname(pkgdir)
os.chdir(top)
suite = unittest.defaultTestLoader.discover(
    os.path.join(pkgdir, 'tests', 'unit'), top_level_dir=top)
result = unittest.TextTestRunner(stream=sys.stderr, verbosity=0).run(suite)
failed = {t.id() for t, _ in result.failures + result.errors}
unexpected = sorted(failed - expected)
stale = sorted(expected - failed)
print('%s: ran %d, failed %d (expected %d), skipped %d'
      % (package, result.testsRun, len(failed), len(expected), len(result.skipped)))
for t in unexpected:
    print('UNEXPECTED_FAILURE ' + t)
for t in stale:
    print('STALE_EXPECTED ' + t)
if unexpected or stale or result.testsRun == 0:
    sys.exit(1)
print('UNIT_EXPECTED_PASS ' + package)
