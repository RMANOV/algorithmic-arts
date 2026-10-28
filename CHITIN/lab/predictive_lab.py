"""CHITIN shadow laboratory. Nothing runs on import; production model is unchanged."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import time

SOURCE = Path(__file__).resolve().parents[1] / 'battle_evolution.py'


def load_model():
    spec = importlib.util.spec_from_file_location('chitin_predictive_lab_model', SOURCE)
    model = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = model
    spec.loader.exec_module(model)
    return model


def compute_scores(utility, eligible, energy, health, pressure, previous, tick, predictive):
    """Both arms use only own observables; no RNG or world internals here."""
    scores = list(utility)
    veto = None
    forecast = None
    if 1 in eligible:
        if energy < 80 or health < 55 or pressure > 1:
            scores[1] = -1000
            veto = 'reactive_reserve'
        elif predictive and previous is not None:
            old_tick, old_energy = previous
            if tick > old_tick:
                rate = max(-0.2, min(0.0, (energy - old_energy) / (tick - old_tick)))
                forecast = (energy - 12.0) * 0.55 + 50.0 * rate
                if forecast < 30:
                    scores[1] = -1000
                    veto = 'forecast_reserve'
    return scores, veto, forecast


def install(model, mode):
    """Install hooks in this imported module instance; never alters source or other processes."""
    original_lookahead = model.BattleWorld._lookahead
    original_die = model.BattleWorld._die
    original_choose = model.BattleWorld._choose
    original_target = model.predictive_target

    def choose(world, agent, sensed):
        if world.factions[agent.faction].method != 'Lookahead':
            return original_choose(world, agent, sensed)
        if not hasattr(world, '_lab_previous'):
            world._lab_previous, world._lab_events, world._lab_pending = {}, [], {}
            world._lab_forecast_gates = 0
            world._lab_epoch = world.episode
        if getattr(world, '_lab_epoch', world.episode) != world.episode:
            world._lab_previous.clear()
            world._lab_pending.clear()
            world._lab_epoch = world.episode
        world._lab_veto, world._lab_forecast = None, None
        pending = world._lab_pending
        old = pending.pop(agent.uid, None)
        if old is not None:
            old.update(event='next_decision', end_tick=world.tick,
                       energy_delta=agent.energy-old['energy'], health_delta=agent.health-old['health'])
            world._lab_events.append(old)
        original_choose(world, agent, sensed)
        if mode != 'shadow':
            pending[agent.uid] = dict(uid=agent.uid, tick=world.tick, action=agent.action,
                veto=getattr(world, '_lab_veto', None), forecast=getattr(world, '_lab_forecast', None),
                energy=agent.energy, health=agent.health)
            world._lab_pending = pending

    def scoring(world, agent, sensed, utility):
        if not hasattr(world, '_lab_previous'):
            world._lab_previous, world._lab_events, world._lab_pending = {}, [], {}
            world._lab_forecast_gates = 0
        eligible = world.eligible_indices(agent, sensed)
        previous = world._lab_previous.get(agent.uid)
        predictive = mode in ('B', 'shadow')
        scores, veto, forecast = compute_scores(utility, eligible, agent.energy, agent.health,
                                                sensed['pressure'], previous, world.tick, predictive)
        world._lab_previous[agent.uid] = (world.tick, agent.energy)
        world._lab_veto, world._lab_forecast = veto, forecast
        if veto == 'forecast_reserve':
            world._lab_forecast_gates += 1
        if mode == 'shadow':
            # The original native predictor may use more world information than _sense.
            # Shadow estimates are therefore descriptive and are never presented as equal-input comparisons.
            return original_lookahead(world, agent, sensed, utility)
        return scores, 'laboratory reactive reserve + conditional forecast' if predictive else 'laboratory reactive reserve'

    def die(world, agent):
        if hasattr(world, '_lab_previous'):
            world._lab_previous.pop(agent.uid, None)
        if mode != 'shadow' and hasattr(world, '_lab_pending'):
            row = world._lab_pending.pop(agent.uid, None)
            if row is not None:
                row.update(event='death', end_tick=world.tick,
                           energy_delta=agent.energy-row['energy'], health_delta=agent.health-row['health'])
                world._lab_events.append(row)
        return original_die(world, agent)

    model.BattleWorld._choose = choose
    model.BattleWorld._lookahead = scoring
    model.BattleWorld._die = die
    if mode != 'shadow':
        # A/B use the same physical target, not the native predictive target.
        model.predictive_target = lambda world, agent, sensed, action, default: default
    return original_target


def trial(seed, arm, episode_ticks):
    model = load_model()
    install(model, arm)
    wall, cpu = time.perf_counter(), time.process_time()
    world = model.BattleWorld(seed=seed, max_agents=60, episode_ticks=episode_ticks, learning=True)
    # Initialize even when the faction makes no eligible decisions.
    world._lab_previous, world._lab_events, world._lab_pending = {}, [], {}
    world._lab_forecast_gates = 0
    world._lab_epoch = world.episode
    episode = world.episode
    faction_id = next(f.id for f in world.factions if f.method == 'Lookahead')
    while world.episode == episode and world.tick <= episode_ticks:
        world.step()
    if world.episode == episode:
        raise RuntimeError('epoch failed to close')
    snapshot = world.episodes[-1]
    for row in world._lab_pending.values():
        row.update(event='censored_epoch', end_tick=snapshot['episode_tick'])
        world._lab_events.append(row)
    faction = next(f for f in snapshot['factions'] if f['id'] == faction_id)
    assert faction['method'] == 'Lookahead'
    return {'seed':seed, 'arm':arm, 'epoch_ticks':snapshot['episode_tick'],
            'population':snapshot['populations'][faction_id], 'faction':faction,
            'events':world._lab_events, 'forecast_gates':world._lab_forecast_gates,
            'cpu_seconds':time.process_time()-cpu, 'wall_seconds':time.perf_counter()-wall,
            'ledger_error':snapshot['ledger_error']}


def write_atomic(path, payload):
    temp = path.with_suffix(path.suffix+'.tmp')
    temp.write_text(json.dumps(payload, indent=2, allow_nan=False), encoding='utf-8')
    temp.replace(path)


def run(output, start_seed, seeds, episode_ticks):
    if output.exists():
        raise FileExistsError('choose a new output path; existing evidence is never overwritten')
    output.parent.mkdir(parents=True, exist_ok=True)
    registration = Path(__file__).with_name('PREREGISTRATION.md')
    watched = {'runtime':SOURCE, 'script':Path(__file__).resolve(), 'registration':registration}
    hashes = {name:hashlib.sha256(path.read_bytes()).hexdigest() for name,path in watched.items()}
    result = {'status':'starting', 'sha256':hashes,
              'registration':'PREREGISTRATION.md', 'first_seed':start_seed, 'seed_count':seeds,
              'episode_ticks':episode_ticks, 'trials':[]}

    def verify_frozen():
        if any(hashlib.sha256(path.read_bytes()).hexdigest() != hashes[name] for name,path in watched.items()):
            raise RuntimeError('registered script, plan or runtime changed during run')
    write_atomic(output, result)
    for seed in range(start_seed, start_seed+seeds):
        for arm in ('A', 'B'):
            result.update(status='started_trial', current_seed=seed, current_arm=arm)
            write_atomic(output, result)
            try:
                verify_frozen()
                result['trials'].append(trial(seed, arm, episode_ticks))
                verify_frozen()
            except BaseException as exc:
                result.update(status='failed', error=type(exc).__name__)
                write_atomic(output, result)
                raise
            result['status'] = 'completed_trial'
            write_atomic(output, result)
            print(seed, arm, 'completed', flush=True)
    result.update(status='completed_all', current_seed=None, current_arm=None)
    write_atomic(output, result)
    return result


def launch_shadow():
    model = load_model()
    install(model, 'shadow')
    app = model.BattleApp(seed=42, max_agents=60)
    # Show diagnostic veto count only; this is not a count of changed choices.
    draw = app.draw
    def draw_shadow():
        draw()
        count = getattr(app.world, '_lab_forecast_gates', 0)
        title = f'CHITIN — shadow lab | forecast vetoes {count} | native Lookahead unchanged'
        if app.root.title() != title:
            app.root.title(title)
    app.draw = draw_shadow
    app.root.title('CHITIN — shadow lab | native Lookahead unchanged')
    app.run()


def main(argv=None):
    parser = argparse.ArgumentParser(description='CHITIN observation-only research laboratory')
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--gui', action='store_true')
    action.add_argument('--run', action='store_true')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--seed', type=int, default=9201)
    parser.add_argument('--seeds', type=int, default=8)
    parser.add_argument('--episode-ticks', type=int, default=1500)
    args = parser.parse_args(argv)
    if args.gui:
        if args.output: parser.error('--output applies to --run')
        launch_shadow()
    else:
        if not args.output: parser.error('--run requires --output')
        if not (1 <= args.seeds <= 100 and 120 <= args.episode_ticks <= 100000):
            parser.error('seed count or episode length out of bounds')
        if args.seed < 0 or args.seed + args.seeds - 1 >= 2**32:
            parser.error('seed out of bounds')
        run(args.output, args.seed, args.seeds, args.episode_ticks)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
