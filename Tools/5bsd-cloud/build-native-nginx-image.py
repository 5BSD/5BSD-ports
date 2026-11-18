#!/usr/bin/env python3.12
"""Build an OCI nginx fixture from a verified native port stage and identified host libraries."""
import argparse, gzip, hashlib, io, json, subprocess, tarfile
from pathlib import Path
p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--work', type=Path, required=True)
p.add_argument('--build-report', type=Path, required=True)
p.add_argument('--listen-port', type=int, default=80, help='fixture HTTP listen port (default: 80)')
a = p.parse_args(); w = a.work.resolve()
if not 1 <= a.listen_port <= 65535:
    p.error('--listen-port must be in 1..65535')
if w.exists() or not w.is_relative_to('/usr/obj'):
    p.error('new work directory under /usr/obj required')
w.mkdir(mode=0o700)
proof_path = a.build_report.resolve()
if not proof_path.is_relative_to('/usr/obj'):
    p.error('build report must be under /usr/obj')
proof = json.loads(proof_path.read_text())
if proof.get('result') != 'PASS' or any(proof.get(k) != 'PASS' for k in ('checksum', 'stage', 'check-plist', 'package')):
    raise RuntimeError('verified native nginx build required')
binary = Path(proof['binary']).resolve()
if not binary.is_relative_to('/usr/obj') or not str(binary).endswith('/stage/usr/local/sbin/nginx'):
    raise RuntimeError('unexpected stage binary')
if hashlib.sha256(binary.read_bytes()).hexdigest() != proof['binary_sha256']:
    raise RuntimeError('stage binary hash mismatch')
files = {'/usr/local/sbin/nginx': binary.read_bytes()}
listing = subprocess.check_output(['ldd', str(binary)], text=True)
(w / 'nginx.ldd').write_text(listing)
for line in listing.splitlines():
    words = line.split()
    if '=>' in words:
        dep = words[words.index('=>') + 1]
        if not dep.startswith('/'):
            raise RuntimeError('unresolved nginx library: ' + line)
        files[dep] = Path(dep).read_bytes()
files['/libexec/ld-elf.so.1'] = Path('/libexec/ld-elf.so.1').read_bytes()
inputs = {name: hashlib.sha256(data).hexdigest() for name, data in sorted(files.items())}
# Generate fixture-only identity databases; never copy host password databases.
etc = w / 'identity'; etc.mkdir()
master = etc / 'master.passwd'
master.write_text('root:*:0:0::0:0:Fixture root:/root:/bin/sh\nnobody:*:65534:65534::0:0:Fixture nobody:/:/bin/sh\n')
subprocess.run(['/usr/sbin/pwd_mkdb', '-p', '-d', str(etc), str(master)], check=True)
for name in ('passwd', 'master.passwd', 'pwd.db', 'spwd.db'):
    files['/etc/' + name] = (etc / name).read_bytes()
files['/etc/group'] = b'wheel:*:0:root\nnobody:*:65534:\n'
files['/etc/nginx/nginx.conf'] = b"""user nobody;
worker_processes 1;
pid /tmp/nginx.pid;
error_log stderr notice;
events { worker_connections 64; }
http {
 access_log off;
 client_body_temp_path /tmp/client-body;
 proxy_temp_path /tmp/proxy;
 fastcgi_temp_path /tmp/fastcgi;
 uwsgi_temp_path /tmp/uwsgi;
 scgi_temp_path /tmp/scgi;
 server { listen 80; root /var/www; }
}
"""
files['/etc/nginx/nginx.conf'] = files['/etc/nginx/nginx.conf'].replace(b'listen 80;', ('listen %d;' % a.listen_port).encode())
files['/var/www/index.html'] = b'5BSD native nginx fixture\n'
raw = io.BytesIO()
dirs = {'/dev', '/tmp', '/root', '/etc', '/tmp/nginx', '/tmp/nginx/logs'}
for name in files:
    dirs.update(str(x) for x in Path(name).parents if str(x) != '/')
with tarfile.open(fileobj=raw, mode='w', format=tarfile.USTAR_FORMAT) as archive:
    for name in sorted(dirs):
        info = tarfile.TarInfo(name.lstrip('/')); info.type = tarfile.DIRTYPE
        info.mode = 0o1777 if name == '/tmp' else 0o755; archive.addfile(info)
    for name, data in sorted(files.items()):
        info = tarfile.TarInfo(name.lstrip('/')); info.size = len(data)
        info.mode = 0o600 if name in ('/etc/master.passwd', '/etc/spwd.db') else (0o644 if name.startswith(('/etc/', '/var/www/')) else 0o555)
        archive.addfile(info, io.BytesIO(data))
root = w / 'oci'; (root / 'blobs/sha256').mkdir(parents=True)
def encode(x): return json.dumps(x, sort_keys=True, separators=(',', ':')).encode()
def blob(data, media):
    digest = hashlib.sha256(data).hexdigest(); (root / 'blobs/sha256' / digest).write_bytes(data)
    return {'digest': 'sha256:' + digest, 'size': len(data), 'mediaType': media}
data = raw.getvalue()
layer = blob(gzip.compress(data, mtime=0), 'application/vnd.oci.image.layer.v1.tar+gzip')
config = {'architecture': 'amd64', 'os': 'freebsd', 'config': {'Entrypoint': ['/usr/local/sbin/nginx'], 'Cmd': ['-p', '/tmp/nginx/', '-c', '/etc/nginx/nginx.conf', '-g', 'daemon off;'], 'Env': ['PATH=/usr/local/sbin:/bin:/usr/bin', 'LD_LIBRARY_PATH=/usr/local/lib'], 'WorkingDir': '/'}, 'rootfs': {'type': 'layers', 'diff_ids': ['sha256:' + hashlib.sha256(data).hexdigest()]}}
cfg = blob(encode(config), 'application/vnd.oci.image.config.v1+json')
manifest = blob(encode({'schemaVersion': 2, 'mediaType': 'application/vnd.oci.image.manifest.v1+json', 'config': cfg, 'layers': [layer]}), 'application/vnd.oci.image.manifest.v1+json')
(root / 'index.json').write_bytes(encode({'schemaVersion': 2, 'manifests': [dict(manifest, annotations={'org.opencontainers.image.ref.name': 'v1'}, platform={'os': 'freebsd', 'architecture': 'amd64'})]}))
(root / 'oci-layout').write_bytes(encode({'imageLayoutVersion': '1.0.0'}))
r = {'result': 'BUILT; runtime qualification pending', 'scope': 'staged native nginx plus identified host libraries; not a coherent release-base image', 'manifest': manifest['digest'], 'listen_port': a.listen_port, 'input_sha256': inputs, 'host_uname': subprocess.check_output(['uname', '-a'], text=True).strip(), 'config': config, 'generated_identity_files': ['/etc/passwd', '/etc/master.passwd', '/etc/pwd.db', '/etc/spwd.db', '/etc/group'], 'build_report_sha256': hashlib.sha256(proof_path.read_bytes()).hexdigest(), 'nginx_binary_sha256': proof['binary_sha256'], 'layer_bytes': len(data), 'builder_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
(w / 'image.json').write_text(json.dumps(r, indent=2) + '\n')
print(json.dumps({'result': r['result'], 'manifest': r['manifest'], 'layer_bytes': r['layer_bytes']}))
