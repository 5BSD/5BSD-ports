#!/usr/bin/env python3
"""Check declared direct port-version bounds against the selected ports tree.

This checks metadata, not dependency builds, transitive bounds, upstream upper
constraints, optional features, or runtime compatibility. A nonzero status
means at least one checked bound, origin, or availability check failed.
"""
import concurrent.futures
import fnmatch
import pathlib
import re
import subprocess
import sys

SERVICES = ('py-glance', 'py-keystone', 'py-nova', 'py-neutron',
            'py-placement', 'py-networking-5bsd')
DEPENDENCY = re.compile(r'([^:]+?)(>=|<=|>|<|=)([^:]+):([^@]+)(?:@(.*))?')
EXECUTABLE = re.compile(r'([^:]+):([^@]+)(?:@(.*))?')


def run(*args):
    return subprocess.run(args, text=True, capture_output=True, check=False)


def main():
    if len(sys.argv) != 2:
        raise SystemExit('usage: check-port-versions.py PORTSDIR')
    root = pathlib.Path(sys.argv[1]).resolve()
    declarations = []
    executables = []
    errors = []
    for service in SERVICES:
        p = run('make', '-C', str(root / 'openstack' / service),
                'PORTSDIR=' + str(root), '-V', 'BUILD_DEPENDS', '-V', 'RUN_DEPENDS')
        if p.returncode:
            errors.append(f'{service}: make failed: {p.stderr.strip()}')
            continue
        for item in p.stdout.split():
            match = DEPENDENCY.fullmatch(item)
            if match:
                declarations.append((service,) + match.groups())
            elif item.startswith('/') and ':' in item:
                origin = item.split(':', 1)[1].split('@', 1)[0]
                if not (root / origin / 'Makefile').is_file():
                    errors.append(f'{service}: missing executable origin {origin}')
            elif (match := EXECUTABLE.fullmatch(item)):
                command, origin, flavor = match.groups()
                executables.append((service, command, origin, flavor or ''))
            elif ':' in item:
                errors.append(f'{service}: unrecognized dependency {item}')
    origins = sorted({(x[4], x[5] or '') for x in declarations} |
                     {(x[2], x[3]) for x in executables})

    def inspect(pair):
        origin, flavor = pair
        port = root / origin
        if not (port / 'Makefile').is_file():
            return pair, (None, f'{origin}: missing origin')
        args = ['make', '-C', str(port), 'PORTSDIR=' + str(root)]
        if flavor:
            args.append('FLAVOR=' + flavor)
        p = run(*args, '-V', 'PKGVERSION', '-V', 'IGNORE', '-V', 'PLIST',
                '-V', 'PKGBASE')
        lines = p.stdout.splitlines()
        if p.returncode or not lines or not lines[0]:
            return pair, (None, f'{origin}@{flavor}: make failed: {p.stderr.strip()}')
        plist = lines[2] if len(lines) > 2 else ''
        pkgbase = lines[3] if len(lines) > 3 else ''
        return pair, (lines[0], lines[1] if len(lines) > 1 else '', plist,
                      pkgbase)

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        versions = dict(pool.map(inspect, origins))
    for (origin, flavor), (version, issue, _, _) in versions.items():
        if version is None:
            errors.append(issue)
        elif issue:
            errors.append(f'{origin}@{flavor}: unavailable: {issue}')
    for service, package, op, required, origin, flavor in declarations:
        actual, _, _, _ = versions[(origin, flavor or '')]
        if actual is None:
            continue
        p = run('pkg', 'version', '-t', actual, required)
        relation = p.stdout.strip()
        if p.returncode or relation not in ('<', '=', '>'):
            errors.append(f'{service}: cannot compare {origin} {actual} with {required}')
            continue
        allowed = {'>=': ('>', '='), '>': ('>',), '=': ('=',),
                   '<=': ('<', '='), '<': ('<',)}[op]
        if relation not in allowed:
            errors.append(f'{service}: {package}{op}{required}: {origin} provides {actual}')
    for service, command, origin, flavor in executables:
        _, _, plist, pkgbase = versions[(origin, flavor)]
        if fnmatch.fnmatchcase(command, pkgbase):
            continue
        plist_path = pathlib.Path(plist)
        if not plist_path.is_absolute():
            plist_path = root / origin / plist_path
        if not plist_path.is_file():
            errors.append(f'{service}: {command}:{origin}@{flavor}: missing plist {plist}')
            continue
        entries = {line.removeprefix('@comment ') for line in
                   plist_path.read_text().splitlines()}
        if not any(entry.lstrip('@').rstrip().endswith('/' + command)
                   for entry in entries):
            errors.append(f'{service}: {command}:{origin}@{flavor}: '
                          'executable missing from plist')
    for error in errors:
        print(error, file=sys.stderr)
    print(f'Checked {len(declarations)} versioned and {len(executables)} '
          f'executable declarations in {len(origins)} '
          f'origin/flavor pairs; {len(errors)} problem(s).')
    return 1 if errors else 0


if __name__ == '__main__':
    raise SystemExit(main())
