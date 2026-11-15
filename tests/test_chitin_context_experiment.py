import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / 'CHITIN' / 'lab' / 'context_filter' / 'experiment.py'


def load_runner():
    if not PATH.exists():
        return None
    spec = importlib.util.spec_from_file_location('context_filter_runner_test', PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class ContextExperimentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lab = load_runner()

    def runner(self):
        self.assertIsNotNone(self.lab, 'the context experiment runner must exist')
        return self.lab

    @unittest.skipUnless(os.name == 'nt', 'Windows priority contract')
    def test_priority_uses_native_belownormal_without_admin(self):
        result = self.runner()._priority()
        self.assertEqual(result['priority'], 'BelowNormal')
        self.assertEqual(result['native_class'], 0x4000)

    def test_matrix_rotation_keeps_one_row_per_seed_regime_arm(self):
        lab = self.runner()
        keys = list(lab.matrix_keys([51, 52], 51, ['stable', 'tempest_switch']))
        self.assertEqual(len(keys), 20)
        self.assertEqual(len(set(keys)), 20)
        self.assertEqual({(s, r) for s, r, _, _ in keys}, {(51, 0), (52, 1)})
        self.assertEqual({a for _, _, _, a in keys}, set(lab.ARMS))
        with self.assertRaises(ValueError):
            list(lab.matrix_keys([51, 51], 51, ['stable']))

    def test_run_is_durable_and_refuses_to_replace_existing_evidence(self):
        lab = self.runner()
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'manifest.json'
            def fake_trial(seed, role, regime, arm, ticks=1000):
                return dict(seed=seed, role=role, regime=regime, arm=arm,
                            ticks_completed=ticks, records=[])
            with patch.object(lab, 'trial', side_effect=fake_trial), patch.object(
                lab, 'source_hashes', return_value={'fixed_test_source': 'hash'}
            ):
                result = lab.run(output, [51], 51, ['stable'], 5)
            self.assertEqual(result['status'], 'complete')
            self.assertEqual(result['trial_count'], result['expected_trial_count'])
            raw = output.parent / result['trials_file']
            rows = [json.loads(line) for line in raw.read_text(encoding='utf-8').splitlines()]
            self.assertEqual(len(rows), 5)
            self.assertEqual(result['trials_sha256'], lab.sha(raw))
            original = output.read_bytes()
            with self.assertRaises(FileExistsError):
                lab.run(output, [51], 51, ['stable'], 5)
            self.assertEqual(original, output.read_bytes())

    def test_source_freeze_mismatch_stops_before_first_trial(self):
        lab = self.runner()
        with tempfile.TemporaryDirectory() as directory:
            freeze = Path(directory) / 'freeze.json'
            freeze.write_text(json.dumps({'sha256': {'wrong.py': 'not-the-source'}}), encoding='utf-8')
            output = Path(directory) / 'result.json'
            with patch.object(lab, 'trial') as trial:
                with self.assertRaisesRegex(RuntimeError, 'freeze'):
                    lab.run(output, [51], 51, ['stable'], 5, freeze)
                trial.assert_not_called()
            self.assertFalse(output.exists())

    def test_source_drift_is_recorded_as_failed_without_second_trial(self):
        lab = self.runner()
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'result.json'
            hashes = [{'source': 'first'}, {'source': 'first'}, {'source': 'second'}]
            with patch.object(lab, 'source_hashes', side_effect=hashes), patch.object(
                lab, 'trial', return_value={'seed': 51, 'arm': 'P0S0', 'records': []}
            ) as trial:
                with self.assertRaisesRegex(RuntimeError, 'source drift'):
                    lab.run(output, [51], 51, ['stable'], 5)
            result = json.loads(output.read_text(encoding='utf-8'))
            self.assertEqual(result['status'], 'failed')
            self.assertEqual(result['trial_count'], 1)
            self.assertEqual(trial.call_count, 1)

    def test_native_pure_control_has_identical_choices_physics_and_rng(self):
        lab = self.runner()
        first = lab.trial(5101101, 0, 'stable', 'P0S0', ticks=35)
        pure = lab.trial(5101101, 0, 'stable', 'PURE', ticks=35)
        self.assertEqual(first['trajectory_hash'], pure['trajectory_hash'])
        self.assertGreater(first['total_decisions'], 0)
        self.assertEqual(first['total_decisions'] + first['death_before_first_choice'], len(first['records']))
        self.assertEqual(sum(first['outcomes'].values()), len(first['records']))
        self.assertEqual(first['post_switch_decisions'], 0)
        self.assertEqual(first['changed_decisions'], 0)
        self.assertEqual(first['initial_founders'], 4)
        self.assertTrue(first['full_window'])

    def test_native_switch_records_all_actions_not_only_build_opportunities(self):
        lab = self.runner()
        row = lab.trial(5101101, 0, 'tempest_switch', 'PURE', ticks=515)
        self.assertTrue(row['regime_switch_applied'])
        self.assertGreater(row['post_switch_decisions'], 0)
        post = [r for r in row['records'] if r['decision_id'] is not None and r['start_tick'] > 500]
        self.assertEqual(len(post), row['post_switch_decisions'])
        self.assertTrue(any(r['action'] != 'BUILD' for r in post))
        self.assertEqual(sum(row['outcomes'].values()), len(row['records']))
        self.assertLess(abs(row['metal_error']), 1e-8)


if __name__ == '__main__':
    unittest.main()
