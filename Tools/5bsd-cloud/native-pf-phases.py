"""Render two guarded disposable-worker PF and post-registration CNI phases."""
import hashlib
import ipaddress
import json
import re
import shlex


def pf_phase(hostname,pf):
    if not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',hostname) or not pf:
        raise ValueError('hostname and PF sample required')
    q=shlex.quote
    pre='''set -eu
PATH=/sbin:/bin:/usr/sbin:/usr/bin:/usr/local/sbin:/usr/local/bin; export PATH
 test -f /tests/5bsd-cloud-disposable
 test "$(hostname)" = '''+q(hostname)+'''
 test "$(sysctl -n kern.mac_capability_isolation.enforce)" = 1
 test "$(sysctl -n net.pf.filter_local)" = 0
 test ! -e /etc/sysctl.conf.before-native-pf
 test ! -e /etc/rc.conf.before-native-pf
 test ! -e /etc/pf.conf
 test ! -L /etc/pf.conf
 if test -e /etc/sysctl.conf; then ! grep -Eq '^[[:space:]]*net[.]pf[.]filter_local[[:space:]]*=' /etc/sysctl.conf; fi
 pods=$(crictl --runtime-endpoint unix:///var/run/crio/crio.sock --timeout 120s pods -q); test -z "$pods"
 test "$(pfctl -s info | awk '/^Status:/ { print $2 }')" = Disabled
 rules=$(pfctl -sr); test -z "$rules"
 set -- /usr/local/etc/cni/net.d/*; test "$1" = '/usr/local/etc/cni/net.d/*'
 test ! -e /tmp/native-pf.conf; test ! -L /tmp/native-pf.conf
'''
    apply='''set -eu
PATH=/sbin:/bin:/usr/sbin:/usr/bin:/usr/local/sbin:/usr/local/bin; export PATH
 umask 077; set -C; printf %s '''+q(pf)+''' > /tmp/native-pf.conf
 pfctl -nf /tmp/native-pf.conf
 cp -p /etc/rc.conf /etc/rc.conf.before-native-pf
 install -m 600 /tmp/native-pf.conf /etc/pf.conf
 sysrc gateway_enable=YES pf_enable=YES
 sysctl net.inet.ip.forwarding=1
 if test -e /etc/sysctl.conf; then cp -p /etc/sysctl.conf /etc/sysctl.conf.before-native-pf; fi
 printf '\\nnet.pf.filter_local=1\\n' >> /etc/sysctl.conf
 sysctl net.pf.filter_local=1
 pfctl -f /etc/pf.conf
 pfctl -e
 rm /tmp/native-pf.conf
'''
    return pre,apply,hashlib.sha256(pf.encode()).hexdigest()


