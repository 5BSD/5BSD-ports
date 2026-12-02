#!/usr/bin/env python3.12
"""Deploy one prepared private configuration to a disposable native CP lab guest."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import subprocess
import tarfile
import tempfile
import time


def digest(data):
    return hashlib.sha256(data).hexdigest()


def validate_launch(image, port):
    image = Path(image)
    if image.is_symlink() or not image.is_dir():
        raise ValueError('real image directory required')
    files = [image/'result.json', image/'run-command.json', image/'known_hosts']
    if any(f.is_symlink() or not f.is_file() for f in files):
        raise ValueError('image launch receipts and host key required')
    build = json.loads(files[0].read_bytes())
    launch = json.loads(files[1].read_bytes())
    host = files[2].read_bytes()
    actual = digest(host)
    if (build.get('result') != 'BUILT_NOT_BOOTED' or
            actual != build.get('known_hosts_sha256') or
            actual != launch.get('known_hosts_sha256') or
            digest(files[0].read_bytes()) != launch.get('build_report_sha256') or
            build.get('guest_image_sha256') != launch.get('image_sha256')):
        raise ValueError('launch and image host key evidence mismatch')
    if not re.fullmatch(rb'\[127\.0\.0\.1\]:' + str(port).encode() +
                        rb' ssh-ed25519 [A-Za-z0-9+/]+={0,2}\n?', host):
        raise ValueError('host key does not match selected SSH port')
    return actual


def check_api_certificates(data):
    with tarfile.open(fileobj=io.BytesIO(data), mode='r:') as archive:
        ca = archive.extractfile('usr/local/etc/kubernetes/pki/ca.crt').read()
        leaf = archive.extractfile('usr/local/etc/kubernetes/pki/apiserver.crt').read()
    with tempfile.TemporaryDirectory(prefix='native-deploy-pki-') as temp:
        ca_path, leaf_path = Path(temp)/'ca.crt', Path(temp)/'apiserver.crt'
        ca_path.write_bytes(ca); leaf_path.write_bytes(leaf)
        for path in (ca_path, leaf_path):
            subprocess.run(['openssl','x509','-in',str(path),'-noout','-checkend','300'],
                           stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True)
        subprocess.run(['openssl','verify','-purpose','sslserver','-verify_ip','172.30.56.1',
                        '-CAfile',str(ca_path),str(leaf_path)],
                       stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True)


def validate(config):
    config = Path(config)
    if config.is_symlink() or not config.is_dir() or config.stat().st_mode & 0o077:
        raise ValueError('configuration directory must be private and real')
    report_path, archive_path = config/'result.json', config/'configuration.tar'
    for f in (report_path, archive_path):
        if f.is_symlink() or not f.is_file() or f.stat().st_mode & 0o077:
            raise ValueError('configuration inputs must be private regular files')
    report = json.loads(report_path.read_bytes())
    data = archive_path.read_bytes()
    files = report.get('file_sha256')
    if report.get('result') != 'PREPARED' or not isinstance(files, dict) or not files:
        raise ValueError('prepared configuration receipt required')
    if digest(data) != report.get('archive_sha256'):
        raise ValueError('archive digest mismatch')
    required = {'etc/rc.conf.d/etcd36', 'etc/rc.conf.d/kube_apiserver',
                'etc/rc.conf.d/kube_controller_manager', 'etc/rc.conf.d/kube_scheduler',
                'usr/local/etc/etcd/etcd.yaml', 'usr/local/etc/kubernetes/admin.conf',
                'usr/local/etc/kubernetes/pki/ca.crt', 'usr/local/etc/kubernetes/pki/apiserver.crt',
                'usr/local/etc/kubernetes/pki/etcd/ca.crt',
                'usr/local/etc/kubernetes/pki/etcd/healthcheck-client.crt',
                'usr/local/etc/kubernetes/pki/etcd/healthcheck-client.key'}
    if not required.issubset(files):
        raise ValueError('missing required configuration destinations')
    seen = set()
    with tarfile.open(fileobj=io.BytesIO(data), mode='r:') as tar:
        for member in tar:
            name = member.name
            p = PurePosixPath(name)
            if (name in seen or name not in files or p.is_absolute() or str(p) != name or
                    any(part in ('', '.', '..') for part in p.parts) or
                    not (name.startswith('usr/local/etc/kubernetes/') or
                         name == 'usr/local/etc/etcd/etcd.yaml' or name in required) or
                    not member.isfile() or member.uid != 0 or member.gid != 0 or member.mode != 0o600):
                raise ValueError('unsafe or unexpected archive member')
            seen.add(name)
            stream = tar.extractfile(member)
            if stream is None or digest(stream.read()) != files[name]:
                raise ValueError('member digest mismatch')
    if seen != set(files):
        raise ValueError('archive member set mismatch')
    return data, files, digest(report_path.read_bytes())


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--configuration', type=Path, required=True)
    p.add_argument('--image', type=Path, required=True)
    p.add_argument('--key', type=Path, required=True)
    p.add_argument('--ssh-port', type=int, required=True)
    p.add_argument('--work', type=Path, required=True)
    p.add_argument('--ready-timeout', type=int, default=600)
    a = p.parse_args()
    config, image, key, work = (x.absolute() for x in (a.configuration,a.image,a.key,a.work))
    if any(x != x.resolve() or not x.is_relative_to('/usr/obj') for x in (config,image,key,work)):
        p.error('real paths under /usr/obj required')
    if work.exists() or not work.parent.is_dir() or not 1024 <= a.ssh_port <= 65535 or not 30 <= a.ready_timeout <= 1800:
        p.error('new work directory, unprivileged SSH port and timeout 30..1800 required')
    hostkey = image/'known_hosts'
    if any(x.is_symlink() or not x.is_file() for x in (key,hostkey)) or key.stat().st_mode & 0o077:
        p.error('private key and image known_hosts required')
    hostkey_sha = validate_launch(image, a.ssh_port)
    data, files, report_sha = validate(config)
    check_api_certificates(data)
    os.umask(0o077); work.mkdir(mode=0o700)
    result = {'result':'RUNNING','stage':'preflight','configuration_report_sha256':report_sha,
              'archive_sha256':digest(data),'known_hosts_sha256':hostkey_sha,
              'scope':'disposable native control plane startup; no worker join or conformance proof'}
    def save(): (work/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    def ssh(command, stdin=None):
        args=['ssh','-F','/dev/null','-o','IdentitiesOnly=yes','-o','ForwardAgent=no','-o','ClearAllForwardings=yes','-o','GlobalKnownHostsFile=/dev/null','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(hostkey),
              '-o','ConnectTimeout=15','-p',str(a.ssh_port),'-i',str(key),'root@127.0.0.1',command]
        return subprocess.run(args,input=stdin,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=90,check=True)
    parents = set()
    for name in files:
        parents.update('/'+str(x) for x in PurePosixPath(name).parents if str(x) != '.')
    q=shlex.quote
    preflight = ['set -eu','test -f /tests/5bsd-cloud-disposable','test ! -e /root/5bsd-native-config.tar','test ! -L /root/5bsd-native-config.tar']
    preflight += ['test ! -L '+q(path)+'; if test -e '+q(path)+'; then test -d '+q(path)+'; fi' for path in sorted(parents)]
    preflight += ['test ! -e '+q('/'+name)+'; test ! -L '+q('/'+name) for name in sorted(files)]
    preflight += ['! service etcd36 status >/dev/null 2>&1', '! service kube_apiserver status >/dev/null 2>&1']
    save()
    try:
        ssh('; '.join(preflight))
        result['stage']='transfer'; save()
        ssh('set -eu; umask 077; set -C; cat > /root/5bsd-native-config.tar',data)
        ssh('set -eu; test "$(sha256 -q /root/5bsd-native-config.tar)" = '+q(digest(data))+'; tar -xpf /root/5bsd-native-config.tar -C /')
        check=['set -eu']
        for name,h in sorted(files.items()):
            path=q('/'+name)
            check.append('test -f '+path+'; test ! -L '+path+'; test "$(sha256 -q '+path+')" = '+q(h))
        ssh('; '.join(check))
        result['stage']='etcd-start'; save(); ssh('service etcd36 start')
        result['stage']='etcd-health'; save()
        deadline=time.monotonic()+a.ready_timeout
        health='ETCDCTL_API=3 /usr/local/bin/etcdctl --endpoints=https://127.0.0.1:2379 --cacert=/usr/local/etc/kubernetes/pki/etcd/ca.crt --cert=/usr/local/etc/kubernetes/pki/etcd/healthcheck-client.crt --key=/usr/local/etc/kubernetes/pki/etcd/healthcheck-client.key endpoint health'
        while True:
            try: ssh(health); break
            except subprocess.CalledProcessError:
                if time.monotonic() >= deadline: raise
                time.sleep(5)
        result['stage']='api-start'; save()
        ssh('service kube_apiserver start')
        result['stage']='api-health'; save(); deadline=time.monotonic()+a.ready_timeout
        while True:
            try: ssh('/usr/local/bin/kubectl --kubeconfig=/usr/local/etc/kubernetes/admin.conf get --raw=/readyz'); break
            except subprocess.CalledProcessError:
                if time.monotonic() >= deadline: raise
                time.sleep(5)
        result['stage']='dependent-services-start'; save()
        ssh('set -eu; service kube_controller_manager start; service kube_scheduler start')
        ssh('rm /root/5bsd-native-config.tar')
        result.update(result='API_READY',stage='done')
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        result.update(result='FAIL',error=type(e).__name__,note='Partial guest changes and staged archive may remain; inspect before retrying')
    save()
    print(json.dumps(result,indent=2))
    return 0 if result['result']=='API_READY' else 1

if __name__=='__main__':
    raise SystemExit(main())
