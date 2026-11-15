"""Evaluation contracts for the own-history context experiment."""
import importlib
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'CHITIN'))


def rows():
    data = []
    for seed in range(4):
        for regime in ('stable', 'tempest_switch'):
            for arm in ('P0S0', 'P1S0', 'P0S1', 'P1S1', 'PURE'):
                data.append(dict(
                    seed=seed, role=seed, regime=regime, arm=arm,
                    ticks_requested=1000, ticks_completed=1000,
                    full_window=True, initial_founders=4,
                    matured_per_founder=1.5 if arm == 'P1S1' else 1.0,
                    matured_offspring=6 if arm == 'P1S1' else 4,
                    focal_extinct=False, records=[], total_decisions=0,
                    post_switch_decisions=3, changed_decisions=0,
                    changed_post_switch_decisions=0,
                    cpu_seconds=1.02 if arm == 'P1S1' else 1.0,
                    trajectory_hash='same-control', births=0, deaths=0,
                    second_generation_births=0, metal_error=0.0,
                ))
    return data


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        path = ROOT / 'CHITIN/lab/context_filter/analyze.py'
        self.assertTrue(path.exists(), 'context analysis is not implemented')
        self.module = importlib.import_module('lab.context_filter.analyze')

    def analyze(self, data):
        return self.module.analyze(data, list(range(4)), bootstrap=200)

    def test_matrix_rejects_missing_and_duplicate_worlds(self):
        data = rows()
        with self.assertRaises(ValueError):
            self.analyze(data[:-1])
        with self.assertRaises(ValueError):
            self.analyze(data + [data[0]])

    def test_positive_registered_target_uses_seed_clusters(self):
        result = self.analyze(rows())
        primary = result['primary']
        self.assertTrue(primary['target_pass'])
        self.assertEqual(primary['maturity']['seed_clusters'], 4)
        self.assertEqual(primary['maturity']['paired_units'], 8)
        self.assertEqual(primary['maturity']['mean'], .5)
        self.assertAlmostEqual(primary['cpu_ratio_vs_pure']['estimate'], 1.02)

    def test_censoring_prevents_target_without_imputing_zero(self):
        data = rows()
        for row in data:
            if row['seed'] == 0 and row['arm'] == 'P1S1':
                row['ticks_completed'] = 800
                row['full_window'] = False
                row['matured_per_founder'] = 50.0
        result = self.analyze(data)
        self.assertFalse(result['primary']['target_pass'])
        self.assertEqual(result['primary']['paired_censored'], 2)
        self.assertEqual(result['primary']['maturity']['seed_clusters'], 3)
        self.assertEqual(result['primary']['maturity']['mean'], .5)

    def test_cpu_cost_against_pure_can_reject_positive_maturity(self):
        data = rows()
        for row in data:
            if row['arm'] == 'P1S1':
                row['cpu_seconds'] = 1.2
        result = self.analyze(data)
        self.assertFalse(result['primary']['cpu_target_pass'])
        self.assertFalse(result['primary']['target_pass'])

    def test_control_hash_mismatch_is_rejected(self):
        data = rows()
        next(row for row in data if row['arm'] == 'PURE')['trajectory_hash'] = 'different'
        with self.assertRaises(ValueError):
            self.analyze(data)

    def test_zero_effect_does_not_pass(self):
        data = rows()
        for row in data:
            row['matured_per_founder'] = 1.0
        result = self.analyze(data)
        self.assertFalse(result['primary']['maturity_target_pass'])
        self.assertFalse(result['primary']['target_pass'])

    def test_short_smoke_horizon_cannot_pass_primary(self):
        data = rows()
        for row in data:
            row['ticks_requested'] = 750
            row['ticks_completed'] = 750
        result = self.analyze(data)
        self.assertFalse(result['primary']['target_pass'])
        self.assertEqual(result['primary']['maturity']['paired_units'], 0)

    def test_regimes_are_averaged_within_seed(self):
        data = rows()
        for row in data:
            if row['arm'] == 'P1S1':
                row['matured_per_founder'] = 3.0 if row['regime'] == 'stable' else 1.0
        result = self.analyze(data)
        self.assertEqual(result['primary']['maturity']['mean'], 1.0)
        self.assertEqual(result['primary']['maturity']['seed_clusters'], 4)

    def test_death_and_censor_denominators_remain_visible(self):
        data = rows()
        data[0]['records'] = [dict(outcome='death', decision_id=1), dict(outcome='cutoff_censored', decision_id=2)]
        data[0]['total_decisions'] = 2
        result = self.analyze(data)
        summary = result['arms']['P0S0']
        self.assertEqual(summary['record_count'], 2)
        self.assertEqual(summary['outcomes'], {'death': 1, 'cutoff_censored': 1})

    def test_wrong_role_or_founders_is_rejected(self):
        for field, value in [('role', 5), ('initial_founders', 10)]:
            data = rows()
            data[0][field] = value
            with self.assertRaises(ValueError):
                self.analyze(data)

    def test_duplicate_decision_ids_cannot_replace_missing_choice(self):
        data = rows()
        data[0]['records'] = [dict(outcome='death', decision_id=1)] * 2
        data[0]['total_decisions'] = 2
        with self.assertRaises(ValueError):
            self.analyze(data)

    def test_death_before_first_choice_is_separate_from_decisions(self):
        data = rows()
        data[0]['records'] = [dict(outcome='death_before_first_choice', decision_id=None)]
        result = self.analyze(data)
        self.assertEqual(result['arms']['P0S0']['record_count'], 1)

    def test_control_compute_diagnostic_is_reported(self):
        result = self.analyze(rows())
        self.assertEqual(result['paired']['control_maturity']['mean'], 0.0)
        self.assertEqual(result['control_cpu_ratio_vs_pure']['estimate'], 1.0)

    def test_forecast_comparisons_use_common_eligible_cohort(self):
        known = dict(outcome='observed', start_energy=50., end_energy=51.,
                     start_health=60., end_health=60., mined=0., births=0,
                     arrived=True, metadata=dict(chosen_candidate='baseline',
                     filtered_predictions={'baseline': {'utility': 1., 'status': 'observed'}},
                     reference_predictions={'baseline': {'utility': 0., 'status': 'own_mean'}},
                     zero_predictions={'baseline': {'utility': 0.}}))
        unknown = dict(known, metadata=dict(chosen_candidate='baseline',
                       zero_predictions={'baseline': {'utility': 0.}}))
        result = self.module.prediction_scores([known, unknown])
        matched = result['matched']['filtered_vs_zero']
        self.assertEqual(matched['eligible'], 1)
        self.assertEqual(matched['filtered_utility_mae'], 0.)
        self.assertEqual(matched['baseline_utility_mae'], 1.)

    def test_compaction_preserves_scoring_and_accounting(self):
        data = rows()
        data[0]['total_decisions'] = 1
        data[0]['records'] = [dict(uid=7, decision_id=1, outcome='observed',
            start_energy=50., end_energy=51., start_health=60., end_health=60.,
            mined=0., births=0, arrived=True, start_observation={'large': list(range(1000))},
            metadata=dict(chosen_candidate='baseline', filtered_predictions={
                'baseline': {'utility': 1., 'arrival_probability': .5, 'status': 'observed',
                             'context_weights': list(range(64))},
                'unchosen': {'utility': 1000.}}, zero_predictions={'baseline': {'utility': 0.}}))]
        compact = [self.module.compact_trial(row) for row in data]
        self.assertEqual(self.analyze(data), self.analyze(compact))
        self.assertNotIn('start_observation', compact[0]['records'][0])


if __name__ == '__main__':
    unittest.main()
