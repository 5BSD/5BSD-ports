#!/usr/bin/env python3.12
"""Build and test a fresh kube-proxy port, retaining package provenance.

Run under the external /usr/obj/5BSD-heavy-build.lock after timed guest tests.
Uses installed build dependencies; never installs a package on the host.
"""
import argparse
import hashlib
import importlib.util
import json
import os
import re
from pathlib import Path
import shutil
import subprocess


P1_TESTS = {
    'TestUDPAnchorAndByteBoundsDoNotPersistOrLoad',
    'TestUDPCancelSupersededIntentPreservesInstalledAndHistory',
    'TestUDPCrashAfterCommitRefusesAmbiguousReplay',
    'TestUDPDeletionAndRecreationRetainOwners',
    'TestUDPFailedLoadRetainsDurableIntent',
    'TestUDPHistoryBoundPreservesLastInstalled',
    'TestUDPJournalDiskRecoveryAndLock',
    'TestUDPJournalRejectsUnsafePathsAndFiles',
    'TestUDPJournalRejectsWritableAncestor',
    'TestUDPJournalRulesKeepOrderingAndNoStateMutation',
    'TestUDPJournalSerializedBoundaryIncludesNewline',
    'TestUDPOwnershipFullReconcileLifecycle',
    'TestUDPOwnershipStableUIDAndReappearance',
    'TestUDPPendingIntentSupersededBeforeLoad',
    'TestUDPPersistenceFailurePreventsLoad',
    'TestUDPSupersededIntentBoundNeverLoadsOldRules',
    'TestUDPUnknownAndChangedAnchorRefused',
}
PF_PACKAGE = "k8s.io/kubernetes/pkg/proxy/pf"
CURRENT_PORTREVISION = 16
DEFAULT_PF_INCLUDE_ROOT = Path('/usr/obj/usr/src/amd64.amd64/tmp/usr/include')
PF_SOURCE_HEADER = Path('/usr/src/contrib/openbsd-pf/sys/net/pfvar.h')


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def inputs(port):
    paths = [p for p in port.iterdir() if p.is_file()]
    paths += [p for p in (port/'files').rglob('*') if p.is_file()]
    return {str(p.relative_to(port)): sha(p) for p in sorted(paths)}


def port_revision(port):
    values = re.findall(r'^PORTREVISION\s*=\s*([0-9]+)\s*$', (port/'Makefile').read_text(), re.MULTILINE)
    if len(values) != 1: raise ValueError('one literal PORTREVISION required')
    return int(values[0])


def validate_candidate_revision(port, expected, native=False):
    revision = port_revision(port)
    if revision != expected or revision != (8 if native else 7):
        raise ValueError('explicit candidate revision required: '+str(8 if native else 7))
    return revision


def verify_go_tests(log, package=PF_PACKAGE, required=P1_TESTS):
    started, passed = set(), set()
    package_pass = False
    for line in log.splitlines():
        try: event = json.loads(line)
        except ValueError:
            if line.lstrip().startswith(('{'+'"Time"', '{'+'"Action"')):
                raise ValueError('malformed Go JSON evidence')
            continue
        if not isinstance(event, dict) or event.get('Package') != package: continue
        action, test = event.get('Action'), event.get('Test')
        if action in ('fail','skip'): raise ValueError('Go failure or skip: '+str(test or package))
        if test:
            if package_pass: raise ValueError('test event after package completion')
            if action == 'run':
                if test in started: raise ValueError('duplicate test start: '+test)
                started.add(test)
            elif action == 'pass':
                if test not in started or test in passed: raise ValueError('invalid test completion: '+test)
                passed.add(test)
        elif action == 'pass':
            if package_pass or started != passed: raise ValueError('duplicate or incomplete package completion')
            package_pass = True
    missing = required - passed
    if missing or not package_pass or started != passed:
        raise ValueError('missing test/package completion: '+','.join(sorted(missing)))
    return sorted(passed)


