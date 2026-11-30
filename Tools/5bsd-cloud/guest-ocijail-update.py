#!/usr/local/bin/python3.12
"""Guest-only CPU affinity update regression tests; never install the runtime."""
from pathlib import Path
import argparse, concurrent.futures, hashlib, json, os, subprocess, time
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--expected-hostname', default='5bsd-crio-softupdates')
parser.add_argument('--expected-hostuuid', help='UUID from independent guest identity observation')
args=parser.parse_args()
root=Path(__file__).resolve().parent
os.chdir(root)
assert Path('/tests/5bsd-cloud-disposable').is_file()
assert subprocess.check_output(['hostname'],text=True).strip()==args.expected_hostname
if args.expected_hostuuid:
    assert subprocess.check_output(['sysctl','-n','kern.hostuuid'],text=True).strip()==args.expected_hostuuid
assert subprocess.check_output(['sysctl','-n','hw.ncpu'],text=True).strip()=='2'
assert subprocess.check_output(['jls','-n','jid'],text=True).strip()==''
(root/'state').mkdir()
(root/'evidence').mkdir()
record={'result':'RUNNING','cases':[], 'scope':'OCI CPU-affinity updates on native/Linux jails; no CRI resize or quota/memory qualification'}
owned=[]
def installed_runtime_hash():
    path=Path('/usr/local/bin/ocijail')
    if path.is_file(): return hashlib.sha256(path.read_bytes()).hexdigest()
    return 'NONREGULAR' if path.exists() or path.is_symlink() else None
installed=installed_runtime_hash()
assert installed!='NONREGULAR', 'installed runtime path is not a regular file'
record['installed_runtime_before']=installed
record['expected_hostname']=args.expected_hostname
record['expected_hostuuid']=args.expected_hostuuid

def save(): (root/'result.json').write_text(json.dumps(record,indent=2)+'\n')
def run(argv,data=None,ok=True):
    p=subprocess.run(argv,input=data,text=True,capture_output=True,timeout=120)
    idx=len(record['cases'])
    record['cases'].append({'argv':argv,'input':data,'exit':p.returncode,'stdout':p.stdout,'stderr':p.stderr})
    save()
    if ok and p.returncode: raise RuntimeError('command failed: '+str(argv)+' '+p.stderr)
    return p

def oci(*args,**kw): return run([str(root/'ocijail'),'--root',str(root/'state'),*args],**kw)
def update(cid,value,ok=True):
    return oci('update','--resources','-',cid,data=json.dumps(value),ok=ok)
def mask(cid):
    state=json.loads((root/'state'/cid/'state.json').read_text())
    text=run(['cpuset','-g','-j',str(state['jid'])]).stdout
    return text.splitlines()[0].split('mask:',1)[1].strip()
def check_mask(cid,want):
    actual=mask(cid)
    if actual!=want: raise RuntimeError(f'{cid}: expected {want}, got {actual}')
    state=json.loads((root/'state'/cid/'state.json').read_text())
    if state['status']=='running':
        process_mask=run(['cpuset','-g','-p',str(state['pid'])]).stdout.splitlines()[0].split('mask:',1)[1].strip()
        if process_mask!=want: raise RuntimeError(f'{cid}: process mask {process_mask} differs from jail {want}')
        tids=run(['ps','-H','-p',str(state['pid']),'-o','tid=']).stdout.split()
        assert tids
        for tid in tids:
            thread_mask=run(['cpuset','-g','-t',tid]).stdout.splitlines()[0].split('mask:',1)[1].strip()
            if thread_mask!=want: raise RuntimeError(f'{cid}: thread {tid} mask {thread_mask} differs from jail {want}')
def reject(cid,value):
    before=mask(cid); state=(root/'state'/cid/'state.json').read_bytes()
    p=update(cid,value,ok=False)
    assert p.returncode!=0,p
    assert mask(cid)==before
    assert (root/'state'/cid/'state.json').read_bytes()==state

def create(cid,abi,parent=None):
    b=root/cid;b.mkdir()
    conf={'ociVersion':'1.0.2','root':{'path':'/'},'process':{'args':[str(root/('probe-'+abi)),'serve'],'cwd':'/','env':[],'user':{'uid':1000,'gid':1000}},'annotations':{'org.freebsd.jail.ip4.addr':'127.0.0.1'}}
    if parent: conf['annotations']['org.freebsd.parentJail']=parent
    (b/'config.json').write_text(json.dumps(conf))
    owned.append(cid)
    # The child inherits these descriptors and writes after create exits.
    with (b/'stdout').open('w') as out,(b/'stderr').open('w') as err:
        p=subprocess.run([str(root/'ocijail'),'--root',str(root/'state'),'create','-b',str(b),cid],stdout=out,stderr=err,timeout=120)
    assert p.returncode==0,(b/'stderr').read_text()
    check_mask(cid,'0, 1')

def delete(cid):
    oci('delete','--force',cid)
    owned.remove(cid)
    assert not (root/'state'/cid).exists()

