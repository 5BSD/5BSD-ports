#!/usr/bin/env python3.12
"""Track stable upstream patch releases separately from prototype fork branches."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess

VERSION = re.compile(r'v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)')
SHA = re.compile(r'[0-9a-f]{40}')

def select_release(text, baseline):
    version = VERSION.fullmatch(baseline)
    if not version:
        raise ValueError('baseline must be a stable vMAJOR.MINOR.PATCH tag')
    major, minor, patch = map(int, version.groups())
    tags = {}
    for line in text.splitlines():
        fields = line.split()
        if len(fields) != 2 or not SHA.fullmatch(fields[0]):
            raise ValueError('malformed upstream ref row')
        digest, ref = fields
        if not ref.startswith('refs/tags/'):
            raise ValueError('unexpected non-tag ref')
        name = ref.removeprefix('refs/tags/')
        peeled = name.endswith('^{}')
        name = name.removesuffix('^{}')
        candidate = VERSION.fullmatch(name)
        if not candidate:
            continue
        numbers = tuple(map(int, candidate.groups()))
        if numbers[:2] != (major, minor):
            continue
        key = (numbers, peeled)
        if key in tags and tags[key] != digest:
            raise ValueError('ambiguous tag target')
        tags[key] = digest
    numbers = sorted({key[0] for key in tags})
    current = (major, minor, patch)
    if current not in numbers:
        raise ValueError('baseline tag absent from upstream series')
    for candidate in numbers:
        if (candidate, False) not in tags:
            raise ValueError('peeled ref without its tag')
    def commit(candidate):
        return tags.get((candidate, True), tags[(candidate, False)])
    latest = numbers[-1]
    return {'baseline_commit': commit(current), 'latest_tag': 'v' + '.'.join(map(str, latest)),
            'latest_commit': commit(latest),
            'status': 'UPDATE_AVAILABLE' if latest > current else 'UNCHANGED'}

def check(record, fetch_root=None):
    if fetch_root is not None:
        raise ValueError("fetch cache is disabled pending secure cache design")
    started = datetime.now(timezone.utc).isoformat()
    name, url, baseline = record['name'], record['url'], record['baseline']
    if not re.fullmatch(r'[a-z0-9-]+', name) or not re.fullmatch(r'https://github.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\.git', url):
        raise ValueError('invalid release source')
    version = VERSION.fullmatch(baseline)
    if not version:
        raise ValueError('invalid baseline version')
    pattern = 'refs/tags/v' + '.'.join(version.groups()[:2]) + '.*'
    query = subprocess.run(['git', 'ls-remote', '--tags', '--exit-code', url, pattern], check=True, capture_output=True, text=True, timeout=90)
    result = {**record, **select_release(query.stdout, baseline),
              'scope': 'stable patches in the baseline minor series only; no EOL/advisory assessment or automatic merge'}
    if record.get('pinned_baseline_commit') and result['baseline_commit'] != record['pinned_baseline_commit']:
        raise ValueError('baseline tag no longer matches reviewed commit')
    result.update(observation_started_at=started, observation_finished_at=datetime.now(timezone.utc).isoformat(),
                  baseline_identity='MATCHES_REVIEWED_COMMIT' if record.get('pinned_baseline_commit') else 'UNPINNED_DISCOVERY_ONLY')
    return result

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, default=Path(__file__).with_name('releases.json'))
    parser.add_argument('--fetch-root', type=Path)
    args = parser.parse_args()
    if args.fetch_root is not None:
        parser.error("fetch cache is disabled pending secure cache design")
    results = []
    for record in json.loads(args.manifest.read_text()):
        try:
            results.append(check(record, args.fetch_root))
        except (KeyError, ValueError, OSError, subprocess.SubprocessError) as error:
            results.append({**record, 'status': 'ERROR', 'error': str(error)})
    print(json.dumps(results, indent=2))
    return 2 if any(r['status'] == 'ERROR' for r in results) else int(any(r['status'] == 'UPDATE_AVAILABLE' for r in results))

if __name__ == '__main__':
    raise SystemExit(main())
