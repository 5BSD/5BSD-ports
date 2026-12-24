"""Render a guarded .56 underlay setup for one disposable 5BSD worker."""
import ipaddress
import re
import shlex


def render(hostname,address):
    if not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',hostname):
        raise ValueError('DNS label hostname required')
    ip=ipaddress.IPv4Address(address);network=ipaddress.IPv4Network('172.30.56.0/24')
    if ip not in network or ip in (network.network_address,network.broadcast_address,network.network_address+1,network.network_address+2):
        raise ValueError('available private native-lab worker address required')
    q=shlex.quote
    preflight=('set -eu; test -f /tests/5bsd-cloud-disposable; '
      'test "$(hostname)" = '+q(hostname)+'; '
      'test ! -e /etc/rc.conf.d/netif; test ! -L /etc/rc.conf.d/netif; '
      'ifconfig vtnet1 >/dev/null; '
      '! ifconfig vtnet1 | grep -q "^[[:space:]]*inet "; '
      'if service kubelet status >/dev/null 2>&1; then exit 1; fi')
    conf='ifconfig_vtnet1="up"\nifconfig_vtnet1_alias0="inet '+str(ip)+'/24"\n'
    apply=('set -eu; ifconfig vtnet1 up; ifconfig vtnet1 inet '+str(ip)+'/24 alias; '
           'umask 077; set -C; printf %s '+q(conf)+' > /etc/rc.conf.d/netif; '
           'ifconfig vtnet1 | grep -F -- '+q('inet '+str(ip)+' '))
    return preflight,apply


def main():
    import argparse,hashlib,json,os,subprocess
    from pathlib import Path
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--worker',type=Path,required=True);p.add_argument('--key',type=Path,required=True)
    p.add_argument('--work',type=Path,required=True);p.add_argument('--port',type=int,default=25443)
    p.add_argument('--hostname',default='worker-qualification-r3');p.add_argument('--address',default='172.30.56.3')
    a=p.parse_args();worker,key,work=(x.resolve() for x in (a.worker,a.key,a.work))
    if any(not x.is_relative_to('/usr/obj') for x in (worker,key,work)) or work.exists() or not work.parent.is_dir() or not 1024<=a.port<=65535:
        p.error('new work, lab paths and unprivileged port required')
    for f in (worker/'known_hosts',key):
        if f.is_symlink() or not f.is_file():p.error('pinned host and private key required')
    preflight,apply=render(a.hostname,a.address)
    os.umask(0o077);work.mkdir(mode=0o700)
    report={'result':'RUNNING','stage':'preflight','hostname':a.hostname,'address':a.address,
            'scope':'disposable underlay address only; no Kubernetes join or pod-network proof'}
    def save():(work/'result.json').write_text(json.dumps(report,indent=2)+'\n')
    def remote(command):
        return subprocess.run(['ssh','-F','/dev/null','-o','IdentitiesOnly=yes','-o','ForwardAgent=no','-o','ClearAllForwardings=yes','-o','GlobalKnownHostsFile=/dev/null','-o','BatchMode=yes','-o','ConnectTimeout=120','-o','StrictHostKeyChecking=yes',
           '-o','UserKnownHostsFile='+str(worker/'known_hosts'),'-i',str(key),'-p',str(a.port),
           'root@127.0.0.1','sh -c '+shlex.quote(command)],capture_output=True,text=True,check=True,timeout=240)
    save()
    try:
        remote(preflight);report['stage']='apply';save();(work/'apply.sh').write_text(apply)
        result=remote(apply);(work/'apply.log').write_text(result.stdout+result.stderr)
        report.update(result='ADDRESS_CONFIGURED_NOT_NETWORK_QUALIFIED',stage='done')
    except (OSError,ValueError,subprocess.SubprocessError) as e:
        if isinstance(e,subprocess.CalledProcessError):(work/'apply.log').write_text((e.stdout or '')+(e.stderr or ''))
        report.update(result='FAILED_INSPECT_BEFORE_RETRY',error_type=type(e).__name__)
    save();print(json.dumps(report,indent=2));return int(report['result']!='ADDRESS_CONFIGURED_NOT_NETWORK_QUALIFIED')
if __name__=='__main__':raise SystemExit(main())
