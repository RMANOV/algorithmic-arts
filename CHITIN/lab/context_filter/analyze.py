"""Seed-cluster analysis; forecast accuracy never substitutes for fitness."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import random
import statistics

ARMS = ('P0S0', 'P1S0', 'P0S1', 'P1S1', 'PURE')
REGIMES = ('stable', 'tempest_switch')


def compact_trial(row):
    """Retain every scored value/identity without duplicating raw model histories.

    Full decision snapshots remain in the hashed source JSONL. Analysis holds
    only its required projection in memory; a trial is decoded once at a time.
    """
    compact = {key: value for key, value in row.items() if key != 'records'}
    records = []
    needed = ('uid', 'faction', 'decision_id', 'start_tick', 'end_tick', 'outcome',
              'start_energy', 'end_energy', 'start_health', 'end_health',
              'mined', 'births', 'arrived')
    for record in row['records']:
        small = {key: record[key] for key in needed if key in record}
        metadata = record.get('metadata') or {}
        candidate = metadata.get('chosen_candidate')
        small['metadata'] = {'chosen_candidate': candidate}
        for model in ('filtered', 'reference', 'zero', 'last'):
            prediction = (metadata.get(model + '_predictions') or {}).get(candidate)
            if prediction is not None:
                small['metadata'][model + '_predictions'] = {candidate: {
                    key: prediction[key] for key in ('utility', 'arrival_probability', 'status')
                    if key in prediction}}
        records.append(small)
    compact['records'] = records
    return compact


def percentile(values, q):
    values = sorted(values)
    index = (len(values) - 1) * q
    low = int(index)
    return values[low] + (values[min(low + 1, len(values) - 1)] - values[low]) * (index - low)


def cluster_summary(pairs, bootstrap=10000):
    """Average regimes within seed, then resample independent seeds."""
    clusters = defaultdict(list)
    for seed, difference in pairs:
        clusters[seed].append(difference)
    values = [statistics.mean(clusters[seed]) for seed in sorted(clusters)]
    if not values:
        return dict(mean=None, lower95=None, upper95=None, seed_clusters=0, paired_units=0)
    rng = random.Random(20261105)
    draws = [statistics.mean(rng.choices(values, k=len(values))) for _ in range(bootstrap)]
    return dict(mean=statistics.mean(values), lower95=percentile(draws, .025),
                upper95=percentile(draws, .975), seed_clusters=len(values), paired_units=len(pairs))


def cpu_ratio(index, seeds, numerator='P1S1', denominator='PURE', bootstrap=10000):
    totals = []
    for seed in seeds:
        values = []
        for arm in (numerator, denominator):
            rows = [index[seed, regime, arm] for regime in REGIMES]
            values.extend((sum(row['cpu_seconds'] for row in rows),
                           sum(row['ticks_completed'] for row in rows)))
        totals.append(values)

    def ratio(selection):
        sums = [sum(totals[i][j] for i in selection) for j in range(4)]
        return (sums[0] / sums[1]) / (sums[2] / sums[3])

    rng = random.Random(20261105)
    draws = [ratio(rng.choices(range(len(totals)), k=len(totals))) for _ in range(bootstrap)]
    return dict(estimate=ratio(range(len(totals))), lower95=percentile(draws, .025),
                upper95=percentile(draws, .975), seed_clusters=len(seeds))


def prediction_scores(records):
    """Scores only chosen observed intervals, with all-outcome denominators."""
    scores = {key: {'eligible': 0, 'fallback': 0, 'utility_abs_error_sum': 0.0,
                    'arrival_eligible': 0, 'arrival_brier_sum': 0.0}
              for key in ('filtered', 'reference', 'zero', 'last')}
    observed = 0
    matched = {name: dict(eligible=0, filtered_sum=0., baseline_sum=0.)
               for name in ('filtered_vs_reference', 'filtered_vs_zero', 'filtered_vs_last')}
    for row in records:
        if row['outcome'] != 'observed':
            continue
        observed += 1
        if row.get('end_energy') is None or row.get('end_health') is None:
            continue
        utility = (row['end_energy'] - row['start_energy'] + row['mined']
                   + min(0.0, row['end_health'] - row['start_health']) + 12 * row['births'])
        metadata = row.get('metadata') or {}
        candidate = metadata.get('chosen_candidate')
        errors = {}
        for key, score in scores.items():
            forecast = (metadata.get(key + '_predictions') or {}).get(candidate) or {}
            value = forecast.get('utility')
            if value is None or not math.isfinite(value):
                continue
            score['eligible'] += 1
            score['fallback'] += 'fallback' in str(forecast.get('status', ''))
            score['utility_abs_error_sum'] += abs(value - utility)
            errors[key] = abs(value - utility)
            arrival = forecast.get('arrival_probability')
            if arrival is not None:
                score['arrival_eligible'] += 1
                score['arrival_brier_sum'] += (arrival - float(row['arrived'])) ** 2
        for baseline in ('reference', 'zero', 'last'):
            if 'filtered' in errors and baseline in errors:
                pair = matched['filtered_vs_' + baseline]
                pair['eligible'] += 1
                pair['filtered_sum'] += errors['filtered']
                pair['baseline_sum'] += errors[baseline]
    for score in scores.values():
        score['utility_mae'] = (score['utility_abs_error_sum'] / score['eligible']
                                if score['eligible'] else None)
        score['arrival_brier'] = (score['arrival_brier_sum'] / score['arrival_eligible']
                                  if score['arrival_eligible'] else None)
    for pair in matched.values():
        pair['filtered_utility_mae'] = pair['filtered_sum'] / pair['eligible'] if pair['eligible'] else None
        pair['baseline_utility_mae'] = pair['baseline_sum'] / pair['eligible'] if pair['eligible'] else None
    return dict(all_records=len(records), observed_intervals=observed, models=scores, matched=matched,
                scope='conditional chosen-interval descriptive scores; not independent trials')


def analyze(rows, expected_seeds, bootstrap=10000):
    if bootstrap < 1 or not expected_seeds or len(set(expected_seeds)) != len(expected_seeds):
        raise ValueError('nonempty unique expected seeds and positive bootstrap required')
    expected = {(seed, regime, arm) for seed in expected_seeds for regime in REGIMES for arm in ARMS}
    index = {}
    for row in rows:
        key = row['seed'], row['regime'], row['arm']
        if key in index or key not in expected:
            raise ValueError('duplicate or unexpected world: ' + str(key))
        if row['initial_founders'] <= 0 or not 0 < row['ticks_completed'] <= row['ticks_requested']:
            raise ValueError('invalid founders or observation horizon')
        if row['full_window'] != (row['ticks_completed'] == row['ticks_requested']):
            raise ValueError('full-window label contradicts actual ticks')
        if row['cpu_seconds'] <= 0 or not math.isfinite(row['cpu_seconds']):
            raise ValueError('missing/invalid measured CPU')
        decision_ids = [r.get('decision_id') for r in row['records'] if r.get('decision_id') is not None]
        if (len(decision_ids) != row['total_decisions'] or len(set(decision_ids)) != len(decision_ids)
                or any(r.get('decision_id') is None and r['outcome'] != 'death_before_first_choice'
                       for r in row['records'])):
            raise ValueError('decision accounting does not close')
        index[key] = row
    if set(index) != expected:
        raise ValueError('incomplete matrix: ' + str(len(expected - set(index))) + ' missing')
    def endpoint_complete(row):
        return row['ticks_requested'] == 1000 and row['ticks_completed'] == 1000
    for seed in expected_seeds:
        seed_rows = [row for row in rows if row['seed'] == seed]
        expected_role = (seed - min(expected_seeds)) % 6
        if any(row['role'] != expected_role for row in seed_rows):
            raise ValueError('focal role differs from frozen seed assignment')
        if len({row['initial_founders'] for row in seed_rows}) != 1:
            raise ValueError('initial founder counts differ within paired seed')
        for regime in REGIMES:
            if index[seed, regime, 'P0S0']['trajectory_hash'] != index[seed, regime, 'PURE']['trajectory_hash']:
                raise ValueError('diagnostic and pure controls have different physical trajectories')
    arms = {}
    for arm in ARMS:
        selected = [row for row in rows if row['arm'] == arm]
        records = [record for row in selected for record in row['records']]
        completed = [row for row in selected if endpoint_complete(row)]
        arms[arm] = dict(
            worlds=len(selected), full_window_worlds=len(completed),
            censored_worlds=len(selected) - len(completed),
            mature110=sum(row['matured_offspring'] for row in selected),
            complete_mean_matured_per_founder=statistics.mean(row['matured_per_founder'] for row in completed) if completed else None,
            births=sum(row['births'] for row in selected),
            second_generation_births=sum(row['second_generation_births'] for row in selected),
            deaths=sum(row['deaths'] for row in selected),
            focal_extinction_worlds=sum(row['focal_extinct'] for row in selected),
            record_count=len(records), outcomes=dict(Counter(row['outcome'] for row in records)),
            post_switch_decisions=sum(row['post_switch_decisions'] for row in selected),
            changed_decisions=sum(row['changed_decisions'] for row in selected),
            changed_post_switch_decisions=sum(row['changed_post_switch_decisions'] for row in selected),
            total_cpu_seconds=sum(row['cpu_seconds'] for row in selected),
            ticks_executed=sum(row['ticks_completed'] for row in selected),
            max_metal_error=max(abs(row['metal_error']) for row in selected),
            forecasts=prediction_scores(records),
        )

    contrasts = {'combined': ('P1S1', 'P0S0'), 'predictor_only': ('P1S0', 'P0S0'),
                 'selector_only': ('P0S1', 'P0S0'), 'predictor_given_selector': ('P1S1', 'P0S1'),
                 'control_maturity': ('P0S0', 'PURE')}
    paired = {}
    for name, (a, b) in contrasts.items():
        pairs = [(seed, index[seed, regime, a]['matured_per_founder']
                  - index[seed, regime, b]['matured_per_founder'])
                 for seed in expected_seeds for regime in REGIMES
                 if endpoint_complete(index[seed, regime, a]) and endpoint_complete(index[seed, regime, b])]
        paired[name] = cluster_summary(pairs, bootstrap)
    interaction = []
    for seed in expected_seeds:
        for regime in REGIMES:
            cells = [index[seed, regime, arm] for arm in ARMS[:4]]
            if all(endpoint_complete(row) for row in cells):
                y00, y10, y01, y11 = [row['matured_per_founder'] for row in cells]
                interaction.append((seed, y11 - y10 - y01 + y00))
    paired['interaction'] = cluster_summary(interaction, bootstrap)
    maturity = paired['combined']
    complete_pairs = maturity['paired_units']
    cpu = cpu_ratio(index, expected_seeds, bootstrap=bootstrap)
    full = complete_pairs == len(expected_seeds) * len(REGIMES)
    mature_pass = maturity['lower95'] is not None and maturity['lower95'] >= .25
    cpu_pass = cpu['upper95'] <= 1.10
    no_higher_extinction = arms['P1S1']['focal_extinction_worlds'] <= arms['P0S0']['focal_extinction_worlds']
    primary = dict(maturity=maturity, paired_censored=len(expected_seeds) * len(REGIMES) - complete_pairs,
                   full_paired_coverage=full, maturity_target_pass=mature_pass,
                   cpu_ratio_vs_pure=cpu, cpu_target_pass=cpu_pass,
                   no_higher_observed_focal_extinction=no_higher_extinction,
                   target_pass=full and mature_pass and cpu_pass and no_higher_extinction)
    strata = {}
    for regime in REGIMES:
        pairs = [(seed, index[seed, regime, 'P1S1']['matured_per_founder']
                   - index[seed, regime, 'P0S0']['matured_per_founder']) for seed in expected_seeds
                 if endpoint_complete(index[seed, regime, 'P1S1']) and endpoint_complete(index[seed, regime, 'P0S0'])]
        strata[regime] = cluster_summary(pairs, bootstrap)
    return dict(matrix=dict(expected_worlds=len(expected), completed_worlds=len(rows),
                            seed_clusters=len(expected_seeds), controls_identical=True),
                arms=arms, paired=paired, primary=primary, strata=strata,
                control_cpu_ratio_vs_pure=cpu_ratio(index, expected_seeds, 'P0S0', bootstrap=bootstrap),
                limitations=['complete-case maturity estimates are conditional',
                             'interval accuracy is descriptive and selected-action conditional',
                             'age110 does not prove reproductive fitness'])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inputs', nargs='+', required=True)
    parser.add_argument('--seeds', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--bootstrap', type=int, default=10000)
    args = parser.parse_args(argv)
    rows, hashes = [], {}
    for name in args.inputs:
        path = Path(name)
        digest = hashlib.sha256()
        with path.open('rb') as stream:
            for line in stream:
                digest.update(line)
                if line.strip():
                    rows.append(compact_trial(json.loads(line)))
        hashes[str(path)] = digest.hexdigest()
    summary = analyze(rows, [int(x) for x in args.seeds.split(',')], args.bootstrap)
    summary['input_sha256'] = hashes
    Path(args.output).write_text(json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
    print(json.dumps({'worlds': len(rows), 'primary': summary['primary']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
