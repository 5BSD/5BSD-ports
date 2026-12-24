#!/usr/bin/env python3.12
"""Test immutable bootstrap pins and generated fixture provenance inputs."""
import base64
import hashlib
import json
import re
import runpy
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import linux_control_plane_pins as pins

tools = Path(__file__).parent
bootstrap = (tools / 'linux-control-plane-bootstrap.sh').read_text()
assert 'apt_snapshot=' + pins.APT_SNAPSHOT in bootstrap
assert 'apt-get "${apt_opts[@]}" update --snapshot "$apt_snapshot"' in bootstrap
assert 'apt-get "${apt_opts[@]}" install -y --no-install-recommends --snapshot "$apt_snapshot"' in bootstrap
assert '-o Dir::Etc::sourceparts=-' in bootstrap
assert '-o Dir::State::lists="$apt_lists"' in bootstrap
assert '-o APT::Update::Error-Mode=any' in bootstrap
assert 'apt-get "${apt_opts[@]}" --simulate --no-install-recommends' in bootstrap
assert 'systemctl mask --runtime apt-daily.timer apt-daily-upgrade.timer' in bootstrap
assert 'systemctl stop apt-daily.timer apt-daily-upgrade.timer' in bootstrap
assert 'state=$(systemctl show --property=ActiveState --value "$1") || return 1' in bootstrap
assert 'case "$state" in inactive|failed)' in bootstrap
assert 'systemctl mask --runtime apt-daily.service apt-daily-upgrade.service' in bootstrap
assert 'systemctl stop apt-daily.service' not in bootstrap
assert 'installed-packages.tsv.sha256' in bootstrap
assert 'audit=$(dpkg --audit) || return 1' in bootstrap
assert bootstrap.count('check_dpkg_clean') == 3
audit_fn = re.search(r'check_dpkg_clean\(\) \{.*?\n\}', bootstrap, re.S)
assert audit_fn
for dpkg_mock, expected in [
    ('dpkg() { return 0; }', 0),
    ("dpkg() { echo 'package has incomplete configuration'; return 0; }", 1),
    ('dpkg() { return 2; }', 1),
]:
    result = subprocess.run(['bash', '-c', dpkg_mock + '\n' + audit_fn.group(0) + '\ncheck_dpkg_clean'],
                            text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert result.returncode == expected, (result.returncode, result.stdout, result.stderr)
assert "${db:Status-Status}\\t${binary:Package}\\t${Version}\\n" in bootstrap
assert '$1 == "installed"' in bootstrap
assert 'mktemp "/usr/local/bin/.${name}.XXXXXX"' in bootstrap
assert 'sha256sum -c -' in bootstrap
assert 'mv -f "$tmp" "/usr/local/bin/$name"' in bootstrap
assert bootstrap.index('sha256sum -c -') < bootstrap.index('mv -f "$tmp"')
for package, version in pins.APT_PACKAGES.items():
    assert f'{package}={version}' in bootstrap
    assert f"dpkg-query -W -f='${{Version}}' {package})" in bootstrap
for name, digest in pins.KUBERNETES_BINARY_SHA256.items():
    assert f'{name}) expected={digest} ;;' in bootstrap
assert pins.KUBERNETES_VERSION in bootstrap
subprocess.run(['bash', '-n', str(tools / 'linux-control-plane-bootstrap.sh')], check=True)

with tempfile.TemporaryDirectory(prefix='linux-cp-pins-') as temp:
    root = Path(temp)
    image = root / 'image.qcow2'
    image.write_bytes(b'test image bytes')
    work = root / 'fixture'
    digest = hashlib.sha256(image.read_bytes()).hexdigest()

    def fake_run(cmd, **kwargs):
        if cmd[0] == 'ssh-keygen':
            key = Path(cmd[-1])
            key.write_text('TEST-PRIVATE-KEY\n')
            key.chmod(0o600)
            blob = (len(b'ssh-ed25519').to_bytes(4, 'big') + b'ssh-ed25519' +
                    (32).to_bytes(4, 'big') + bytes(range(32)))
            Path(str(key) + '.pub').write_text(
                'ssh-ed25519 ' + base64.b64encode(blob).decode() + ' TEST-ONLY\n')
        elif cmd[0] in ('makefs', 'qemu-img'):
            Path(cmd[-2]).touch()
        else:
            raise AssertionError(cmd)
        return subprocess.CompletedProcess(cmd, 0)

    original = Path.is_relative_to

    def allow_test_fixture(self, other):
        if Path(other) == Path('/usr/obj') and original(self, root):
            return True
        return original(self, other)

    with patch.object(Path, 'is_relative_to', allow_test_fixture), \
         patch('subprocess.run', side_effect=fake_run), \
         patch.object(sys, 'argv', [str(tools / 'prepare-linux-control-plane.py'),
                                    '--work', str(work), '--image', str(image),
                                    '--sha256', digest]):
        runpy.run_path(str(tools / 'prepare-linux-control-plane.py'), run_name='__main__')

    inputs = json.loads((work / 'inputs.json').read_text())
    assert inputs['apt_snapshot'] == pins.APT_SNAPSHOT
    assert inputs['apt_packages'] == pins.APT_PACKAGES
    assert inputs['apt_inrelease_sha256'] == pins.APT_INRELEASE_SHA256
    assert inputs['apt_main_amd64_packages_xz_sha256'] == pins.APT_MAIN_AMD64_PACKAGES_XZ_SHA256
    assert inputs['kubernetes_version'] == pins.KUBERNETES_VERSION
    assert inputs['kubernetes_binary_sha256'] == pins.KUBERNETES_BINARY_SHA256
    assert inputs['kubernetes_signature_verification'].startswith('not_verified_locally')
    cloud = json.loads((work / 'seed/user-data').read_text().split('\n', 1)[1])
    assert cloud['package_update'] is False
    assert cloud['package_upgrade'] is False
    assert cloud['package_reboot_if_required'] is False
    bootcmd = cloud['bootcmd'][0]
    assert bootcmd[:2] == ['bash', '-c']
    assert 'systemctl mask --runtime apt-daily.timer apt-daily-upgrade.timer' in bootcmd[2]
    assert bootcmd[2].index('systemctl mask --runtime apt-daily.timer') < bootcmd[2].index('systemctl stop apt-daily.timer')
    assert bootcmd[2].index('systemctl stop apt-daily.timer') < bootcmd[2].index('systemctl show --property=ActiveState')
    assert 'systemctl mask --runtime apt-daily.service apt-daily-upgrade.service' in bootcmd[2]
    assert 'case "$state" in inactive|failed)' in bootcmd[2]
    assert bootcmd[2].count('apt_service_inactive apt-daily') == 4
    assert '--now' not in bootcmd[2] and 'systemctl stop apt-daily.service' not in bootcmd[2]

    count_path = str(root / 'apt-service-count')
    mock = r'''systemctl() {
      case "$1" in
        mask|stop) return 0 ;;
        show)
          unit=${@: -1}
          case "$unit" in
            apt-daily.service)
              apt_count=$(cat @COUNTFILE@ 2>/dev/null || echo 0)
              apt_count=$((apt_count + 1)); echo "$apt_count" >@COUNTFILE@
              if [ "$apt_count" -eq 1 ]; then echo activating; else echo inactive; fi ;;
            apt-daily-upgrade.service) echo inactive ;;
            *) return 2 ;;
          esac ;;
        *) return 2 ;;
      esac
    }
    sleep() { :; }
    seq() { echo '1 2'; }
    '''.replace('@COUNTFILE@', count_path)
    result = subprocess.run(['bash', '-c', mock + bootcmd[2]], text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert result.returncode == 0, (result.returncode, result.stdout, result.stderr)

    bad_state_mock = r'''systemctl() {
      case "$1" in mask|stop) return 0 ;; show) echo unknown; return 0 ;; *) return 2 ;; esac
    }
    sleep() { :; }
    seq() { echo '599 600'; }
    '''
    result = subprocess.run(['bash', '-c', bad_state_mock + bootcmd[2]], text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert result.returncode == 75, (result.returncode, result.stdout, result.stderr)

    query_error_mock = r'''systemctl() {
      case "$1" in mask|stop) return 0 ;; show) return 2 ;; *) return 2 ;; esac
    }
    sleep() { :; }
    seq() { echo '599 600'; }
    '''
    result = subprocess.run(['bash', '-c', query_error_mock + bootcmd[2]], text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert result.returncode == 75, (result.returncode, result.stdout, result.stderr)
    payload = {entry['path']: entry['content'] for entry in cloud['write_files']}
    assert payload['/usr/local/sbin/bootstrap-control-plane'] == bootstrap

print('PASS: fixed Ubuntu snapshot, package versions, Kubernetes digests, generated receipt pins; no VM or network used')
