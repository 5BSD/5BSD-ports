#!/usr/bin/env python3.12
"""Run selected unchanged upstream CRI specs in a marked worker."""
import argparse, hashlib, json, re, shlex, subprocess
from pathlib import Path
from lab_evidence import read_evidence_archive, storage_workers

p = argparse.ArgumentParser(description=__doc__)
for name in ('work', 'control-plane', 'worker'):
    p.add_argument('--' + name, type=Path, required=True)
p.add_argument('--label', required=True)
p.add_argument('--ssh-port', type=int, default=22241, help='marked disposable worker SSH port')
p.add_argument('--ssh-key', type=Path, help='worker SSH key; defaults to control-plane/id_ed25519')
p.add_argument('--standalone-worker', action='store_true', help='require kubelet absent before/after; never start or stop it')
p.add_argument('--probe-timeout-seconds', type=int, default=30, help='preflight crictl connection/probe budget, 5..120; upstream spec deadlines unchanged')
p.add_argument('--suite', choices=('host-network-port-forward', 'security-identity-rootfs', 'security-nonewprivs', 'security-groups-policy', 'runtime-info', 'sandbox', 'idempotence-no-image', 'idempotence-existing-container', 'container-basic', 'multi-container', 'container-volume-log', 'streaming-dns-hostname', 'networking-port-forward', 'image-management', 'pod-container-benchmark', 'full-functional'), default='sandbox')
p.add_argument('--stream-transport', choices=('spdy', 'websocket'), default='spdy')
p.add_argument('--image-inventory', type=Path, help='hash-verified upstream image metadata report, required for image-management and full-functional')
p.add_argument('--web-image', help='digest-pinned cached web fixture, required only for full-functional')
p.add_argument('--hostnet-image', help='digest-pinned cached host-network web fixture, required only for full-functional')
p.add_argument('--test-image', help='digest-pinned utility image, required for container-basic')
p.add_argument('--image-storage-budget-bytes', type=int, help='conservative additional image/unpack/container storage budget; required for uncached utility images')
p.add_argument('--minimum-storage-reserve-bytes', type=int, help='explicit free-space reserve after image budget (minimum 256 MiB); default 20 percent')
p.add_argument('--critest-sha256', required=True)
p.add_argument('--critest-binary', type=Path, required=True, help='local pinned binary used to verify test selection before guest changes')
p.add_argument('--suite-timeout-seconds', type=int, default=540, help='overall selected-suite wall-clock budget, 60..3600 seconds; upstream assertions and RPC deadlines unchanged')
p.add_argument('--stage-test-binary', action='store_true', help='run the verified local binary from a private guest evidence directory')
a = p.parse_args()
if not 5 <= a.probe_timeout_seconds <= 120:
    p.error('probe timeout must be 5..120 seconds')
ssh_observation_budget = a.suite_timeout_seconds + 360 + 6 * max(0, a.probe_timeout_seconds - 30)
def probe_budget(command):
    return command.replace('timeout -k 5 45 crictl ', 'timeout -k 5 ' + str(a.probe_timeout_seconds + 15) + ' crictl --timeout ' + str(a.probe_timeout_seconds) + 's ')
if not 1024 <= a.ssh_port <= 65535:
    p.error('worker SSH port must be unprivileged')
if not 60 <= a.suite_timeout_seconds <= 3600:
    p.error('suite timeout must be 60..3600 seconds')
if (a.suite in ('image-management', 'full-functional')) != (a.image_inventory is not None):
    p.error('--image-inventory is required for image-management and full-functional only')
if a.image_storage_budget_bytes is not None and ((not a.test_image and a.suite not in ('image-management', 'full-functional')) or not 1 <= a.image_storage_budget_bytes <= 32 * 1024**3):
    p.error('image storage budget requires a container image or image-management suite, and 1 byte..32 GiB')
if a.minimum_storage_reserve_bytes is not None and (a.image_storage_budget_bytes is None or not 256 * 1024**2 <= a.minimum_storage_reserve_bytes <= 32 * 1024**3):
    p.error('explicit reserve requires an image storage budget and must be 256 MiB..32 GiB')
if a.suite in ('image-management', 'full-functional') and a.image_storage_budget_bytes is None:
    p.error('image suites require --image-storage-budget-bytes for fixture pulls')
w = a.work.resolve()
if w.exists() or not all(x.resolve().is_relative_to('/usr/obj') for x in (w, a.control_plane, a.worker)):
    p.error('new work and lab paths under /usr/obj required')
if not re.fullmatch('[a-z][a-z0-9-]{0,30}', a.label) or not re.fullmatch('[0-9a-f]{64}', a.critest_sha256):
    p.error('short label and exact critest SHA256 required')
if a.suite in ('host-network-port-forward', 'security-identity-rootfs', 'container-basic', 'multi-container', 'container-volume-log', 'streaming-dns-hostname', 'networking-port-forward', 'pod-container-benchmark', 'idempotence-existing-container', 'full-functional'):
    if not a.test_image or not re.fullmatch(r'[a-zA-Z0-9./:_-]+@sha256:[0-9a-f]{64}', a.test_image):
        p.error('container suites require a digest-pinned --test-image')
elif a.test_image:
    p.error('--test-image applies only to container suites')
if a.stream_transport != 'spdy' and a.suite != 'streaming-dns-hostname':
    p.error('WebSocket transport applies only to the streaming suite')
stream_flags = ['--websocket-exec=true', '--websocket-attach=true'] if a.stream_transport == 'websocket' else []
if a.suite == 'full-functional':
    for value in (a.web_image, a.hostnet_image):
        if not value or not re.fullmatch(r'[a-zA-Z0-9./:_-]+@sha256:[0-9a-f]{64}', value):
            p.error('full-functional requires digest-pinned --web-image and --hostnet-image')
    ssh_observation_budget += 600
