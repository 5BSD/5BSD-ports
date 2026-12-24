#!/usr/bin/env python3.12
"""Prepare/build a native production-path topology observer; never execute it.

Use --build under the maintained external heavy-build lock, after guest test
coordination. Default only writes the build plan and observer source.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess

OBSERVER = '''//go:build freebsd && amd64 && cgo

package main

import (
	"encoding/json"
	"flag"
	"fmt"
	"os"
	"runtime"

	"golang.org/x/sys/unix"
	"k8s.io/klog/v2"
	"k8s.io/kubernetes/pkg/kubelet/cadvisor"
)

func observe() error {
	klog.InitFlags(nil)
	if err := flag.Set("v", "2"); err != nil {
		return err
	}
	host := flag.String("expected-hostname", "", "exact disposable guest hostname")
	uuid := flag.String("expected-hostuuid", "", "exact disposable guest kern.hostuuid")
	flag.Parse()
	if flag.NArg() != 0 || *host == "" || *uuid == "" {
		return fmt.Errorf("explicit guest identity required")
	}
	if runtime.GOOS != "freebsd" || runtime.GOARCH != "amd64" {
		return fmt.Errorf("native freebsd/amd64 required")
	}
	marker, err := os.Stat("/tests/5bsd-cloud-disposable")
	if err != nil || !marker.Mode().IsRegular() {
		return fmt.Errorf("disposable guest marker required")
	}
	actual, err := os.Hostname()
	if err != nil || actual != *host {
		return fmt.Errorf("guest hostname differs")
	}
	actualUUID, err := unix.Sysctl("kern.hostuuid")
	if err != nil || actualUUID != *uuid {
		return fmt.Errorf("guest hostuuid differs")
	}
	cpus, err := unix.SysctlUint32("kern.smp.cpus")
	if err != nil || cpus != 2 {
		return fmt.Errorf("two-vCPU guest required")
	}
	enforcement, err := unix.SysctlUint32("kern.mac_capability_isolation.enforce")
	if err != nil || enforcement != 1 {
		return fmt.Errorf("expected enforced guest required")
	}
	client, err := cadvisor.New(klog.Background(), nil, "/", nil, false, false)
	if err != nil {
		return err
	}
	info, err := client.MachineInfo()
	if err != nil {
		return err
	}
	return json.NewEncoder(os.Stdout).Encode(info)
}

func main() {
	if err := observe(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
'''


def require(ok, message):
    if not ok: raise ValueError(message)


def sha(path):
    with path.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def load_helper(path):
    spec=importlib.util.spec_from_file_location('qualified_kubelet_deployer',path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


def validate_receipt(receipt):
    r=json.loads(receipt.read_text())
    require(r.get('result') == r.get('package_payload') == 'PASS','completed package receipt required')
    require(r.get('portrevision') == r.get('expected_portrevision') == 7,'candidate7 receipt required')


def source_path(text, work):
    require(len(text.splitlines()) == 1,'ambiguous WRKSRC')
    source=Path(text.strip()).resolve()
    require(source.is_relative_to((work/'workdirs').resolve()),'WRKSRC outside isolated work tree')
    require((source/'go.mod').is_file(),'missing Kubernetes source module')
    require((source/'pkg/kubelet/cadvisor/topology_native_freebsd.go').is_file(),'native topology source missing')
    return source


def source_manifest(source):
    entries = {}
    for path in sorted(source.rglob("*")):
        name = str(path.relative_to(source))
        if path.is_symlink():
            require(path.resolve().is_relative_to(source.resolve()), "source symlink escapes isolated tree: "+name)
            entries[name] = {"symlink": os.readlink(path)}
        elif path.is_file():
            entries[name] = {"sha256": sha(path)}
    return entries


def build_command(base, cpus):
    require(type(cpus) is int and cpus > 0,'positive CPU count required')
    require('MAKE_JOBS_NUMBER='+str(cpus) in base,'port CPU budget differs')
    return ['nice','-n','20',*base,'GO_TARGET=./cmd/5bsd-topology-observer:topology-observer','do-build']


def port_build_inputs(text, source, work):
    names = ('GO_ENV','GO_BUILDFLAGS','GO_CMD','GO_WRKSRC','GO_WRKDIR_BIN','SETENVI')
    lines = text.splitlines()
    require(len(lines) == len(names),'ambiguous port build environment')
    values = dict(zip(names, lines))
    assignments = dict(item.split('=',1) for item in shlex.split(values['GO_ENV']))
    require(assignments.get('CGO_ENABLED') == '1','port must enable native cgo')
    require(assignments.get('GOTOOLCHAIN') == 'local','port toolchain must be local')
    require('GOWORK' not in assignments,'unexpected port workspace override')
    require('-mod=vendor' in shlex.split(values['GO_BUILDFLAGS']),'vendored port build required')
    require(shlex.split(values['SETENVI']) == ['/usr/bin/env','-i'],'isolated port environment required')
    require(Path(values['GO_WRKSRC']).resolve() == source,'port Go source mismatch')
    output = Path(values['GO_WRKDIR_BIN']).resolve()
    require(output.is_relative_to((work/'workdirs').resolve()),'port binary output escapes work tree')
    require((source/'go.work').is_file(),'production workspace missing')
    return values, output/'topology-observer'


def validate_build_metadata(text):
    values = {}
    for line in text.splitlines():
        fields = line.split()
        if len(fields) == 2 and fields[0] == 'build' and '=' in fields[1]:
            key, value = fields[1].split('=', 1)
            require(key not in values, 'duplicate build metadata: '+key)
            values[key] = value
    require(all(values.get(key) == value for key, value in
                [('GOOS', 'freebsd'), ('GOARCH', 'amd64'), ('CGO_ENABLED', '1')]), 'native cgo metadata missing')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for field in ('ports','work','build-report'):p.add_argument('--'+field,type=Path,required=True)
    p.add_argument('--build',action='store_true')
    a=p.parse_args()
    a.ports=a.ports.resolve();a.work=a.work.resolve();a.build_report=a.build_report.resolve()
    require(all(x.is_relative_to('/usr/obj') for x in (a.ports,a.work,a.build_report)),'all inputs/staging under /usr/obj required')
    require(not a.work.exists(),'new isolated work directory required')
    validate_receipt(a.build_report)
    here=Path(__file__).resolve()
    helper=here.with_name('deploy-kubelet-package-lab.py')
    builder=here.with_name('build-kubelet-package.py')
    identities={str(x):sha(x) for x in (here,helper,builder,a.build_report,a.ports/'Mk/Uses/go.mk',a.ports/'Mk/bsd.port.mk')}
    verify=load_helper(helper).verify
    proof=verify(a.build_report,a.ports)
    cpus=int(subprocess.check_output(['sysctl','-n','hw.ncpu'],text=True))
    require(cpus > 0,'invalid available logical CPUs')
    env=dict(os.environ,INSTALL_AS_USER='true',GOTOOLCHAIN='local',GOMAXPROCS=str(cpus),
             GOOS='freebsd',GOARCH='amd64',CGO_ENABLED='1',GOFLAGS='')
    env.pop('GOWORK',None)
    os.umask(0o077);a.work.mkdir()
    shutil.copyfile(here,a.work/'builder.py')
    (a.work/'observer.go').write_text(OBSERVER)
    observer_hash=sha(a.work/'observer.go')
    base=['make','-C',str(a.ports/'sysutils/kubelet'),'WRKDIRPREFIX='+str(a.work/'workdirs'),
          'DEFAULT_VERSIONS=go=1.26','NO_DEPENDS=yes','BATCH=yes','PORT_DBDIR='+str(a.work/'options'),'MAKE_JOBS_NUMBER='+str(cpus)]
    report={'result':'PREPARED','scope':'compile-only native observer; no native observation or guest qualification',
            'live_run_verified':False,'input_sha256':identities,'qualified_package':proof,
            'observer_source_sha256':observer_hash,'logical_cpus':cpus,'commands':[],
            'environment':{k:env[k] for k in ('GOOS','GOARCH','CGO_ENABLED','GOTOOLCHAIN','GOMAXPROCS','GOFLAGS')},
            'plan':[shlex.join([*base,'checksum']),shlex.join([*base,'patch']),
                    shlex.join(build_command(base,cpus))]}
    def save():
        tmp=a.work/'result.tmp';tmp.write_text(json.dumps(report,indent=2)+'\n');tmp.replace(a.work/'result.json')
    def guard():
        require(all(sha(Path(path))==digest for path,digest in identities.items()),'qualification helper/receipt changed')
        require(verify(a.build_report,a.ports)==proof,'qualified inputs/artifacts changed')
        require(sha(a.work/'observer.go')==observer_hash,'observer source changed')
    def run(command,label,cwd=None):
        report['commands'].append(command);save()
        with (a.work/(label+'.log')).open('wb') as log:
            subprocess.run(command,cwd=cwd,env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
        guard();report[label]='PASS';save()
    save()
    if not a.build:
        print(json.dumps(report,indent=2));return 0
    try:
        require(os.uname().sysname=='FreeBSD' and os.uname().machine=='amd64','native FreeBSD amd64 build host required')
        guard();report['result']='RUNNING';save()
        toolchain=subprocess.check_output(['go126','env','-json','GOVERSION','GOROOT','GOOS','GOARCH','CGO_ENABLED','CC','CXX','CGO_CFLAGS','CGO_CPPFLAGS','CGO_CXXFLAGS','CGO_LDFLAGS'],env=env,text=True)
        (a.work/'go-environment.json').write_text(toolchain)
        report['go_environment_sha256']=sha(a.work/'go-environment.json');save()
        for target in ('checksum','patch'):run(['nice','-n','20',*base,target],target)
        source=source_path(subprocess.check_output([*base,'-V','WRKSRC'],env=env,text=True),a.work)
        report['source']=str(source)
        require(not (source/'cmd/5bsd-topology-observer').exists(),'observer command path already exists')
        # Record the exact production Go inputs, not a copied discovery algorithm.
        production={str(f.relative_to(source)):sha(f) for f in sorted((source/'pkg/kubelet/cadvisor').glob('*.go'))}
        report['cadvisor_source_sha256']=production
        directory=source/'cmd/5bsd-topology-observer';directory.mkdir()
        shutil.copyfile(a.work/'observer.go',directory/'main.go')
        manifest=source_manifest(source)
        (a.work/'source-manifest.json').write_text(json.dumps(manifest,sort_keys=True,indent=2)+'\n')
        report['source_manifest_sha256']=sha(a.work/'source-manifest.json')
        variables = ('GO_ENV','GO_BUILDFLAGS','GO_CMD','GO_WRKSRC','GO_WRKDIR_BIN','SETENVI')
        query = [*base,*[item for name in variables for item in ('-V',name)]]
        resolved = subprocess.check_output(query,env=env,text=True)
        values, port_binary = port_build_inputs(resolved,source,a.work)
        (a.work/'port-build-environment.txt').write_text(resolved)
        report['port_build_environment'] = values
        report['port_build_environment_sha256'] = sha(a.work/'port-build-environment.txt')
        report['workspace_sha256'] = sha(source/'go.work')
        command = build_command(base,cpus)
        plan = subprocess.check_output([*command[:-1],'-n',command[-1]],env=env,text=True)
        require('GOPROXY=off' in plan and 'GOWORK=off' not in plan,'unexpected port offline/workspace plan')
        (a.work/'port-compile-plan.txt').write_text(plan)
        report['port_compile_plan_sha256'] = sha(a.work/'port-compile-plan.txt')
        require(not port_binary.exists(),'observer output already exists')
        port_binary.parent.mkdir(parents=True,exist_ok=True)
        run(command,'compile')
        require(subprocess.check_output(query,env=env,text=True)==resolved,'port build environment changed')
        binary=a.work/'topology-observer'
        require(port_binary.is_file() and not port_binary.is_symlink(),'missing or unsafe port observer output')
        shutil.copyfile(port_binary,binary)
        binary.chmod(0o500)
        require(source_manifest(source)==manifest,'isolated compilation source tree changed')
        require(sha(directory/'main.go')==observer_hash,'compiled observer source changed')
        require(binary.is_file() and binary.stat().st_size > 0,'missing compiled observer')
        # go version -m reads build metadata; it does not execute the observer.
        metadata=subprocess.check_output(['go126','version','-m',str(binary)],text=True)
        (a.work/'binary-build-info.txt').write_text(metadata)
        validate_build_metadata(metadata)
        guard();report.update(result='BUILT_NOT_RUN',binary_path=str(binary),binary_sha256=sha(binary),binary_build_info_sha256=sha(a.work/'binary-build-info.txt'))
    except Exception as error:
        report.update(result='FAIL',error=type(error).__name__+': '+str(error))
    save();print(json.dumps(report,indent=2));return int(report['result']!='BUILT_NOT_RUN')


if __name__=='__main__':raise SystemExit(main())
