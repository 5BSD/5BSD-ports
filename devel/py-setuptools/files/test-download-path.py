#!/usr/bin/env python3
"""Exercise setuptools PackageIndex with a stubbed network download."""
import unittest
from setuptools.package_index import PackageIndex

class DownloadPaths(unittest.TestCase):
    def setUp(self):
        self.index = PackageIndex()
        self.index.url_ok = lambda *a: True
        self.index._attempt_download = lambda url, path: path
        self.root = '/tmp/sdk-downloads'

    def download(self, path):
        return self.index._download_url('https', 'https://example.test/' + path, self.root)

    def test_normal_names(self):
        for url, expected in [('pkg.tar.gz', 'pkg.tar.gz'),
                              ('pkg.egg.zip', 'pkg.egg'),
                              ('a%20b.whl', 'a b.whl'),
                              ('pkg.tar.gz#sha256=123', 'pkg.tar.gz')]:
            with self.subTest(url=url):
                self.assertEqual(self.download(url), self.root + '/' + expected)

    def test_decoded_paths_rejected(self):
        for url in ('%2fetc%2fpasswd', 'a%2fb', '%5cwindows',
                    '%2e%2e%2fescape', '%2f%2ftmp%2fsdk-downloads-other%2fpwn',
                    '%2Ftmp%2Fsdk-downloads%2Fpwn'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                self.download(url)

    def test_local_file_url(self):
        self.assertEqual(self.index._download_url('file', 'file:///tmp/a%20b.whl', self.root),
                         '/tmp/a b.whl')

if __name__ == '__main__':
    unittest.main()