elif a.web_image or a.hostnet_image:
    p.error('web and hostnet fixtures apply only to full-functional')
w.mkdir(mode=0o700)
guest = '/tmp/5bsd-critest-' + a.label
if a.suite == 'full-functional':
    inventory_file = Path(__file__).with_name('cri-functional-cases.json')
    expected = set(json.loads(inventory_file.read_text()))
    if len(expected) != 67 or any('benchmark' in name for name in expected):
        raise RuntimeError('unexpected pinned functional inventory')
    focus = '.*'
elif a.suite == 'security-groups-policy':
    expected = {"[k8s.io] Security Context SupplementalGroupsPolicy when SupplementalGroupsPolicy=Merge (Default) if the container's primary UID belongs to some groups in the image, runtime should add SupplementalGroups to them", "[k8s.io] Security Context SupplementalGroupsPolicy when SupplementalGroupsPolicy=Strict even if the container's primary UID belongs to some groups in the image, runtime should not add SupplementalGroups to them"}
    focus = '(' + '|'.join(re.escape(name) + '$' for name in sorted(expected)) + ')'
elif a.suite == 'security-nonewprivs':
    expected = {'[k8s.io] Security Context NoNewPrivs should ' + text for text in
                ('not allow privilege escalation when true', 'allow privilege escalation when false')}
    focus = '(' + '|'.join(re.escape(name) + '$' for name in sorted(expected)) + ')'
elif a.suite == 'security-identity-rootfs':
    texts = ('return error if RunAsGroup is set without RunAsUser',
             'support RunAsGroup', 'support RunAsUser', 'support RunAsUserName',
             'support SupplementalGroups', 'support that ReadOnlyRootfs is false',
             'support that ReadOnlyRootfs is true')
    expected = {'[k8s.io] Security Context bucket runtime should ' + text for text in texts}
    focus = '(' + '|'.join(re.escape(name) + '$' for name in sorted(expected)) + ')'
elif a.suite == 'pod-container-benchmark':
    # Upstream --benchmark replaces ginkgo.focus with 'benchmark'. Use its
    # skip flag to select only this spec, then verify exact names by dry run.
    focus = 'benchmark'
    expected = {'[k8s.io] PodSandbox benchmark about start a container from scratch benchmark about start a container from scratch'}
elif a.suite == 'runtime-info':
    focus = 'Runtime info runtime should support returning runtime info'
    expected = {'[k8s.io] ' + focus + ' runtime should return ' + name + ' [Conformance]' for name in ('version info', 'runtime conditions')}
elif a.suite == 'sandbox':
    focus = 'PodSandbox runtime should support basic operations on PodSandbox'
    expected = {'[k8s.io] ' + focus + ' runtime should support ' + text + ' [Conformance]' for text in
                ('running PodSandbox', 'stopping PodSandbox', 'removing PodSandbox', 'preserving PodSandbox attributes')}
elif a.suite == 'idempotence-no-image':
    focus = r'Idempotence (StopPodSandbox|RemovePodSandbox|RemoveContainer|RemoveImage|StopContainer should not return an error if not found)'
    expected = {'[k8s.io] Idempotence ' + operation + ' should not return an error if not found' for operation in
                ('StopPodSandbox', 'RemovePodSandbox', 'StopContainer', 'RemoveContainer', 'RemoveImage')}
    expected.add('[k8s.io] Idempotence StopPodSandbox should not return an error if already stopped')

elif a.suite == 'idempotence-existing-container':
    focus = r'Idempotence StopContainer should not return an error if already stopped'
    expected = {'[k8s.io] ' + focus}

elif a.suite == 'image-management':
    focus = r'(Image Manager|Image Identifier Consistency|Image Consistency)'
    expected = {
        '[k8s.io] Image Manager public image with tag should be pulled and removed [Conformance]',
        '[k8s.io] Image Manager public image should timeout if requested [Conformance]',
        '[k8s.io] Image Manager public image without tag should be pulled and removed [Conformance]',
        '[k8s.io] Image Manager public image with digest should be pulled and removed [Conformance]',
        '[k8s.io] Image Manager image status should support all kinds of references [Conformance]',
        '[k8s.io] Image Manager image status get image fields should not have Uid|Username empty [Conformance]',
        '[k8s.io] Image Manager listImage should get exactly 3 image in the result list [Conformance]',
        '[k8s.io] Image Manager listImage should get exactly 3 repoTags in the result image [Conformance]',
        '[k8s.io] Image Manager removing image by one tag should remove all tags [Conformance]',
        '[k8s.io] Image Manager removing image from one registry should remove all tags from other registries [Conformance]',
        '[k8s.io] Image Identifier Consistency should return the same image identifier across all APIs [Conformance]',
        '[k8s.io] Image Identifier Consistency should return the same image identifier when pulled from different registries [Conformance]',
        '[k8s.io] Image Consistency should not list or get image status immediately after removal [Conformance]',
        '[k8s.io] Image Consistency should list and get image status immediately after pulling [Conformance]',
        '[k8s.io] Image Consistency should not fail on simultaneous RemoveImage calls [Conformance]',
    }

elif a.suite == 'multi-container':
    expected = {'[k8s.io] Multiple Containers [Conformance] when running multiple containers in a pod should support ' + name
                for name in ('network', 'container log', 'container exec')}
    focus = '(' + '|'.join(re.escape(name) + '$' for name in sorted(expected)) + ')'

