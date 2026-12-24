import importlib.util
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('bootstrap', Path(__file__).with_name('bootstrap-native-control-image.py'))
bootstrap = importlib.util.module_from_spec(spec); spec.loader.exec_module(bootstrap)


class BootstrapTests(unittest.TestCase):
    def test_exact_module_set_and_tampering(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); local = root / 'local'; canonical = root / 'canonical'
            local.mkdir(); canonical.mkdir()
            for name in bootstrap.FILES:
                (local / name).write_text(name); (canonical / name).write_text(name)
            bootstrap.check_modules(local, canonical)
            (local / bootstrap.FILES[2]).write_text('changed')
            with self.assertRaises(ValueError): bootstrap.check_modules(local, canonical)
            (local / bootstrap.FILES[2]).unlink()
            (local / bootstrap.FILES[2]).symlink_to(canonical / bootstrap.FILES[2])
            with self.assertRaises(ValueError): bootstrap.check_modules(local, canonical)
            (local / bootstrap.FILES[2]).unlink()
            (local / bootstrap.FILES[2]).write_text(bootstrap.FILES[2])
            (canonical / bootstrap.FILES[0]).write_text('changed canonical')
            with self.assertRaises(ValueError): bootstrap.check_modules(local, canonical)
            (canonical / bootstrap.FILES[0]).unlink()
            with self.assertRaises(ValueError): bootstrap.check_modules(local, canonical)


if __name__ == '__main__':
    unittest.main()
