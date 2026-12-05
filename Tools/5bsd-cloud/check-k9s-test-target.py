#!/usr/bin/env python3.12
"""Validate the maintained bounded k9s Go test selection and source coverage."""
import argparse
from pathlib import Path
import re

REQUIRED_TARGETS = ('./internal/port', './internal/client', './internal/model1')


def parse_targets(makefile):
    matches = re.findall(r'^GO_TESTTARGET\s*=\s*(.*)$', makefile, re.MULTILINE)
    if len(matches) != 1:
        raise ValueError('k9s Makefile must declare exactly one literal GO_TESTTARGET')
    targets = tuple(matches[0].split())
    if targets != REQUIRED_TARGETS:
        raise ValueError('k9s GO_TESTTARGET differs from the reviewed bounded package set')
    if not re.search(r'^GO_TESTFLAGS\+=\s*-count=1\s*$', makefile, re.MULTILINE):
        raise ValueError('k9s test target must disable Go test-result caching with -count=1')
    return targets


def check_source(source, targets):
    for target in targets:
        package = Path(source)/target.removeprefix('./')
        if not list(package.glob('*_test.go')):
            raise ValueError('k9s test package has no upstream test files: '+target)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--makefile', type=Path, default=Path(__file__).parents[2]/'sysutils/k9s/Makefile')
    parser.add_argument('--source', type=Path, required=True, help='Patched k9s module source root')
    args = parser.parse_args()
    targets = parse_targets(args.makefile.read_text())
    check_source(args.source, targets)
    print('PASS: '+', '.join(targets))


if __name__ == '__main__':
    main()