elif a.suite == 'container-basic':
    focus = 'Container runtime should support basic operations on container'
    expected = {'[k8s.io] ' + focus + ' runtime should support ' + text + ' [Conformance]' for text in (
        'creating container', 'preserving container attributes', 'starting container', 'stopping container',
        'removing created container', 'removing running container', 'removing stopped container',
        'execSync', 'execSync with timeout', 'listing container stats', 'listing stats for started containers',
        'listing stats for started containers when filter is nil',
        'listing stats for three created containers when filter is nil.',
        'listing stats for containers filtered by labels')}

elif a.suite == 'host-network-port-forward':
    focus = 'Streaming runtime should support streaming interfaces runtime should support portforward in host network'
    expected = {'[k8s.io] ' + focus}

elif a.suite == 'networking-port-forward':
    focus = r'(Streaming runtime should support streaming interfaces runtime should support portforward|Networking runtime should support networking runtime should support port mapping)'
    expected = {'[k8s.io] Streaming runtime should support streaming interfaces runtime should support portforward [Conformance]'}
    expected.update('[k8s.io] Networking runtime should support networking runtime should support port mapping ' + name + ' [Conformance]' for name in ('with only container port', 'with host port and container port'))
    focus = '(' + '|'.join(re.escape(name) + '$' for name in sorted(expected)) + ')'

elif a.suite == 'container-volume-log':
    focus = r'Container runtime should support (adding volume and device|log)'
    expected = {'[k8s.io] Container runtime should support ' + context + ' runtime should support ' + name + ' [Conformance]' for context, name in (
        ('adding volume and device', 'starting container with volume'),
        ('adding volume and device', 'starting container with volume when host path is a symlink'),
        ('log', 'starting container with log'),
        ('log', 'reopening container log'))}

else:
    focus = r'(Streaming runtime should support streaming interfaces runtime should support (exec with tty|attach)|Networking runtime should support networking runtime should support (DNS config|set hostname))'
    expected = {'[k8s.io] Streaming runtime should support streaming interfaces runtime should support ' + name + ' [Conformance]' for name in (
        'exec with tty=false and stdin=false', 'exec with tty=true and stdin=true', 'attach')}
    expected.update('[k8s.io] Networking runtime should support networking runtime should support ' + name + ' [Conformance]' for name in ('DNS config', 'set hostname'))

suite_flags = list(stream_flags)
if a.suite == 'full-functional':
    suite_flags += ['--ginkgo.skip=benchmark']
if a.suite == 'pod-container-benchmark':
    suite_flags += ['--benchmark', '--ginkgo.skip=' + r'(Image|Container|PodSandbox) benchmark about operations']

def spec_name(spec):
    return ' '.join(spec.get('ContainerHierarchyTexts', []) + [spec['LeafNodeText']])
ssh = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=120', '-o', 'StrictHostKeyChecking=yes',
       '-o', 'UserKnownHostsFile=' + str(a.worker / 'known_hosts'), '-i', str(a.ssh_key or a.control_plane / 'id_ed25519'),
       '-p', str(a.ssh_port), 'root@127.0.0.1']
report = {'result': 'RUNNING', 'scope': 'selected unchanged upstream CRI specs; not full CRI conformance or Kubernetes recovery',
          'suite': a.suite, 'test_image': a.test_image, 'image_storage_budget_bytes': a.image_storage_budget_bytes,
          'minimum_storage_reserve_bytes': a.minimum_storage_reserve_bytes, 'stream_transport': a.stream_transport,
          'guest_evidence': guest, 'critest_sha256': a.critest_sha256, 'focus': focus,
          'suite_timeout_seconds': a.suite_timeout_seconds,
          'process_timeout_seconds': a.suite_timeout_seconds + 60,
          'ssh_observation_timeout_seconds': ssh_observation_budget,
          'cri_probe_timeout_seconds': a.probe_timeout_seconds,
          'ssh_connect_timeout_seconds': 120,
          'runner_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
          'evidence_reader_sha256': hashlib.sha256(Path(__file__).with_name('lab_evidence.py').read_bytes()).hexdigest()}

def save():
    (w / 'result.json').write_text(json.dumps(report, indent=2) + '\n')

