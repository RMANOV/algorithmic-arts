"""Natural five-arm CHITIN context-filter experiment; import runs no worlds."""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import fields, is_dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import time


HERE = Path(__file__).resolve().parent
CHITIN = HERE.parents[1]
if str(CHITIN) not in sys.path:
    sys.path.insert(0, str(CHITIN))

SWITCH = 500
ARMS = ('P0S0', 'P1S0', 'P0S1', 'P1S1', 'PURE')
REGIMES = ('stable', 'tempest_switch')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def source_hashes():
    """Hash runtime modules, the reused strong reflex, analysis and protocol."""
    paths = set(CHITIN.glob('*.py'))
    paths.update((Path(__file__).resolve(), HERE / 'analyze.py',
                  HERE / 'PREREGISTRATION.md',
                  CHITIN / 'lab' / 'post_switch_ooda' / 'experiment.py'))
    return {str(path.relative_to(CHITIN)).replace('\\', '/'): sha(path)
            for path in sorted(paths)}


def _normal(value):
    if is_dataclass(value):
        return {field.name: _normal(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, dict):
        return {str(key): _normal(item) for key, item in sorted(
            value.items(), key=lambda pair: str(pair[0]))}
    if isinstance(value, (tuple, list)):
        return [_normal(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return sorted((_normal(item) for item in value), key=repr)
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError('non-finite physical state')
    if value is None or isinstance(value, (str, bool, int, float)):
        return value
    raise TypeError('unsupported physical state: ' + type(value).__name__)


def trajectory_hash(world, records):
    """Compare executed focal choices, final physical state and RNG streams.

    Forecasts, policy objects, elapsed time and drawing trails deliberately do
    not participate: these differ between diagnostic and pure-reflex controls.
    This is a choice/end-state fingerprint, not a claim of every hidden state
    at every intermediate tick being identical.
    """
    agents = []
    for actor in sorted(world.agents, key=lambda a: a.uid):
        agents.append({field.name: _normal(getattr(actor, field.name))
                       for field in fields(actor)
                       if field.name not in ('trace', 'forecast', 'trail')})
    state = {
        'choices': [[r['uid'], r['decision_id'], r['start_tick'], r['action'], r['target']]
                    for r in sorted((r for r in records if r['decision_id'] is not None),
                                    key=lambda r: r['decision_id'])],
        'tick': world.tick, 'episode_tick': world.episode_tick,
        'episode': world.episode, 'mode': world.mode,
        'agents': agents, 'nodes': _normal(world.nodes),
        'hazards': _normal(world.hazards), 'bases': _normal(world.bases),
        'reserve': world.reserve, 'food': getattr(world, 'food', None),
        'metal_total': world.metal_total(),
        'rng': world.rng.getstate(), 'tie_rng': world.tie_rng.getstate(),
        'local_rng': {str(uid): rng.getstate() for uid, rng in sorted(world._local_rng.items())},
        'factions': [{key: getattr(f, key) for key in (
            'id', 'score', 'reward', 'births', 'kills', 'losses', 'decisions')}
                     for f in world.factions],
    }
    encoded = json.dumps(state, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(encoded.encode('utf-8')).hexdigest()


def trial(seed, role, regime, arm, ticks=1000):
    if arm not in ARMS or regime not in REGIMES:
        raise ValueError('unknown arm or regime')
    if isinstance(ticks, bool) or not isinstance(ticks, int) or not 1 <= ticks <= 100000:
        raise ValueError('ticks must be an integer in1..100000')
    if isinstance(role, bool) or not isinstance(role, int) or role not in range(6):
        raise ValueError('focal role must be0..5')
    # Lazy import permits inspecting matrix/source contracts without executing
    # or even constructing the model.
    import context_filter

    cpu_start, wall_start = time.process_time(), time.perf_counter()
    policy = context_filter.ContextPolicy(
        faction=role, predictor_on=arm[1] == '1' if arm != 'PURE' else False,
        selector_on=arm[3] == '1' if arm != 'PURE' else False,
        pure=arm == 'PURE', enabled_after=SWITCH,
    )
    world = context_filter.ContextWorld(
        seed=seed, max_agents=60, auto=False, learning=False,
        episode_ticks=max(120, ticks), policy=policy,
    )
    founders = sum(a.faction == role and a.parent is None for a in world.agents)
    if not founders:
        raise AssertionError('no initial focal founders')
    switched = False
    while world.tick < ticks and not world._imperial_done:
        if regime == 'tempest_switch' and world.tick == SWITCH:
            world.set_mode('Tempest')
            switched = True
        world.step()
    termination = ('winner' if world.terminal_winner is not None else
                   'extinction' if world._imperial_done else 'cutoff')
    world.cutoff(reason=termination + '_censored')
    # CPU includes construction, real physics and interval settlement. Hashing
    # and JSON output are outside this measure equally for every arm.
    cpu_seconds = time.process_time() - cpu_start
    wall_seconds = time.perf_counter() - wall_start
    if world.pending:
        raise AssertionError('unclosed action intervals')
    records = [r for r in world.records if r['faction'] == role]
    decisions = world.factions[role].decisions
    decision_records = [r for r in records if r['decision_id'] is not None]
    if len(decision_records) != decisions:
        raise AssertionError('every actual focal decision needs one interval outcome')
    post = [r for r in decision_records if r['start_tick'] > SWITCH]
    changed = [r for r in decision_records if r['metadata'].get('changed')]
    births = world.factions[role].births
    second_generation_births = sum(
        len(event['children']) for event in world.birth_events
        if event['faction'] == role and event['parent_is_descendant']
    )
    focal = [a for a in world.agents if a.faction == role]
    matured = world.matured_offspring[role]
    return {
        'seed': seed, 'role': role, 'regime': regime, 'arm': arm,
        'predictor_on': policy.predictor_on, 'selector_on': policy.selector_on,
        'pure': policy.pure, 'ticks_requested': ticks, 'ticks_completed': world.tick,
        'regime_switch_applied': switched, 'termination': termination,
        'winner': world.terminal_winner, 'full_window': world.tick == ticks,
        'endpoint_complete': ticks == 1000 and world.tick == 1000,
        'matured_per_founder_censored': ticks != 1000 or world.tick < 1000,
        'initial_founders': founders, 'focal_population_end': len(focal),
        'focal_extinct': not focal, 'matured_offspring': matured,
        'matured_count_partial': matured, 'matured_per_founder': matured / founders,
        'births': births, 'deaths': world.deaths[role],
        'second_generation_births': second_generation_births,
        'maturity_events': world.maturity_events, 'birth_events': world.birth_events,
        'total_decisions': decisions, 'post_switch_decisions': len(post),
        'death_before_first_choice': len(records) - len(decision_records),
        'changed_decisions': len(changed),
        'changed_post_switch_decisions': sum(r['start_tick'] > SWITCH for r in changed),
        'outcomes': dict(Counter(r['outcome'] for r in records)),
        'cpu_seconds': cpu_seconds, 'wall_seconds': wall_seconds,
        'cpu_per_executed_tick': cpu_seconds / world.tick if world.tick else None,
        'metal_error': world.last_ledger_error, 'records': records,
        'trajectory_hash': trajectory_hash(world, records),
        'trajectory_hash_scope': 'focal choices, final physical state and all RNG streams',
    }


def matrix_keys(seeds, base_seed, regimes):
    seeds, regimes = list(seeds), list(regimes)
    if not seeds or len(seeds) != len(set(seeds)):
        raise ValueError('seeds must be nonempty and unique')
    if any(isinstance(s, bool) or not isinstance(s, int) or not 0 <= s < 2**32 for s in seeds):
        raise ValueError('invalid seed')
    if not regimes or len(regimes) != len(set(regimes)) or any(r not in REGIMES for r in regimes):
        raise ValueError('regimes must be known, nonempty and unique')
    for seed in seeds:
        role = (seed - base_seed) % 6
        for index, regime in enumerate(regimes):
            offset = (seed + role + index) % len(ARMS)
            for arm in ARMS[offset:] + ARMS[:offset]:
                yield seed, role, regime, arm


def _priority():
    if os.name != 'nt':
        return {'platform': sys.platform, 'priority': 'not_windows'}
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.GetCurrentProcess.argtypes = []
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.SetPriorityClass.restype = wintypes.BOOL
    kernel.GetPriorityClass.argtypes = [wintypes.HANDLE]
    kernel.GetPriorityClass.restype = wintypes.DWORD
    current = kernel.GetCurrentProcess()
    if not kernel.SetPriorityClass(current, 0x4000):
        raise ctypes.WinError(ctypes.get_last_error())
    actual = kernel.GetPriorityClass(current)
    if actual != 0x4000:
        raise OSError('BelowNormal priority readback failed')
    return {'platform': sys.platform, 'priority': 'BelowNormal', 'native_class': actual}


def _atomic_save(path, payload):
    temporary = path.with_suffix(path.suffix + '.tmp')
    with temporary.open('w', encoding='utf-8', newline='\n') as stream:
        json.dump(payload, stream, indent=2, allow_nan=False)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)


def run(output, seeds, base_seed, regimes=REGIMES, ticks=1000, expected_source_freeze=None):
    output = Path(output)
    raw = output.with_suffix(output.suffix + '.trials.jsonl')
    if output.exists() or raw.exists():
        raise FileExistsError('refusing to overwrite previous evidence')
    keys = list(matrix_keys(seeds, base_seed, regimes))
    before = source_hashes()
    if expected_source_freeze is not None:
        expected_source_freeze = Path(expected_source_freeze)
        frozen = json.loads(expected_source_freeze.read_text(encoding='utf-8'))
        expected = frozen.get('sha256', frozen.get('sha256_before', frozen))
        if expected != before:
            raise RuntimeError('source freeze mismatch before experiment')
    manifest = {
        'schema_version': 1, 'status': 'running', 'sha256_before': before,
        'seeds': list(seeds), 'base_seed': base_seed, 'regimes': list(regimes),
        'arms': list(ARMS), 'ticks': ticks, 'switch_tick': SWITCH,
        'expected_trial_count': len(keys), 'trial_count': 0,
        'trials_file': raw.name, 'process': _priority(),
        'expected_source_freeze_sha256': sha(expected_source_freeze) if expected_source_freeze else None,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    # Claim the manifest exclusively before any simulation; later atomic writes
    # replace only this invocation's claim.
    with output.open('x', encoding='utf-8') as claim:
        json.dump(manifest, claim, indent=2, allow_nan=False)
    try:
        with raw.open('x', encoding='utf-8', newline='\n') as stream:
            for seed, role, regime, arm in keys:
                if source_hashes() != before:
                    raise RuntimeError('source drift before trial')
                row = trial(seed, role, regime, arm, ticks)
                stream.write(json.dumps(row, allow_nan=False, separators=(',', ':')) + '\n')
                stream.flush()
                os.fsync(stream.fileno())
                manifest['trial_count'] += 1
                _atomic_save(output, manifest)
                print(seed, role, regime, arm, flush=True)
        manifest['sha256_after'] = source_hashes()
        if manifest['sha256_after'] != before:
            raise RuntimeError('source drift after experiment')
        manifest['trials_sha256'] = sha(raw)
        manifest['status'] = 'complete'
    except BaseException as exc:
        manifest['status'] = 'failed'
        manifest['error'] = type(exc).__name__ + ': ' + str(exc)
        _atomic_save(output, manifest)
        raise
    _atomic_save(output, manifest)
    return manifest


def _comma_ints(value):
    try:
        values = [int(item) for item in value.split(',') if item.strip()]
    except ValueError as exc:
        raise argparse.ArgumentTypeError('seeds must be comma-separated integers') from exc
    if not values:
        raise argparse.ArgumentTypeError('provide at least one seed')
    return values


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--seeds', type=_comma_ints, required=True)
    parser.add_argument('--base-seed', type=int, required=True)
    parser.add_argument('--regimes', nargs='+', choices=REGIMES, default=list(REGIMES))
    parser.add_argument('--ticks', type=int, default=1000)
    parser.add_argument('--expected-source-freeze', type=Path)
    args = parser.parse_args(argv)
    run(args.output, args.seeds, args.base_seed, args.regimes, args.ticks,
        args.expected_source_freeze)


if __name__ == '__main__':
    main()
