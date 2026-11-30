#!/usr/local/bin/python3.12
"""Offline provenance and configuration guards for recovered-world staging."""
import importlib.util
import json
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('stage_recovered_world', HERE / 'stage-recovered-world.py')
stage = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stage)

ROOT = Path('/usr/obj/5BSD-kubernetes-upstream/pf-k1-qualification-r2')
RECOVERY = ROOT / 'recovery-r2'
SNAPSHOT = ROOT / 'snapshot/result.json'
PROOF = RECOVERY / 'world-proof/result.json'
EVALUATOR = RECOVERY / 'recovered_build.py'
LINEAGE = RECOVERY / 'qualification_lineage.py'
VALIDATOR = RECOVERY / 'completion-validator.py'
POLICY = RECOVERY / 'policy.json'


def validate():
    return stage.validate_recovery(
        SNAPSHOT, stage.sha(SNAPSHOT), PROOF, stage.sha(PROOF),
        EVALUATOR, stage.sha(EVALUATOR), LINEAGE, stage.sha(LINEAGE),
        VALIDATOR, stage.sha(VALIDATOR), POLICY, stage.sha(POLICY))


class RecoveredStageTests(unittest.TestCase):
    def test_exact_reviewed_recovery_reproduces_proof(self):
        self.assertEqual(validate()[1]['result'], 'RECOVERED_WORLD_COMPLETION_NOT_BOOTED')

    def test_corrupt_or_mismatched_snapshot_and_proof_rejected(self):
        with self.assertRaisesRegex(ValueError, 'digest mismatch'):
            stage.validate_recovery(SNAPSHOT, '0' * 64, PROOF, stage.sha(PROOF),
                                    EVALUATOR, stage.sha(EVALUATOR), LINEAGE, stage.sha(LINEAGE),
                                    VALIDATOR, stage.sha(VALIDATOR), POLICY, stage.sha(POLICY))
        proof = json.loads(PROOF.read_text())
        self.assertNotEqual(proof.get('result'), 'BUILD_PASS_NOT_BOOTED')

    def test_evaluator_and_lineage_pins_are_mandatory(self):
        with self.assertRaisesRegex(ValueError, 'recovery provenance mismatch'):
            stage.validate_recovery(SNAPSHOT, stage.sha(SNAPSHOT), PROOF, stage.sha(PROOF),
                                    EVALUATOR, '0' * 64, LINEAGE, stage.sha(LINEAGE),
                                    VALIDATOR, stage.sha(VALIDATOR), POLICY, stage.sha(POLICY))

    def test_kernel_or_copy_configuration_mismatch_rejected(self):
        snapshot, proof = validate()
        world = PROOF.parent
        kernel_proof = json.loads((ROOT / 'kernel/result.json').read_text())
        original = Path(proof['original_build'])
        stage.validate_config_origins(proof, original, world, ROOT / 'kernel', kernel_proof)
        changed = dict(kernel_proof)
        changed['inputs_sha256'] = dict(changed['inputs_sha256'])
        changed['inputs_sha256'][str(ROOT / 'kernel/src.conf')] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'kernel configuration differs'):
            stage.validate_config_origins(proof, original, world, ROOT / 'kernel', changed)

    def test_kernel_receipt_uses_exact_pinned_empty_stage_validator(self):
        q = stage.load_module('maintained_test_qualifier', stage.QUALIFIER,
                               stage.sha(stage.QUALIFIER))
        with self.assertRaisesRegex(ValueError, 'missing or ambiguous frontend completion'):
            q.validate_build_receipt(ROOT / 'kernel', 'kernel', validate()[0])
        proof = stage.validate_kernel_receipt(ROOT / 'kernel', validate()[0],
                                               VALIDATOR, q)
        self.assertEqual(proof['result'], 'BUILD_PASS_NOT_BOOTED')

    def test_stage_targets_are_maintained_world_then_kernel_only(self):
        self.assertEqual(stage.STAGE_TARGETS, ('stage-packages-world', 'stage-packages-kernel'))
        self.assertNotIn('publish-packages', stage.STAGE_TARGETS)


if __name__ == '__main__':
    unittest.main()
