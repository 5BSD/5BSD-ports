#!/usr/bin/env python3.12
"""Audit support-port pins and patch overlap without fetching or modifying sources."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

PROJECTS = {'cri-tools': ('cri-tools', 'sysutils/cri-tools'),
            'conmon': ('conmon', 'sysutils/conmon'), 'etcd36': ('etcd', 'devel/etcd36')}

def require(condition, message):
    if not condition: raise ValueError(message)

def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()

def literal(text, variable, default=None):
    rows = re.findall(r'^'+re.escape(variable)+r'\s*([?:+!]?=)\s*([^\n]*)$', text, re.M)
    if not rows and default is not None: return default
    require(len(rows) == 1 and rows[0][0] == '=', 'unsupported or ambiguous Makefile assignment: '+variable)
    value = rows[0][1].split('#', 1)[0].strip()
    require(re.fullmatch(r'[A-Za-z0-9_.-]+', value), 'nonliteral Makefile value: '+variable)
    return value

def one(records, name):
    found = [r for r in records if r.get('name') == name]
    require(len(found) == 1, 'missing/duplicate tracking entry: '+name)
    return found[0]

def snapshot(port):
    paths = [p for p in port.iterdir() if p.is_file()]
    paths += [p for p in (port/'files').rglob('*') if p.is_file()]
    return {str(p.relative_to(port)): sha(p) for p in sorted(paths)}

def patch_inventory(port):
    result = []
    for patch in sorted((port/'files').glob('patch-*')):
        paths = set(); unknown = []
        for line in patch.read_text().splitlines():
            if not line.startswith(('+++ ', '--- ')): continue
            token = line[4:].split('\t', 1)[0]
            # Ports patches use a tab timestamp or a bare path. Refuse ambiguous
            # whitespace rather than inventing a filename and hiding overlap.
            if token == '/dev/null': continue
            if re.search(r'\s', token): unknown.append(line); continue
            token = token.removeprefix('a/').removeprefix('b/')
            if line.startswith('--- '): token = token.removesuffix('.orig')
            if token.startswith('/') or '..' in token.split('/'):
                unknown.append(line); continue
            paths.add(token)
        result.append({'file': str(patch.relative_to(port)), 'sha256': sha(patch), 'paths': sorted(paths),
                       'unparsed_headers': unknown, 'parsed': bool(paths) and not unknown})
    return result

def audit(name, ports, branches, releases, observations=None, cache=None):
    release_name, port_name = PROJECTS[name]
    branch, release = one(branches, name), one(releases, release_name)
    require(branch['port'] == port_name and port_name in release['ports'], 'tracked port mapping mismatch')
    require(branch['url'] == release['url'], 'branch/release source mismatch')
    require(re.fullmatch(r'https://github.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\.git', branch['url']), 'unexpected source URL')
    require(re.fullmatch(r'[0-9a-f]{40}', branch['commit']), 'invalid baseline commit')
    require(branch['commit'] == release['pinned_baseline_commit'], 'branch pin differs from reviewed release baseline')
    port = ports/port_name; before = snapshot(port)
    text = (port/'Makefile').read_text()
    version = literal(text, 'DISTVERSION'); prefix = literal(text, 'DISTVERSIONPREFIX', '')
    account = literal(text, 'GH_ACCOUNT'); project = literal(text, 'GH_PROJECT', literal(text, 'PORTNAME'))
    source = literal(text, 'GH_TAGNAME', prefix+version)
    require(branch['url'] == 'https://github.com/'+account+'/'+project+'.git', 'port source repository mismatch')
    require(release['baseline'] == 'v'+version, 'port version differs from reviewed release tag')
    require(source == branch['commit'] or source == release['baseline'], 'port source pin/tag differs from reviewed metadata')
    require('distinfo' in before, 'checksum-pinned distinfo required')
    patches = patch_inventory(port)
    row = {'name': name, 'port': port_name, 'baseline_commit': branch['commit'], 'release_tag': release['baseline'],
           'port_source': source, 'portrevision': literal(text, 'PORTREVISION', '0'), 'port_inputs_sha256': before,
           'patches': patches, 'unparsed_patch_files': [p['file'] for p in patches if not p['parsed']],
           'pin_consistency': 'CONSISTENT', 'compatibility': 'NOT_TESTED', 'patch_application': 'NOT_TESTED'}
    if observations is not None:
        observation = one(observations, name)
        require(observation['status'] in ('UNCHANGED', 'UPDATE_AVAILABLE'), 'upstream observation failed')
        for key in ('url', 'ref', 'commit'):
            require(observation[key] == branch[key], 'observation metadata differs from current tracking: '+key)
        target = observation['observed']; require(re.fullmatch(r'[0-9a-f]{40}', target), 'invalid observed commit')
        repo = cache/(name+'.git')
        def git(*args):
            return subprocess.check_output(['git', '--no-replace-objects', '--git-dir='+str(repo), *args])
        require(git('rev-parse', '--is-bare-repository').strip() == b'true', 'bare cache required')
        for commit in (branch['commit'], target):
            require(git('rev-parse', '--verify', commit+'^{commit}').decode().strip() == commit, 'missing/noncommit cached object')
        changed = {p.decode() for p in git('diff', '--no-ext-diff', '--no-textconv', '--no-renames', '--name-only', '-z', branch['commit'], target).split(b'\0') if p}
        local = {path for patch in patches for path in patch['paths']}
        row['comparison'] = {'observed_commit': target, 'changed_paths': sorted(changed),
                             'local_patch_overlap': sorted(changed & local), 'ancestry': 'NOT_ASSESSED',
                             'shallow_repository': git('rev-parse', '--is-shallow-repository').strip() == b'true',
                             'reviewed_head_matches_target': branch.get('reviewed_head') == target,
                             'limitation': 'snapshot path overlap only; non-overlap is not compatibility or patch-obsolescence proof'}
    require(snapshot(port) == before, 'port inputs changed during audit')
    return row

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ports', type=Path, required=True)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--branch-report', type=Path)
    parser.add_argument('--cache', type=Path)
    args = parser.parse_args(); ports = args.ports.resolve(); work = args.work.resolve()
    require(not work.exists() and ports.is_relative_to('/usr/obj') and work.is_relative_to('/usr/obj'), 'ports and fresh work must be under /usr/obj')
    require(bool(args.branch_report) == bool(args.cache), 'branch report and cache must be supplied together')
    for path in (args.branch_report, args.cache):
        if path: require(path.resolve().is_relative_to('/usr/obj'), 'comparison inputs must be under /usr/obj')
    work.mkdir(mode=0o700)
    directory = ports/'Tools/5bsd-cloud'
    manifests = [directory/'upstreams.json', directory/'releases.json']
    report = {'scope': 'support-port pin consistency and optional snapshot path overlap; no fetch, merge, build or runtime qualification',
              'result': 'RUNNING', 'inputs_sha256': {str(p): sha(p) for p in manifests}, 'ports': []}
    if args.branch_report: report['inputs_sha256'][str(args.branch_report)] = sha(args.branch_report)
    report['tool_sha256'] = sha(Path(__file__))
    try:
        branches, releases = [json.loads(p.read_text()) for p in manifests]
        observations = json.loads(args.branch_report.read_text()) if args.branch_report else None
        for name in PROJECTS:
            try: report['ports'].append(audit(name, ports, branches, releases, observations, args.cache))
            except (KeyError, ValueError, OSError, subprocess.SubprocessError) as error:
                report['ports'].append({'name': name, 'pin_consistency': 'ERROR', 'error': str(error)})
        require(all(sha(Path(p)) == digest for p, digest in report['inputs_sha256'].items()), 'tracking inputs changed during audit')
        report['result'] = 'CONSISTENT' if all(p['pin_consistency'] == 'CONSISTENT' for p in report['ports']) else 'ERROR'
    except Exception as error: report.update(result='ERROR', error=str(error))
    (work/'result.json').write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps({'result': report['result'], 'evidence': str(work)}))
    return int(report['result'] != 'CONSISTENT')

if __name__ == '__main__': raise SystemExit(main())
