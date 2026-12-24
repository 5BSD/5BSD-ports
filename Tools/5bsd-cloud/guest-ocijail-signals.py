#!/usr/local/bin/python3.12
"""Disposable 2-CPU guest only. Candidate runtime stays beside this script.
Native/Linux jail signal and stale-state cleanup tests; no quota/conformance claim.
"""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import select
import shlex
import stat
import subprocess
import time
import uuid


def require(value, message):
    if not value:
        raise RuntimeError(message)


def digest(path):
    path = Path(path)
    if not path.exists() and not path.is_symlink():
        return 'absent'
    require(stat.S_ISREG(path.lstat().st_mode), f'nonregular file: {path}')
    return hashlib.sha256(path.read_bytes()).hexdigest()


def ready_record(text, abi):
    fields = text.split()
    require(len(fields) == 2 and fields[1] == abi, 'ready ABI/shape mismatch')
    require(fields[0].isdigit() and 1 < int(fields[0]) <= 2147483647, 'invalid ready PID')
    return int(fields[0])


def reply_record(text, token, pid, abi):
    fields = text.split()
    require(len(fields) == 4 and fields[0] == token and fields[1] == str(pid)
            and fields[3] == abi and fields[2].isdigit(), 'reply identity mismatch')
    count = int(fields[2])
    require(count <= 1, 'unexpected duplicate pending signals')
    return count


def jail_records(text):
    records = {}
    for line in text.splitlines():
        row = dict(x.split('=', 1) for x in shlex.split(line))
        require(set(row) == {'jid', 'name'} and row['jid'].isdigit(), 'ambiguous jail listing')
        jid = int(row['jid'])
        require(jid > 0 and jid not in records, 'duplicate/invalid jail identity')
        records[jid] = row['name']
    return records


def wait_text(path, predicate, deadline):
    """Register before reading, then wait for directory writes (no sleep polling)."""
    fd = os.open(path.parent, os.O_RDONLY)
    try:
        with closing(select.kqueue()) as queue:
            change = select.kevent(fd, filter=select.KQ_FILTER_VNODE,
                                  flags=select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                                  fflags=select.KQ_NOTE_WRITE | select.KQ_NOTE_RENAME | select.KQ_NOTE_DELETE)
            queue.control([change], 0, 0)
            while True:
                if path.exists():
                    require(path.is_file() and not path.is_symlink(), 'unexpected response file type')
                    text = path.read_text()
                    if predicate(text):
                        return text
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(f'probe readiness/reply deadline: {path}')
                queue.control(None, 1, remaining)
    finally:
        os.close(fd)


