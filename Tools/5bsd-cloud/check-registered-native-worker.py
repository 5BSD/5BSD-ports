#!/usr/bin/env python3.12
"""Read-only Ready check for a previously registered native worker."""
import argparse
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import shlex
import subprocess


def check(node, expected):
    if (node.get('metadata',{}).get('name') != expected['name'] or
        node.get('status',{}).get('nodeInfo',{}).get('operatingSystem') != 'freebsd' or
        node.get('spec',{}).get('podCIDR') != expected['pod_cidr'] or
        not any(x.get('type')=='InternalIP' and x.get('address')==expected['internal_ip'] for x in node.get('status',{}).get('addresses',[])) or
        not any(x.get('type')=='Ready' and x.get('status')=='True' for x in node.get('status',{}).get('conditions',[]))):
        raise ValueError('registered node identity, CIDR or readiness mismatch')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--join-result',type=Path,required=True);p.add_argument('--control-plane',type=Path,required=True)
    p.add_argument('--key',type=Path,required=True);p.add_argument('--port',type=int,default=25441);p.add_argument('--work',type=Path,required=True)
    a=p.parse_args();source,cp,key,work=(x.resolve() for x in (a.join_result,a.control_plane,a.key,a.work))
    if (any(not x.is_relative_to('/usr/obj') for x in (source,cp,key,work)) or work.exists() or not work.parent.is_dir() or not 1024<=a.port<=65535):p.error('new work and lab inputs under /usr/obj required')
    data=source.read_bytes();report=json.loads(data);expected=report.get('node_info',{})
    name=expected.get('name','')
    if (report.get('result')!='NODE_REGISTERED_NOT_READY_QUALIFIED' or report.get('kubeadm_join_succeeded') is not True or
        not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',name) or
        expected.get('operating_system')!='freebsd' or not expected.get('internal_ip') or not expected.get('pod_cidr')):
        p.error('successful registered join receipt required')
    ipaddress.IPv4Address(expected['internal_ip']);subnet=ipaddress.IPv4Network(expected['pod_cidr'],strict=True)
    if subnet.prefixlen!=24:p.error('assigned /24 required')
    for f in (cp/'known_hosts',key):
        if f.is_symlink() or not f.is_file():p.error('pinned host and private key required')
    os.umask(0o077);work.mkdir(mode=0o700)
    out={'result':'RUNNING','stage':'wait-ready','join_result_sha256':hashlib.sha256(data).hexdigest(),
         'scope':'authenticated API node readiness only; no network traffic or policy proof'}
    def save():(work/'result.json').write_text(json.dumps(out,indent=2)+'\n')
    def remote(command):
        return subprocess.run(['ssh','-F','/dev/null','-o','IdentitiesOnly=yes','-o','ForwardAgent=no','-o','ClearAllForwardings=yes','-o','GlobalKnownHostsFile=/dev/null','-o','BatchMode=yes','-o','ConnectTimeout=120','-o','StrictHostKeyChecking=yes',
             '-o','UserKnownHostsFile='+str(cp/'known_hosts'),'-i',str(key),'-p',str(a.port),'root@127.0.0.1',
             'sh -c '+shlex.quote(command)],capture_output=True,text=True,check=True,timeout=780).stdout
    save()
    try:
        remote('set -eu; test -f /tests/5bsd-cloud-disposable; export KUBECONFIG=/usr/local/etc/kubernetes/admin.conf; '
               '/usr/local/bin/kubectl wait --for=condition=Ready node/'+shlex.quote(name)+' --timeout=10m >/dev/null')
        out['stage']='inspect-node';save()
        data=remote('KUBECONFIG=/usr/local/etc/kubernetes/admin.conf /usr/local/bin/kubectl get node '+shlex.quote(name)+' -o json')
        check(json.loads(data),expected)
        out.update(result='NODE_READY',node_info=expected,stage='done')
    except (OSError,ValueError,subprocess.SubprocessError) as e:
        out.update(result='FAILED_INSPECT_BEFORE_RETRY',error_type=type(e).__name__)
    save();print(json.dumps(out,indent=2));return int(out['result']!='NODE_READY')
if __name__=='__main__':raise SystemExit(main())
