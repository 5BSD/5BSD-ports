#!/usr/bin/env python3.12
"""Build an OCI test fixture from identified installed 5BSD utilities; not a release image."""
import argparse, gzip, hashlib, io, json, subprocess, tarfile
from pathlib import Path
p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--work', type=Path, required=True)
a = p.parse_args(); w = a.work.resolve()
if w.exists() or not w.is_relative_to('/usr/obj'):
    p.error('new work directory under /usr/obj required')
w.mkdir(mode=0o700)
files = {}
for name in ['/bin/sh', '/bin/echo', '/bin/sleep', '/bin/ls', '/bin/cat', '/bin/hostname', '/bin/pgrep', '/usr/bin/top', '/usr/bin/id', '/usr/bin/touch']:
    path = Path(name)
    files[name] = path.read_bytes()
    listing = subprocess.check_output(['ldd', name], text=True)
    (w / (path.name + '.ldd')).write_text(listing)
    for line in listing.splitlines():
        words = line.split()
        if '=>' in words:
            dep = words[words.index('=>') + 1]
            if not dep.startswith('/'):
                raise RuntimeError('unresolved library for ' + name + ': ' + line)
            files[dep] = Path(dep).read_bytes()
files['/libexec/ld-elf.so.1'] = Path('/libexec/ld-elf.so.1').read_bytes()
inputs = {name: hashlib.sha256(data).hexdigest() for name, data in sorted(files.items())}
identity = w / 'identity'
identity.mkdir(mode=0o700)
master = b'root:*:0:0::0:0:Fixture root:/root:/bin/sh\nnobody:*:65534:65534::0:0:Fixture nobody:/:/bin/sh\n'
source = identity / 'master.input'
source.write_bytes(master)
source.chmod(0o600)
generator = Path('/usr/sbin/pwd_mkdb')
command = [str(generator), '-N', '-p', '-d', str(identity), str(source)]
subprocess.run(command, check=True, timeout=30)
for name in ('passwd', 'master.passwd', 'pwd.db', 'spwd.db'):
    files['/etc/' + name] = (identity / name).read_bytes()
files['/etc/group'] = b'wheel:*:0:root\nnobody:*:65534:\n'
generated = {name: hashlib.sha256(data).hexdigest() for name, data in files.items() if name.startswith('/etc/')}
raw = io.BytesIO()
dirs = {'/dev', '/tmp', '/root', '/etc'}
for name in files:
    dirs.update(str(x) for x in Path(name).parents if str(x) != '/')
with tarfile.open(fileobj=raw, mode='w', format=tarfile.USTAR_FORMAT) as archive:
    for name in sorted(dirs):
        info = tarfile.TarInfo(name.lstrip('/')); info.type = tarfile.DIRTYPE
        info.mode = 0o1777 if name == '/tmp' else 0o755; archive.addfile(info)
    for name, data in sorted(files.items()):
        info = tarfile.TarInfo(name.lstrip('/')); info.size = len(data)
        info.mode = 0o600 if name in ('/etc/master.passwd', '/etc/spwd.db') else (0o644 if name.startswith('/etc/') else 0o555)
        archive.addfile(info, io.BytesIO(data))
root = w / 'oci'; (root / 'blobs/sha256').mkdir(parents=True)
def encode(x): return json.dumps(x, sort_keys=True, separators=(',', ':')).encode()
def blob(data, media):
    digest = hashlib.sha256(data).hexdigest(); (root / 'blobs/sha256' / digest).write_bytes(data)
    return {'digest': 'sha256:' + digest, 'size': len(data), 'mediaType': media}
data = raw.getvalue()
layer = blob(gzip.compress(data, mtime=0), 'application/vnd.oci.image.layer.v1.tar+gzip')
config = {'architecture': 'amd64', 'os': 'freebsd', 'config': {'Cmd': ['top'], 'Env': ['PATH=/bin:/usr/bin', 'TOP=-b -d infinity', 'TERM=dumb'], 'WorkingDir': '/'}, 'rootfs': {'type': 'layers', 'diff_ids': ['sha256:' + hashlib.sha256(data).hexdigest()]}}
cfg = blob(encode(config), 'application/vnd.oci.image.config.v1+json')
manifest = blob(encode({'schemaVersion': 2, 'mediaType': 'application/vnd.oci.image.manifest.v1+json', 'config': cfg, 'layers': [layer]}), 'application/vnd.oci.image.manifest.v1+json')
(root / 'index.json').write_bytes(encode({'schemaVersion': 2, 'manifests': [dict(manifest, annotations={'org.opencontainers.image.ref.name': 'v1'}, platform={'os': 'freebsd', 'architecture': 'amd64'})]}))
(root / 'oci-layout').write_bytes(encode({'imageLayoutVersion': '1.0.0'}))
r = {'result': 'BUILT; runtime qualification pending', 'scope': 'installed-host utility fixture, not coherent staged-world or published release image', 'manifest': manifest['digest'], 'input_sha256': inputs, 'host_uname': subprocess.check_output(['uname', '-a'], text=True).strip(), 'config': config, 'generated_identity_files': sorted(generated), 'generated_identity_sha256': generated, 'identity_generator': {'command': command, 'sha256': hashlib.sha256(generator.read_bytes()).hexdigest(), 'source_sha256': hashlib.sha256(master).hexdigest()}, 'layer_bytes': len(data), 'builder_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
(w / 'image.json').write_text(json.dumps(r, indent=2) + '\n')
print(json.dumps({'result': r['result'], 'manifest': r['manifest'], 'layer_bytes': r['layer_bytes']}))