save()
try:
 for abi in ['freebsd','linux']:
    cid='cpu-update-'+abi
    create(cid,abi)
    update(cid,{'cpu':{'cpus':'0'},'memory':{}})
    check_mask(cid,'0')
    oci('start',cid)
    deadline=time.monotonic()+120
    while 'probe serving os='+abi not in (root/cid/'stdout').read_text():
        if time.monotonic()>deadline: raise RuntimeError('probe did not start: '+(root/cid/'stderr').read_text())
        time.sleep(.2)
    update(cid,{'cpu':{'cpus':'0-1','mems':''},'memory':{}});check_mask(cid,'0, 1')
    update(cid,{'cpu':{'cpus':'1'}});check_mask(cid,'1')
    # A fresh exec/fork must inherit the narrowed jail mask.
    process={'args':['/bin/sh','-c','/bin/cpuset -g -p $$'],'cwd':'/',
             'env':[],'user':{'uid':1000,'gid':1000}}
    process_path=root/cid/'exec.json';process_path.write_text(json.dumps(process))
    output=oci('exec','--process',str(process_path),cid).stdout
    assert output.splitlines()[0].split('mask:',1)[1].strip()=='1',output
    # Even jail root cannot expand a process beyond its jail CPU set.
    jid=json.loads((root/'state'/cid/'state.json').read_text())['jid']
    escaped=run(['jexec',str(jid),'/bin/cpuset','-l','0','/usr/bin/true'],ok=False)
    assert escaped.returncode!=0,escaped
    check_mask(cid,'1')
    for value in [{'cpu':{'cpus':'2'}},{'cpu':{'cpus':'0','quota':1000}},
                  {'cpu':{'cpus':'0'},'memory':{'limit':1048576}},
                  {'cpu':{'cpus':'0,'}},{'cpu':{'cpus':'-1'}},
                  {'cpu':{'cpus':0}},{'cpu':{'mems':'0'}},
                  {'unified':{'memory.max':'1024'}},None]:
        reject(cid,value)
    update(cid,{'cpu':{},'memory':{}});check_mask(cid,'1')
    before=mask(cid)
    assert oci('update','--resources','-',cid,data='{',ok=False).returncode!=0
    check_mask(cid,before)
    # Verify updates serialize without deadlock or partial JSON state writes.
    # These nested masks have a valid intersection in either ordering.
    commands=[[str(root/'ocijail'),'--root',str(root/'state'),'update','-r','-',cid] for _ in range(2)]
    def concurrent_one(pair):
        command,cpus=pair
        return subprocess.run(command,input=json.dumps({'cpu':{'cpus':cpus}}),text=True,capture_output=True,timeout=120)
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        results=list(pool.map(concurrent_one,zip(commands,['0-1','1'])))
    assert all(p.returncode==0 for p in results),results
    update(cid,{'cpu':{'cpus':'0-1'}});check_mask(cid,'0, 1')
    # Exec inherits the container's jail mask; check the init process too.
    pid=json.loads((root/'state'/cid/'state.json').read_text())['pid']
    run(['cpuset','-g','-p',str(pid)])
    oci('kill',cid,'9')
    deadline=time.monotonic()+120
    while json.loads(oci('state',cid).stdout)['status']!='stopped':
        if time.monotonic()>deadline: raise RuntimeError('container did not stop')
        time.sleep(.2)
    assert update(cid,{'cpu':{'cpus':'0'}},ok=False).returncode!=0
    delete(cid)
    assert update(cid,{'cpu':{'cpus':'0'}},ok=False).returncode!=0
    record[abi]='PASS';save()
 # Restrict a parent jail, then verify a child cannot expand past it.
 create('cpu-update-parent','freebsd')
 update('cpu-update-parent',{'cpu':{'cpus':'0'}})
 # Child starts with inherited mask, unlike the general create helper.
 b=root/'cpu-update-child';b.mkdir()
 conf=json.loads((root/'cpu-update-parent/config.json').read_text())
 conf['annotations']['org.freebsd.parentJail']='cpu-update-parent'
 (b/'config.json').write_text(json.dumps(conf));owned.append('cpu-update-child')
 with (b/'stdout').open('w') as out,(b/'stderr').open('w') as err:
    p=subprocess.run([str(root/'ocijail'),'--root',str(root/'state'),'create','-b',str(b),'cpu-update-child'],stdout=out,stderr=err,timeout=120)
 assert p.returncode==0,(b/'stderr').read_text()
 check_mask('cpu-update-child','0')
 reject('cpu-update-child',{'cpu':{'cpus':'1'}})
 reject('cpu-update-child',{'cpu':{'cpus':'0-1'}})
 check_mask('cpu-update-parent','0')
 delete('cpu-update-child');delete('cpu-update-parent')
 record['parent_boundary']='PASS'
 for badid in ['../outside','.','..','/tmp/outside']:
    assert update(badid,{},ok=False).returncode!=0
 record['result']='PASS'
except Exception as e:
 record.update(result='FAIL',error=str(e));raise
finally:
 errors=[]
 for cid in reversed(owned.copy()):
    try: delete(cid)
    except Exception as e: errors.append(str(e))
 record['cleanup_errors']=errors
 record['jails_after']=subprocess.check_output(['jls','-n','jid','name'],text=True)
 record['installed_runtime_unchanged']=installed==installed_runtime_hash()
 if errors or record['jails_after'].strip() or not record['installed_runtime_unchanged']: record['result']='FAIL'
 save()
print(json.dumps({k:v for k,v in record.items() if k!='cases'},indent=2))
