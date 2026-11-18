#!/usr/bin/env python3.12
"""Qualify native etcd TLS, persistence and snapshot restore in a disposable guest."""
import argparse, hashlib, json, os, re, shlex, shutil, subprocess, tarfile
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__)
for name in ['work', 'control-plane', 'worker', 'port', 'build-result']:
    p.add_argument('--' + name, type=Path, required=True)
a = p.parse_args()
w = a.work.resolve()
if w.exists() or not all(x.resolve().is_relative_to('/usr/obj') for x in vars(a).values()):
    p.error('new work directory and all inputs under /usr/obj required')
if not re.fullmatch(r'etcd-native-[a-z0-9-]{1,40}', w.name):
    p.error('work directory name must begin etcd-native- and contain only lowercase letters, digits and hyphens')
os.umask(0o077)
w.mkdir()
report = {'scope': 'single native etcd in existing disposable 5BSD worker: mutual TLS, restart persistence and snapshot restore; not HA, matching-base or Kubernetes control-plane qualification', 'result': 'RUNNING'}
def save():
    (w / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
def local(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
    with (w / 'prepare.log').open('a') as f:
        f.write(shlex.join(cmd) + '\n' + r.stdout + r.stderr)
    if r.returncode:
        raise RuntimeError('preparation command failed: ' + cmd[0])
    return r.stdout
opts = ['-o', 'BatchMode=yes', '-o', 'ConnectTimeout=20', '-o', 'StrictHostKeyChecking=yes', '-o', 'UserKnownHostsFile=' + str(a.worker / 'known_hosts'), '-i', str(a.control_plane / 'id_ed25519')]
ssh = ['ssh'] + opts + ['-p', '22241', 'root@127.0.0.1']
guest = '/tmp/' + w.name
staged = False
save()
try:
    proof = json.loads(a.build_result.read_text())
    if proof['result'] != 'PASS':
        raise RuntimeError('passing package build evidence required')
    stage = Path(local(['make', '-C', str(a.port), '-V', 'STAGEDIR']).strip())
    payload = w / 'payload'
    payload.mkdir()
    report['binaries'] = {}
    for name in ['etcd', 'etcdctl', 'etcdutl']:
        binary = stage / 'usr/local/bin' / name
        digest = sha(binary)
        if digest != proof['binaries'][name]['sha256']:
            raise RuntimeError('staged binary differs from package evidence: ' + name)
        shutil.copy2(binary, payload / name)
        report['binaries'][name] = digest
    shell = Path(__file__).with_name('guest-native-etcd.sh')
    shutil.copy2(shell, payload / 'guest-test.sh')
    report['guest_script_sha256'] = sha(shell)
    (payload / 'binary-hashes.txt').write_text(''.join(v + ' ' + k + '\n' for k, v in report['binaries'].items()))
    pki = w / 'pki'
    pki.mkdir()
    for ca in ['ca', 'bad-ca']:
        local(['openssl', 'req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:prime256v1', '-nodes', '-days', '1', '-sha256', '-subj', '/CN=' + w.name + '-' + ca, '-addext', 'basicConstraints=critical,CA:TRUE', '-keyout', str(pki / (ca + '.key')), '-out', str(pki / (ca + '.crt'))])
        shutil.copy2(pki / (ca + '.crt'), payload / (ca + '.crt'))
    for serial, name in enumerate(['server', 'client'], 2):
        ext = pki / (name + '.ext')
        ext.write_text('basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=' + ('serverAuth,clientAuth\nsubjectAltName=IP:127.0.0.1\n' if name == 'server' else 'clientAuth\n'))
        local(['openssl', 'req', '-new', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:prime256v1', '-nodes', '-subj', '/CN=' + w.name + '-' + name, '-keyout', str(pki / (name + '.key')), '-out', str(pki / (name + '.csr'))])
        local(['openssl', 'x509', '-req', '-in', str(pki / (name + '.csr')), '-CA', str(pki / 'ca.crt'), '-CAkey', str(pki / 'ca.key'), '-set_serial', str(serial), '-days', '1', '-sha256', '-extfile', str(ext), '-out', str(pki / (name + '.crt'))])
        for suffix in ['key', 'crt']:
            shutil.copy2(pki / (name + '.' + suffix), payload / (name + '.' + suffix))
    archive = w / 'payload.tar.gz'
    with tarfile.open(archive, 'w:gz', compresslevel=1) as tar:
        for item in sorted(payload.iterdir()):
            info = tar.gettarinfo(str(item), arcname=item.name)
            info.uid = info.gid = 0
            info.uname = info.gname = 'root'
            info.mode = 0o555 if item.name in report['binaries'] else 0o600
            with item.open('rb') as src:
                tar.addfile(info, src)
    report['payload_sha256'] = sha(archive)
    save()
    command = 'test -f /tests/5bsd-cloud-disposable && test ! -e ' + shlex.quote(guest) + ' && umask 077 && mkdir ' + shlex.quote(guest) + ' && tar -xf - -C ' + shlex.quote(guest)
    with archive.open('rb') as src, (w / 'transfer.log').open('wb') as log:
        r = subprocess.run(ssh + [command], stdin=src, stdout=log, stderr=subprocess.STDOUT, timeout=180)
    if r.returncode:
        raise RuntimeError('guest payload transfer failed')
    staged = True
    with (w / 'run.log').open('wb') as log:
        r = subprocess.run(ssh + [shlex.join(['sh', guest + '/guest-test.sh', guest])], stdout=log, stderr=subprocess.STDOUT, timeout=600)
    report['guest_exit_code'] = r.returncode
    report['passed_checks'] = [line.removeprefix('PASS ') for line in (w / 'run.log').read_text().splitlines() if line.startswith('PASS ')]
    required = ['authenticated-tls-health', 'authenticated-put-get', 'missing-client-certificate-rejected', 'wrong-server-ca-rejected', 'data-survives-restart', 'snapshot-created', 'snapshot-restores-original-value', 'test-server-stopped']
    report['result'] = 'PASS' if r.returncode == 0 and report['passed_checks'] == required else 'FAIL'
except Exception as e:
    report.update(result='FAIL', error=str(e))
finally:
    if staged:
        try:
            r = subprocess.run(ssh + [shlex.join(['sh', guest + '/guest-test.sh', guest, '--cleanup'])], capture_output=True, text=True, timeout=90)
            (w / 'cleanup.log').write_text(r.stdout + r.stderr)
            report['cleanup_exit_code'] = r.returncode
            if r.returncode:
                report['result'] = 'FAIL'
            for name in ['server.log', 'health.log', 'no-client-cert.log', 'wrong-server-ca.log', 'snapshot-status.json', 'snapshot-restore.log']:
                r = subprocess.run(ssh + [shlex.join(['cat', guest + '/' + name])], capture_output=True, text=True, timeout=90)
                (w / name).write_text(r.stdout)
                (w / (name + '.stderr')).write_text(r.stderr)
            if report['result'] == 'PASS':
                snapshot = json.loads((w / 'snapshot-status.json').read_text())
                if snapshot['revision'] < 2 or snapshot['totalKey'] < 1:
                    raise RuntimeError('snapshot missing committed key metadata')
                report['snapshot'] = snapshot
        except Exception as e:
            report.update(result='FAIL', collection_or_cleanup_error=str(e))
    save()
print(json.dumps(report, indent=2))
raise SystemExit(report['result'] != 'PASS')
