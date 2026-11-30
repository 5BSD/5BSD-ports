import importlib.util
from pathlib import Path
import struct
import tempfile
import unittest
import zlib


def load(name, path):
    s = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m

A = load('audit', Path(__file__).with_name('audit-staged-elf.py'))
C = load('checker', '/usr/src/tools/build/bazel/elf-debug-check.py')


def elf32(parts, etype=2, machine=3):
    names = b'\0.shstrtab\0' + b''.join(n.encode() + b'\0' for n in parts)
    payload = bytearray(b'\0' * 52)
    entries = [(0,) * 10]
    for name, data in {'.shstrtab': names, **parts}.items():
        offset = len(payload); payload.extend(data)
        entries.append((names.index(name.encode() + b'\0'), 1, 0, 0, offset, len(data), 0, 0, 1, 0))
    offset = len(payload)
    for entry in entries: payload.extend(struct.pack('<IIIIIIIIII', *entry))
    payload[:16] = b'\x7fELF\x01\x01\x01' + b'\0' * 9
    struct.pack_into('<HHIIIIIHHHHHH', payload, 16, etype, machine, 1, 0, 0, offset, 0, 52, 0, 0, 40, len(entries), 1)
    return bytes(payload)


def elf(parts, etype=2):
    names = b'\0.shstrtab\0' + b''.join(n.encode() + b'\0' for n in parts)
    payload = bytearray(b'\0' * 64)
    entries = [(0,) * 10]
    for name, data in {'.shstrtab': names, **parts}.items():
        offset = len(payload); payload.extend(data)
        entries.append((names.index(name.encode() + b'\0'), 1, 0, 0, offset, len(data), 0, 0, 1, 0))
    offset = len(payload)
    for e in entries: payload.extend(struct.pack('<IIQQQQIIQQ', *e))
    payload[:16] = b'\x7fELF\x02\x01\x01' + b'\0' * 9
    struct.pack_into('<HHIQQQIHHHHHH', payload, 16, etype, 62, 1, 0, 0, offset, 0, 64, 0, 0, 64, len(entries), 1)
    return bytes(payload)


