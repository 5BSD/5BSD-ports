#!/usr/bin/env python3
"""Exercise setuptools PackageIndex download paths."""
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import quote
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


class DownloadHTTP(unittest.TestCase):
    def test_local_http_download_and_traversal(self):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                body = b"package data"
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with TemporaryDirectory(prefix="setuptools-download-test-") as tmp:
                root = Path(tmp)
                downloads = root / "downloads"
                downloads.mkdir()
                outside = root / "escaped.whl"
                url = f"http://127.0.0.1:{server.server_port}/"
                index = PackageIndex()
                with self.assertRaises(ValueError):
                    index._download_url("http", url + quote(str(outside), safe=""), str(downloads))
                self.assertFalse(outside.exists())
                index._download_url("http", url + "normal.whl", str(downloads))
                self.assertEqual((downloads / "normal.whl").read_bytes(), b"package data")
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

if __name__ == '__main__':
    unittest.main()
