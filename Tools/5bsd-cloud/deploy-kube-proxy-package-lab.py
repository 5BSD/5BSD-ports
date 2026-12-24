#!/usr/bin/env python3.12
"""Scoped kube-proxy package replacement on an explicitly identified lab worker."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import uuid


def require(value, message):
    if not value: raise RuntimeError(message)

def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()

def verify(report_path, ports):
    report = json.loads(report_path.read_text())
    require(report['result'] == 'PASS' and report['package_payload'] == 'PASS', 'completed package qualification required')
    for target in ('checksum', 'patch', 'test', 'stage', 'check-plist', 'package'):
        require(report.get(target) == 'PASS' and (report_path.parent/(target+'.log')).is_file(), 'missing qualification stage/log: '+target)
    require(report['test_packages'] == ['./pkg/proxy/pf'], 'PF package tests required')
    builder = Path(__file__).with_name('build-kube-proxy-package.py')
    require(sha(builder) == report['builder_sha256'] and sha(report_path.parent/'builder.py') == report['builder_sha256'], 'builder provenance changed')
    spec = importlib.util.spec_from_file_location('proxy_builder', builder)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    require(module.inputs(ports/'sysutils/kube-proxy') == report['port_inputs'], 'port inputs changed')
    package = Path(report['package_path']).resolve()
    require(package.is_relative_to('/usr/obj') and sha(package) == report['package_sha256'], 'package identity mismatch')
    require(sha(Path(report['binary_path'])) == report['binary_sha256'], 'staged binary identity mismatch')
    payload = subprocess.check_output(['tar', '-xOf', str(package), '/usr/local/bin/kube-proxy'])
    require(hashlib.sha256(payload).hexdigest() == report['binary_sha256'], 'package payload identity mismatch')
    manifest = json.loads(subprocess.check_output(['tar', '-xOf', str(package), '+COMPACT_MANIFEST']))
    require(manifest['name'] == 'kube-proxy' and manifest['origin'] == 'sysutils/kube-proxy' and manifest['prefix'] == '/usr/local', 'unexpected package identity')
    require(not manifest.get('scripts') and not manifest.get('deps'), 'scripts/dependencies outside scoped package replacement')
    names = subprocess.check_output(['tar', '-tf', str(package)], text=True).splitlines()
    allowed = {'+MANIFEST', '+COMPACT_MANIFEST', '/usr/local/bin/kube-proxy', '/usr/local/etc/rc.d/kube_proxy', '/usr/local/share/sbom/pc/kube-proxy.pc', '/usr/local/share/licenses/'}
    prefix = '/usr/local/share/licenses/kube-proxy-'+manifest['version']+'/'
    require(all(name in allowed or (name.startswith(prefix) and '..' not in name.split('/')) for name in names), 'package contains unrelated paths')
    require(names.count('/usr/local/bin/kube-proxy') == names.count('/usr/local/etc/rc.d/kube_proxy') == 1, 'unique binary/rc payload required')
    return {'report_sha256': sha(report_path), 'package_path': str(package), 'package_sha256': report['package_sha256'],
            'binary_sha256': report['binary_sha256'], 'version': manifest['version'], 'abi': manifest['abi']}


def validate(config):
    for field in ('hostuuid', 'hostname', 'node'):
        require(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.-]*', config[field]), 'invalid '+field)
    require(config['install_mode'] in ('package', 'payload'), 'explicit package or payload install mode required')
    for field in (('current_binary_sha256', 'pkg_sha256') if config['install_mode'] == 'package' else ('current_binary_sha256',)):
        require(re.fullmatch(r'[0-9a-f]{64}', config[field]), 'invalid '+field)
    tool = config['kubectl']
    require(tool['mode'] in ('stage', 'installed'), 'explicit kubectl staging or installed-tool mode required')
    require(re.fullmatch(r'[0-9a-f]{64}', tool['sha256']), 'pinned kubectl SHA256 required')
    require(tool['path'].startswith('/') and re.fullmatch(r'[/A-Za-z0-9_.-]+', tool['path']), 'absolute kubectl artifact/tool path required')
    if tool['mode'] == 'stage': require(Path(tool['path']).resolve().is_relative_to('/usr/obj'), 'staged kubectl source must be under /usr/obj')
    require(config['start_mode'] in ('daemon', 'rc'), 'explicit existing daemon or rc start mode required')
    if config['install_mode'] == 'package':
        require(config['pkg_path'].startswith('/') and re.fullmatch(r'[/A-Za-z0-9_.-]+', config['pkg_path']), 'absolute pkg-static path required')
    for field in ('key', 'known_hosts'):
        require(Path(config[field]).resolve().is_relative_to('/usr/obj'), 'lab SSH inputs must be under /usr/obj')
    require(1024 <= config['ssh_port'] <= 65535, 'unprivileged lab SSH port required')


def identity_guard(config):
    return '\n'.join(['test -f /tests/5bsd-cloud-disposable',
                      'test "$(sysctl -n kern.hostuuid)" = '+shlex.quote(config['hostuuid']),
                      'test "$(hostname)" = '+shlex.quote(config['hostname']),
                      'test "$(sysctl -n kern.mac_capability_isolation.enforce)" = 1'])


def script(config, proof, remote):
    expected = '/usr/local/bin/kube-proxy --config=/usr/local/etc/kubernetes/kube-proxy.yaml --hostname-override='+config['node']+' --v=2'
    start = 'service kube_proxy onestart' if config['start_mode'] == 'rc' else '/usr/sbin/daemon -f -H -o /var/log/kube_proxy.log -p /var/run/kube_proxy.pid '+shlex.quote('/usr/local/bin/kube-proxy')+' --config=/usr/local/etc/kubernetes/kube-proxy.yaml --hostname-override='+shlex.quote(config['node'])+' --v=2'
    rc_guard = ''
    if config['start_mode'] == 'rc':
        rc_guard = '''(
. /etc/rc.subr
name=kube_proxy
load_rc_config "$name"
test "${kube_proxy_config:-/usr/local/etc/kubernetes/kube-proxy.yaml}" = /usr/local/etc/kubernetes/kube-proxy.yaml
test "${kube_proxy_flags:-}" = __FLAGS__
)'''.replace('__FLAGS__', shlex.quote('--hostname-override='+config['node']+' --v=2'))
    text = r'''#!/bin/sh
set -eu
umask 077
PATH=/sbin:/bin:/usr/sbin:/usr/bin:/usr/local/sbin:/usr/local/bin
export PATH
__GUARD__
d=__DIR__
expected=__EXPECTED__
mode=__MODE__
pkg=__PKG__
kubectl=__KUBECTL__
test "$(sha256 -q "$kubectl")" = __KUBECTL_SHA__
__KUBECTL_MODE__
test -x "$kubectl"
if test "$mode" = package; then test "$(sha256 -q "$pkg")" = __PKG_TOOL_SHA__; fi
test "$(sha256 -q "$d/proxy.pkg")" = __ARCHIVE_SHA__
test "$(sha256 -q /usr/local/bin/kube-proxy)" = __OLD_SHA__
test ! -L /usr/local/bin/kube-proxy
test ! -e /usr/local/bin/.kube-proxy.deploy
__RC_GUARD__
pkgcmd() { timeout -k 10 180 "$pkg" -o REPOS_DIR=/nonexistent -o HANDLE_RC_SCRIPTS=false "$@"; }
proxy_pid() {
 pid=$(cat /var/run/kube_proxy.pid)
 case "$pid" in ''|*[!0-9]*) return 1;; esac
 test "$(ps -p "$pid" -o command=)" = "$expected"
 test "$(pgrep -x kube-proxy)" = "$pid"
}
start_proxy() {
 __START__
 count=0
 until proxy_pid; do
  count=$((count + 1)); test "$count" -le 30 || return 1
  sleep 2
 done
}
stop_proxy() {
 proxy_pid || return 1
 kill -TERM "$pid"
 count=0
 while kill -0 "$pid" 2>/dev/null; do
  count=$((count + 1)); test "$count" -le 30 || return 1
  sleep 2
 done
 # Do not replace a binary while any proxy still runs.
 set +e
 pgrep -x kube-proxy >/dev/null
 status=$?
 set -e
 test "$status" = 1
}
config_hashes() {
 for f in /etc/pf.conf /etc/rc.conf /etc/rc.conf.local /etc/rc.conf.d/kube_proxy /usr/local/etc/rc.conf.d/kube_proxy /usr/local/etc/kubernetes/kube-proxy.yaml /usr/local/etc/kubernetes/kube-proxy.kubeconfig /usr/local/etc/kubernetes/kube-proxy.token; do
  if test -f "$f"; then sha256 "$f"; else echo "ABSENT $f"; fi
 done
}
preserve_check() {
 config_hashes > "$d/config.after.sha256" || return 1
 cmp -s "$d/config.before.sha256" "$d/config.after.sha256" || return 1
 # Modern PF includes match/pass nat-to/rdr-to in the unified IP ruleset.
 pfctl -sr > "$d/root-rules.after" || return 1
 cmp -s "$d/root-rules.before" "$d/root-rules.after" || return 1
 ps -p "$kubelet_pid" -o lstart= -o command= > "$d/kubelet.after" || return 1
 cmp -s "$d/kubelet.before" "$d/kubelet.after" || return 1
 test "$(pgrep -x kubelet)" = "$kubelet_pid" || return 1
 pfctl -si | grep -q '^Status: Enabled' || return 1
}
proxy_pid
mkdir /var/run/5bsd-kube-proxy-deploy.lock
stopped=0
installed=0
finish() {
 status=$?
 trap - EXIT HUP INT TERM
 if test "$status" -ne 0; then
  echo DEPLOY_FAILED > "$d/status"
  if test "$stopped" = 1; then
   # Refuse broad process killing or restoration while an unknown proxy runs.
   set +e
   (
    set -e
    set +e
    pgrep -x kube-proxy >/dev/null
    running=$?
    set -e
    case "$running" in 0) stop_proxy;; 1) :;; *) exit 1;; esac
    if test "$installed" = 1; then
     if test "$mode" = package; then pkgcmd add -I -f "$oldpkg";
     else cp -p "$d/backup/proxy.binary" /usr/local/bin/.kube-proxy.deploy; mv -f /usr/local/bin/.kube-proxy.deploy /usr/local/bin/kube-proxy; fi
    fi
    test "$(sha256 -q /usr/local/bin/kube-proxy)" = __OLD_SHA__
    if test "$mode" = package; then test "$(pkgcmd query '%v' kube-proxy)" = "$oldversion"; fi
    start_proxy
    preserve_check
   ) > "$d/rollback.log" 2>&1
   rollback=$?
   set -e
   if test "$rollback" = 0; then echo ROLLED_BACK_PROCESS_STARTED >> "$d/status"; else echo ROLLBACK_FAILED_INSPECT >> "$d/status"; fi
  fi
 fi
 rmdir /var/run/5bsd-kube-proxy-deploy.lock
 exit "$status"
}
trap finish EXIT
trap 'exit 1' HUP INT TERM
kubelet_pid=$(pgrep -x kubelet)
case "$kubelet_pid" in ''|*[!0-9]*) exit 1;; esac
ps -p "$kubelet_pid" -o lstart= -o command= > "$d/kubelet.before"
config_hashes > "$d/config.before.sha256"
pfctl -sr > "$d/root-rules.before"
pfctl -si | grep -q '^Status: Enabled'
mkdir "$d/backup"
# Keep credential backups ONLY on the marked worker, in this mode-0700 directory.
for f in /etc/pf.conf /etc/rc.conf /etc/rc.conf.local /etc/rc.conf.d/kube_proxy /usr/local/etc/rc.conf.d/kube_proxy /usr/local/etc/kubernetes/kube-proxy.yaml /usr/local/etc/kubernetes/kube-proxy.kubeconfig /usr/local/etc/kubernetes/kube-proxy.token; do
 if test -f "$f"; then mkdir -p "$d/backup$(dirname "$f")"; cp -p "$f" "$d/backup$f"; fi
done
tar -xOf "$d/proxy.pkg" /usr/local/bin/kube-proxy > "$d/new.binary"
test "$(sha256 -q "$d/new.binary")" = __NEW_SHA__
if test "$mode" = package; then
oldversion=$(pkgcmd query '%v' kube-proxy)
test "$(pkgcmd query '%o' kube-proxy)" = sysutils/kube-proxy
test -z "$(pkgcmd query '%dn' kube-proxy)"
pkgcmd create -o "$d/backup" kube-proxy
set -- "$d"/backup/kube-proxy-*.pkg
test "$#" = 1; oldpkg=$1; test -f "$oldpkg"
tar -xOf "$oldpkg" /usr/local/bin/kube-proxy > "$d/backup/proxy.binary"
test "$(sha256 -q "$d/backup/proxy.binary")" = __OLD_SHA__
sha256 "$oldpkg" > "$d/backup/package.sha256"
else
 cp -p /usr/local/bin/kube-proxy "$d/backup/proxy.binary"
 test "$(sha256 -q "$d/backup/proxy.binary")" = __OLD_SHA__
fi
# Read-only authentication/authorization check using existing proxy credentials.
# Do not export credentials, refresh tokens, or mistake this for proxy sync proof.
"$kubectl" --kubeconfig=/usr/local/etc/kubernetes/kube-proxy.kubeconfig --request-timeout=30s get services --all-namespaces -o name > "$d/services.before"
"$kubectl" --kubeconfig=/usr/local/etc/kubernetes/kube-proxy.kubeconfig --request-timeout=30s get endpointslices --all-namespaces -o name > "$d/endpointslices.before"
stopped=1
stop_proxy
installed=1
if test "$mode" = package; then pkgcmd add -I -f "$d/proxy.pkg";
else
 test ! -e /usr/local/bin/.kube-proxy.deploy
 install -m 0555 -o root -g wheel "$d/new.binary" /usr/local/bin/.kube-proxy.deploy
 mv -f /usr/local/bin/.kube-proxy.deploy /usr/local/bin/kube-proxy
fi
test "$(sha256 -q /usr/local/bin/kube-proxy)" = __NEW_SHA__
if test "$mode" = package; then test "$(pkgcmd query '%v' kube-proxy)" = __NEW_VERSION__; fi
start_proxy
"$kubectl" --kubeconfig=/usr/local/etc/kubernetes/kube-proxy.kubeconfig --request-timeout=30s get services --all-namespaces -o name > "$d/services.after"
"$kubectl" --kubeconfig=/usr/local/etc/kubernetes/kube-proxy.kubeconfig --request-timeout=30s get endpointslices --all-namespaces -o name > "$d/endpointslices.after"
preserve_check
pfctl -a 'cni-rdr/*' -sr > "$d/proxy-rules.after"
echo INSTALLED_AUTHENTICATED_PROCESS_STARTED > "$d/status"
cat "$d/status"
'''
    for key, value in {'GUARD': identity_guard(config), 'DIR': shlex.quote(remote), 'EXPECTED': shlex.quote(expected),
                       'KUBECTL': shlex.quote(remote+'/kubectl' if config['kubectl']['mode'] == 'stage' else config['kubectl']['path']),
                       'KUBECTL_SHA': config['kubectl']['sha256'],
                       'KUBECTL_MODE': 'chmod 0700 "$kubectl"' if config['kubectl']['mode'] == 'stage' else ':',
                       'MODE': config['install_mode'], 'PKG': shlex.quote(config.get('pkg_path', '')), 'PKG_TOOL_SHA': config.get('pkg_sha256', 'unused'), 'ARCHIVE_SHA': proof['package_sha256'],
                       'OLD_SHA': config['current_binary_sha256'], 'NEW_SHA': proof['binary_sha256'], 'NEW_VERSION': shlex.quote(proof['version']),
                       'RC_GUARD': rc_guard, 'START': start}.items(): text = text.replace('__'+key+'__', value)
    return text.replace('/usr/local/bin/.kube-proxy.deploy', '/usr/local/bin/.kube-proxy.deploy-'+remote.rsplit('-', 1)[1])


def ssh_options(config):
    return ['-i', config['key'], '-o', 'IdentitiesOnly=yes', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
            '-o', 'UserKnownHostsFile='+config['known_hosts'], '-o', 'ConnectTimeout=60']


def deploy(args, config, proof):
    tool = config['kubectl']
    if tool['mode'] == 'stage':
        require(sha(Path(tool['path'])) == tool['sha256'], 'local staged kubectl artifact hash mismatch')
    remote = '/tmp/5bsd-proxy-deploy-'+uuid.uuid4().hex
    generated = script(config, proof, remote)
    (args.work/'deploy.sh').write_text(generated)
    result = {'result': 'PREPARED', 'package': proof, 'worker': config, 'guest_directory': remote,
              'synchronization_verified': False, 'traffic_verified': False,
              'package_database_updated': False,
              'scope': 'package replacement, exact process start and separate existing-credential API checks only', 'commands': []}
    def persist(): (args.work/'result.json').write_text(json.dumps(result, indent=2)+'\n')
    options = ssh_options(config)
    ssh = ['ssh', '-T', *options, '-p', str(config['ssh_port']), 'root@127.0.0.1']
    def run(argv, label, data=None, timeout=180):
        result['commands'].append(argv); persist()
        with (args.work/(label+'.log')).open('wb') as log:
            completed = subprocess.run(argv, input=data, stdout=log, stderr=subprocess.STDOUT, timeout=timeout)
        require(completed.returncode == 0, label+' failed; guest requires inspection')
    persist()
    if not args.execute: return result
    try:
        result['result'] = 'RUNNING'; persist()
        guard = 'set -eu; '+identity_guard(config).replace('\n', '; ')+'; umask 077; mkdir '+shlex.quote(remote)
        run(ssh+['sh -c '+shlex.quote(guard)], 'prepare')
        run(['scp', '-q', *options, '-P', str(config['ssh_port']), proof['package_path'], 'root@127.0.0.1:'+remote+'/proxy.pkg'], 'transfer', timeout=300)
        if tool['mode'] == 'stage':
            require(sha(Path(tool['path'])) == tool['sha256'], 'kubectl artifact changed before transfer')
            run(['scp', '-q', *options, '-P', str(config['ssh_port']), tool['path'], 'root@127.0.0.1:'+remote+'/kubectl'], 'transfer-kubectl', timeout=300)
        run(ssh+['sh -s'], 'deploy', generated.encode(), timeout=1800)
        require('INSTALLED_AUTHENTICATED_PROCESS_STARTED' in (args.work/'deploy.log').read_text().splitlines(), 'completion marker missing')
        result['result'] = 'INSTALLED_AUTHENTICATED_PROCESS_STARTED'
        result['package_database_updated'] = config['install_mode'] == 'package'
    except Exception as error:
        result.update(result='FAIL_INSPECT_BEFORE_RETRY', error=type(error).__name__+': '+str(error), rollback='unconfirmed; inspect guest status/rollback.log')
    persist(); return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('build-report', 'ports', 'config', 'work'): p.add_argument('--'+name, type=Path, required=True)
    p.add_argument('--execute', action='store_true', help='perform prepared disposable worker deployment; default only writes reviewable script')
    args = p.parse_args()
    require(not args.work.exists() and all(x.resolve().is_relative_to('/usr/obj') for x in (args.work, args.ports, args.build_report, args.config)), 'new work and lab inputs under /usr/obj required')
    config = json.loads(args.config.read_text()); validate(config)
    proof = verify(args.build_report.resolve(), args.ports.resolve())
    os.umask(0o077); args.work.mkdir(mode=0o700)
    (args.work/'deployer.py').write_bytes(Path(__file__).read_bytes())
    result = deploy(args, config, proof)
    print(json.dumps({'result': result['result'], 'synchronization_verified': False, 'evidence': str(args.work)}))
    return int(result['result'] not in ('PREPARED', 'INSTALLED_AUTHENTICATED_PROCESS_STARTED'))

if __name__ == '__main__': raise SystemExit(main())