script = '''set -eu
test -f /tests/5bsd-cloud-disposable
test -x /usr/local/bin/critest
test "$(sha256 -q /usr/local/bin/critest)" = EXPECTED
mkdir -m 700 GUEST
sha256 -r /usr/local/bin/critest /usr/local/bin/kubelet /usr/local/bin/crio /usr/local/bin/ocijail /usr/local/bin/conmon > GUEST/binaries.txt
timeout -k 5 45 crictl --runtime-endpoint unix:///var/run/crio/crio.sock pods -o json > GUEST/before.json
IMAGE_PREFLIGHT
timeout -k 5 45 crictl --runtime-endpoint unix:///var/run/crio/crio.sock ps -a -o json > GUEST/containers-before.json
mount -p > GUEST/mounts-before.txt
jls -n name > GUEST/jails-before.txt
ps -axo pid= -o ppid= -o args= > GUEST/processes-before.txt
awk '{if (NF<3 || $1 !~ /^[0-9]+$/ || $2 !~ /^[0-9]+$/) bad=1; name=$3; sub("^.*/", "", name); if (name ~ /^(storage-untar|storage-applyLayer|storage-tar)$/) found=1} END {exit (NR==0 || bad || found)?1:0}' GUEST/processes-before.txt
service kubelet onestatus
printf 'PREFLIGHT_COMPLETE\\n'
restore() {
    code=$?
    trap - EXIT HUP INT TERM
    set +e
    service kubelet onestatus > GUEST/restore.log 2>&1 || service kubelet start >> GUEST/restore.log 2>&1
    timeout -k 5 65 sh -c 'while ! service kubelet onestatus; do sleep 2; done' >> GUEST/restore.log 2>&1
    restored=$?
    echo "$restored" > GUEST/restore.exit
    if [ "$restored" != 0 ]; then code=1; fi
    exit "$code"
}
trap restore EXIT
trap 'exit 130' HUP INT TERM
timeout -k 5 60 service kubelet stop
set +e
timeout -k 10 PROCESS_TIMEOUT /usr/local/bin/critest --ginkgo.no-color STREAM_OPTIONS IMAGE_OPTION --ginkgo.fail-on-empty --ginkgo.timeout=SUITE_TIMEOUTs --ginkgo.focus=FOCUS --ginkgo.json-report=GUEST/report.json --runtime-endpoint=unix:///var/run/crio/crio.sock --image-endpoint=unix:///var/run/crio/crio.sock > GUEST/run.log 2>&1
code=$?
set -e
echo "$code" > GUEST/test.exit
timeout -k 5 45 crictl --runtime-endpoint unix:///var/run/crio/crio.sock pods -o json > GUEST/after.json
timeout -k 5 45 crictl --runtime-endpoint unix:///var/run/crio/crio.sock ps -a -o json > GUEST/containers-after.json
mount -p > GUEST/mounts-after.txt
jls -n name > GUEST/jails-after.txt
ps -axo pid= -o ppid= -o args= > GUEST/processes-after.txt
exit "$code"
'''.replace('EXPECTED', shlex.quote(a.critest_sha256)).replace('GUEST', shlex.quote(guest)).replace('FOCUS', shlex.quote(focus)).replace('PROCESS_TIMEOUT', str(a.suite_timeout_seconds + 60)).replace('SUITE_TIMEOUT', str(a.suite_timeout_seconds))
image_preflight = ''
image_option = ''
reserve = str(a.minimum_storage_reserve_bytes) if a.minimum_storage_reserve_bytes is not None else '$(( ($2 * 1024 + 4) / 5 ))'
if a.test_image:
    image_key = {'networking-port-forward': 'webServerTestImage', 'host-network-port-forward': 'hostNetWebServerTestImage'}.get(a.suite, 'defaultTestContainerImage')
    image_config = image_key + ': ' + a.test_image + '\n'
    if a.suite == 'full-functional':
        image_config += 'webServerTestImage: ' + a.web_image + '\nhostNetWebServerTestImage: ' + a.hostnet_image + '\n'
    (w / 'test-images.yaml').write_text(image_config)
    image_preflight = "printf %s " + shlex.quote(image_config) + " > " + shlex.quote(guest + '/test-images.yaml')
    cache_check = "timeout -k 5 45 crictl --runtime-endpoint unix:///var/run/crio/crio.sock inspecti " + shlex.quote(a.test_image)
    image_preflight += "\nif " + cache_check + " > " + shlex.quote(guest + '/image-before.json') + " 2> " + shlex.quote(guest + '/image-before.stderr') + "; then cached=1; else cached=0; fi"
    budget = a.image_storage_budget_bytes or 0
    image_preflight += "\nif [ \"$cached\" = 0 ] && [ " + str(budget) + " -eq 0 ]; then echo 'uncached image requires --image-storage-budget-bytes' >&2; exit 66; fi"
    image_preflight += "\ndf -Pk /var/db/containers/storage > " + shlex.quote(guest + '/image-disk-before.txt')
    image_preflight += "\nset -- $(tail -1 " + shlex.quote(guest + '/image-disk-before.txt') + ")"
    image_preflight += "\nif [ \"$(( $4 * 1024 - " + str(budget) + " ))\" -lt \"" + reserve + "\" ]; then echo 'image storage budget breaches reserve' >&2; exit 66; fi"
    image_preflight += "\ntimeout -k 5 300 crictl --timeout " + str(a.probe_timeout_seconds) + "s --runtime-endpoint unix:///var/run/crio/crio.sock pull " + shlex.quote(a.test_image) + " > " + shlex.quote(guest + '/image-pull.log') + " 2>&1"
    if a.suite == 'full-functional':
        for image in (a.web_image, a.hostnet_image):
            image_preflight += '\ntimeout -k 5 300 crictl --timeout ' + str(a.probe_timeout_seconds) + 's --runtime-endpoint unix:///var/run/crio/crio.sock pull ' + shlex.quote(image) + ' >> ' + shlex.quote(guest+'/image-pull.log') + ' 2>&1'
    image_option = '--test-images-file=' + shlex.quote(guest + '/test-images.yaml')
elif a.suite in ('image-management', 'full-functional'):
    # These specs pull their own fixtures. Budget their additional storage
    # before stopping kubelet, just as for explicitly supplied utility images.
    image_preflight = "df -Pk /var/db/containers/storage > " + shlex.quote(guest + '/image-disk-before.txt')
    image_preflight += "\nset -- $(tail -1 " + shlex.quote(guest + '/image-disk-before.txt') + ")"
    image_preflight += "\nif [ \"$(( $4 * 1024 - " + str(a.image_storage_budget_bytes) + " ))\" -lt \"" + reserve + "\" ]; then echo 'image storage budget breaches reserve' >&2; exit 66; fi"