CURRENT_PF_TESTS = {
    'TestConditionalIdentityValidatesCompleteKernelCompareKey',
    'TestConditionalIdentityEmptyAnchorUsesNoRulesShape',
    'TestConditionalCleanupReconcileUsesDurableOwnerAndExactAnchor',
    'TestUDPServingIncludesEmptyCurrentService',
    'TestDeletedServiceHistoricalFrontendUsesNoRulesAndRetiredOwner',
    'TestMissingUDPAnchorRecognizesOnlyDIOCGetRulesEINVAL',
    'TestUDPConditionalTransactionAEmptyBAndSameFDTicket',
    'TestUDPConditionalTransactionRejectsAmbiguousGenerationAndReleases',
    'TestUDPConditionalTransactionPropagatesTicketReleaseError',
    'TestUDPGenerationJournalTransitionsAndRecovery',
    'TestUDPGenerationJournalRejectsUnsafeJournal',
    'TestDualStackIPv6RulesUseIPv6NodeSource',
    'TestUDPIPv6ServiceCleanupReconcile',
    'TestUDPIPv6OutboundAndCrossFamilyPreservation',
    'TestUDPIPv4MappedLoopbackNotFrontend',
    'TestExistingUDPEmptyDeleteThenRecreated',
    'TestExistingUDPExpiredContextNoInventory',
    'TestExistingUDPFailuresPreserveAcknowledgedCount',
    'TestExistingUDPLateStateAfterFirstScan',
    'TestExistingUDPOutboundAndSourceNAT',
    'TestExistingUDPPeriodicScanAndFailureRetries',
    'TestExistingUDPReconcileNodePortAndFailureRetry',
    'TestExistingUDPSelectsOnlyRemovedBackend',
    'TestExistingUDPServingUnreadyEndpointPreserved',
    'TestHostSourceIPv6AndEmptyPool',
    'TestHostSourcePolicies',
    'TestNodePortClusterSNAT',
    'TestPolicyPoolDeterministic',
    'TestPolicyRules',
    'TestUDPInventoryBoundedGrowthAndEmpty',
    'TestUDPInventoryCancellationAroundCalls',
    'TestUDPInventoryDecodeFieldsAndFamilies',
    'TestUDPInventoryDynamicSizingAndResourceErrors',
    'TestUDPInventoryFailuresAndCloseDiscardSnapshot',
    'TestUDPInventoryLocalCreatorStability',
    'TestUDPInventoryNativeBatchBoundariesAndCancellation',
    'TestUDPInventoryNativeCreatorEndian',
    'TestUDPInventoryNativeLayoutDecode',
    'TestUDPInventoryNativeSizeAndAllocationErrors',
    'TestUDPInventoryNilAndFailedOpen',
    'TestUDPInventoryRejectsBeforeOpen',
    'TestUDPReconcileAddressFailurePreservesDeletion',
    'TestUDPReconcileAlreadyAbsentAnchor',
    'TestUDPReconcileDeleteRetry',
    'TestUDPReconcileEndpointEligibility',
    'TestUDPReconcileEndpointLifecycle',
    'TestUDPReconcileLoadFailureAndRetry',
    'TestUDPReconcilePolicyTableFailureAndRetry',
    'TestUDPReconcileProtocolIsolation',
    'TestUDPReconcileRecreatedServiceCancelsDeletion',
    'TestUDPReconcileRemoteOnlyLocalPolicy',
}
CURRENT_APP_TESTS = {"TestPFUDPCleanupRequiresNodeCIDRWatchdog", "TestPFUDPCleanupForwardsActualNodePodCIDRs"}

def current_test_receipt(log, package, required):
    passed = verify_go_tests(log, package=package, required=set(required))
    starts, terminal = 0, False
    for line in log.splitlines():
        try: event = json.loads(line)
        except ValueError: continue
        if not isinstance(event, dict) or event.get('Package') != package: continue
        if terminal: raise ValueError('event after package completion')
        if event.get('Action') == 'start': starts += 1
        if event.get('Action') == 'pass' and not event.get('Test'): terminal = True
    if starts != 1 or not terminal: raise ValueError('one complete package execution required')
    return passed


