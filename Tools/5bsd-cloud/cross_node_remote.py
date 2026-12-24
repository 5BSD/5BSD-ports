"""Pinned SSH transport for a native disposable control-plane coordinator.

The authenticated control-plane kubeconfig remains on the guest. The local HTTP
proxy port is loopback-only and owned by the SSH forwarding process.
"""
import http.client, json, os, re, secrets, select, shlex, socket, stat, subprocess, tempfile, time, urllib.error
from pathlib import Path


def require(value,message):
    if not value:raise RuntimeError(message)


def load_config(path):
    p=Path(path);require(p.is_absolute() and p.is_file() and not p.is_symlink(),'remote config must be absolute regular file')
    c=json.loads(p.read_text())
    require(set(c)=={'host','port','user','key','known_hosts','hostname'},'unexpected remote config')
    require(c['host']=='127.0.0.1' and c['user']=='root','only root over loopback is supported')
    require(type(c['port']) is int and 1024<=c['port']<=65535,'invalid SSH port')
    require(re.fullmatch(r'[a-z0-9](?:[-a-z0-9.]*[a-z0-9])?',c['hostname']) is not None,'invalid hostname')
    for x in ('key','known_hosts'):
        f=Path(c[x]);require(f.is_absolute() and f.is_file() and not f.is_symlink(),'missing SSH input '+x)
    return c


def ssh_args(c, forward=False):
    return ['ssh','-F','/dev/null','-T','-o','BatchMode=yes','-o','IdentitiesOnly=yes','-o','IdentityAgent=none','-o','StrictHostKeyChecking=yes',
            '-o','UserKnownHostsFile='+c['known_hosts'],'-o','GlobalKnownHostsFile=/dev/null','-o','ClearAllForwardings='+('no' if forward else 'yes'),
            '-o','ExitOnForwardFailure=yes','-o','ConnectTimeout=30','-o','ServerAliveInterval=30','-o','ServerAliveCountMax=6',
            '-i',c['key'],'-p',str(c['port'])]


def validate_guest(c,runner=subprocess.run):
    shell='test -f /tests/5bsd-cloud-disposable && test ! -L /tests/5bsd-cloud-disposable && test "$(hostname)" = '+shlex.quote(c['hostname'])
    r=runner(ssh_args(c)+['root@'+c['host'],shell],text=True,capture_output=True,timeout=90)
    require(r.returncode==0,'native control-plane marker or identity check failed')


def kubectl(c,args,data=None,timeout=150,runner=subprocess.run):
    require(isinstance(args,list) and all(isinstance(x,str) for x in args),'invalid kubectl arguments')
    remote=shlex.join(['/usr/local/bin/kubectl','--kubeconfig=/usr/local/etc/kubernetes/admin.conf','--request-timeout=90s']+args)
    remote='test -f /tests/5bsd-cloud-disposable && test ! -L /tests/5bsd-cloud-disposable && test "$(hostname)" = '+shlex.quote(c['hostname'])+' && exec '+remote
    r=runner(ssh_args(c)+['root@'+c['host'],remote],input=data,text=True,capture_output=True,timeout=timeout)
    if r.returncode:raise RuntimeError('remote kubectl failed (%s): %s'%(r.returncode,r.stderr[-2000:]))
    return r.stdout.strip()


class UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, path, timeout):
        super().__init__('localhost',timeout=timeout);self.path=path
    def connect(self):
        self.sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);self.sock.settimeout(self.timeout);self.sock.connect(self.path)


def request(path,method,resource,data=None,timeout=90):
    conn=UnixHTTPConnection(path,timeout)
    try:
        payload=None if data is None else json.dumps(data).encode()
        conn.request(method,resource,body=payload,headers={'Content-Type':'application/json','Host':'localhost'})
        response=conn.getresponse();body=response.read()
        if response.status>=400:raise urllib.error.HTTPError(resource,response.status,response.reason,response.headers,None)
        return json.loads(body)
    finally:conn.close()


def proxy(c,popen=subprocess.Popen):
    local=tempfile.TemporaryDirectory(prefix='5bsd-xdns-',dir='/tmp');local_path=local.name+'/api.sock'
    remote_dir='/tmp/5bsd-cross-'+secrets.token_hex(12);remote_path=remote_dir+'/api.sock'
    # Remote shell retains the child and exits when the SSH stdin closes.
    # The directory is exclusive and mode 0700; cleanup only touches our path.
    d=shlex.quote(remote_dir);sock=shlex.quote(remote_path)
    guard='test -f /tests/5bsd-cloud-disposable && test ! -L /tests/5bsd-cloud-disposable && test "$(hostname)" = '+shlex.quote(c['hostname'])
    script=guard+' && umask 077 && mkdir -m 700 '+d+' && ( '
    cleanup='if test "$(ps -o ppid= -p "$child" | tr -d " ")" = "$$"; then kill "$child" 2>/dev/null || true; wait "$child" 2>/dev/null || true; fi; rm -f '+sock+'; rmdir '+d
    script+='trap '+shlex.quote(cleanup)+' EXIT HUP INT TERM; '
    script+='/usr/local/bin/kubectl --kubeconfig=/usr/local/etc/kubernetes/admin.conf proxy --unix-socket='+sock+' & child=$!; cat >/dev/null )'
    forward=local_path+':'+remote_path
    try:
        process=popen(ssh_args(c,forward=True)+['-o','StreamLocalBindMask=0177','-L',forward,'root@'+c['host'],script],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
    except Exception:local.cleanup();raise
    return process,local,local_path,remote_path


def verify_local_socket(path):
    p=Path(path);parent=os.lstat(p.parent);entry=os.lstat(p)
    require(stat.S_ISDIR(parent.st_mode) and parent.st_uid==os.geteuid() and parent.st_mode & 0o077==0,'unsafe local proxy directory')
    require(stat.S_ISSOCK(entry.st_mode) and entry.st_uid==os.geteuid() and entry.st_mode & 0o077==0,'unsafe local proxy socket')


def wait_ready(process, remote_path, timeout=30):
    deadline=time.monotonic()+timeout;data=b''
    while b'\n' not in data:
        remaining=deadline-time.monotonic()
        if remaining<=0:raise RuntimeError('remote proxy readiness timed out')
        ready,_,_=select.select([process.stdout],[],[],remaining)
        if not ready:raise RuntimeError('remote proxy readiness timed out')
        chunk=os.read(process.stdout.fileno(),1024)
        if not chunk:raise RuntimeError('remote proxy exited before readiness')
        data+=chunk
        if len(data)>4096:raise RuntimeError('excessive proxy output')
    line=data.split(b'\n',1)[0].decode('utf-8',errors='replace').strip()
    require(line=='Starting to serve on '+remote_path,'unexpected remote proxy readiness response')
    require(process.poll() is None,'proxy exited during startup')


def close_proxy(process,local):
    errors=[]
    try:
        if process.stdin:process.stdin.close()
        try:status=process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            errors.append('proxy shutdown timed out');process.terminate()
            try:process.wait(timeout=10)
            except subprocess.TimeoutExpired:process.kill();process.wait();errors.append('proxy killed')
        else:
            if status:errors.append('proxy exited with status '+str(status))
    finally:
        if process.stdout:process.stdout.close()
        local.cleanup()
    if errors:raise RuntimeError('; '.join(errors))
