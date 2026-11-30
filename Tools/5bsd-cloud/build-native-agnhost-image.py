#!/usr/bin/env python3.12
"""Build a native Kubernetes OCI fixture from a verified package and native utility image."""
import argparse
import gzip
import hashlib
import io
import json
import re
import subprocess
import tarfile
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__)
for name in ('work', 'build-report', 'base-image'):
    p.add_argument('--' + name, type=Path, required=True)
p.add_argument('--fixture', choices=('agnhost', 'nonewprivs'), default='agnhost')
a = p.parse_args()
w, proof_path, base = (x.resolve() for x in (a.work, a.build_report, a.base_image))
if w.exists() or not all(x.is_relative_to('/usr/obj') for x in (w, proof_path, base)):
    p.error('new output and identified inputs under /usr/obj required')
proof = json.loads(proof_path.read_text())
if (proof.get('result') != 'PASS' or not proof.get('package_payload_matches_stage') or
        any(proof.get(key) != 'PASS' for key in ('checksum', 'stage', 'check-plist', 'package'))):
    p.error('verified native port package required')
binary_name = 'agnhost' if a.fixture == 'agnhost' else 'k8s-nnp'
binary_proof = proof.get('binaries', {}).get(binary_name, proof if a.fixture == 'agnhost' else {})
if not binary_proof.get('binary') or not binary_proof.get('package_payload_matches_stage') or (a.fixture == 'nonewprivs' and proof.get('nnp_version') != '1.4'):
    p.error('verified selected fixture binary and version required')
binary = Path(binary_proof['binary']).resolve()
if not binary.is_relative_to('/usr/obj') or binary.name != binary_name:
    p.error('unexpected native binary path')
data = binary.read_bytes()
if hashlib.sha256(data).hexdigest() != binary_proof['binary_sha256']:
    p.error('native binary hash mismatch')
identity = subprocess.check_output(['file', '-b', str(binary)], text=True)
if 'FreeBSD' not in identity or 'statically linked' not in identity:
    p.error('static native FreeBSD binary required')
base_layout = base / 'oci'
index = json.loads((base_layout / 'index.json').read_text())
if len(index['manifests']) != 1:
    p.error('one base manifest required')


def base_blob(descriptor):
    digest = descriptor['digest']
    if not re.fullmatch(r'sha256:[0-9a-f]{64}', digest):
        raise ValueError('invalid base digest')
    content = (base_layout / 'blobs/sha256' / digest[7:]).read_bytes()
    if len(content) != descriptor['size'] or hashlib.sha256(content).hexdigest() != digest[7:]:
        raise ValueError('base blob identity mismatch')
    return content


manifest = json.loads(base_blob(index['manifests'][0]))
config = json.loads(base_blob(manifest['config']))
if (config['os'], config['architecture']) != ('freebsd', 'amd64'):
    p.error('native amd64 base required')
if len(config['rootfs']['diff_ids']) != len(manifest['layers']):
    p.error('base layer/diff-ID mismatch')
layers = []
for desc, diff in zip(manifest['layers'], config['rootfs']['diff_ids']):
    content = base_blob(desc)
    if desc['mediaType'] != 'application/vnd.oci.image.layer.v1.tar+gzip':
        p.error('expected gzip OCI base layer')
    if 'sha256:' + hashlib.sha256(gzip.decompress(content)).hexdigest() != diff:
        p.error('base layer content identity mismatch')
    layers.append((desc, content))
w.mkdir(mode=0o700)
root = w / 'oci'
(root / 'blobs/sha256').mkdir(parents=True)
etc = w / 'identity'
etc.mkdir()
master = etc / 'master.input'
master.write_text('root:*:0:0::0:0:Fixture root:/root:/bin/sh\n'
                  'nobody:*:65534:65534::0:0:Fixture nobody:/:/bin/sh\n'
                  'user-defined-in-image:*:1000:1000::0:0:Fixture user:/home/user-defined-in-image:/bin/sh\n')