def current_payload_member(listing):
    # Match only normal spellings of the exact binary, not traversal aliases.
    allowed = {'usr/local/bin/kube-proxy', '/usr/local/bin/kube-proxy',
               './usr/local/bin/kube-proxy'}
    members = [name for name in listing.splitlines() if name in allowed]
    if len(members) != 1:
        raise ValueError('expected one exact kube-proxy payload member')
    return members[0]


def validate_current_revision(port, expected):
    revision = port_revision(port)
    if expected != CURRENT_PORTREVISION or revision != CURRENT_PORTREVISION:
        raise ValueError('fresh work and actual revision'+str(CURRENT_PORTREVISION)+' required')
    return revision


def validate_pf_include_root(root, source_header=PF_SOURCE_HEADER):
    """Require the staged buildworld PF ABI, without changing host headers."""
    root = Path(root).resolve(strict=True)
    source_header = Path(source_header).resolve(strict=True)
    if not root.is_relative_to('/usr/obj'):
        raise ValueError('PF include root must be under /usr/obj')
    header = root/'net/pfvar.h'
    if not header.is_file():
        raise ValueError('staged PF header is missing')
    staged = header.read_text()
    if 'DIOCUDPSTATECOND' not in staged or 'struct pfioc_udp_cond' not in staged:
        raise ValueError('staged PF header lacks the conditional UDP ABI')
    if sha(header) != sha(source_header):
        raise ValueError('staged PF header does not match current /usr/src ABI')
    return root, header


def current_go_environment(base, env, include_root):
    """Resolve GO_ENV with the staged ABI include path first in CGO_CFLAGS."""
    existing_cflags = subprocess.check_output(
        [*base, '-V', 'CGO_CFLAGS'], env=env, text=True).strip()
    cgo_flags = '-I' + str(include_root)
    if existing_cflags:
        cgo_flags += ' ' + existing_cflags
    goenv = subprocess.check_output(
        [*base, 'CGO_CFLAGS=' + cgo_flags, '-V', 'GO_ENV'],
        env=env, text=True).strip()
    if not goenv or 'CGO_CFLAGS=' not in goenv:
        raise ValueError('ports GO_ENV does not contain CGO_CFLAGS')
    return goenv, cgo_flags


