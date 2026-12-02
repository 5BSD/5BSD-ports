#!/usr/bin/env python3.12
"""Test exact worker-builder closure snapshotting and host-pinned transfer."""
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

TOOL = Path(__file__).with_name('worker-stage-transfer.py')
spec = importlib.util.spec_from_file_location('worker_stage_transfer', TOOL)
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)

with tempfile.TemporaryDirectory(prefix='worker-builder-transfer-') as temporary:
    root = Path(temporary)
    source = root / 'source'
    source.mkdir()
    files = {
        'build-worker.py': "BUILDER_INPUTS = ('build-worker.py', 'helper.py', 'guest-worker.sh')\n",
        'helper.py': 'VALUE = 7\n',
        'guest-worker.sh': '#!/bin/sh\nexit 0\n',
    }
    for name, content in files.items():
        path = source / name
        path.write_text(content)
        if name.endswith('.sh'):
            path.chmod(0o755)
    archive, manifest_path = root / 'builder.tar', root / 'builder.json'
    subprocess.run([sys.executable, str(TOOL), 'create-builder', '--source-root', str(source),
                    '--archive', str(archive), '--manifest', str(manifest_path)], check=True)
    manifest = json.loads(manifest_path.read_text())
    pin = manifest['inputs_sha256']
    assert manifest['inputs'] == list(files)
    destination = root / 'guest-builder'
    subprocess.run([sys.executable, str(TOOL), 'builder-extract', '--archive', str(archive),
                    '--manifest', str(manifest_path), '--destination', str(destination),
                    '--expected-inputs-sha256', pin], check=True)
    subprocess.run([sys.executable, str(TOOL), 'verify-builder', '--root', str(destination),
                    '--manifest', str(manifest_path),
                    '--expected-inputs-sha256', pin], check=True)
    assert (destination / 'guest-worker.sh').stat().st_mode & 0o777 == 0o755

    # A replacement archive and self-consistent replacement manifest still fail
    # when the separately pinned digest from the original create step is used.
    changed = root / 'changed'
    changed.mkdir()
    for name, content in files.items():
        (changed / name).write_text(content.replace('VALUE = 7', 'VALUE = 8'))
    changed_archive, changed_manifest = root / 'changed.tar', root / 'changed.json'
    subprocess.run([sys.executable, str(TOOL), 'create-builder', '--source-root', str(changed),
                    '--archive', str(changed_archive), '--manifest', str(changed_manifest)], check=True)
    replacement = json.loads(changed_manifest.read_text())
    assert replacement['inputs_sha256'] != pin
    rejected = subprocess.run([sys.executable, str(TOOL), 'builder-extract',
        '--archive', str(changed_archive), '--manifest', str(changed_manifest),
        '--destination', str(root / 'rejected'), '--expected-inputs-sha256', pin],
        capture_output=True, text=True, check=False)
    assert rejected.returncode == 2 and 'host-pinned digest' in rejected.stderr
    assert not (root / 'rejected').exists()
    replacement_verify = subprocess.run([sys.executable, str(TOOL), 'verify-builder',
        '--root', str(changed), '--manifest', str(changed_manifest),
        '--expected-inputs-sha256', pin], capture_output=True, text=True, check=False)
    assert replacement_verify.returncode == 2 and 'host-pinned digest' in replacement_verify.stderr

    # Manifest tampering without recomputing the digest is rejected.
    tampered = dict(manifest)
    tampered['records'] = [dict(record) for record in manifest['records']]
    tampered['records'][1]['sha256'] = hashlib.sha256(b'forged').hexdigest()
    tampered_path = root / 'tampered.json'
    tampered_path.write_text(json.dumps(tampered))
    bad = subprocess.run([sys.executable, str(TOOL), 'builder-extract', '--archive', str(archive),
        '--manifest', str(tampered_path), '--destination', str(root / 'tampered-dest'),
        '--expected-inputs-sha256', pin], capture_output=True, text=True, check=False)
    assert bad.returncode == 2 and 'manifest digest mismatch' in bad.stderr
    assert not (root / 'tampered-dest').exists()

    # The transfer CLI validates locally, uses strict SSH host checking and
    # carries the independent digest pin into the guest extraction command.
    captured = []
    args = SimpleNamespace(host='127.0.0.1', user='root', identity='/tmp/key',
        known_hosts='/tmp/known_hosts', port=25429, remote_dir='/mnt/workdisk/builder-r1',
        destination='/mnt/workdisk/builder-inputs-r1', archive=str(archive),
        manifest=str(manifest_path), kind='builder', expected_inputs_sha256=pin)
    with patch.object(module.subprocess, 'run', side_effect=lambda argv, **kw: captured.append(argv)):
        module.transfer(args)
    assert len(captured) == 5
    remote_command = captured[-1][-1]
    assert 'StrictHostKeyChecking=yes' in captured[-1]
    for option in ('IdentitiesOnly=yes', 'ForwardAgent=no', 'ClearAllForwardings=yes',
                   'GlobalKnownHostsFile=/dev/null'):
        assert option in captured[-1], option
    assert '-F' in captured[-1] and '/dev/null' in captured[-1]
    assert 'IdentitiesOnly=yes' in captured[1]
    assert '--expected-inputs-sha256 ' + pin in remote_command
    assert 'builder-extract' in remote_command
    args.archive, args.manifest = str(changed_archive), str(changed_manifest)
    with patch.object(module.subprocess, 'run') as transfer_calls:
        try:
            module.transfer(args)
        except ValueError as error:
            assert 'explicit host pin' in str(error)
        else:
            raise AssertionError('transfer accepted a replacement bundle under the old host pin')
        transfer_calls.assert_not_called()

print('worker builder closure creation, pinned extraction, tamper rejection, and strict-SSH transfer: PASS')