def cni_phase(hostname,network,pf_sha,rules_sha):
    network=ipaddress.IPv4Network(network,strict=True)
    if (network.prefixlen!=24 or not network.subnet_of(ipaddress.IPv4Network('10.245.0.0/16')) or
        not all(re.fullmatch('[0-9a-f]{64}',x or '') for x in (pf_sha,rules_sha)) or
        not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',hostname)):
        raise ValueError('native assigned pod /24 and pinned PF evidence required')
    config={'cniVersion':'0.4.0','name':'matching-lab','plugins':[{'type':'bridge','bridge':'cni-match','isGateway':True,'ipMasq':False,'hairpinMode':True,'ipam':{'type':'host-local','ranges':[[{'subnet':str(network),'gateway':str(network.network_address+1)}]],'routes':[{'dst':'0.0.0.0/0'}]}},{'type':'portmap','capabilities':{'portMappings':True},'snat':True}]}
    q=shlex.quote
    script='''set -eu
PATH=/sbin:/bin:/usr/sbin:/usr/bin:/usr/local/sbin:/usr/local/bin; export PATH
 test -f /tests/5bsd-cloud-disposable
 test "$(hostname)" = '''+q(hostname)+'''
 test "$(sysctl -n net.pf.filter_local)" = 1
 test "$(sysctl -n net.inet.ip.forwarding)" = 1
 test "$(sysctl -n kern.mac_capability_isolation.enforce)" = 1
 test "$(pfctl -s info | awk '/^Status:/ { print $2 }')" = Enabled
 test "$(sha256 -q /etc/pf.conf)" = '''+q(pf_sha)+'''
 rules=$(pfctl -sr)
 test "$(printf '%s\\n' "$rules" | sha256 -q)" = '''+q(rules_sha)+'''
 pods=$(crictl --runtime-endpoint unix:///var/run/crio/crio.sock --timeout 120s pods -q); test -z "$pods"
 set -- /usr/local/etc/cni/net.d/*; test "$1" = '/usr/local/etc/cni/net.d/*'
 test ! -e /usr/local/etc/cni/net.d/.10-matching.conflist.new
 case " $(ifconfig -C) " in *' bridge '*) ;; *) exit 1;; esac
 case " $(ifconfig -C) " in *' epair '*) ;; *) exit 1;; esac
'''
    script+='umask 077; set -C; printf %s '+q(json.dumps(config)+'\n')+' > /usr/local/etc/cni/net.d/.10-matching.conflist.new\n'
    script+='chmod 644 /usr/local/etc/cni/net.d/.10-matching.conflist.new\nmv /usr/local/etc/cni/net.d/.10-matching.conflist.new /usr/local/etc/cni/net.d/10-matching.conflist\n'
    return script


def main():
    import argparse,os,subprocess
    from pathlib import Path
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--phase',choices=('pf','cni'),required=True);p.add_argument('--work',type=Path,required=True)
    p.add_argument('--worker',type=Path,required=True);p.add_argument('--key',type=Path,required=True)
    p.add_argument('--ssh-port',type=int,required=True);p.add_argument('--hostname',default='worker-qualification-r3')
    p.add_argument('--pf-sample',type=Path);p.add_argument('--pf-result',type=Path);p.add_argument('--join-result',type=Path)
    a=p.parse_args();work,worker,key=(x.resolve() for x in (a.work,a.worker,a.key))
    paths=[work,worker,key]+[x.resolve() for x in (a.pf_sample,a.pf_result,a.join_result) if x]
    if any(not x.is_relative_to('/usr/obj') for x in paths) or work.exists() or not work.parent.is_dir() or not 1024<=a.ssh_port<=65535:
        p.error('new work and lab inputs under /usr/obj required')
    for f in (worker/'known_hosts',key):
        if f.is_symlink() or not f.is_file():p.error('pinned host key and private key required')
    hosthash=hashlib.sha256((worker/'known_hosts').read_bytes()).hexdigest()
    if a.phase=='pf':
        if a.pf_sample is None or a.pf_result or a.join_result:p.error('PF phase requires only --pf-sample')
        pre,apply,pfhash=pf_phase(a.hostname,a.pf_sample.read_text())
    else:
        if not a.pf_result or not a.join_result or a.pf_sample:p.error('CNI phase requires --pf-result and --join-result')
        pf=json.loads(a.pf_result.read_text());join=json.loads(a.join_result.read_text());node=join.get('node_info',{})
        if (pf.get('result')!='PF_CONFIGURED_NOT_TRAFFIC_QUALIFIED' or pf.get('hostkey_sha256')!=hosthash or
            pf.get('hostname')!=a.hostname or join.get('result')!='NODE_REGISTERED_NOT_READY_QUALIFIED' or
            join.get('kubeadm_join_succeeded') is not True or join.get('worker_known_hosts_sha256')!=hosthash or node.get('name')!='5bsd-native-worker' or
            node.get('operating_system')!='freebsd' or node.get('internal_ip')!='172.30.56.3'):
            p.error('matching PF and registered native worker receipts required')
        apply=cni_phase(a.hostname,node.get('pod_cidr',''),pf.get('pf_sha256'),pf.get('rules_sha256'))
        pre=None;pfhash=pf['pf_sha256']
    os.umask(0o077);work.mkdir(mode=0o700)
    result={'result':'RUNNING','phase':a.phase,'hostname':a.hostname,'hostkey_sha256':hosthash,'pf_sha256':pfhash,
            'scope':'disposable worker PF/CNI configuration only; no pod traffic, external egress or policy proof'}
    def save():(work/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    def remote(script):
        return subprocess.run(['ssh','-F','/dev/null','-o','IdentitiesOnly=yes','-o','ForwardAgent=no','-o','ClearAllForwardings=yes','-o','GlobalKnownHostsFile=/dev/null','-T','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','ConnectTimeout=120',
          '-o','UserKnownHostsFile='+str(worker/'known_hosts'),'-i',str(key),'-p',str(a.ssh_port),'root@127.0.0.1','sh -s'],
          input=script.encode(),stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True,timeout=600)
    save()
    try:
        if pre:result['stage']='preflight';save();remote(pre)
        result['stage']='apply';save();(work/'apply.sh').write_text(apply)
        run=remote(apply);(work/'apply.log').write_bytes(run.stdout+run.stderr)
        if a.phase=='pf':
            result['stage']='pin-active-rules';save()
            actual=remote('set -eu; test "$(sha256 -q /etc/pf.conf)" = '+shlex.quote(pfhash)+'; pfctl -sr\n').stdout
            if not actual or not actual.endswith(b'\n'):raise ValueError('cannot capture active PF rules')
            result['rules_sha256']=hashlib.sha256(actual).hexdigest()
            result['result']='PF_CONFIGURED_NOT_TRAFFIC_QUALIFIED'
        else:result.update(result='CNI_CONFIGURED_NOT_TRAFFIC_QUALIFIED',pod_cidr=node['pod_cidr'])
        result['stage']='done'
    except (OSError,ValueError,subprocess.SubprocessError) as e:
        if isinstance(e,subprocess.CalledProcessError):(work/'failure.log').write_bytes((e.stdout or b'')+(e.stderr or b''))
        result.update(result='FAILED_INSPECT_BEFORE_RETRY',error_type=type(e).__name__)
    save();print(json.dumps(result,indent=2));return int(not result['result'].endswith('NOT_TRAFFIC_QUALIFIED'))
if __name__=='__main__':raise SystemExit(main())
