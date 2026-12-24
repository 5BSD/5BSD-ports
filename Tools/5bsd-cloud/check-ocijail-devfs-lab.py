#!/usr/bin/env python3.12
"""Exercise an uninstalled ocijail candidate in isolated jails in a marked worker VM."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tarfile
import uuid

p = argparse.ArgumentParser(description=__doc__)
for name in ['work', 'build-report', 'probe-report', 'control-plane', 'worker']:
    p.add_argument('--' + name, type=Path, required=True)
a = p.parse_args()
work = a.work.resolve()
if work.exists() or not all(x.resolve().is_relative_to('/usr/obj') for x in vars(a).values()):
    p.error('use /usr/obj paths and a new work directory')
proof = json.loads(a.build_report.read_text())
probes = json.loads(a.probe_report.read_text())
if proof.get('result') != 'PASS' or not proof.get('package_payload_matches_stage') or probes.get('result') != 'PASS':
    p.error('verified package and probe build reports are required')
binary = Path(proof['binary'])
h = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
if h(binary) != proof['binary_sha256']:
    p.error('candidate binary hash mismatch')
work.mkdir(mode=0o700)
shutil.copyfile(__file__, work / 'runner.py')
payload = work / 'payload'
payload.mkdir()
shutil.copyfile(binary, payload / 'ocijail')
(payload / 'ocijail').chmod(0o555)
for target in ['freebsd', 'linux']:
    source = a.probe_report.parent / ('probe-' + target)
    if h(source) != probes[target]['sha256']:
        raise RuntimeError('probe hash mismatch: ' + target)
    shutil.copyfile(source, payload / ('probe-' + target))
    (payload / ('probe-' + target)).chmod(0o555)
run_id = uuid.uuid4().hex[:10]
guest = '/tmp/ocijail-devfs-' + run_id
cases = []
for target in ['freebsd', 'linux']:
    for rootmode in ['rw', 'ro']:
        for volumemode in ['rw', 'ro']:
            for uid in [0, 1000]:
                cases.append(dict(name=f'{target}-{rootmode}-{volumemode}-{uid}',
                    target=target, rootmode=rootmode, volumemode=volumemode, uid=uid))
    cases.append(dict(name=target+'-removed-link', target=target,
        rootmode='ro', volumemode='rw', uid=0, mutate=True))
for rootmode in ['rw', 'ro']:
    for failure in ['device', 'post-handler', 'late-mount']:
        cases.append(dict(name=rootmode+'-fail-'+failure, target='freebsd',
            rootmode=rootmode, volumemode='rw', uid=0, failure=failure))
for case in cases:
    name = case['name']
    bundle = payload / 'bundles' / name
    (bundle / 'root/dev').mkdir(parents=True)
    (bundle / 'root/proc').mkdir()
    (bundle / 'sources').mkdir()
    for path in [bundle, bundle / 'root', bundle / 'root/dev', bundle / 'root/proc', bundle / 'sources']:
        path.chmod(0o755)
    for filename in ['termination-log', 'extra-log']:
        (bundle / 'sources' / filename).write_text('original\n')
        (bundle / 'sources' / filename).chmod(0o666)
    mounts = [dict(destination='/dev', type='devfs', source='devfs', options=['ruleset=4'])]
    if case.get('failure') == 'post-handler':
        mounts[0]['options'].append('rule=path null invalid-action')
    for filename in ['termination-log', 'extra-log']:
        mounts.append(dict(destination='/dev/'+filename, type='bind',
            source=guest+'/bundles/'+name+'/sources/'+filename,
            options=[case['volumemode'], 'rprivate', 'bind']))
    if case.get('failure') == 'device':
        mounts[1]['destination'] = '/dev/null'
    if case.get('failure') == 'late-mount':
        mounts.append(dict(destination='/late', type='nullfs', source=guest+'/absent-source'))
    if case['target'] == 'linux':
        mounts.append(dict(destination='/proc', type='linprocfs', source='linprocfs', options=['ro']))
    config = dict(ociVersion='1.0.2', root=dict(path='root', readonly=case['rootmode']=='ro'),
        process=dict(cwd='/', terminal=False, user=dict(uid=case['uid'], gid=case['uid']),
            env=['PATH=/'], args=['/probe', case['rootmode'], case['volumemode'], str(case['uid']),
                                 'mutate' if case.get('mutate') else 'keep']), mounts=mounts)
    (bundle / 'config.json').write_text(json.dumps(config, indent=2)+'\n')
    case['id'] = 'devfs-' + run_id + '-' + name
archive = work / 'payload.tar.gz'
with tarfile.open(archive, 'w:gz') as tar:
    for path in payload.iterdir():
        tar.add(path, arcname=path.name)
ssh = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=45',
       '-o', 'StrictHostKeyChecking=yes', '-o', 'UserKnownHostsFile='+str(a.worker/'known_hosts'),
       '-i', str(a.control_plane/'id_ed25519'), '-p', '22241', 'root@127.0.0.1']
record = dict(result='RUNNING', scope='isolated candidate jails in marked VM; installed runtime unchanged',
              guest=guest, cases=cases, binary_sha256=h(binary),
              archive_sha256=h(archive), steps=[], build_report_sha256=h(a.build_report),
              probe_report_sha256=h(a.probe_report))
def save():
    (work/'result.json').write_text(json.dumps(record, indent=2)+'\n')
save()
def remote(label, command, input_file=None, timeout=180):
    record['steps'].append(dict(label=label, command=command))
    save()
    with (work/(label+'.stdout')).open('wb') as out, (work/(label+'.stderr')).open('wb') as err:
        result = subprocess.run(ssh+[command], stdin=input_file, stdout=out, stderr=err, timeout=timeout)
    record['steps'][-1]['exit'] = result.returncode
    save()
    if result.returncode:
        raise RuntimeError(label+' failed; inspect captured evidence before cleanup')
    return (work/(label+'.stdout')).read_text()
def collect_evidence():
    names = ['mounts-observed', 'guard-target.stdout', 'guard-target.stderr',
             'guard-source.stdout', 'guard-source.stderr']
    for case in cases:
        names.extend('bundles/'+case['name']+'/'+name for name in
                     ['stdout', 'stderr', 'state-after', 'jail-after'])
    command = 'set -eu; test -f /tests/5bsd-cloud-disposable; cd '+shlex.quote(guest)+' && '+\
        ': > evidence-files; for f in '+' '.join(shlex.quote(x) for x in names)+\
        '; do if test -f "$f"; then printf "%s\\n" "$f" >> evidence-files; fi; done; '+\
        'tar -cf evidence.tar -T evidence-files; base64 < evidence.tar'
    encoded = remote('evidence', command)
    artifact = work/'guest-evidence.tar'
    artifact.write_bytes(base64.b64decode(''.join(encoded.split()), validate=True))
    record['guest_evidence_sha256'] = h(artifact)
    save()

script = '''set -eu
test -f /tests/5bsd-cloud-disposable
d=GUEST
test "$(sha256 -q "$d/ocijail")" = CANDIDATE
installed_before=$(sha256 -q /usr/local/bin/ocijail)
mkdir "$d/state"
no_mounts() {
 mount -p > "$d/mounts-observed"
 if awk -v prefix="$d/" 'index($1,prefix)==1 || index($2,prefix)==1 {found=1} END {exit !found}' "$d/mounts-observed"; then
  echo "FAIL surviving owned mount" >&2; return 1
 fi
}
'''.replace('GUEST', shlex.quote(guest)).replace('CANDIDATE', shlex.quote(h(binary)))
for case in cases:
    name, cid = case['name'], case['id']
    script += f'''b="$d/bundles/{name}"
ln "$d/probe-{case['target']}" "$b/root/probe"
echo 'BEGIN {name}'
'''
    create = f'"$d/ocijail" --root "$d/state" create --bundle "$b" {cid} > "$b/stdout" 2> "$b/stderr"'
    if case.get('failure'):
        expected = {'device':'File exists', 'post-handler':'devfs exited with error', 'late-mount':'source path does not exist'}[case['failure']]
        script += f'''if {create}; then echo 'FAIL unexpected create success' >&2; exit 20; fi
grep -F {shlex.quote(expected)} "$b/stderr" > /dev/null
test ! -e "$d/state/{cid}"
'''
    else:
        script += f'''{create}
"$d/ocijail" --root "$d/state" start {cid}
timeout 120 sh -c 'while ! grep -q "^PASS jailed file mounts$" "$1"; do if grep -q "^FAIL:" "$2"; then cat "$2" >&2; exit 1; fi; sleep 1; done' sh "$b/stdout" "$b/stderr"
timeout 120 sh -c 'while :; do "$1" --root "$2" state "$3" > "$4"; if grep -q stopped "$4"; then exit 0; fi; sleep 1; done' sh "$d/ocijail" "$d/state" {cid} "$b/state-after"
"$d/ocijail" --root "$d/state" delete {cid}
test ! -e "$d/state/{cid}"
'''
    script += f'''if jls -j {cid} jid > "$b/jail-after" 2>&1; then echo 'FAIL surviving jail' >&2; exit 21; fi
no_mounts
'''
    if not case.get('failure'):
        for filename in ['termination-log', 'extra-log']:
            expected = 'original' if case['volumemode']=='ro' else 'written-'+filename
            script += f'test "$(cat "$b/sources/{filename}")" = {shlex.quote(expected)}\n'
    script += f'echo "PASS {name}"\n'
script += '''# Guard state deletion with both a mount target and a nullfs source.
mkdir -p "$d/guard-state/guard/protected" "$d/guard-source" "$d/guard-view"
echo sentinel > "$d/guard-source/sentinel"
mount_nullfs -o ro "$d/guard-source" "$d/guard-state/guard/protected"
if "$d/ocijail" --root "$d/guard-state" delete guard > "$d/guard-target.stdout" 2> "$d/guard-target.stderr"; then exit 30; fi
grep -F 'still referenced by mount' "$d/guard-target.stderr" > /dev/null
test "$(cat "$d/guard-source/sentinel")" = sentinel
umount "$d/guard-state/guard/protected"
"$d/ocijail" --root "$d/guard-state" delete guard
test ! -e "$d/guard-state/guard"
echo 'PASS state-target-guard'
mkdir -p "$d/guard-state/guard/backing"
echo sentinel > "$d/guard-state/guard/backing/sentinel"
mount_nullfs -o ro "$d/guard-state/guard/backing" "$d/guard-view"
if "$d/ocijail" --root "$d/guard-state" delete guard > "$d/guard-source.stdout" 2> "$d/guard-source.stderr"; then exit 31; fi
grep -F 'still referenced by mount' "$d/guard-source.stderr" > /dev/null
test "$(cat "$d/guard-state/guard/backing/sentinel")" = sentinel
umount "$d/guard-view"
"$d/ocijail" --root "$d/guard-state" delete guard
test ! -e "$d/guard-state/guard"
echo 'PASS state-source-guard'
no_mounts
test "$(sha256 -q /usr/local/bin/ocijail)" = "$installed_before"
echo 'PASS installed-runtime-unchanged'
echo 'PASS all-owned-mounts-and-jails-removed'
'''
(work/'guest.sh').write_text(script)
try:
    out = remote('preflight', 'test -f /tests/5bsd-cloud-disposable && test ! -e '+shlex.quote(guest)+' && df -k /tmp')
    fields = out.strip().splitlines()[-1].split()
    size, available = int(fields[1])*1024, int(fields[3])*1024
    allocation = sum(x.stat().st_size for x in payload.rglob('*') if x.is_file()) + 16*1024*1024
    if available-allocation < size//5:
        raise RuntimeError('guest disk reserve would fall below 20 percent')
    with archive.open('rb') as src:
        remote('upload', 'umask 022; mkdir '+shlex.quote(guest)+' && tar -xzf - -C '+shlex.quote(guest), src)
    with (work/'guest.sh').open('rb') as src:
        out = remote('test', 'sh -s', src, timeout=1800)
    collect_evidence()
    passed = [line[5:] for line in out.splitlines() if line.startswith('PASS ')]
    expected = [c['name'] for c in cases]+['state-target-guard', 'state-source-guard',
                                        'installed-runtime-unchanged', 'all-owned-mounts-and-jails-removed']
    if passed != expected:
        raise RuntimeError('test inventory mismatch')
    record.update(result='PASS', passed_checks=len(passed), scratch='retained for inspection; no active mounts or jails')
    save()
    print('PASS', len(passed), 'checks; no installed runtime changes')
except Exception as error:
    if any(x['label']=='upload' and x.get('exit')==0 for x in record['steps']) and not any(x['label']=='evidence' for x in record['steps']):
        try:
            collect_evidence()
        except Exception as evidence_error:
            record['evidence_error'] = str(evidence_error)
    record.update(result='FAIL', error=str(error), scratch='preserved; reconcile owned mounts/jails before removal')
    save()
    raise
