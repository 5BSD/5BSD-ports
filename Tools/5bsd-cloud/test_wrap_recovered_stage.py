#!/usr/local/bin/python3.12
"""Offline checks for the recovered-stage binding receipt."""
import hashlib
import importlib.util
from pathlib import Path
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('wrap_recovered_stage', HERE / 'wrap-recovered-stage.py')
wrap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wrap)

ROOT = Path('/usr/obj/5BSD-kubernetes-upstream/pf-k1-qualification-r2')
REC = ROOT / 'recovery-r2'
STAGE = ROOT / 'stage-recovered-world-r2'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class WrapperTests(unittest.TestCase):
    def args(self, work):
        return type('Args', (), {
            'snapshot': ROOT / 'snapshot/result.json', 'snapshot_sha256': sha(ROOT / 'snapshot/result.json'),
            'world_result': REC / 'world-proof/result.json', 'world_sha256': sha(REC / 'world-proof/result.json'),
            'kernel_build': ROOT / 'kernel', 'stage_result': STAGE / 'result.json',
            'recovery_evaluator': REC / 'recovered_build.py', 'evaluator_sha256': sha(REC / 'recovered_build.py'),
            'recovery_lineage': REC / 'qualification_lineage.py', 'lineage_sha256': sha(REC / 'qualification_lineage.py'),
            'recovery_validator': REC / 'completion-validator.py', 'validator_sha256': sha(REC / 'completion-validator.py'),
            'recovery_policy': REC / 'policy.json', 'policy_sha256': sha(REC / 'policy.json'),
            'qualifier_sha256': sha(wrap.QUALIFIER), 'stager_sha256': sha(wrap.STAGER), 'work': work,
        })()

    def test_current_stage_revalidates_and_binds_recovered_world(self):
        with tempfile.TemporaryDirectory(dir='/usr/obj') as temp:
            args = self.args(Path(temp) / 'wrapper')
            result = wrap.bind(args)
            self.assertEqual(result['result'], 'STAGE_WRAPPER_PASS')
            self.assertEqual(result['world_result'], 'RECOVERED_WORLD_COMPLETION_NOT_BOOTED')
            self.assertEqual(result['kernel_result'], 'BUILD_PASS_NOT_BOOTED')
            self.assertEqual(result['inputs_sha256'][str(args.world_result)], args.world_sha256)

    def test_wrong_world_receipt_pin_rejected(self):
        with tempfile.TemporaryDirectory(dir='/usr/obj') as temp:
            args = self.args(Path(temp) / 'wrapper')
            args.world_sha256 = '0' * 64
            with self.assertRaisesRegex(ValueError, 'digest mismatch'):
                wrap.bind(args)

    def test_existing_work_directory_rejected(self):
        with tempfile.TemporaryDirectory(dir='/usr/obj') as temp:
            args = self.args(Path(temp))
            with self.assertRaisesRegex(ValueError, 'fresh work'):
                wrap.bind(args)


if __name__ == '__main__':
    unittest.main()