master.chmod(0o600)
subprocess.run(['/usr/sbin/pwd_mkdb', '-N', '-p', '-d', str(etc), str(master)], check=True)
files = {'agnhost': (data, 0o555)} if a.fixture == 'agnhost' else {'usr/local/bin/nnp': (data, 0o6755)}
for name in ('passwd', 'master.passwd', 'pwd.db', 'spwd.db'):
    files['etc/' + name] = ((etc / name).read_bytes(), 0o600 if name in ('master.passwd', 'spwd.db') else 0o644)
files['etc/group'] = (b'wheel:*:0:root\nnobody:*:65534:\nuser-defined-in-image:*:1000:user-defined-in-image\ngroup-defined-in-image:*:50000:user-defined-in-image\n', 0o644)
raw = io.BytesIO()
with tarfile.open(fileobj=raw, mode='w', format=tarfile.USTAR_FORMAT) as tar:
    directories = ('uploads', 'var', 'var/run', 'home', 'home/user-defined-in-image')
    if a.fixture == 'nonewprivs':
        directories += ('usr', 'usr/local', 'usr/local/bin')
    for name in directories:
        entry = tarfile.TarInfo(name); entry.type = tarfile.DIRTYPE; entry.mode = 0o755
        if name == 'home/user-defined-in-image': entry.uid = entry.gid = 1000
        tar.addfile(entry)
    for name, (content, mode) in sorted(files.items()):
        entry = tarfile.TarInfo(name); entry.size = len(content); entry.mode = mode
        tar.addfile(entry, io.BytesIO(content))
    if a.fixture == 'agnhost':
        entry = tarfile.TarInfo('agnhost-2'); entry.type = tarfile.SYMTYPE; entry.linkname = 'agnhost'; entry.mode = 0o777
        tar.addfile(entry)


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':')).encode()


def blob(content, media):
    digest = hashlib.sha256(content).hexdigest()
    (root / 'blobs/sha256' / digest).write_bytes(content)
    return {'digest': 'sha256:' + digest, 'size': len(content), 'mediaType': media}


for desc, content in layers:
    blob(content, desc['mediaType'])
layer = blob(gzip.compress(raw.getvalue(), mtime=0), 'application/vnd.oci.image.layer.v1.tar+gzip')
config['config'] = {'Entrypoint': ['/agnhost'], 'Cmd': ['pause'], 'Env': ['PATH=/bin:/usr/bin:/'], 'WorkingDir': '/'}
if a.fixture == 'nonewprivs':
    config['config'] = {'Cmd': ['/usr/local/bin/nnp'], 'Env': ['PATH=/usr/local/bin:/bin:/usr/bin'], 'WorkingDir': '/'}
config['rootfs']['diff_ids'].append('sha256:' + hashlib.sha256(raw.getvalue()).hexdigest())
config.pop('history', None)
cfg = blob(encode(config), 'application/vnd.oci.image.config.v1+json')
manifest['config'] = cfg
manifest['layers'].append(layer)
output = blob(encode(manifest), 'application/vnd.oci.image.manifest.v1+json')
(root / 'index.json').write_bytes(encode({'schemaVersion': 2, 'manifests': [dict(output, annotations={'org.opencontainers.image.ref.name': 'v1'}, platform={'os': 'freebsd', 'architecture': 'amd64'})]}))
(root / 'oci-layout').write_bytes(encode({'imageLayoutVersion': '1.0.0'}))
result = {'result': 'BUILT_RUNTIME_QUALIFICATION_PENDING', 'scope': 'Native lab fixture; not full upstream Linux image parity or a release image', 'manifest': output['digest'], 'base_manifest': index['manifests'][0]['digest'], 'fixture': a.fixture, 'binary_sha256': binary_proof['binary_sha256'], 'build_report_sha256': hashlib.sha256(proof_path.read_bytes()).hexdigest(), 'builder_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), 'native_version': proof['version'] if a.fixture == 'agnhost' else proof['nnp_version'], 'omitted_upstream_image_components': (['external DNS/network tools', 'porter TLS fixture', 'fake-registry image data'] if a.fixture == 'agnhost' else ['upstream Linux base image'])}
(w / 'image.json').write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps(result, indent=2))
