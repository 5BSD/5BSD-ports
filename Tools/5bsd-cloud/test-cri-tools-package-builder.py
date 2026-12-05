#!/usr/bin/env python3.12
"""Offline false-PASS gates; never runs make, Go, SSH or a guest."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('builder', Path(__file__).with_name('build-cri-tools-package.py'))
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)


def events():
    # Independently enumerated contract; missing subtests must not be accepted.
    names = ['TestCRILogLogicalLines', 'TestCRILogRejectsMalformed', 'TestCRILogReadErrors']
    names += ['TestCRILogLogicalLines/' + x for x in ['full', 'fragmented', 'interleaved', 'separate', 'empty', 'unfinished', 'metadata']]
    return [e for name in names for e in [dict(Action='run', Package=b.PACKAGE, Test=name),
                                         dict(Action='pass', Package=b.PACKAGE, Test=name)]] + [dict(Action='pass', Package=b.PACKAGE)]


def encoded(rows):
    return '===> normal make progress\n' + '\n'.join(json.dumps(x) for x in rows)


def report(selected, skipped):
    return [{'SuiteSucceeded': True, 'SuiteConfig': {'DryRun': True}, 'SpecReports':
             [dict(LeafNodeType='It', ContainerHierarchyTexts=['CRI'], LeafNodeText=n, State=state)
              for names, state in [(selected, 'passed'), (skipped, 'skipped')] for n in names]}]


class Gates(unittest.TestCase):
    def test_finds_ports_package_under_wrkdir_prefix(self):
        with tempfile.TemporaryDirectory(dir='/usr/obj') as d:
            root = Path(d)
            archive = root/'workdirs/usr/obj/ports/sysutils/cri-tools/work/pkg/cri-tools.pkg'
            archive.parent.mkdir(parents=True)
            archive.write_bytes(b'package')
            (root/'packages').mkdir()
            (root/'packages/cri-tools.pkg').symlink_to(archive)
            self.assertEqual(b.find_package_archive(root, 'cri-tools'), archive)

    def test_package_search_rejects_duplicates_and_external_only_symlinks(self):
        with tempfile.TemporaryDirectory(dir='/usr/obj') as d:
            root = Path(d)
            one = root/'one/cri-tools.pkg';one.parent.mkdir();one.write_bytes(b'one')
            two = root/'two/cri-tools.pkg';two.parent.mkdir();two.write_bytes(b'two')
            with self.assertRaisesRegex(ValueError, 'one real package artifact'):
                b.find_package_archive(root, 'cri-tools')
            one.unlink();two.unlink();two.symlink_to('/usr/obj/external-cri-tools.pkg')
            with self.assertRaisesRegex(ValueError, 'one real package artifact'):
                b.find_package_archive(root, 'cri-tools')

    def test_exact_package_binary_member_spellings(self):
        self.assertEqual(b.package_binary_member('/usr/local/bin/crictl\n', '/usr/local', 'crictl'),
                         '/usr/local/bin/crictl')
        self.assertEqual(b.package_binary_member('./usr/local/bin/critest\n', '/usr/local', 'critest'),
                         './usr/local/bin/critest')
        for listing in ('usr/local/bin/other\n', '../usr/local/bin/crictl\n',
                        '/usr/local/bin/crictl\n/usr/local/bin/crictl\n'):
            with self.subTest(listing=listing), self.assertRaises(ValueError):
                b.package_binary_member(listing, '/usr/local', 'crictl')

    def test_complete_parser_and_subtests(self):
        self.assertEqual(b.parser_gate(encoded(events()))['skips'], 0)

    def test_missing_parser_or_subtest(self):
        for name in ['TestCRILogReadErrors', 'TestCRILogLogicalLines/unfinished']:
            with self.subTest(name=name), self.assertRaises(ValueError):
                b.parser_gate(encoded([x for x in events() if x.get('Test') != name]))

    def test_skip_failure_and_no_package_pass(self):
        for action in ['skip', 'fail']:
            rows = events(); rows[1]['Action'] = action
            with self.subTest(action=action), self.assertRaises(ValueError):
                b.parser_gate(encoded(rows))
        with self.assertRaises(ValueError):
            b.parser_gate(encoded(events()[:-1]))

    def test_duplicate_and_wrong_package(self):
        with self.assertRaises(ValueError):
            b.parser_gate(encoded(events() + [events()[0]]))
        rows = events(); rows[0]['Package'] = 'different/package'
        with self.assertRaises(ValueError):
            b.parser_gate(encoded(rows))

    def test_unexpected_additional_test(self):
        with self.assertRaises(ValueError):
            b.parser_gate(encoded(events() + [dict(Action='run', Package=b.PACKAGE, Test='Unreviewed')]))

    def test_malformed_json(self):
        with self.assertRaises(ValueError):
            b.parser_gate(encoded(events()) + '\n{broken')

    def fixtures(self, root):
        old = [f'functional-{n}' for n in range(67)]
        bench = [f'benchmark-{n}' for n in range(5)]
        added = ['groups-Merge', 'groups-Strict']
        a, c = root/'prior.json', root/'current.json'
        a.write_text(json.dumps(report(old, bench)))
        c.write_text(json.dumps(report(old+added, bench)))
        return a, c, {'CRI '+x for x in added}

    def test_exact_native_inventory(self):
        with tempfile.TemporaryDirectory() as d:
            a, c, added = self.fixtures(Path(d))
            self.assertEqual(b.inventory_gate(a, c, added)['native_functional'], 69)

    def test_same_count_wrong_case(self):
        with tempfile.TemporaryDirectory() as d:
            a, c, added = self.fixtures(Path(d)); data=json.loads(c.read_text())
            data[0]['SpecReports'][0]['LeafNodeText']='wrong-case';c.write_text(json.dumps(data))
            with self.assertRaises(ValueError):b.inventory_gate(a,c,added)

    def test_duplicate_or_not_dry(self):
        with tempfile.TemporaryDirectory() as d:
            a,c,added=self.fixtures(Path(d));data=json.loads(c.read_text())
            data[0]['SpecReports'].append(data[0]['SpecReports'][0]);c.write_text(json.dumps(data))
            with self.assertRaises(ValueError):b.inventory_gate(a,c,added)
            a,c,added=self.fixtures(Path(d));data=json.loads(c.read_text());data[0]['SuiteConfig']['DryRun']=False;c.write_text(json.dumps(data))
            with self.assertRaises(ValueError):b.inventory_gate(a,c,added)

    def test_unexpected_skip(self):
        with tempfile.TemporaryDirectory() as d:
            a,c,added=self.fixtures(Path(d));data=json.loads(c.read_text())
            data[0]['SpecReports'][0]['State']='skipped';c.write_text(json.dumps(data))
            with self.assertRaises(ValueError):b.inventory_gate(a,c,added)

    def test_source_tree_missing_extra_and_symlink(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'a.go').write_text('reviewed')
            expected=b.regular_tree(root,'.go');(root/'b.go').write_text('unexpected')
            self.assertNotEqual(b.regular_tree(root,'.go'),expected)
            (root/'b.go').unlink();(root/'link.go').symlink_to(root/'a.go')
            with self.assertRaises(ValueError):b.regular_tree(root,'.go')

    def test_mixed_reviewed_inputs_keep_evidence_paths(self):
        source = '/usr/obj/reference/pkg/validate/a.go'
        evidence = '/usr/obj/evidence/inventory.json'
        reference = Path('/usr/obj/reference')
        review = {'inputs_sha256': {source: 'source-hash', evidence: 'evidence-hash'}}
        hashes = {source: 'source-hash', evidence: 'evidence-hash'}
        with patch.object(Path, 'is_file', return_value=True), patch.object(b, 'sha', side_effect=lambda p: hashes[str(p)]):
            self.assertEqual(b.reviewed_inputs(review, reference), hashes)
        hashes[evidence] = 'changed'
        with patch.object(Path, 'is_file', return_value=True), patch.object(b, 'sha', side_effect=lambda p: hashes[str(p)]):
            with self.assertRaises(ValueError):
                b.reviewed_inputs(review, reference)

    def test_environment_quotes_no_shell_execution(self):
        self.assertEqual(b.assignments('CFLAGS="-O2 -pipe" PWD="${PWD}"'),{'CFLAGS':'-O2 -pipe','PWD':'${PWD}'})
        with self.assertRaises(ValueError):b.assignments('CFLAGS=-O2 unexpected-command')


if __name__ == '__main__':
    unittest.main()