script = script.replace('IMAGE_PREFLIGHT', image_preflight).replace('IMAGE_OPTION', image_option).replace('STREAM_OPTIONS', shlex.join(suite_flags))
if a.suite in ('networking-port-forward', 'host-network-port-forward', 'multi-container', 'full-functional'):
    cni_paths = ' '.join('/usr/local/libexec/cni/'+name for name in ('bridge', 'firewall', 'host-local', 'loopback', 'portmap', 'static', 'tuning'))
    script = script.replace('service kubelet onestatus\nprintf', 'sha256 -r '+cni_paths+' > '+shlex.quote(guest+'/cni-before.txt')+'\nservice kubelet onestatus\nprintf')
    script = script.rsplit('exit "$code"', 1)[0] + 'sha256 -r '+cni_paths+' > '+shlex.quote(guest+'/cni-after.txt')+'\nexit "$code"\n'
    # Capture the shared redirect parent, including existing kube-proxy children.
    script = script.replace('service kubelet onestatus\nprintf',
        "pfctl -a 'cni-rdr/*' -sr > " + shlex.quote(guest + '/pf-before.txt') + "\n" +
        "sockstat -46l -p 12000,12001 > " + shlex.quote(guest + '/ports-before.txt') + "\n" +
        "test \"$(wc -l < " + shlex.quote(guest + '/ports-before.txt') + ")\" -eq 1\nservice kubelet onestatus\nprintf")
    script = script.rsplit('exit "$code"', 1)[0] + "pfctl -a 'cni-rdr/*' -sr > " + shlex.quote(guest + '/pf-after.txt') + '\nexit "$code"\n'
if a.suite in ('image-management', 'full-functional'):
    script = script.replace('service kubelet onestatus\nprintf',
        'timeout -k 5 45 crictl --runtime-endpoint unix:///var/run/crio/crio.sock images -o json > '+shlex.quote(guest+'/images-before.json')+'\nservice kubelet onestatus\nprintf')
    script = script.rsplit('exit "$code"', 1)[0] + 'timeout -k 5 45 crictl --runtime-endpoint unix:///var/run/crio/crio.sock images -o json > '+shlex.quote(guest+'/images-after.json')+'\nexit "$code"\n'
if a.suite == 'full-functional':
    script = script.replace('sockstat -46l -p 12000,12001', 'sockstat -46l -p 12000,12001,12002,12003')
if a.suite == 'host-network-port-forward':
    script = script.replace('sockstat -46l -p 12000,12001', 'sockstat -46l -p 12002,12003')
test_binary = guest + '/critest' if a.stage_test_binary else '/usr/local/bin/critest'
if a.stage_test_binary:
    script = script.replace('/usr/local/bin/critest', test_binary)
    script = script.replace('mkdir -m 700 ' + shlex.quote(guest), 'test -d ' + shlex.quote(guest))
if a.standalone_worker:
    # A stopped service alone does not prove no independently launched kubelet.
    # pgrep exit 1 means no matches; errors must fail the guard.
    check_absent = 'status=0; pgrep -x kubelet > /dev/null || status=$?; test "$status" = 1'
    script = script.replace('service kubelet onestatus\nprintf', check_absent + '\nprintf')
    restore_service = """    service kubelet onestatus > GUEST/restore.log 2>&1 || service kubelet start >> GUEST/restore.log 2>&1
    timeout -k 5 65 sh -c 'while ! service kubelet onestatus; do sleep 2; done' >> GUEST/restore.log 2>&1
    restored=$?""".replace('GUEST', shlex.quote(guest))
    restore_absence = """    status=0
    pgrep -x kubelet > GUEST/restore.log 2>&1 || status=$?
    test "$status" = 1
    restored=$?""".replace('GUEST', shlex.quote(guest))
    if restore_service not in script:
        raise RuntimeError('standalone mode could not identify service restoration block')
    script = script.replace(restore_service, restore_absence)
    script = script.replace('timeout -k 5 60 service kubelet stop', check_absent)
    if 'service kubelet' in script:
        raise RuntimeError('standalone script must not manage kubelet')
report['kubelet_mode'] = 'require-absent' if a.standalone_worker else 'stop-and-restore-running'
script = probe_budget(script)
report['suite_flags'] = suite_flags
if a.suite == 'pod-container-benchmark':
    report['scope'] = 'Unchanged upstream pod/container startup benchmark with default five-second threshold; not functional conformance'
if a.suite == 'full-functional':
    report['scope'] = 'Single upstream functional CRI suite run; excludes five benchmarks; not Kubernetes conformance'
    report['web_image'] = a.web_image
    report['hostnet_image'] = a.hostnet_image
    report['functional_inventory_sha256'] = hashlib.sha256(inventory_file.read_bytes()).hexdigest()
