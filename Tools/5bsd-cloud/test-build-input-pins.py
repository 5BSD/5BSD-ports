import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location('builder', Path(__file__).with_name('build-crio-package.py'))
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)

class BuildInputs(unittest.TestCase):
    def test_rejects_input_drift_and_database_wal(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            ports, db, dist, copied = root/'ports', root/'graph/db', root/'dist', root/'copy'
            for path in (ports/'Mk', ports/'Templates', db, dist, copied):
                path.mkdir(parents=True)
            for path in (ports/'Mk/rule', ports/'Templates/a', dist/'archive', db/'local.sqlite', copied/'local.sqlite'):
                path.write_bytes(b'input')
            graph = db.parent/'result.json'
            graph.write_text(json.dumps({'result':'PASS', 'database_sha256':builder.sha(db/'local.sqlite')}))
            pins = {'framework':builder.file_tree(ports/'Mk'), 'templates':builder.file_tree(ports/'Templates'), 'distfiles':builder.file_tree(dist), 'database':builder.sha(db/'local.sqlite'), 'graph_receipt':builder.sha(graph)}
            candidate = {'build_inputs':pins}
            builder.verify_build_inputs(candidate,ports,db,dist,copied)
            for path in (ports/'Mk/rule', ports/'Templates/a', dist/'archive', db/'local.sqlite', copied/'local.sqlite', graph):
                original = path.read_bytes()
                path.write_bytes(b'changed')
                with self.assertRaises(ValueError):
                    builder.verify_build_inputs(candidate,ports,db,dist,copied)
                path.write_bytes(original)
            (copied/'local.sqlite-wal').write_bytes(b'pending')
            with self.assertRaisesRegex(ValueError, 'WAL'):
                builder.verify_build_inputs(candidate,ports,db,dist,copied)
            (copied/'local.sqlite-wal').unlink()
            (dist/'extra').write_bytes(b'extra')
            with self.assertRaises(ValueError):
                builder.verify_build_inputs(candidate,ports,db,dist,copied)
            (dist/'extra').unlink()
            for path in (ports/'Mk/file-link', ports/'Mk/dir-link'):
                path.symlink_to(ports/'Templates', target_is_directory=True)
                with self.assertRaisesRegex(ValueError, 'symlink'):
                    builder.verify_build_inputs(candidate,ports,db,dist,copied)
                path.unlink()
            (db/'local.sqlite-wal').write_bytes(b'pending')
            with self.assertRaisesRegex(ValueError, 'WAL'):
                builder.verify_build_inputs(candidate,ports,db,dist,copied)
            (db/'local.sqlite-wal').unlink()
            original_graph = graph.read_bytes()
            graph.write_text(json.dumps({'result':'FAIL', 'database_sha256':pins['database']}))
            pins['graph_receipt'] = builder.sha(graph)
            with self.assertRaisesRegex(ValueError, 'not verified'):
                builder.verify_build_inputs(candidate,ports,db,dist,copied)
            graph.write_bytes(original_graph)
            pins['graph_receipt'] = builder.sha(graph)
            (ports/'Templates/a').unlink()
            (ports/'Templates').rmdir()
            with self.assertRaises(ValueError):
                builder.verify_build_inputs(candidate,ports,db,dist,copied)

if __name__ == '__main__':
    unittest.main()