class Lab:
    def __init__(self, root, args):
        self.root, self.args = root, args
        self.candidate = root / 'ocijail'
        self.state = root / 'state'
        self.owned, self.probes, self.outside = [], {}, None
        self.record = {'result': 'RUNNING', 'commands': [], 'rounds': [],
                       'scope': 'native/Linux jail signals and owned lifecycle cleanup; no full OCI/CRI conformance'}
        self.installed = args.installed_sha256

    def command(self, argv, ok=True, **kw):
        result = subprocess.run(list(map(str, argv)), text=True, capture_output=True, timeout=120, **kw)
        self.record['commands'].append({'argv': list(map(str, argv)), 'exit': result.returncode,
                                       'stdout': result.stdout, 'stderr': result.stderr})
        self.save()
        if ok:
            require(result.returncode == 0, f'command failed: {argv}: {result.stderr}')
        return result

    def oci(self, *argv, **kw):
        return self.command([self.candidate, '--root', self.state, *argv], **kw)

    def save(self):
        (self.root / 'result.json').write_text(json.dumps(self.record, indent=2) + '\n')

    def guard(self):
        require(os.geteuid() == 0, 'guest root required')
        require(self.root.is_relative_to('/tests') and self.root != Path('/tests'), 'run directory must be below /tests')
        require(not (self.root/'result.json').exists(), 'result path must be fresh')
        for directory in [self.root, *self.root.parents]:
            require(directory.stat().st_mode & 0o001, 'probe directory must be searchable by UID1000')
        marker = Path('/tests/5bsd-cloud-disposable')
        require(marker.is_file() and not marker.is_symlink(), 'disposable guest marker missing')
        require(self.command(['hostname']).stdout.strip() == self.args.expected_hostname, 'hostname mismatch')
        require(self.command(['sysctl', '-n', 'kern.hostuuid']).stdout.strip() == self.args.expected_hostuuid, 'host UUID mismatch')
        require(self.command(['sysctl', '-n', 'hw.ncpu']).stdout.strip() == '2', 'two-CPU guest required')
        require(not jail_records(self.command(['jls', '-n', 'jid', 'name']).stdout), 'guest already has jails')
        require(digest('/usr/local/bin/ocijail') == self.installed, 'installed runtime identity differs')
        for filename, expected in [('ocijail', self.args.candidate_sha256),
                                   ('probe-freebsd', self.args.native_probe_sha256),
                                   ('probe-linux', self.args.linux_probe_sha256)]:
            require(digest(self.root / filename) == expected, f'candidate input differs: {filename}')
            require((self.root/filename).stat().st_mode & 0o001, 'probe/runtime must be executable by UID1000')
        if self.installed != 'absent':
            require(not self.candidate.samefile('/usr/local/bin/ocijail'), 'candidate aliases installed runtime')
        require(not self.state.exists(), 'state directory must be fresh')
        self.state.mkdir()
        self.record['inputs'] = {name: digest(self.root/name) for name in ['ocijail','probe-freebsd','probe-linux']}
        self.record['guest'] = {'hostname': self.args.expected_hostname, 'hostuuid': self.args.expected_hostuuid}
        self.record['installed_before'] = self.installed
        self.save()

    def fixture(self, cid, abi, tree):
        directory = self.root / cid
        directory.mkdir(mode=0o777)
        os.chmod(directory, 0o777)
        roles = ['init', 'c1', 'c2'] if tree else ['init']
        for role in roles:
            os.mkfifo(directory/(role+'.in'), 0o666)
            os.chmod(directory/(role+'.in'), 0o666)
        return directory, roles

    def observe(self, cid, abi, directory, roles, jid):
        for role in roles:
            text = wait_text(directory/(role+'.ready'), lambda text: bool(text.strip()), time.monotonic()+120)
            pid = ready_record(text, abi)
            require(self.command(['ps', '-p', str(pid), '-o', 'jid=']).stdout.strip() == str(jid), 'probe jail mismatch')
            require(pid not in [entry['pid'] for entry in self.probes.values()], 'duplicate probe PID')
            self.probes[(cid,role)] = {'pid': pid, 'abi': abi, 'directory': directory, 'jid': jid}

    def create(self, cid, abi, tree=False):
        directory, roles = self.fixture(cid, abi, tree)
        config = {'ociVersion': '1.0.2', 'root': {'path': '/'},
                  'process': {'args': [str(self.root/('probe-'+abi)), 'tree' if tree else 'solo', str(directory)],
                              'cwd': '/', 'env': [], 'user': {'uid': 1000, 'gid': 1000}},
                  'annotations': {'org.freebsd.jail.ip4.addr': '127.0.0.1'}}
        (directory/'config.json').write_text(json.dumps(config))
        self.owned.append(cid)
        # Container inherits file descriptors: don't use capture_output pipes.
        with (directory/'stdout').open('w') as out, (directory/'stderr').open('w') as err:
            p = subprocess.run([str(self.candidate),'--root',str(self.state),'create','-b',str(directory),cid],
                               stdout=out,stderr=err,timeout=120)
        require(p.returncode == 0, f'create failed: {cid}: {(directory/"stderr").read_text()}')
        self.oci('start',cid)
        state = json.loads((self.state/cid/'state.json').read_text())
        require(jail_records(self.command(['jls','-n','jid','name']).stdout).get(state['jid']) == cid, 'created jail identity mismatch')
        self.observe(cid,abi,directory,roles,state['jid'])
        require(self.probes[(cid,'init')]['pid'] == state['pid'], 'init PID differs from runtime state')
        return state

    def outside_start(self, abi):
        directory, roles = self.fixture('outside-'+abi,abi,False)
        with (directory/'stdout').open('w') as out,(directory/'stderr').open('w') as err:
            self.outside = subprocess.Popen([str(self.root/('probe-'+abi)),'solo',str(directory)],stdout=out,stderr=err,user=1000,group=1000,extra_groups=[])
        self.observe('outside-'+abi,abi,directory,roles,0)
        require(self.probes[('outside-'+abi,'init')]['pid'] == self.outside.pid, 'outside PID mismatch')

    def round(self, expected):
        token = uuid.uuid4().hex
        seen = {}
        for key, entry in self.probes.items():
            fd = os.open(entry['directory']/(key[1]+'.in'), os.O_WRONLY|os.O_NONBLOCK)
            try:
                data = (token+'\n').encode()
                require(os.write(fd,data) == len(data), 'short command write')
            finally:
                os.close(fd)
            text = wait_text(entry['directory']/(key[1]+'.reply'),
                             lambda text: text.split()[:1] == [token], time.monotonic()+120)
            seen[key] = reply_record(text,token,entry['pid'],entry['abi'])
        wanted = {key: int(key in expected) for key in self.probes}
        self.record['rounds'].append({'token': token, 'observed': {':'.join(k):v for k,v in seen.items()},
                                      'expected': {':'.join(k):v for k,v in wanted.items()}})
        self.save()
        require(seen == wanted, 'signal recipient set differs')

    def delete(self,cid):
        self.oci('delete','--force',cid)
        require(not (self.state/cid).exists(), 'state survived delete')
        require(cid not in jail_records(self.command(['jls','-n','jid','name']).stdout).values(), 'jail survived delete')
        self.owned.remove(cid)
        self.probes = {key:value for key,value in self.probes.items() if key[0] != cid}

    def exercise(self,abi):
        target, sibling = 'signals-'+abi, 'sibling-'+abi
        self.outside_start(abi)
        state = self.create(target,abi,True)
        sibling_state = self.create(sibling,abi)
        self.round(set())
        self.oci('kill','--pid='+str(self.probes[(target,'c1')]['pid']),target,'SIGUSR1')
        self.round({(target,'c1')})
        self.oci('kill',target,'USR1')
        self.round({(target,'init')})
        self.oci('kill','--all',target,'usr1')
        self.round({(target,'init'),(target,'c1'),(target,'c2')})
        for value in ['0','-1','2147483648']:
            require(self.oci('kill','--pid='+value,target,'SIGUSR1',ok=False).returncode != 0,'invalid PID accepted')
            self.round(set())
        # Positive foreign/missing PID may normalize confined ESRCH to success.
        for key in [('outside-'+abi,'init'),(sibling,'init')]:
            self.oci('kill','--pid='+str(self.probes[key]['pid']),target,'SIGUSR1',ok=False)
            self.round(set())
        state_path = self.state/target/'state.json'
        original = state_path.read_bytes()
        try:
            changed = dict(state);changed['jid'] = sibling_state['jid']
            state_path.write_text(json.dumps(changed))
            for command in [('kill',target,'SIGUSR1'),('delete','--force',target)]:
                require(self.oci(*command,ok=False).returncode != 0,'name/JID mismatch accepted')
                require(state_path.read_text() == json.dumps(changed),'refused operation changed state')
                require(jail_records(self.command(['jls','-n','jid','name']).stdout).get(state['jid']) == target,'target jail changed')
                self.round(set())
        finally:
            state_path.write_bytes(original)
        try:
            changed = dict(state);changed['pid'] = -1
            state_path.write_text(json.dumps(changed))
            require(self.oci('kill',target,'SIGUSR1',ok=False).returncode != 0,'invalid saved init PID accepted')
            self.round(set())
        finally:
            state_path.write_bytes(original)
        # Legacy failed-create state has no valid PID: delete must remove only
        # its checked jail, with no global kill(-1) or kill(0).
        changed = dict(state);changed.update(pid=-1,status='created')
        state_path.write_text(json.dumps(changed))
        self.delete(target)
        self.round(set())
        # An absent legacy jail must not redirect cleanup to an unrelated jail
        # merely because stale state contains that other numeric JID.
        missing = 'missing-'+abi
        directory = self.state/missing
        directory.mkdir()
        self.owned.append(missing)
        legacy = dict(state)
        legacy.update(pid=-1,status='created',jid=sibling_state['jid'])
        legacy['config'] = {'mounts': [], 'hooks': {}}
        (directory/'state.json').write_text(json.dumps(legacy))
        self.delete(missing)
        self.round(set())
        self.delete(sibling)
        self.round(set())
        self.outside_stop()
        self.record[abi] = 'PASS'
        self.save()

    def outside_stop(self):
        if self.outside is None:
            return
        process = self.outside
        try:
            require(process.poll() is None, 'outside sentinel exited unexpectedly')
            if process.poll() is None:
                key = next(key for key,value in self.probes.items() if value['pid'] == process.pid)
                entry = self.probes[key]
                fd = os.open(entry['directory']/(key[1]+'.in'),os.O_WRONLY|os.O_NONBLOCK)
                try:
                    require(os.write(fd,b'quit\n') == 5,'short quit')
                finally:
                    os.close(fd)
                require(process.wait(timeout=120) == 0,'outside sentinel failed')
        finally:
            if process.poll() is None:
                process.kill();process.wait(timeout=120)
            self.probes = {key:value for key,value in self.probes.items() if value['pid'] != process.pid}
            self.outside = None

    def run(self):
        self.guard()
        outcome = 'FAIL'
        try:
            for abi in ['freebsd','linux']:
                self.exercise(abi)
            outcome = 'PASS'
        except (TimeoutError, subprocess.TimeoutExpired) as error:
            self.record.update(result='INCONCLUSIVE',error=str(error))
        except Exception as error:
            self.record.update(result='FAIL',error=str(error))
        finally:
            errors=[]
            for cid in list(reversed(self.owned)):
                try:self.delete(cid)
                except Exception as error:errors.append(str(error))
            try:self.outside_stop()
            except Exception as error:errors.append(str(error))
            self.record['cleanup_errors']=errors
            self.record['installed_after']=digest('/usr/local/bin/ocijail')
            self.record['jails_after']=jail_records(self.command(['jls','-n','jid','name']).stdout)
            self.record['inputs_unchanged'] = all(digest(self.root/name) == value for name,value in self.record['inputs'].items())
            if errors or self.record['jails_after'] or self.record['installed_after'] != self.installed or not self.record['inputs_unchanged']:
                self.record['result']='FAIL'
            elif self.record['result'] == 'RUNNING':
                self.record['result'] = outcome
            self.save()
        return 0 if self.record['result']=='PASS' else 1


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ['expected-hostname','expected-hostuuid','installed-sha256','candidate-sha256','native-probe-sha256','linux-probe-sha256']:
        parser.add_argument('--'+name,required=True)
    args=parser.parse_args()
    for value in [args.candidate_sha256,args.native_probe_sha256,args.linux_probe_sha256] + ([] if args.installed_sha256=='absent' else [args.installed_sha256]):
        require(len(value)==64 and all(c in '0123456789abcdef' for c in value), 'expected SHA256 must be lowercase hex')
    return Lab(Path(__file__).resolve().parent,args).run()

if __name__=='__main__':
    raise SystemExit(main())