def build_current(args):
    # Normal ports path using buildworld's staged PF ABI; never install host headers.
    if args.native_candidate_config or args.native_config_sha256 or any(
            getattr(args, n.replace('-', '_')+'_review') or
            getattr(args, n.replace('-', '_')+'_review_sha256')
            for n in ('pf-cgo','pf-nocgo','app')):
        raise ValueError('revision'+str(CURRENT_PORTREVISION)+' uses staged native headers and normal ports, not legacy native review arguments')
    ports, work = args.ports.resolve(), args.work.resolve()
    if not all(p.is_relative_to('/usr/obj') for p in (ports, work)):
        raise ValueError('ports and work must be under /usr/obj')
    port = ports/'sysutils/kube-proxy'
    if work.exists():
        raise ValueError('fresh work directory required')
    validate_current_revision(port, args.expected_portrevision)
    include_root, pf_header = validate_pf_include_root(args.pf_include_root)
    before = inputs(port)
    pinned = {str(p):sha(p) for p in (Path(__file__).resolve(),ports/'Mk/Uses/go.mk',
                                     ports/'Mk/bsd.port.mk',pf_header,PF_SOURCE_HEADER)}
    cpus = int(subprocess.check_output(['sysctl','-n','hw.ncpu'],text=True))
    if cpus < 1: raise ValueError('invalid logical CPU count')
    os.umask(0o077); work.mkdir()
    shutil.copyfile(__file__, work/'builder.py')
    report = {'result':'RUNNING','portrevision':CURRENT_PORTREVISION,'expected_portrevision':CURRENT_PORTREVISION,
              'port_inputs':before,'builder_sha256':sha(Path(__file__)),
              'inputs_sha256':pinned,'logical_cpus':cpus,'commands':[],
              'pf_include_root':str(include_root),
              'pf_header_sha256':sha(pf_header),
              'tests':{},'state_invalidation_verified':False,
              'scope':'normal native ports built against current staged PF headers; PF/app tests and package; no live PF/conformance proof'}
    def save(): (work/'result.json').write_text(json.dumps(report,indent=2)+'\n')
    def guard():
        if inputs(port)!=before or any(sha(Path(p))!=h for p,h in pinned.items()):
            raise RuntimeError('build input changed')
    env={'PATH':'/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin'}
    base=['make','-C',str(port),'WRKDIRPREFIX='+str(work/'workdirs'),
          'PORT_DBDIR='+str(work/'options'),'PACKAGES='+str(work/'packages'),'DEFAULT_VERSIONS=go=1.26',
          'NO_DEPENDS=yes','BATCH=yes','INSTALL_AS_USER=true','MAKE_JOBS_NUMBER='+str(cpus)]
    def execute(command,label):
        guard();report['commands'].append(command);save()
        with (work/(label+'.log')).open('wb') as log:
            rc=subprocess.run(command,env=env,stdout=log,stderr=subprocess.STDOUT).returncode
        (work/(label+'-exit-status')).write_text(str(rc)+'\n')
        guard()
        if rc: raise RuntimeError(label+' exited '+str(rc))
    save()
    try:
        goenv,cgo_flags=current_go_environment(base,env,include_root)
        base+=['GO_ENV='+goenv+' GOENV=off GOTOOLCHAIN=local GOMAXPROCS='+str(cpus)+
               ' GOCACHE='+str(work/'go-cache')+' GOSUMDB=off']
        (work/'resolved-GO_ENV.txt').write_text(goenv+'\n')
        (work/'resolved-CGO_CFLAGS.txt').write_text(cgo_flags+'\n')
        for target in ('checksum','patch'):
            execute(['nice','-n','20',*base,target],target);report[target]='PASS';save()
        for name,package,target,required in (
                ('pf',PF_PACKAGE,'./pkg/proxy/pf',CURRENT_PF_TESTS),
                ('app','k8s.io/kubernetes/cmd/kube-proxy/app','./cmd/kube-proxy/app',CURRENT_APP_TESTS)):
            flags='-json -count=1 -p='+str(cpus)+' -mod=vendor -buildvcs=false'
            execute(['nice','-n','20',*base,'GO_TESTTARGET='+target,'GO_TESTFLAGS='+flags,'do-test'],'test-'+name)
            log=work/('test-'+name+'.log')
            passed=current_test_receipt(log.read_text(),package,required)
            report['tests'][name]={'package':package,'required':sorted(required),'passed':passed,'log_sha256':sha(log)};save()
        for target in ('stage','check-plist','package'):
            execute(['nice','-n','20',*base,target],target);report[target]='PASS';save()
        wrkdir=work/'workdirs'/str(port).lstrip('/')/'work'
        packages=list((wrkdir/'pkg').glob('*.pkg'))
        if len(packages)!=1: raise RuntimeError('expected one package')
        package=packages[0];binary=wrkdir/'stage/usr/local/bin/kube-proxy'
        binary_hash=sha(binary)
        payload_member=current_payload_member(subprocess.check_output(['tar','-tf',str(package)],text=True))
        report['package_payload_member']=payload_member
        payload=hashlib.sha256(subprocess.check_output(['tar','-xOf',str(package),payload_member])).hexdigest()
        if payload!=binary_hash: raise RuntimeError('package binary differs from staged binary')
        guard()
        report.update(result='PASS',package_path=str(package),package_sha256=sha(package),
                      binary_path=str(binary),binary_sha256=binary_hash,package_payload='PASS')
    except Exception as error: report.update(result='FAIL',error=str(error))
    save();print(json.dumps(report,indent=2));return int(report['result']!='PASS')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ports', type=Path, required=True)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--expected-portrevision', type=int, required=True, help='Explicit reviewed candidate revision; never a deployment default')
    parser.add_argument('--pf-include-root', type=Path, default=DEFAULT_PF_INCLUDE_ROOT,
                        help='matching buildworld staged include root under /usr/obj; never uses installed host PF headers')
    parser.add_argument('--native-candidate-config',type=Path,help='Explicit matched-stage native bridge qualification; revision8 only')
    parser.add_argument('--native-config-sha256')
    for name in ('pf-cgo','pf-nocgo','app'):
        parser.add_argument('--'+name+'-review',type=Path)
        parser.add_argument('--'+name+'-review-sha256')
    args = parser.parse_args()
    if args.expected_portrevision == CURRENT_PORTREVISION:
        return build_current(args)
    integration_path=Path(__file__).with_name('proxy-integrated-gates.py')
    integration_hash=sha(integration_path)
    spec=importlib.util.spec_from_file_location('integrated',integration_path)
    integrated=importlib.util.module_from_spec(spec);spec.loader.exec_module(integrated)
    if sha(integration_path)!=integration_hash:parser.error('integration helper changed while loading')
    if bool(args.native_candidate_config)!=bool(args.native_config_sha256):parser.error('native config and explicit hash required together')
    native=None;native_proof=None
    if args.native_candidate_config:
        helper=Path(__file__).with_name('proxy-native-provenance.py')
        spec=importlib.util.spec_from_file_location('native',helper);native=importlib.util.module_from_spec(spec);spec.loader.exec_module(native)
        native_proof=native.verify_inputs(args.native_candidate_config,args.native_config_sha256)
    try: reviews=integrated.review_specs(args,native is not None,P1_TESTS,native.NATIVE_TESTS if native else set())
    except (ValueError,OSError,KeyError) as error: parser.error(str(error))
    integration_inputs={str(integration_path):integration_hash,
                        str(Path(__file__).with_name('pf_source_gate.py')):integrated.GATE_SHA256}
    ports, work = args.ports.resolve(), args.work.resolve()
    if not all(p.is_relative_to('/usr/obj') for p in (ports, work)):
        parser.error('ports and work must be under /usr/obj')
    port = ports/'sysutils/kube-proxy'
    if work.exists() or not (port/'Makefile').is_file():
        parser.error('existing proxy port and new work directory required')
    try: revision = validate_candidate_revision(port, args.expected_portrevision,native is not None)
    except ValueError as error: parser.error(str(error))
    required=P1_TESTS | (native.NATIVE_TESTS if native else set())
    before = inputs(port)
    builder_hash = sha(Path(__file__))
    framework = {str(path): sha(path) for path in (ports/'Mk/Uses/go.mk', ports/'Mk/bsd.port.mk')}
    cpus = int(subprocess.check_output(['sysctl', '-n', 'hw.ncpu']))
    os.umask(0o077)
    work.mkdir()
    shutil.copyfile(__file__, work/'builder.py')
    report = {'result': 'RUNNING', 'scope': ('Fresh kube-proxy package, complete PF cgo/nocgo and cmd/kube-proxy/app Go package tests; no live PF or Kubernetes conformance' if native else 'Fresh kube-proxy package and complete PF Go package tests; no live PF or Kubernetes conformance'),
              'port_inputs': before, 'builder_sha256': builder_hash, 'framework_sha256': framework,
              'portrevision': revision, 'expected_portrevision': args.expected_portrevision,
              'required_tests': ({name:spec['required'] for name,spec in reviews.items()} if native else sorted(required)), 'state_invalidation_verified': False,
              'logical_cpus': cpus, 'test_packages': ['./pkg/proxy/pf'], 'commands': [],
              'integrated_review_records':reviews,'integration_helper_sha256':integration_inputs}

    def save():
        (work/'result.json').write_text(json.dumps(report, indent=2)+'\n')

    env = dict(os.environ, INSTALL_AS_USER='true', GOTOOLCHAIN='local', GOMAXPROCS=str(cpus))
    base = ['make', '-C', str(port), 'WRKDIRPREFIX='+str(work/'workdirs'),
            'DEFAULT_VERSIONS=go=1.26', 'NO_DEPENDS=yes', 'BATCH=yes',
            'PORT_DBDIR='+str(work/'options'), 'MAKE_JOBS_NUMBER='+str(cpus),
            'GO_TESTTARGET=./pkg/proxy/pf',
            'GO_TESTFLAGS=-json -buildvcs=false -mod=vendor -count=1 -p='+str(cpus)]
    save()
    source=None;module_inputs={}
    def check_integrated():
        if inputs(port)!=before or sha(Path(__file__))!=builder_hash or any(sha(Path(name))!=digest for name,digest in framework.items()):
            raise RuntimeError('qualification inputs changed')
        for name,digest in integration_inputs.items():
            if sha(Path(name))!=digest:raise RuntimeError('integrated source gate input changed')
        if source is not None:
            proof=integrated.verify_sources(source,reviews)
            integrated.verify_module_identity(source,module_inputs)
            return proof
    def execute(command,label):
        report['commands'].append(command);save()
        with (work/(label+'.log')).open('wb') as log:
            completed=subprocess.run(command,env=env,stdout=log,stderr=subprocess.STDOUT)
        (work/(label+'-exit-status')).write_text(str(completed.returncode)+'\n')
        if completed.returncode:raise RuntimeError(label+' exited '+str(completed.returncode))
    try:
        native_config=None
        if native:
            wrapper=Path(__file__).with_name('proxy-native-cc.py')
            native_config,cc_config=native.configure(native_proof,work,wrapper)
            native_helpers={str(p):sha(p) for p in (helper,wrapper,cc_config)}
            env.update(CC=str(wrapper),FIVEBSD_NATIVE_CC_CONFIG=str(cc_config),FIVEBSD_NATIVE_CC_CONFIG_SHA256=sha(cc_config),GOCACHE=str(work/'native-go-cache'))
            base+=['CC='+str(wrapper),'CGO_CFLAGS=--sysroot='+native_proof['sysroot'],'CGO_LDFLAGS=--sysroot='+native_proof['sysroot'],'GO_TESTFLAGS=-json -work -buildvcs=false -mod=vendor -count=1 -p='+str(cpus)]
            base,expanded=native.resolved_environment(base,env,work,native_config,cc_config,wrapper)
            base=integrated.tier_make(base,reviews['pf-cgo'],cpus)
            report['test_packages']=['./pkg/proxy/pf','./cmd/kube-proxy/app']
            report['native']={'expanded_environment':expanded,'inputs':native_proof,'compiler_config':native_config,'helper_sha256':native_helpers,'running_host':subprocess.check_output(['uname','-a'],text=True).strip(),'scope':'native compile plus pure unit tests; no PF ioctl/runtime kernel qualification'}
            save()
        for target in ('checksum', 'patch', 'test', 'stage', 'check-plist', 'package'):
            check_integrated()
            if inputs(port) != before or sha(Path(__file__)) != builder_hash or any(sha(Path(path)) != digest for path,digest in framework.items()):
                raise RuntimeError('port inputs changed during qualification')
            if native:
                native.verify_inputs(args.native_candidate_config,args.native_config_sha256)
                for name,digest in native_helpers.items():native.pinned(name,digest)
            if native and target=='test':
                tier_results={}
                for name,specification in reviews.items():
                    check_integrated()
                    native.verify_inputs(args.native_candidate_config,args.native_config_sha256)
                    for path,digest in native_helpers.items():native.pinned(path,digest)
                    if inputs(port)!=before:raise RuntimeError('port input changed between test tiers')
                    tier_base=integrated.tier_make(base,specification,cpus)
                    expanded=subprocess.check_output([*tier_base,'-n','do-test'],env=env,text=True)
                    integrated.verify_expanded(expanded,specification,cpus)
                    (work/(name+'-expanded.txt')).write_text(expanded)
                    # Explicit do-test bypasses the ports test cookie, so every
                    # CGO/app tier actually executes its own complete package.
                    execute(['nice','-n','20',*tier_base,'do-test'],'test-'+name)
                    check_integrated()
                    log=work/('test-'+name+'.log')
                    passed=verify_go_tests(log.read_text(),package=specification['package'],required=set(specification['required']))
                    tier_results[name]={'package':specification['package'],'tier':specification['tier'],'required':specification['required'],'passed':passed,'log_sha256':sha(log),'expanded_sha256':sha(work/(name+'-expanded.txt')),'record_sha256':specification['sha256']}
                    report['tests']=tier_results;save()
                report['native']['actual']=native.verify_trace_records(work/'native-trace',native_config)
                report[target]='PASS';save();continue
            command = ['nice', '-n', '20', *base, target]
            report['commands'].append(command)
            save()
            with (work/(target+'.log')).open('wb') as log:
                completed = subprocess.run(command, env=env, stdout=log, stderr=subprocess.STDOUT)
            (work/(target+'-exit-status')).write_text(str(completed.returncode)+'\n')
            if completed.returncode:
                raise RuntimeError(target+' exited '+str(completed.returncode))
            if inputs(port) != before or sha(Path(__file__)) != builder_hash or any(sha(Path(path)) != digest for path,digest in framework.items()):
                raise RuntimeError('qualification inputs changed during step')
            if native and target=='patch':
                source=Path(subprocess.check_output([*base,'-V','WRKSRC'],env=env,text=True).strip()).resolve()
                if not source.is_relative_to(work/'workdirs'):raise RuntimeError('source escaped private ports work directory')
                module_inputs=integrated.module_identity(source)
                if not re.search(r'^module\s+k8s\.io/kubernetes\s*$',(source/'go.mod').read_text(),re.MULTILINE):raise RuntimeError('unexpected Kubernetes module')
                report['module_inputs']=module_inputs
                report['integrated_source']=check_integrated()
                report['native']['source_inputs']=native.source_identity(source,native_proof)
                for var in ('GO_ENV','MAKE_ENV','CGO_CFLAGS','CGO_LDFLAGS'):
                    (work/('resolved-'+var+'.txt')).write_text(subprocess.check_output([*base,'-V',var],env=env,text=True))
            if native and target in ('test','stage','check-plist','package'):
                check_integrated()
                native.source_identity(source,native_proof)
                report['native']['actual']=native.verify_trace_records(work/'native-trace',native_config)
            if target == 'test':
                report['tests'] = {'package': PF_PACKAGE, 'required': sorted(required),
                                   'passed': verify_go_tests((work/'test.log').read_text(),required=required),
                                   'log_sha256': sha(work/'test.log')}
            report[target] = 'PASS'
            save()
        if inputs(port) != before or sha(Path(__file__)) != builder_hash or any(sha(Path(path)) != digest for path,digest in framework.items()):
            raise RuntimeError('port inputs changed during qualification')
        wrkdir = work/'workdirs'/str(port).lstrip('/')/'work'
        packages = list((wrkdir/'pkg').glob('*.pkg'))
        if len(packages) != 1:
            raise RuntimeError('expected one package')
        package = packages[0]
        binary = wrkdir/'stage/usr/local/bin/kube-proxy'
        binary_hash = sha(binary)
        payload_hash = hashlib.sha256(subprocess.check_output(
            ['tar', '-xOf', str(package), '/usr/local/bin/kube-proxy'])).hexdigest()
        if payload_hash != binary_hash:
            raise RuntimeError('package binary differs from staged binary')
        if inputs(port) != before or sha(Path(__file__)) != builder_hash or any(sha(Path(path)) != digest for path,digest in framework.items()):
            raise RuntimeError('qualification inputs changed before publication of result')
        if native:
            native.verify_inputs(args.native_candidate_config,args.native_config_sha256)
            for name,digest in native_helpers.items():native.pinned(name,digest)
            report['native']['actual']=native.verify_trace_records(work/'native-trace',native_config)
        check_integrated()
        report.update(result='PASS', package_path=str(package), package_sha256=sha(package),
                      binary_path=str(binary), binary_sha256=binary_hash,
                      package_payload='PASS')
    except Exception as error:
        report.update(result='FAIL', error=str(error))
    save()
    print(json.dumps(report, indent=2))
    return int(report['result'] != 'PASS')


if __name__ == '__main__':
    raise SystemExit(main())
