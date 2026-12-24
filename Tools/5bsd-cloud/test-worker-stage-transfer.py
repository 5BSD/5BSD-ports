#!/usr/bin/env python3.12
"""Exercise host-enumerated worker stage snapshot and safe extraction."""
import json
import os
from pathlib import Path
import copy
import base64
import hashlib
import io
import subprocess
import sys
import tempfile
import tarfile

from worker_provenance import stage_tree_digest

TOOL = Path(__file__).with_name('worker-stage-transfer.py')

with tempfile.TemporaryDirectory(prefix='worker-stage-transfer-') as temporary:
    base = Path(temporary)
    source = base / 'source'
    source.mkdir(mode=0o755)
    (source / 'private dir').mkdir(mode=0o700)
    secret = source / 'private dir' / 'payload'
    secret.write_bytes(b'owner and mode must survive\n')
    secret.chmod(0o4755)
    os.link(secret, source / 'hardlink')
    (source / 'sticky').mkdir(mode=0o1777)
    (source / 'sticky').chmod(0o1777)
    (source / '-leading').write_text('tar list entries beginning with dash are paths\n')
    (source / 'link').symlink_to('private dir/payload')
    archive, manifest_path = base / 'stage.tar', base / 'stage.json'
    subprocess.run([sys.executable, str(TOOL), 'create', '--source-root', str(source),
                    '--archive', str(archive), '--manifest', str(manifest_path)], check=True)
    manifest = json.loads(manifest_path.read_text())
    assert manifest['entries'] == 6
    assert manifest['source_filesystem']
    assert manifest['normalized_source_flags'] in ([], ['UF_ARCHIVE'])
    if manifest['normalized_source_flags']:
        assert manifest['source_filesystem'] == 'zfs'
        assert manifest['root_attributes']['flags'] == 0
        assert all(item['flags'] == 0 for item in manifest['attributes'])
    assert manifest['sha256'] == __import__('hashlib').sha256(
        json.dumps(manifest['records'], sort_keys=True, separators=(',', ':')).encode()
    ).hexdigest()
    # The transfer manifest sorts records by raw path bytes; build-bsd's
    # source-provenance receipt sorts the same records by encoded path_b64.
    # Both describe identical records, but their serialized digests differ
    # unless converted to the source-provenance ordering before comparison.
    source_order_records = sorted(manifest['records'], key=lambda item: item['path_b64'])
    source_order_digest = hashlib.sha256(json.dumps(source_order_records,
        sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    assert source_order_digest == stage_tree_digest(source)['sha256']
    assert source_order_digest != manifest['sha256'], 'fixture must exercise ordering difference'
    destination = base / 'guest-stage'
    subprocess.run([sys.executable, str(TOOL), 'extract', '--archive', str(archive),
                    '--manifest', str(manifest_path), '--destination', str(destination)], check=True)
    assert (destination / 'private dir' / 'payload').read_bytes() == secret.read_bytes()
    assert (destination / 'private dir').stat().st_mode & 0o7777 == 0o700
    assert (destination / 'private dir' / 'payload').stat().st_mode & 0o7777 == 0o4755
    assert os.stat(destination / 'hardlink').st_ino == os.stat(
        destination / 'private dir' / 'payload').st_ino
    assert (destination / 'sticky').stat().st_mode & 0o7777 == 0o1777
    assert os.readlink(destination / 'link') == 'private dir/payload'
    assert (destination / '-leading').read_text().startswith('tar list entries')
    with tarfile.open(archive, 'r:') as tar:
        members = tar.getmembers()
        assert any(item.islnk() for item in members), 'fixture should exercise a hardlink archive entry'
    subprocess.run([sys.executable, str(TOOL), 'verify', '--root', str(destination),
                    '--manifest', str(manifest_path)], check=True)
    pinned_manifest_sha = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    rewritten = json.loads(manifest_path.read_text())
    rewritten['source_filesystem'] = 'ufs'
    rewritten['normalized_source_flags'] = []
    rewritten_path = base / 'rewritten-stage.json'
    rewritten_path.write_text(json.dumps(rewritten))
    rewritten_dest = base / 'rewritten-stage'
    rejected_rewrite = subprocess.run([sys.executable, str(TOOL), 'extract',
        '--archive', str(archive), '--manifest', str(rewritten_path),
        '--destination', str(rewritten_dest), '--expected-manifest-sha256',
        pinned_manifest_sha], capture_output=True, text=True, check=False)
    assert rejected_rewrite.returncode == 2
    assert 'differs from explicit host pin' in rejected_rewrite.stderr
    assert not rewritten_dest.exists()
    (destination / 'private dir' / 'payload').write_bytes(b'tampered\n')
    mismatch = subprocess.run([sys.executable, str(TOOL), 'verify', '--root', str(destination),
        '--manifest', str(manifest_path)], capture_output=True, text=True, check=False)
    assert mismatch.returncode == 2 and 'snapshot mismatch: records' in mismatch.stderr

    # A traversal member must be rejected before tar extraction can write it.
    malicious = base / 'malicious.tar'
    with tarfile.open(malicious, 'w') as tar:
        member = tarfile.TarInfo('../escape')
        member.size = 1
        import io
        tar.addfile(member, io.BytesIO(b'x'))
    bad = dict(manifest)
    bad['archive_sha256'] = __import__('hashlib').sha256(malicious.read_bytes()).hexdigest()
    bad['archive_bytes'] = malicious.stat().st_size
    bad_manifest = base / 'bad.json'
    bad_manifest.write_text(json.dumps(bad))
    rejected = base / 'rejected'
    result = subprocess.run([sys.executable, str(TOOL), 'extract', '--archive', str(malicious),
        '--manifest', str(bad_manifest), '--destination', str(rejected)],
        capture_output=True, text=True, check=False)
    assert result.returncode == 2 and 'unsafe, duplicate, or unexpected' in result.stderr
    assert not (base / 'escape').exists()

    hardlink_to_symlink = base / 'hardlink-to-symlink.tar'
    with tarfile.open(archive, 'r:') as source_tar, tarfile.open(hardlink_to_symlink, 'w:') as bad_tar:
        for original in source_tar.getmembers():
            member = copy.copy(original)
            data = source_tar.extractfile(original) if original.isfile() else None
            if member.islnk():
                member.type = tarfile.LNKTYPE
                member.linkname = 'link'
                member.size = 0
                data = None
            bad_tar.addfile(member, data)
    bad_link_manifest = json.loads(manifest_path.read_text())
    bad_link_manifest['archive_sha256'] = __import__('hashlib').sha256(
        hardlink_to_symlink.read_bytes()).hexdigest()
    bad_link_manifest['archive_bytes'] = hardlink_to_symlink.stat().st_size
    bad_link_path = base / 'hardlink-to-symlink.json'
    bad_link_path.write_text(json.dumps(bad_link_manifest))
    bad_link_dest = base / 'bad-link-dest'
    bad_link_result = subprocess.run([sys.executable, str(TOOL), 'extract',
        '--archive', str(hardlink_to_symlink), '--manifest', str(bad_link_path),
        '--destination', str(bad_link_dest)], capture_output=True, text=True, check=False)
    assert bad_link_result.returncode == 2 and 'unsafe hardlink target' in bad_link_result.stderr
    assert not bad_link_dest.exists()

    # bsdtar cannot extract a forward-ordered hardlink reliably. Reject it
    # before creating the destination, even when the manifest is well formed.
    forward_archive = base / 'forward-hardlink.tar'
    payload = b'x'
    with tarfile.open(forward_archive, 'w:') as tar:
        root_info = tarfile.TarInfo('.')
        root_info.type, root_info.mode = tarfile.DIRTYPE, 0o755
        root_info.uid, root_info.gid = os.getuid(), os.getgid()
        tar.addfile(root_info)
        link_info = tarfile.TarInfo('a-link')
        link_info.type, link_info.linkname = tarfile.LNKTYPE, 'z-target'
        link_info.mode, link_info.uid, link_info.gid = 0o644, os.getuid(), os.getgid()
        tar.addfile(link_info)
        target_info = tarfile.TarInfo('z-target')
        target_info.mode, target_info.uid, target_info.gid = 0o644, os.getuid(), os.getgid()
        target_info.size = len(payload)
        tar.addfile(target_info, io.BytesIO(payload))
    paths = ['a-link', 'z-target']
    records = [{'mode': 0o644, 'path_b64': base64.b64encode(p.encode()).decode(),
                'type': 'file', 'size': 1, 'sha256': hashlib.sha256(payload).hexdigest()}
               for p in paths]
    attrs = [{'path_b64': record['path_b64'], 'uid': os.getuid(), 'gid': os.getgid(), 'flags': 0}
             for record in records]
    forward_manifest = {'entries': 2, 'records': records, 'attributes': attrs,
        'sha256': hashlib.sha256(json.dumps(records, sort_keys=True,
            separators=(',', ':')).encode()).hexdigest(),
        'root_attributes': {'mode': 0o755, 'uid': os.getuid(), 'gid': os.getgid(), 'flags': 0},
        'source_filesystem': 'testfs', 'normalized_source_flags': [],
        'archive_sha256': hashlib.sha256(forward_archive.read_bytes()).hexdigest(),
        'archive_bytes': forward_archive.stat().st_size}
    forward_manifest_path = base / 'forward-hardlink.json'
    forward_manifest_path.write_text(json.dumps(forward_manifest))
    forward_dest = base / 'forward-dest'
    forward_result = subprocess.run([sys.executable, str(TOOL), 'extract',
        '--archive', str(forward_archive), '--manifest', str(forward_manifest_path),
        '--destination', str(forward_dest)], capture_output=True, text=True, check=False)
    assert forward_result.returncode == 2 and 'forward hardlink target is unsupported' in forward_result.stderr
    assert not forward_dest.exists()

    # The ZFS workaround is deliberately limited to a uniform UF_ARCHIVE bit.
    # A mixed or additional flag set cannot be normalized as filesystem noise.
    spec = __import__('importlib.util').util.spec_from_file_location('stage_xfer', TOOL)
    stage_xfer = __import__('importlib.util').util.module_from_spec(spec)
    spec.loader.exec_module(stage_xfer)
    synthetic = {'attributes': [{'flags': 0x800}, {'flags': 0x800}],
        'root_attributes': {'flags': 0x800}}
    normalized = stage_xfer.source_filesystem_policy(copy.deepcopy(synthetic), 'zfs')
    assert normalized['normalized_source_flags'] == ['UF_ARCHIVE']
    assert [item['flags'] for item in normalized['attributes']] == [0, 0]
    assert normalized['root_attributes']['flags'] == 0
    mixed = {'attributes': [{'flags': 0x800}, {'flags': 0x802}],
        'root_attributes': {'flags': 0x800}}
    kept = stage_xfer.source_filesystem_policy(copy.deepcopy(mixed), 'zfs')
    assert kept['normalized_source_flags'] == []
    assert [item['flags'] for item in kept['attributes']] == [0x800, 0x802]
    assert kept['root_attributes']['flags'] == 0x800
    explicit = stage_xfer.source_filesystem_policy(copy.deepcopy(mixed), 'ufs')
    assert explicit['normalized_source_flags'] == []
    assert [item['flags'] for item in explicit['attributes']] == [0x800, 0x802]

    # Rehashing a modified manifest must not make a normalized path acceptable.
    for invalid_path in ('private//dir/payload', 'private/./dir/payload', '../escape'):
        tampered = json.loads(manifest_path.read_text())
        item = next(x for x in tampered['records'] if x['type'] == 'file')
        encoded = __import__('base64').b64encode(invalid_path.encode()).decode()
        old = item['path_b64']
        item['path_b64'] = encoded
        matching = next(x for x in tampered['attributes'] if x['path_b64'] == old)
        matching['path_b64'] = encoded
        tampered['records'].sort(key=lambda x: __import__('base64').b64decode(x['path_b64']))
        tampered['attributes'].sort(key=lambda x: __import__('base64').b64decode(x['path_b64']))
        tampered['sha256'] = __import__('hashlib').sha256(json.dumps(
            tampered['records'], sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        tampered_path = base / 'tampered.json'
        tampered_path.write_text(json.dumps(tampered))
        no_extract = base / ('reject-' + str(len(invalid_path)))
        outcome = subprocess.run([sys.executable, str(TOOL), 'extract', '--archive', str(archive),
            '--manifest', str(tampered_path), '--destination', str(no_extract)],
            capture_output=True, text=True, check=False)
        assert outcome.returncode == 2 and ('unsafe relative' in outcome.stderr
               or 'non-canonical path' in outcome.stderr)
        assert not no_extract.exists()
# Exercise the port-input snapshot extraction path used for frozen port trees.
port_root = base / 'port-origin'
(port_root / 'sysutils' / 'demo').mkdir(parents=True)
(port_root / 'sysutils' / 'demo' / 'Makefile').write_text('PORTNAME=demo\n')
port_bytes = (port_root / 'sysutils' / 'demo' / 'Makefile').read_bytes()
port_rel = 'sysutils/demo/Makefile'
port_archive = base / 'ports.tar'
with tarfile.open(port_archive, 'w:') as tar:
    tar.add(port_root / port_rel, arcname=port_rel, recursive=False)
port_manifest = {'schema': 1, 'origins': ['sysutils/demo'],
    'entries': [{'path': port_rel, 'size': len(port_bytes),
                 'sha256': hashlib.sha256(port_bytes).hexdigest()}],
    'archive_sha256': hashlib.sha256(port_archive.read_bytes()).hexdigest()}
port_manifest_path = base / 'ports.json'
port_manifest_path.write_text(json.dumps(port_manifest))
port_dest = base / 'ports-dest'
subprocess.run([sys.executable, str(TOOL), 'ports-extract', '--archive',
    str(port_archive), '--manifest', str(port_manifest_path), '--destination',
    str(port_dest)], check=True)
assert (port_dest / port_rel).read_bytes() == port_bytes
for invalid in ('sysutils/demo/../escape', '/sysutils/demo/file'):
    malformed = copy.deepcopy(port_manifest)
    malformed['entries'][0]['path'] = invalid
    malformed_path = base / 'invalid-ports.json'
    malformed_path.write_text(json.dumps(malformed))
    outcome = subprocess.run([sys.executable, str(TOOL), 'ports-extract',
        '--archive', str(port_archive), '--manifest', str(malformed_path),
        '--destination', str(base / 'invalid-ports-dest')],
        capture_output=True, text=True, check=False)
    assert outcome.returncode == 2 and not (base / 'invalid-ports-dest').exists()

print('worker stage and port transfer snapshots, metadata/content verification, and archive path safety: PASS')
