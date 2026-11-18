#!/usr/bin/env python3.12
"""Offline package verification and deployment orchestration tests."""
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import re
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

path = Path(__file__).with_name('deploy-kube-proxy-package-lab.py')
spec = importlib.util.spec_from_file_location('deploy_proxy', path)
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name)
        self.config = {'hostuuid': '00000000-0000-0000-0000-000000000001', 'hostname': 'worker', 'node': 'worker',
                       'current_binary_sha256': 'a'*64, 'pkg_sha256': 'b'*64, 'pkg_path': '/tmp/verified/pkg-static',
                       'start_mode': 'daemon', 'install_mode': 'payload', 'key': '/usr/obj/key',
                       'known_hosts': '/usr/obj/lab/known_hosts', 'ssh_port': 22247,
                       'kubectl': {'mode': 'installed', 'path': '/usr/local/bin/kubectl', 'sha256': 'e'*64}}
        self.proof = {'package_path': '/usr/obj/proxy.pkg', 'package_sha256': 'c'*64,
                      'binary_sha256': 'd'*64, 'version': '1.0', 'abi': 'FreeBSD:16:amd64'}
    def test_explicit_modes_and_identity_required(self):
        m.validate(self.config)
        for key, value in [('start_mode', 'auto'), ('install_mode', 'bootstrap'), ('hostname', 'worker;reboot'), ('current_binary_sha256', 'bad')]:
            config = dict(self.config); config[key] = value
            with self.assertRaises(RuntimeError): m.validate(config)
        config = dict(self.config, install_mode='package'); del config['pkg_sha256']
        with self.assertRaises(KeyError): m.validate(config)
    def test_preparation_never_contacts_guest(self):
        with patch.object(m.subprocess, 'run') as run:
            result = m.deploy(SimpleNamespace(work=self.work, execute=False), self.config, self.proof)
        run.assert_not_called(); self.assertEqual(result['result'], 'PREPARED')
        self.assertFalse(result['synchronization_verified']); self.assertFalse(result['package_database_updated'])
    def fake_run(self, marker=True, fail=None):
        calls = []
        def run(argv, **kwargs):
            calls.append(argv)
            if fail == 'timeout' and argv[-1] == 'sh -s': raise subprocess.TimeoutExpired(argv, 1800)
            code = 1 if fail == 'exit' and argv[-1] == 'sh -s' else 0
            if argv[-1] == 'sh -s' and marker: kwargs['stdout'].write(b'INSTALLED_AUTHENTICATED_PROCESS_STARTED\n')
            return SimpleNamespace(returncode=code)
        return calls, run
    def test_success_is_bounded_not_sync_or_traffic_acceptance(self):
        calls, run = self.fake_run()
        with patch.object(m.subprocess, 'run', side_effect=run):
            result = m.deploy(SimpleNamespace(work=self.work, execute=True), self.config, self.proof)
        self.assertEqual(result['result'], 'INSTALLED_AUTHENTICATED_PROCESS_STARTED')
        self.assertFalse(result['synchronization_verified']); self.assertFalse(result['traffic_verified'])
        self.assertFalse(result['package_database_updated'])
        self.assertEqual(len(calls), 3)
        self.assertIn('StrictHostKeyChecking=yes', calls[0]); self.assertIn('IdentitiesOnly=yes', calls[0])
    def test_transport_and_missing_marker_never_claim_success(self):
        for marker, fail in [(False, None), (True, 'exit'), (True, 'timeout')]:
            calls, run = self.fake_run(marker, fail)
            with patch.object(m.subprocess, 'run', side_effect=run):
                result = m.deploy(SimpleNamespace(work=self.work, execute=True), self.config, self.proof)
            self.assertEqual(result['result'], 'FAIL_INSPECT_BEFORE_RETRY')
            self.assertIn('unconfirmed', result['rollback']); self.assertFalse(result['package_database_updated'])
            # No blind reconnect/rollback while the remote script may be running.
            self.assertEqual(len(calls), 3)
    def test_staged_kubectl_hash_verified_and_transferred_privately(self):
        tool = self.work/'kubectl'; tool.write_bytes(b'pinned artifact')
        config = dict(self.config, kubectl={'mode': 'stage', 'path': str(tool), 'sha256': m.sha(tool)})
        calls, run = self.fake_run()
        with patch.object(m.subprocess, 'run', side_effect=run):
            result = m.deploy(SimpleNamespace(work=self.work, execute=True), config, self.proof)
        self.assertEqual(result['result'], 'INSTALLED_AUTHENTICATED_PROCESS_STARTED')
        self.assertEqual(len(calls), 4)
        self.assertEqual(calls[2][0], 'scp'); self.assertEqual(calls[2][-2], str(tool))
        self.assertTrue(calls[2][-1].startswith('root@127.0.0.1:/tmp/5bsd-proxy-deploy-'))
        generated = (self.work/'deploy.sh').read_text()
        self.assertIn('chmod 0700 "$kubectl"', generated)
        self.assertIn('test "$(sha256 -q "$kubectl")" = '+m.sha(tool), generated)
        self.assertIn('"$kubectl" --kubeconfig=', generated)
        self.assertNotIn('install '+str(tool), generated)

    def test_bad_staged_kubectl_hash_prevents_any_transport(self):
        tool = self.work/'kubectl'; tool.write_bytes(b'changed')
        config = dict(self.config, kubectl={'mode': 'stage', 'path': str(tool), 'sha256': '0'*64})
        with patch.object(m.subprocess, 'run') as run:
            with self.assertRaises(RuntimeError): m.deploy(SimpleNamespace(work=self.work, execute=True), config, self.proof)
        run.assert_not_called()

    def test_kubectl_mode_and_installed_identity_are_explicit(self):
        for value in ({'mode': 'auto', 'path': '/usr/local/bin/kubectl', 'sha256': 'a'*64},
                      {'mode': 'installed', 'path': 'kubectl', 'sha256': 'a'*64},
                      {'mode': 'installed', 'path': '/usr/local/bin/kubectl', 'sha256': 'bad'}):
            with self.assertRaises(RuntimeError): m.validate(dict(self.config, kubectl=value))

    def test_package_mode_only_claims_database_update_after_completion(self):
        calls, run = self.fake_run(); config = dict(self.config, install_mode='package')
        with patch.object(m.subprocess, 'run', side_effect=run):
            result = m.deploy(SimpleNamespace(work=self.work, execute=True), config, self.proof)
        self.assertTrue(result['package_database_updated'])
    def test_script_syntax_all_modes(self):
        for install in ('payload', 'package'):
            for start in ('daemon', 'rc'):
                text = m.script(dict(self.config, install_mode=install, start_mode=start), self.proof, '/tmp/5bsd-proxy-deploy-abcd')
                self.assertNotIn('__', text)
                # Parse only: never execute deployment commands.
                subprocess.run(['sh', '-n'], input=text, text=True, check=True, capture_output=True)
    def test_script_guards_preservation_and_rollback(self):
        text = m.script(self.config, self.proof, '/tmp/5bsd-proxy-deploy-abcd')
        self.assertIn('test "$(ps -p "$pid" -o command=)" = "$expected"', text)
        self.assertIn('test "$(pgrep -x kube-proxy)" = "$pid"', text)
        self.assertIn('cmp -s "$d/kubelet.before" "$d/kubelet.after"', text)
        self.assertIn('cmp -s "$d/root-rules.before" "$d/root-rules.after"', text)
        self.assertNotIn('pfctl -sn', text)
        self.assertIn('ROLLED_BACK_PROCESS_STARTED', text); self.assertIn('ROLLBACK_FAILED_INSPECT', text)
        self.assertIn('trap finish EXIT', text)
        self.assertIn('pkgcmd add -I -f', text)
        self.assertIn('cp -p "$d/backup/proxy.binary"', text)
        for forbidden in ('pfctl -f', 'pfctl -F', 'service kubelet', 'pkg bootstrap', 'killall', 'config view'):
            self.assertNotIn(forbidden, text)
        self.assertLess(text.index('get endpointslices'), text.index('stopped=1\nstop_proxy'))
        self.assertLess(text.index('pkgcmd create'), text.index('stopped=1\nstop_proxy'))
    def setup_build(self):
        ports = self.work/'ports'; port = ports/'sysutils/kube-proxy'; (port/'files').mkdir(parents=True)
        (port/'Makefile').write_text('fixture')
        builder = Path(__file__).with_name('build-kube-proxy-package.py')
        shutil.copyfile(builder, self.work/'builder.py')
        binary = self.work/'proxy'; binary.write_bytes(b'binary')
        package = self.work/'proxy.pkg'; package.write_bytes(b'archive')
        report = {'result': 'PASS', 'package_payload': 'PASS', 'test_packages': ['./pkg/proxy/pf'],
                  'port_inputs': {'Makefile': m.sha(port/'Makefile')}, 'builder_sha256': m.sha(builder),
                  'package_path': str(package), 'package_sha256': m.sha(package), 'binary_path': str(binary), 'binary_sha256': m.sha(binary)}
        for stage in ('checksum', 'patch', 'test', 'stage', 'check-plist', 'package'):
            report[stage] = 'PASS'; (self.work/(stage+'.log')).write_text('offline evidence')
        report_path = self.work/'build.json'; report_path.write_text(json.dumps(report))
        manifest = {'name': 'kube-proxy', 'origin': 'sysutils/kube-proxy', 'prefix': '/usr/local', 'version': '1.0', 'abi': 'FreeBSD:16:amd64'}
        paths = ['+MANIFEST', '+COMPACT_MANIFEST', '/usr/local/bin/kube-proxy', '/usr/local/etc/rc.d/kube_proxy']
        def output(argv, **kwargs):
            if argv[1] == '-tf': return '\n'.join(paths)+'\n'
            return json.dumps(manifest).encode() if argv[-1] == '+COMPACT_MANIFEST' else b'binary'
        return report_path, ports, report, manifest, paths, output
    def test_package_report_payload_and_scope_verified(self):
        path, ports, report, manifest, names, output = self.setup_build()
        with patch.object(m.subprocess, 'check_output', side_effect=output), patch.object(Path, 'is_relative_to', return_value=True):
            proof = m.verify(path, ports)
            self.assertEqual(proof['binary_sha256'], report['binary_sha256'])
            names.append('/etc/pf.conf')
            with self.assertRaises(RuntimeError): m.verify(path, ports)
            names.pop(); manifest['scripts'] = {'post-install': 'bad'}
            with self.assertRaises(RuntimeError): m.verify(path, ports)
    def test_failed_tests_and_modified_artifacts_rejected(self):
        path, ports, report, manifest, names, output = self.setup_build()
        with patch.object(m.subprocess, 'check_output', side_effect=output), patch.object(Path, 'is_relative_to', return_value=True):
            report['test'] = 'FAIL'; path.write_text(json.dumps(report))
            with self.assertRaises(RuntimeError): m.verify(path, ports)
            report['test'] = 'PASS'; path.write_text(json.dumps(report))
            Path(report['package_path']).write_bytes(b'changed')
            with self.assertRaises(RuntimeError): m.verify(path, ports)

    def payload_transaction(self, scenario):
        root = self.work/scenario; root.mkdir()
        remote = root/'evidence'; remote.mkdir()
        def put(name, data):
            path = root/name.lstrip('/'); path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(data)
            return path
        old = put('/usr/local/bin/kube-proxy', b'old-proxy')
        put('/tests/5bsd-cloud-disposable', b'lab')
        put('/var/run/kube_proxy.pid', b'77777\n')
        put('/etc/pf.conf', b'root pf unchanged')
        put('/usr/local/etc/kubernetes/kube-proxy.yaml', b'fixture config')
        put('/usr/local/etc/kubernetes/kube-proxy.kubeconfig', b'PRIVATE CREDENTIAL FIXTURE')
        (remote/'proxy.pkg').write_bytes(b'archive')
        (remote/'new.content').write_bytes(b'new-proxy')
        (remote/'running').write_text('yes')
        tool = put('/usr/local/bin/kubectl', b'#!/bin/sh\necho resource-fixture\n')
        tool.chmod(0o700)
        config = dict(self.config, current_binary_sha256=m.sha(old), kubectl=dict(self.config['kubectl'], sha256=m.sha(tool)))
        if scenario in ('staged-kubectl-success', 'staged-kubectl-tampered'):
            config['kubectl']['mode'] = 'stage'
            shutil.copyfile(tool, remote/'kubectl'); tool.unlink()
            if scenario == 'staged-kubectl-tampered': (remote/'kubectl').write_bytes(b'changed')
        proof = dict(self.proof, package_sha256=m.sha(remote/'proxy.pkg'), binary_sha256=m.sha(remote/'new.content'))
        generated = m.script(config, proof, '/tmp/5bsd-proxy-deploy-test')
        # Only redirect filesystem paths and the absolute daemon invocation.
        # The transaction, traps, functions and set -e handling are unchanged.
        generated = generated.replace('/tmp/5bsd-proxy-deploy-test', str(remote))
        generated = generated.replace('/usr/sbin/daemon', 'fake_daemon')
        generated = re.sub(r'/usr/local|/var/run|/etc|/tests', lambda match: str(root)+match[0], generated)
        if scenario == 'unsupported-initial-snapshot':
            generated = generated.replace('pfctl -sr > "$d/root-rules.before"', 'pfctl -sn > "$d/root-rules.before"')
        stubs = r'''
fixture=FIXTURE
scenario=SCENARIO
PATH=/bin:/usr/bin:/sbin:/usr/sbin:/usr/local/bin
export PATH
hostname() { echo worker; }
sysctl() { case "$2" in kern.hostuuid) echo 00000000-0000-0000-0000-000000000001;; *) echo 1;; esac; }
pgrep() {
 case "$2" in kubelet) echo 88888;; kube-proxy) test -f "$fixture/running" || return 1; echo 77777;; *) return 2;; esac
}
ps() {
 if test "$2" = 88888; then echo 'fixed kubelet start and argv';
 else test -f "$fixture/running" || return 1; echo "$expected"; fi
}
kill() {
 echo "kill $1" >> "$fixture/events"
 if test "$1" = -0; then test -f "$fixture/running"; return; fi
 test "$scenario" != failed-stop || return 1
 command rm -f "$fixture/running"
}
sleep() { :; }
fake_daemon() {
 echo start >> "$fixture/events"
 if test "$scenario" = failed-first-start && test ! -f "$fixture/start-attempted"; then
  : > "$fixture/start-attempted"; return 1
 fi
 : > "$fixture/running"
}
pfctl() {
 case "$1 ${2-}" in
 '-sr ')
  if test "$scenario" = preservation-mismatch && test -f "$fixture/replaced"; then echo 'unexpected root PF change'; else echo 'pass all'; fi
  if test "$scenario" = translation-mismatch && test -f "$fixture/replaced"; then echo 'match out inet from any to any nat-to 192.0.2.99'; else echo 'match out inet from any to any nat-to 192.0.2.1'; fi
  echo 'match in inet proto tcp from any to 192.0.2.1 port 8080 rdr-to 10.244.1.2 port 80';;
 '-sn ') echo "pfctl: Unknown show modifier 'n'" >&2; return 64;;
 '-si ') echo 'Status: Enabled';;
 '-a cni-rdr/*') echo 'observed proxy rules';;
 *) echo 'unexpected PF command' >&2; return 64;;
 esac
}
kubectl() { echo api-read >> "$fixture/events"; echo resource-fixture; }
tar() { command cat "$fixture/new.content"; }
install() {
 # Generated payload install has fixed flags then source/destination.
 shift 6
 echo install >> "$fixture/events"
 if test "$scenario" = failed-install; then printf partial > "$2"; return 1; fi
 command cp "$1" "$2"
}
mv() {
 echo replace >> "$fixture/events"
 command mv "$@" || return
 if test ! -f "$fixture/replaced"; then
  : > "$fixture/replaced"
  test "$scenario" != partial-replacement || return 1
 fi
}
'''.replace('FIXTURE', str(remote)).replace('SCENARIO', scenario)
        generated = generated.replace('export PATH\n', 'export PATH\n'+stubs, 1)
        completed = subprocess.run(['sh'], input=generated, text=True, capture_output=True, timeout=10)
        return completed, old.read_bytes(), remote

    def test_payload_transaction_success_preserves_kubelet_pf_and_starts_new_binary(self):
        completed, binary, evidence = self.payload_transaction('success')
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(binary, b'new-proxy')
        self.assertEqual((evidence/'status').read_text().strip(), 'INSTALLED_AUTHENTICATED_PROCESS_STARTED')
        self.assertEqual((evidence/'config.before.sha256').read_bytes(), (evidence/'config.after.sha256').read_bytes())
        self.assertEqual((evidence/'kubelet.before').read_bytes(), (evidence/'kubelet.after').read_bytes())
        self.assertIn('kube-proxy.kubeconfig', (evidence/'config.before.sha256').read_text())
        self.assertNotIn('ABSENT '+str(evidence.parent/'usr/local/etc/kubernetes/kube-proxy.kubeconfig'), (evidence/'config.before.sha256').read_text())

    def test_staged_tool_transaction_needs_no_global_kubectl(self):
        completed, binary, evidence = self.payload_transaction('staged-kubectl-success')
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(binary, b'new-proxy')
        self.assertFalse((evidence.parent/'usr/local/bin/kubectl').exists())
        self.assertEqual((evidence/'kubectl').stat().st_mode & 0o777, 0o700)
        self.assertEqual((evidence/'services.after').read_text().strip(), 'resource-fixture')

    def test_remote_tool_hash_mismatch_never_stops_proxy(self):
        completed, binary, evidence = self.payload_transaction('staged-kubectl-tampered')
        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(binary, b'old-proxy')
        self.assertTrue((evidence/'running').exists())
        self.assertFalse((evidence/'events').exists())
        self.assertFalse((evidence.parent/'var/run/5bsd-kube-proxy-deploy.lock').exists())

    def test_payload_failed_first_start_install_and_partial_replace_roll_back(self):
        for scenario in ('failed-first-start', 'failed-install', 'partial-replacement'):
            with self.subTest(scenario=scenario):
                completed, binary, evidence = self.payload_transaction(scenario)
                self.assertNotEqual(completed.returncode, 0)
                self.assertEqual(binary, b'old-proxy', completed.stderr)
                self.assertEqual((evidence/'status').read_text().splitlines(), ['DEPLOY_FAILED', 'ROLLED_BACK_PROCESS_STARTED'])
                self.assertTrue((evidence/'running').exists())

    def test_failed_stop_never_replaces_binary_or_claims_rollback(self):
        completed, binary, evidence = self.payload_transaction('failed-stop')
        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(binary, b'old-proxy')
        self.assertNotIn('install', (evidence/'events').read_text())
        self.assertIn('ROLLBACK_FAILED_INSPECT', (evidence/'status').read_text())

    def test_initial_unsupported_snapshot_does_not_stop_or_install_and_releases_lock(self):
        completed, binary, evidence = self.payload_transaction('unsupported-initial-snapshot')
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("Unknown show modifier 'n'", completed.stderr)
        self.assertEqual(binary, b'old-proxy')
        self.assertTrue((evidence/'running').exists())
        self.assertFalse((evidence/'events').exists())
        self.assertFalse((evidence.parent/'var/run/5bsd-kube-proxy-deploy.lock').exists())
        self.assertEqual((evidence/'status').read_text().strip(), 'DEPLOY_FAILED')

    def test_unified_translation_change_fails_preservation_and_cannot_claim_rollback(self):
        completed, binary, evidence = self.payload_transaction('translation-mismatch')
        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(binary, b'old-proxy')
        self.assertIn('nat-to 192.0.2.1', (evidence/'root-rules.before').read_text())
        self.assertIn('rdr-to', (evidence/'root-rules.before').read_text())
        self.assertIn('nat-to 192.0.2.99', (evidence/'root-rules.after').read_text())
        self.assertIn('ROLLBACK_FAILED_INSPECT', (evidence/'status').read_text())

    def test_preservation_failure_restores_binary_but_stays_inspection_failure(self):
        completed, binary, evidence = self.payload_transaction('preservation-mismatch')
        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(binary, b'old-proxy')
        self.assertIn('ROLLBACK_FAILED_INSPECT', (evidence/'status').read_text())

if __name__ == '__main__': unittest.main()