class TestAudit(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.root = Path(t.name); self.meta = self.root / 'METALOG'
        self.pair('/bin/a')

    def pair(self, name, symbols=False, etype=2):
        debug = elf({'.debug_info': b'actual fixture DWARF placeholder'}, etype=etype)
        link = (Path(name).name + '.debug').encode() + b'\0'
        link += b'\0' * (-len(link) % 4) + struct.pack('<I', zlib.crc32(debug))
        runtime = elf({'.gnu_debuglink': link, **({'.symtab': b'symbol'} if symbols else {})}, etype=etype)
        for n, b in [(name, runtime), ('/usr/lib/debug' + name + '.debug', debug)]:
            p = self.root / n[1:]; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(b)
        self.metadata()

    def metadata(self):
        self.meta.write_text(''.join('.' + n + ' type=' + v['type'] + '\n' for n, v in A.inventory(self.root).items() if n != '/METALOG'))

    def runaudit(self, retain=None): return A.audit(self.root, self.meta, C, 'world', retain or {})
    def test_real_checker_pair(self): self.assertEqual(self.runaudit()['status'], 'passed')
    def test_kernel_fixture_module_outside_boot_kernel(self):
        self.pair('/usr/tests/sys/example/fixture.ko', symbols=True, etype=1)
        result = A.audit(self.root, self.meta, C, 'kernel', {})
        self.assertEqual(result['status'], 'passed', result['errors'])
        self.assertIn('/usr/tests/sys/example/fixture.ko', result['pairs'])
        self.assertEqual(result['pairs']['/usr/tests/sys/example/fixture.ko']['status'], 'passed')
    def test_unlisted_elf(self):
        (self.root/'extra').write_bytes(elf({})); r=self.runaudit()
        self.assertTrue(any('absent from metadata' in e for e in r['errors']))
        self.assertEqual(r['status'], 'failed')
    def test_listed_unpaired(self):
        (self.root/'extra').write_bytes(elf({})); self.metadata()
        self.assertTrue(any('missing declared debug' in e for e in self.runaudit()['errors']))
    def test_orphan_debug(self):
        (self.root/'usr/lib/debug/orphan').write_bytes(elf({'.debug_info':b'x'})); self.metadata()
        self.assertTrue(any('unpaired debug ELF' in e for e in self.runaudit()['errors']))
    def test_corrupt_debug(self):
        p=self.root/'usr/lib/debug/bin/a.debug'; p.write_bytes(p.read_bytes()+b'x')
        self.assertTrue(any('CRC differs' in e for e in self.runaudit()['errors']))
    def test_symlink_debug_not_followed(self):
        p=self.root/'usr/lib/debug/bin/a.debug'; data=p.read_bytes(); p.unlink()
        (self.root/'outside').write_bytes(data); p.symlink_to(self.root/'outside'); self.metadata()
        self.assertEqual(self.runaudit()['status'],'failed')
    def test_explicit_retain(self):
        self.pair('/bin/a',True)
        self.assertEqual(self.runaudit()['status'],'failed')
        policy={'/bin/a':{'sha256':A.sha(self.root/'bin/a'),'reason':'reviewed fixture'}}
        self.assertEqual(self.runaudit(policy)['status'],'passed')
        policy['/bin/a']['sha256']='0'*64
        self.assertEqual(self.runaudit(policy)['status'],'failed')
    def test_alias(self):
        (self.root/'bin/b').write_bytes((self.root/'bin/a').read_bytes())
        (self.root/'usr/lib/debug/bin/b.debug').write_bytes((self.root/'usr/lib/debug/bin/a.debug').read_bytes())
        self.metadata(); r=self.runaudit()
        self.assertEqual(r['status'],'passed'); self.assertEqual(len(r['pairs']),2)
    def test_mutation(self):
        class Changing:
            __file__=C.__file__
            sections=staticmethod(C.sections)
            @staticmethod
            def verify(*args,**kw):
                r=C.verify(*args,**kw); (self.root/'new').write_text('changed'); return r
        self.assertIn('stage changed during audit',A.audit(self.root,self.meta,Changing,'world',{})['errors'])
    def test_metadata_traversal_conflict(self):
        for text in ('./../escape type=file\n','./bin/a type=file\n./bin/a type=dir\n'):
            self.meta.write_text(text)
            with self.assertRaises(ValueError):self.runaudit()

class TestUnsplit(TestAudit):
    def csu(self, name='/usr/lib/crti.o', etype=1):
        p=self.root/name[1:];p.parent.mkdir(parents=True,exist_ok=True)
        p.write_bytes(elf({'.symtab':b'link symbols'},etype));self.metadata()
        return {name:{'classification':'csu-link-input','sha256':A.sha(p),'reason':'explicit reviewed CRT input'}}
    def check(self, policy, kind='world', source=Path('/usr/src')):
        return A.audit(self.root,self.meta,C,kind,{},policy,source)
    def test_dq_foreign_abi_unsplit_catalog(self):
        paths = sorted(n for n, rule in A.UNSPLIT_CATALOG.items()
                       if rule['classification'] == 'dq-static-foreign-test')
        self.assertEqual(len(paths), 7)
        policies = {}
        for name in paths:
            rule = A.UNSPLIT_CATALOG[name]
            data = elf32({'.symtab': b'symbols'}, etype=2, machine=rule['machine']) if rule['elf_class'] == 1 else elf({'.symtab': b'symbols'}, etype=2)
            path = self.root / name[1:]; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(data)
            policies[name] = {'classification': rule['classification'], 'sha256': A.sha(path),
                              'reason': 'freestanding DQ foreign-ABI image compiled by reviewed Makefile rule'}
        self.metadata()
        result = A.audit(self.root, self.meta, C, 'world', {}, policies)
        self.assertEqual(result['status'], 'passed', result['errors'])
        self.assertEqual(len(result['unsplit']), 7)

    def test_dq_foreign_abi_rejects_wrong_elf_class(self):
        name = '/usr/tests/sys/dq/dq_legitimacy_ilp32_linux'
        rule = A.UNSPLIT_CATALOG[name]
        path = self.root / name[1:]; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(elf({'.symtab': b'symbols'}, etype=2))
        record = {'classification': rule['classification'], 'sha256': A.sha(path), 'reason': 'test'}
        with self.assertRaisesRegex(ValueError, 'ELF class/type/machine mismatch'):
            A.classify_extra_unsplit(name, path, record, 'world', C, Path('/usr/src'))

    def test_csu_accepted_and_separate(self):
        p=self.csu();r=self.check(p)
        self.assertEqual(r['status'],'passed');self.assertEqual(len(r['pairs']),1)
        self.assertEqual(set(r['unsplit']),{'/usr/lib/crti.o'})
    def test_csu_hash_type_path_kind(self):
        for name,etype,kind in [('/boot/kernel/fake.ko',1,'world'),('/usr/lib/crti.o',2,'world'),('/usr/lib/crti.o',1,'kernel'),('/usr/lib/random.o',1,'world')]:
            with self.subTest(name=name,etype=etype,kind=kind):
                p=self.csu(name,etype);self.assertEqual(self.check(p,kind)['status'],'failed')
        p=self.csu();p['/usr/lib/crti.o']['sha256']='0'*64
        self.assertEqual(self.check(p)['status'],'failed')
    def test_source_rule_drift(self):
        policy=self.csu();source=self.root/'source'
        for name in A.CSU_SOURCES:
            p=source/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes((Path('/usr/src')/name).read_bytes())
        (source/'lib/csu/Makefile.inc').write_text('altered install policy')
        self.assertTrue(any('installation source changed' in e for e in self.check(policy,source=source)['errors']))
    def test_unused_policy(self):
        p=self.csu();(self.root/'usr/lib/crti.o').unlink();self.metadata()
        self.assertTrue(any('unused unsplit' in e for e in self.check(p)['errors']))

class TestMetadata(unittest.TestCase):
    def parse(self, text):
        with tempfile.TemporaryDirectory() as directory:
            p=Path(directory)/'METALOG';p.write_text(text);return A.metadata(p)
    def test_actual_directory_tag_rows(self):
        first='./usr type=dir uname=root gname=wheel mode=0755 tags=package=runtime\n'
        second='./usr type=dir uname=root gname=wheel mode=0755\n'
        self.assertNotIn('tags',self.parse(first+second)['/usr'])
        self.assertEqual(self.parse(second+first)['/usr']['tags'],'package=runtime')
        third=first.replace('package=runtime','package=switchboard')
        self.assertEqual(self.parse(first+third)['/usr']['tags'],'package=switchboard')
    def test_identity_conflicts_rejected(self):
        first='./usr type=dir uname=root gname=wheel mode=0755 tags=package=runtime\n'
        for second in (first.replace('0755','0700'),first.replace('root','nobody'),first.replace('wheel','operator'),first.replace('type=dir','type=file'),first.replace(' tags=package=runtime',' sha256=abc')):
            with self.subTest(second=second),self.assertRaises(ValueError):self.parse(first+second)
        for kind in ('file','link'):
            line='./x type='+kind+' sha256=abc link=target tags=one\n'
            for changed in (line.replace('abc','def'),line.replace('target','other'),line.replace('tags=one','tags=two')):
                with self.assertRaises(ValueError):self.parse(line+changed)
    def test_exact_duplicate_and_duplicate_key(self):
        line='./x type=file sha256=abc\n'
        self.assertEqual(self.parse(line+line)['/x']['sha256'],'abc')
        with self.assertRaises(ValueError):self.parse('./x type=file type=dir\n')

if __name__=='__main__': unittest.main()
