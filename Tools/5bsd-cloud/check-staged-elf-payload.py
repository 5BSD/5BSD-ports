#!/usr/bin/env python3.12
"""Recheck every binary/debug hash in passed ELF audits before guest assembly.
Does not establish audit coverage, metadata, runtime compatibility or verified boot.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def verify(root, audits):
    checked = {}
    records = {}
    for audit in audits:
        audit = audit.resolve(strict=True)
        if not audit.is_relative_to(root):
            raise ValueError('audit outside staged root')
        data = json.loads(audit.read_text())
        if data.get('status') != 'passed' or not data.get('pairs'):
            raise ValueError('nonempty passing ELF audit required')
        records[str(audit)] = {'sha256': digest(audit), 'pairs': len(data['pairs'])}
        for logical, pair in data['pairs'].items():
            for field in ('binary', 'debug'):
                path = Path(pair[field]).resolve(strict=True)
                if not path.is_relative_to(root):
                    raise ValueError('payload outside staged root: ' + logical)
                if str(path) not in checked:
                    checked[str(path)] = digest(path)
                if checked[str(path)] != pair[field + '_sha256']:
                    raise ValueError('payload hash mismatch: ' + logical + ' ' + field)
    return records, checked


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage', type=Path, required=True)
    parser.add_argument('--audit', type=Path, action='append', required=True)
    parser.add_argument('--work', type=Path, required=True)
    args = parser.parse_args()
    root, work = args.stage.resolve(), args.work.resolve()
    if not root.is_dir() or work.exists() or not all(p.is_relative_to('/usr/obj') for p in (root, work)):
        parser.error('existing stage and new work under /usr/obj required')
    os.umask(0o077)
    work.mkdir(mode=0o700)
    (work / 'checker.py').write_bytes(Path(__file__).read_bytes())
    result = {'result': 'RUNNING', 'scope': __doc__, 'stage': str(root),
              'checker_sha256': digest(Path(__file__))}
    try:
        records, checked = verify(root, args.audit)
        report = work / 'files-sha256.json'
        report.write_text(json.dumps(checked, indent=2) + '\n')
        result.update(result='PASS', audits=records, unique_files=len(checked),
                      files_report_sha256=digest(report))
    except Exception as error:
        result.update(result='FAIL', error=type(error).__name__ + ': ' + str(error))
    (work / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))
    return int(result['result'] != 'PASS')


if __name__ == '__main__':
    raise SystemExit(main())
