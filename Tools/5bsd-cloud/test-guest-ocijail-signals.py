import importlib.util
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('guest',Path(__file__).with_name('guest-ocijail-signals.py'))
guest=importlib.util.module_from_spec(spec);spec.loader.exec_module(guest)

class Tests(unittest.TestCase):
    def test_ready_abi_and_pid(self):
        self.assertEqual(guest.ready_record('42 linux\n','linux'),42)
        for text in ['42 freebsd','0 linux','-1 linux','1 linux','2147483648 linux','42 linux extra']:
            with self.assertRaises(RuntimeError):guest.ready_record(text,'linux')

    def test_reply_identity(self):
        self.assertEqual(guest.reply_record('abc 42 1 linux','abc',42,'linux'),1)
        self.assertEqual(guest.reply_record('abc 42 0 linux','abc',42,'linux'),0)
        for text in ['old 42 0 linux','abc 43 0 linux','abc 42 0 freebsd','abc 42 2 linux','abc 42 -1 linux']:
            with self.assertRaises(RuntimeError):guest.reply_record(text,'abc',42,'linux')

    def test_jail_identity(self):
        self.assertEqual(guest.jail_records('jid=4 name=target\njid=5 name=sibling'),{4:'target',5:'sibling'})
        for text in ['jid=4 name=target\njid=4 name=sibling','jid=0 name=x','jid=4','jid=4 name=x extra=1']:
            with self.assertRaises((RuntimeError,ValueError)):guest.jail_records(text)

    def test_digest_preserves_absence_and_refuses_symlink(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)/'candidate';self.assertEqual(guest.digest(p),'absent')
            p.symlink_to('/nonexistent')
            with self.assertRaises(RuntimeError):guest.digest(p)

    def test_host_root_guard_precedes_command(self):
        class Args:installed_sha256='absent'
        with tempfile.TemporaryDirectory() as temp:
            lab=guest.Lab(Path(temp),Args())
            with patch.object(guest.os,'geteuid',return_value=0),patch.object(lab,'command') as cmd:
                with self.assertRaises(RuntimeError):lab.guard()
                cmd.assert_not_called()
            self.assertEqual(list(Path(temp).iterdir()),[])

    def test_no_assertions_removed_under_optimized_python(self):
        import ast
        tree=ast.parse(Path(guest.__file__).read_text())
        self.assertFalse(any(isinstance(n,ast.Assert) for n in ast.walk(tree)))

    def test_event_wait_reads_ready_file(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)/'reply';p.write_text('nonce 42 0 linux\n')
            self.assertEqual(guest.wait_text(p,lambda x:x.startswith('nonce '),time.monotonic()+2),p.read_text())

    def test_stale_reply_never_passes_at_deadline(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)/'reply';p.write_text('old 42 0 linux\n')
            with self.assertRaises(TimeoutError):guest.wait_text(p,lambda x:x.startswith('nonce '),time.monotonic()-1)

    def test_event_wait_atomic_publication(self):
        import threading
        import concurrent.futures
        original=guest.select.kqueue
        registered=threading.Event()
        class Queue:
            def __init__(self):self.q=original()
            def close(self):self.q.close()
            def control(self, changes, maximum, timeout):
                value=self.q.control(changes,maximum,timeout)
                if changes:registered.set()
                return value
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)/'reply'
            with patch.object(guest.select,'kqueue',Queue),concurrent.futures.ThreadPoolExecutor(1) as pool:
                result=pool.submit(guest.wait_text,p,lambda x:x.startswith('nonce '),time.monotonic()+10)
                self.assertTrue(registered.wait(10),'event registration hang')
                pending=Path(temp)/'pending';pending.write_text('nonce 42 0 linux\n');pending.replace(p)
                self.assertEqual(result.result(timeout=10),'nonce 42 0 linux\n')

    def test_timeout_cannot_become_pass_during_cleanup(self):
        import subprocess
        class Args:installed_sha256='absent'
        with tempfile.TemporaryDirectory() as temp:
            lab=guest.Lab(Path(temp),Args());lab.record['inputs']={}
            with patch.object(lab,'guard'),patch.object(lab,'exercise',side_effect=subprocess.TimeoutExpired('owned-command',120)),patch.object(lab,'command',return_value=subprocess.CompletedProcess([],0,'','')),patch.object(guest,'digest',return_value='absent'):
                self.assertEqual(lab.run(),1)
            self.assertEqual(lab.record['result'],'INCONCLUSIVE')

if __name__=='__main__':unittest.main()
