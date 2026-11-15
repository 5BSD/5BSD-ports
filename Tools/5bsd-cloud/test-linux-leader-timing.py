#!/usr/bin/env python3.12
import importlib.util
from pathlib import Path
import unittest
spec=importlib.util.spec_from_file_location('timing',Path(__file__).with_name('guest-linux-leader-timing.py'))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

class TimingTests(unittest.TestCase):
    def test_only_explicit_flags_change(self):
        source='apiVersion: v1\n    - --leader-elect=true\n    - --bind-address=127.0.0.1\n  image: unchanged\n'
        new=m.transform(source)
        for flag in m.FLAGS:
            self.assertEqual(new.count('    - '+flag+'\n'),1)
            new=new.replace('    - '+flag+'\n','')
        self.assertEqual(new,source)
    def test_refuses_disabled_missing_or_duplicate_marker(self):
        for source in ['', '    - --leader-elect=false\n', '    - --leader-elect=true\n'*2]:
            with self.subTest(source=source),self.assertRaises(ValueError):m.transform(source)
    def test_refuses_custom_or_already_applied_timing(self):
        for flag in m.FLAGS:
            source='    - --leader-elect=true\n    - '+flag.split('=')[0]+'=1s\n'
            with self.subTest(flag=flag),self.assertRaises(ValueError):m.transform(source)
        with self.assertRaises(ValueError):m.transform(m.transform('    - --leader-elect=true\n'))

if __name__=='__main__':unittest.main()
