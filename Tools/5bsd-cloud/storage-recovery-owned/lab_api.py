"""Authenticated SSH/Kubernetes transport and append-only fixture intent journal."""
import fcntl, hashlib, json, os, re, shlex, stat, subprocess, tempfile
from pathlib import Path

def unique_keys(pairs):
 result={}
 for key,value in pairs:
  if key in result:raise ValueError('duplicate JSON key')
  result[key]=value
 return result

NAME = re.compile(r'^[a-z0-9](?:[-a-z0-9.]*[a-z0-9])?$')
RESOURCES = {'Pod':'pods', 'ConfigMap':'configmaps'}

class Journal:
 """Private-directory, one-writer journal; corrupt/partial records fence recovery."""
 def __init__(self, path, resume=False):
  self.path=Path(path); self.broken=False
  parent=self.path.parent.stat()
  if not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.geteuid() or parent.st_mode & 0o077:
   raise RuntimeError('journal directory must be private and owned by this user')
  flags=os.O_RDWR|os.O_NOFOLLOW|(0 if resume else os.O_CREAT|os.O_EXCL)
  self.fd=os.open(self.path,flags,0o600)
  try:
   st=os.fstat(self.fd)
   if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or st.st_mode & 0o077 or st.st_nlink!=1:
    raise RuntimeError('untrusted journal file')
   fcntl.lockf(self.fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
   if not resume:
    dfd=os.open(self.path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(dfd)
    finally:os.close(dfd)
  except BaseException:
   os.close(self.fd);self.broken=True;raise
 def records(self):
  os.lseek(self.fd,0,os.SEEK_SET);chunks=[]
  while True:
   x=os.read(self.fd,65536)
   if not x:break
   chunks.append(x)
  data=b''.join(chunks)
  if not data or not data.endswith(b'\n'):raise RuntimeError('empty or incomplete journal')
  try:
   records=[json.loads(line,object_pairs_hook=unique_keys) for line in data.splitlines()]
   if any(not isinstance(x,dict) for x in records):raise ValueError('record must be object')
   return records
  except (ValueError,UnicodeError) as e:raise RuntimeError('corrupt journal') from e
 def append(self, value):
  if self.broken:raise RuntimeError('journal fenced after write failure')
  data=(json.dumps(value,sort_keys=True,separators=(',',':'))+'\n').encode()
  try:
   os.lseek(self.fd,0,os.SEEK_END)
   while data:
    n=os.write(self.fd,data)
    if n<=0:raise OSError('short journal write')
    data=data[n:]
   os.fsync(self.fd)
  except BaseException:
   self.broken=True;raise
 def close(self):os.close(self.fd)

def digest_fd(fd):
 os.lseek(fd,0,os.SEEK_SET);h=hashlib.sha256()
 while True:
  data=os.read(fd,65536)
  if not data:break
  h.update(data)
 os.lseek(fd,0,os.SEEK_SET)
 return h.hexdigest()

def pinned_ssh(known_hosts,key,binding,port,user,command,payload,runner=subprocess.run):
 """Copy pinned credentials into a private temporary directory for OpenSSH.

 Requires the local UID and its temporary directory to be trusted; OpenSSH
 closes inherited descriptors, so this does not protect against a hostile
 process running as the same UID or against transient in-place modification.
 """
 if not isinstance(binding,dict) or set(binding)!={'known_hosts','id_ed25519'}:raise RuntimeError('incomplete credential binding')
 with tempfile.TemporaryDirectory(prefix='storage-ssh-') as dirname:
  paths={}
  for name,path in [('known_hosts',known_hosts),('id_ed25519',key)]:
   fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
   try:
    st=os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or st.st_mode & (0o077 if name=='id_ed25519' else 0o022) or st.st_nlink!=1:raise RuntimeError('untrusted credential file')
    if digest_fd(fd)!=binding[name]:raise RuntimeError('credential digest changed')
    data=[]
    while True:
     chunk=os.read(fd,65536)
     if not chunk:break
     data.append(chunk)
    content=b''.join(data)
    if hashlib.sha256(content).hexdigest()!=binding[name] or digest_fd(fd)!=binding[name]:raise RuntimeError('credential changed while copying')
   finally:os.close(fd)
   dst=Path(dirname)/name;out=os.open(dst,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
   try:
    remaining=content
    while remaining:
     n=os.write(out,remaining)
     if n<=0:raise OSError('short credential write')
     remaining=remaining[n:]
   finally:os.close(out)
   paths[name]=dst
  ssh=['ssh','-F','/dev/null','-o','IdentitiesOnly=yes','-o','ForwardAgent=no','-o','ClearAllForwardings=yes','-o','GlobalKnownHostsFile=/dev/null','-T','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','ConnectTimeout=10','-o','UserKnownHostsFile='+str(paths['known_hosts']),'-i',str(paths['id_ed25519']),'-p',str(port),user+'@127.0.0.1',shlex.join(command)]
  r=runner(ssh,input=None if payload is None else json.dumps(payload),text=True,capture_output=True,timeout=60)
  if any(hashlib.sha256(paths[n].read_bytes()).hexdigest()!=binding[n] for n in paths):raise RuntimeError('credential changed during operation; outcome ambiguous')
  if r.returncode:raise RuntimeError('SSH command failed: '+r.stderr[-1000:])
  return r.stdout

class API:
 def __init__(self, root, expected_namespace_uid, runner=subprocess.run, binding=None, port=22240, user='tester', kubeconfig='/etc/kubernetes/admin.conf', key_path=None, sudo=True):
  if not expected_namespace_uid:raise ValueError('cluster namespace UID required')
  if not isinstance(port,int) or not 1<=port<=65535 or user not in ('root','tester') or not kubeconfig.startswith('/') or '..' in Path(kubeconfig).parts:raise ValueError('invalid control endpoint')
  self.root=Path(root);self.expected_uid=expected_namespace_uid;self.runner=runner;self.binding=binding;self.port=port;self.user=user;self.kubeconfig=kubeconfig;self.key_path=Path(key_path) if key_path else self.root/'id_ed25519';self.sudo=sudo
  self.control={'endpoint':'127.0.0.1:'+str(port),'user':user,'kubeconfig':kubeconfig,'sudo':sudo}
 def execute(self, command, payload=None):
  return pinned_ssh(self.root/'known_hosts',self.key_path,self.binding,str(self.port),self.user,command,payload,self.runner)
 def kubectl(self):return (['sudo'] if self.sudo else [])+['/usr/local/bin/kubectl','--kubeconfig='+self.kubeconfig,'--request-timeout=25s']
 def request(self, method, path, payload=None):
  command=self.kubectl()+[method,'--raw',path]
  if payload is not None:command.extend(['-f','-'])
  return json.loads(self.execute(command,payload))
 def exec_probe(self,namespace,name,args):
  self.authenticate();self.path('Pod',namespace,name)
  if not isinstance(args,list) or any(not isinstance(x,str) for x in args):raise ValueError('invalid probe arguments')
  cmd=self.kubectl()+['-n',namespace,'exec',name,'--','/probe']+args
  return self.execute(cmd)
 def get_runtime_class(self,name):
  if not isinstance(name,str) or not NAME.fullmatch(name):raise ValueError('invalid runtime class')
  self.authenticate();return self.request('get','/apis/node.k8s.io/v1/runtimeclasses/'+name)
 def get_node(self,name):
  if not isinstance(name,str) or not NAME.fullmatch(name):raise ValueError('invalid node name')
  self.authenticate();return self.request('get','/api/v1/nodes/'+name)
 def get_optional(self,kind,namespace,name):
  self.authenticate();self.path(kind,namespace,name)
  cmd=self.kubectl()+['-n',namespace,'get',RESOURCES[kind],name,'--ignore-not-found','-o','json']
  output=self.execute(cmd)
  return json.loads(output) if output.strip() else None
 def authenticate(self):
  ns=self.request('get','/api/v1/namespaces/kube-system')
  if ns.get('metadata',{}).get('uid')!=self.expected_uid:raise RuntimeError('cluster identity mismatch')
 def path(self,kind,namespace,name=None):
  if kind not in RESOURCES or not isinstance(namespace,str) or not NAME.fullmatch(namespace) or (name is not None and (not isinstance(name,str) or not NAME.fullmatch(name))):raise ValueError('invalid Kubernetes object path')
  path='/api/v1/namespaces/'+namespace+'/'+RESOURCES[kind]
  return path if name is None else path+'/'+name
 def create(self,obj):
  self.authenticate();return self.request('create',self.path(obj['kind'],obj['metadata']['namespace']),obj)
 def get(self,kind,namespace,name):
  self.authenticate();return self.request('get',self.path(kind,namespace,name))
 def delete(self,kind,namespace,name,options):
  self.authenticate();return self.request('delete',self.path(kind,namespace,name),options)