report['guest_test_binary'] = test_binary
report['stage_test_binary'] = a.stage_test_binary
(w / 'run.sh').write_text(script)
save()
try:
    binary = a.critest_binary.resolve()
    assert binary.is_relative_to('/usr/obj'), 'local test binary must be under /usr/obj'
    assert hashlib.sha256(binary.read_bytes()).hexdigest() == a.critest_sha256, 'local test binary hash mismatch'
    preview = subprocess.run([str(binary), '--ginkgo.dry-run', '--ginkgo.no-color', '--ginkgo.fail-on-empty',
                              '--ginkgo.focus=' + focus, '--ginkgo.json-report=' + str(w / 'selection.json'),
                              '--runtime-endpoint=unix:///nonexistent-5bsd-cri-selection.sock',
                              '--image-endpoint=unix:///nonexistent-5bsd-cri-selection.sock'] + suite_flags,
                             capture_output=True, text=True, timeout=90)
    (w / 'selection.log').write_text(preview.stdout + preview.stderr)
    assert preview.returncode == 0, 'local dry-run selection failed; no guest contacted'
    selected = [x for suite in json.loads((w / 'selection.json').read_text()) for x in suite['SpecReports']
                if x.get('LeafNodeType') == 'It' and x['State'] != 'skipped']
    assert len(selected) == len(expected) and {spec_name(x) for x in selected} == expected, 'unexpected test selection; no guest contacted'
    if a.suite in ('image-management', 'full-functional'):
        inventory_path = a.image_inventory.resolve()
        assert inventory_path.is_relative_to('/usr/obj'), 'image inventory must be under /usr/obj'
        inventory = json.loads(inventory_path.read_text())
        assert inventory['config_integrity_result'] == 'PASS', 'image config integrity not verified'
        assert inventory['critest_sha256'] == a.critest_sha256, 'inventory belongs to a different critest build'
        assert hashlib.sha256((inventory_path.parent/'consts.go').read_bytes()).hexdigest() == inventory['constants_sha256'], 'inventory source constants changed'
        expected_references = {
            'gcr.io/k8s-staging-cri-tools/test-image-tag:test',
            'gcr.io/k8s-staging-cri-tools/test-image-latest:latest',
            'gcr.io/k8s-staging-cri-tools/test-image-digest@sha256:9700f9a2f5bf2c45f2f605a0bd3bce7cf37420ec9d3ed50ac2758413308766bf',
            'gcr.io/k8s-staging-cri-tools/test-image-tag:all',
            'gcr.io/k8s-staging-cri-tools/test-image-1:latest',
            'gcr.io/k8s-staging-cri-tools/test-image-2:latest',
            'gcr.io/k8s-staging-cri-tools/test-image-3:latest',
            'gcr.io/k8s-staging-cri-tools/test-image-tags:1',
            'gcr.io/k8s-staging-cri-tools/test-image-tags:2',
            'gcr.io/k8s-staging-cri-tools/test-image-tags:3',
            'gcr.io/k8s-staging-cri-tools/test-image-user-uid:latest',
            'gcr.io/k8s-staging-cri-tools/test-image-user-username:latest',
            'gcr.io/k8s-staging-cri-tools/test-image-user-uid-group:latest',
            'gcr.io/k8s-staging-cri-tools/test-image-user-username-group:latest',
            'registry.k8s.io/pause:3.9',
            'k8s.gcr.io/pause:3.9',
        }
        assert set(inventory['images']) == expected_references, 'unexpected image reference inventory'
        fixture_ids = set()
        for reference, image in inventory['images'].items():
            assert image['config_audit']['result'] == 'PASS'
            for candidate in image['config_audit']['distinct_candidates']:
                for field, digest_field in [('manifest_file', 'manifest_digest'), ('config_file', 'config_digest')]:
                    artifact = (inventory_path.parent/candidate[field]).resolve()
                    assert artifact.is_relative_to(inventory_path.parent), 'invalid inventory artifact path'
                    assert 'sha256:'+hashlib.sha256(artifact.read_bytes()).hexdigest() == candidate[digest_field], 'image metadata artifact changed'
                fixture_ids.add(candidate['config_digest'].removeprefix('sha256:'))
        report['image_inventory_sha256'] = hashlib.sha256(inventory_path.read_bytes()).hexdigest()
        report['image_fixture_ids'] = sorted(fixture_ids)
        (w/'image-inventory.json').write_bytes(inventory_path.read_bytes())
        preflight = subprocess.run(ssh+[probe_budget('test -f /tests/5bsd-cloud-disposable && timeout -k 5 45 crictl --runtime-endpoint unix:///var/run/crio/crio.sock images -o json')], capture_output=True, text=True, timeout=a.probe_timeout_seconds + 150)
        (w/'image-preflight.stdout').write_text(preflight.stdout)
        (w/'image-preflight.stderr').write_text(preflight.stderr)
        assert preflight.returncode == 0, 'image preflight observation failed; kubelet not stopped'
        baseline = {image['id'].removeprefix('sha256:') for image in json.loads(preflight.stdout).get('images', [])}
        assert not baseline.intersection(fixture_ids), 'test image IDs overlap baseline images; refusing destructive image tests'
        if a.suite == 'full-functional':
            # Full runs require cached workload fixtures. Prove their IDs do
            # not overlap the images the destructive image specs remove.
            for index, image in enumerate((a.test_image, a.web_image, a.hostnet_image)):
                observation = subprocess.run(ssh+[probe_budget('test -f /tests/5bsd-cloud-disposable && timeout -k 5 45 crictl --runtime-endpoint unix:///var/run/crio/crio.sock inspecti '+shlex.quote(image))], capture_output=True, text=True, timeout=a.probe_timeout_seconds+150)
                (w/('fixture-'+str(index)+'.json')).write_text(observation.stdout)
                assert observation.returncode == 0, 'full suite workload fixtures must already be cached'
                identity = json.loads(observation.stdout)['status']['id'].removeprefix('sha256:')
                assert identity not in fixture_ids, 'workload fixture overlaps destructive image specs'

    if a.suite == 'security-groups-policy':
        # Upstream uses this fixed tag. Require the verified cached config before
        # staging tests or changing services; feature skips fail the final gate.
        reference = 'gcr.io/k8s-staging-cri-tools/test-image-predefined-group:latest'
        config_id = 'd6aa23b8db37170a3c7d95b3113f53a253136ac39740086b8508a7d5ed212042'
        observation = subprocess.run(ssh + [probe_budget('test -f /tests/5bsd-cloud-disposable && timeout -k 5 45 crictl --runtime-endpoint unix:///var/run/crio/crio.sock inspecti ' + shlex.quote(reference))], capture_output=True, text=True, timeout=a.probe_timeout_seconds + 150)
        (w/'groups-fixture.json').write_text(observation.stdout)
        (w/'groups-fixture.stderr').write_text(observation.stderr)
        assert observation.returncode == 0, 'groups policy suite requires the upstream fixture already cached'
        assert json.loads(observation.stdout)['status']['id'].removeprefix('sha256:') == config_id, 'upstream predefined-group fixture identity mismatch'
        report['groups_fixture'] = {'reference': reference, 'config_id': config_id, 'platform': 'linux/amd64'}

    if a.suite in ('security-nonewprivs', 'full-functional'):
        # Keep the upstream fixed-tag fixture unchanged, but reject a missing
        # or changed cache entry before staging tests or changing services.
        reference = 'registry.k8s.io/e2e-test-images/nonewprivs:1.3'
        config_id = '3e3d1785c0b6ea425c9206b489e187bd62b6dff42ec9451a7ad4c88b1886b86e'
        observation = subprocess.run(ssh + [probe_budget('test -f /tests/5bsd-cloud-disposable && timeout -k 5 45 crictl --runtime-endpoint unix:///var/run/crio/crio.sock inspecti ' + shlex.quote(reference))], capture_output=True, text=True, timeout=a.probe_timeout_seconds + 150)
        (w/'nonewprivs-fixture.json').write_text(observation.stdout)
        (w/'nonewprivs-fixture.stderr').write_text(observation.stderr)
        assert observation.returncode == 0, 'NoNewPrivs suite requires the upstream fixture already cached'
        assert json.loads(observation.stdout)['status']['id'].removeprefix('sha256:') == config_id, 'upstream NoNewPrivs fixture identity mismatch'
        if a.suite == 'full-functional':
            assert config_id not in fixture_ids, 'NoNewPrivs fixture overlaps destructive image specs'
        report['nonewprivs_fixture'] = {'reference': reference, 'config_id': config_id, 'platform': 'linux/amd64'}

    if a.suite in ('multi-container', 'full-functional'):
        # The unchanged upstream spec uses this fixed tag and only pulls when
        # absent. Require the audited Linux/amd64 fixture already cached so
        # that a tag change cannot silently replace the tested fixture.
        httpd_reference = 'registry.k8s.io/e2e-test-images/httpd:2.4.39-4'
        httpd_id = '444b9e2765dc90f9da2738600e3d4450e37f32cdd714c7b73b1a3864fd607940'
        observation = subprocess.run(ssh + [probe_budget('test -f /tests/5bsd-cloud-disposable && timeout -k 5 45 crictl --runtime-endpoint unix:///var/run/crio/crio.sock inspecti ' + shlex.quote(httpd_reference))], capture_output=True, text=True, timeout=a.probe_timeout_seconds + 150)
        (w/'httpd-fixture.json').write_text(observation.stdout)
        (w/'httpd-fixture.stderr').write_text(observation.stderr)
        assert observation.returncode == 0, 'multi-container suite requires the upstream httpd fixture already cached'
        assert json.loads(observation.stdout)['status']['id'].removeprefix('sha256:') == httpd_id, 'upstream httpd fixture identity mismatch'
        if a.suite == 'full-functional':
            assert httpd_id not in fixture_ids, 'HTTPD fixture overlaps destructive image specs'
        report['httpd_fixture'] = {'reference': httpd_reference, 'config_id': httpd_id, 'platform': 'linux/amd64'}

    report['selection'] = {'result': 'DRY_RUN_ONLY', 'selected': sorted(expected), 'tests_executed': False}
    save()
    if a.stage_test_binary:
        # A unique directory and exclusive creation prevent overwriting guest files.
        size = binary.stat().st_size
        # Staging a test executable is not an image pull: keep a fixed reserve
        # and account for the exact payload instead of reserving 20% of root.
        stage_reserve = max(256 * 1024 * 1024, size)
        stage = ('set -eu; test -f /tests/5bsd-cloud-disposable; '
                 'set -- $(df -k /tmp | tail -1); '
                 'test "$(( $4 * 1024 - ' + str(size) + ' ))" -ge ' + str(stage_reserve) + '; '
                 'mkdir -m 700 ' + shlex.quote(guest) + '; umask 077; set -C; cat > ' + shlex.quote(test_binary) +
                 '; test "$(sha256 -q ' + shlex.quote(test_binary) + ')" = ' + shlex.quote(a.critest_sha256) +
                 '; chmod 500 ' + shlex.quote(test_binary))
        with binary.open('rb') as source:
            staged = subprocess.run(ssh + [stage], stdin=source, capture_output=True, timeout=180)
        (w / 'stage.stdout').write_bytes(staged.stdout)
        (w / 'stage.stderr').write_bytes(staged.stderr)
        assert staged.returncode == 0, 'candidate staging failed before service changes; inspect retained guest evidence'
    with (w / 'ssh.stdout').open('w') as out, (w / 'ssh.stderr').open('w') as err:
        z = subprocess.run(ssh + ['sh -s'], input=script, text=True, stdout=out, stderr=err, timeout=ssh_observation_budget)
    report['ssh_exit_code'] = z.returncode
    if 'PREFLIGHT_COMPLETE' not in (w / 'ssh.stdout').read_text():
        raise RuntimeError('guest preflight failed before upstream specs; inspect ssh.stdout/ssh.stderr and test binary identity')
    evidence_files = ('processes-before.txt', 'processes-after.txt', 'binaries.txt', 'mounts-before.txt', 'mounts-after.txt', 'jails-before.txt', 'jails-after.txt', 'before.json', 'after.json', 'containers-before.json', 'containers-after.json', 'run.log', 'report.json', 'test.exit', 'restore.log', 'restore.exit')
    if a.suite in ('image-management', 'full-functional'):
        evidence_files += ('images-before.json', 'images-after.json')
        if not a.test_image:
            evidence_files += ('image-disk-before.txt',)
    if a.test_image:
        evidence_files += ('test-images.yaml', 'image-pull.log', 'image-before.json', 'image-before.stderr', 'image-disk-before.txt')
    if a.suite in ('networking-port-forward', 'host-network-port-forward', 'multi-container', 'full-functional'):
        evidence_files += ('pf-before.txt', 'pf-after.txt', 'ports-before.txt', 'cni-before.txt', 'cni-after.txt')
    # One connection avoids repeated SSH startup under load. Preserve the raw
    # transfer on failure and validate the entire archive before writing files.
    archive_path = w / 'guest-evidence.tar'
    with archive_path.open('xb') as output:
        transfer = subprocess.run(ssh + [shlex.join(['tar', '-cf', '-', '-C', guest, '--', *evidence_files])],
                                  stdout=output, stderr=subprocess.PIPE, timeout=180)
    (w / 'evidence-transfer.stderr').write_bytes(transfer.stderr)
    # A hard timeout can prevent Ginkgo from creating report.json. Preserve
    # other validated diagnostics without treating incomplete evidence as PASS.
    evidence = read_evidence_archive(archive_path, evidence_files, allow_missing=True)
    report['evidence_archive_sha256'] = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    report['evidence_files_missing'] = sorted(set(evidence_files) - set(evidence))
    report['evidence_transfer_exit_code'] = transfer.returncode
    for name, data in evidence.items():
        (w / name).write_bytes(data)
    assert transfer.returncode == 0 and not report['evidence_files_missing'], 'evidence transfer incomplete; validated diagnostics, raw archive and guest files retained'
    if a.stage_test_binary:
        cleanup = subprocess.run(ssh + ['test "$(sha256 -q ' + shlex.quote(test_binary) + ')" = ' +
                                  shlex.quote(a.critest_sha256) + ' && rm ' + shlex.quote(test_binary)],
                                 capture_output=True, text=True, timeout=90)
        report['staged_binary_removed'] = cleanup.returncode == 0
        assert cleanup.returncode == 0, 'could not remove verified staged test executable'
    suites = json.loads((w / 'report.json').read_text())
    cases = [x for suite in suites for x in suite['SpecReports'] if x.get('LeafNodeType') == 'It' and x['State'] != 'skipped']
    report['cases'] = [{'name': spec_name(x), 'state': x['State']} for x in cases]
    before = {x['id'] for x in json.loads((w / 'before.json').read_text()).get('items', [])}
    after = {x['id'] for x in json.loads((w / 'after.json').read_text()).get('items', [])}
    report['sandbox_ids_added'] = sorted(after - before)
    report['sandbox_ids_removed'] = sorted(before - after)
    report['kubelet_state_restored'] = (w / 'restore.exit').read_text().strip() == '0'
    report['kubelet_service_restored'] = None if a.standalone_worker else report['kubelet_state_restored']
    report['test_exit_code'] = int((w / 'test.exit').read_text())
    container_ids = [{x['id'] for x in json.loads((w / ('containers-' + phase + '.json')).read_text()).get('containers', [])} for phase in ('before', 'after')]
    report['container_ids_added'] = sorted(container_ids[1] - container_ids[0])
    report['container_ids_removed'] = sorted(container_ids[0] - container_ids[1])
    for resource in ('mounts', 'jails'):
        inventories = [set((w / (resource + '-' + phase + '.txt')).read_text().splitlines()) for phase in ('before', 'after')]
        report[resource + '_added'] = sorted(inventories[1] - inventories[0])
        report[resource + '_removed'] = sorted(inventories[0] - inventories[1])
    report['storage_workers_before'] = storage_workers((w / 'processes-before.txt').read_text())
    report['storage_workers_after'] = storage_workers((w / 'processes-after.txt').read_text())
    assert not report['storage_workers_before'] and not report['storage_workers_after'], 'storage archive worker observed; inspect pending runtime operation before retry'
    assert not any(report[resource + suffix] for resource in ('mounts', 'jails') for suffix in ('_added', '_removed')), 'mount or jail inventory changed after test cleanup'
    if a.suite in ('networking-port-forward', 'host-network-port-forward', 'multi-container', 'full-functional'):
        report['cni_hashes'] = {Path(line.split()[1]).name: line.split()[0] for line in (w/'cni-before.txt').read_text().splitlines()}
        assert sorted((w/'cni-before.txt').read_text().splitlines()) == sorted((w/'cni-after.txt').read_text().splitlines()), 'CNI binaries changed during test'
        report['pf_redirects_restored'] = sorted((w/'pf-before.txt').read_text().splitlines()) == sorted((w/'pf-after.txt').read_text().splitlines())
        assert report['pf_redirects_restored'], 'CNI PF redirect rules changed after cleanup'
    if a.suite in ('image-management', 'full-functional'):
        image_ids = [{image['id'] for image in json.loads((w/('images-'+phase+'.json')).read_text()).get('images', [])} for phase in ('before', 'after')]
        report['image_ids_added'] = sorted(image_ids[1]-image_ids[0])
        report['image_ids_removed'] = sorted(image_ids[0]-image_ids[1])
        assert not report['image_ids_removed'], 'baseline image IDs removed by test'
    assert len(cases) == len(expected) and {spec_name(x) for x in cases} == expected and all(x['State'] == 'passed' for x in cases), 'expected all selected upstream specs to pass'
    assert before == after, 'sandbox inventory changed after test cleanup'
    assert container_ids[0] == container_ids[1], 'container inventory changed after test cleanup'
    assert report['kubelet_state_restored'] and report['test_exit_code'] == 0 and z.returncode == 0
    report['result'] = 'PASS'
except Exception as e:
    report.update(result='FAIL', error=str(e))
    if isinstance(e, subprocess.TimeoutExpired):
        report['failure_kind'] = 'OBSERVATION_TIMEOUT; inspect remote process/evidence before any retry'
finally:
    save()
print(json.dumps(report, indent=2))
raise SystemExit(report['result'] != 'PASS')
