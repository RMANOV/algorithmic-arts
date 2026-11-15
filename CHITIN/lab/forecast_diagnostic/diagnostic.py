"""Observable 50-tick forecast diagnostic, never changes selected actions."""
from __future__ import annotations
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import time

DIR = Path(__file__).resolve().parent
PRIOR = DIR.parent / 'predictive_lab.py'
RUNTIME = DIR.parents[1] / 'battle_evolution.py'
REGISTRATION = DIR / 'PREREGISTRATION.md'


def load_lab():
    spec = importlib.util.spec_from_file_location('chitin_prior_lab', PRIOR)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class Tracker:
    def __init__(self):
        self.history = {}
        self.pending = []
        self.records = []

    def observe(self, epoch, uid, tick, energy, action, eligible, mode):
        key = (epoch, uid)
        previous = self.history.get(key)
        self.history[key] = (tick, energy)
        if not eligible:
            return
        rate = 0.0
        if previous and tick > previous[0]:
            rate = min(0.2, max(-0.2, (energy-previous[1])/(tick-previous[0])))
        estimate_start = (energy-12.0)*0.55 if action == 'BUILD' else energy
        clip = lambda value: max(0.0, min(100.0, value))
        self.pending.append({'epoch':epoch, 'uid':uid, 'decision_tick':tick,
            'target_tick':tick+50, 'selected_action':action, 'decision_mode':mode,
            'history_available':bool(previous and tick > previous[0]),
            'initial_energy':energy, 'persistence':clip(energy),
            'action_aware':clip(estimate_start), 'candidate':clip(estimate_start+50.0*rate),
            'build_executed':None if action == 'BUILD' else False})

    def birth(self, epoch, uid, tick, succeeded):
        for row in self.pending:
            if (row['epoch'],row['uid'],row['decision_tick']) == (epoch,uid,tick) and row['selected_action'] == 'BUILD':
                row['build_executed'] = succeeded

    def die(self, epoch, uid, tick):
        self._close(lambda r:r['epoch']==epoch and r['uid']==uid,
                    lambda r:dict(event='death', end_tick=tick))
        self.history.pop((epoch,uid), None)

    def finish_tick(self, epoch, tick, alive, mode):
        def outcome(row):
            agent = alive.get(row['uid'])
            if agent is None:
                # A missing UID is never interpreted as a death without a death event.
                return dict(event='missing_censored', end_tick=tick)
            return dict(event='observed', end_tick=tick, target_mode=mode,
                        energy=agent.energy)
        self._close(lambda r:r['epoch']==epoch and r['target_tick']==tick, outcome)

    def censor_epoch(self, epoch, tick):
        self._close(lambda r:r['epoch']==epoch, lambda r:dict(event='epoch_censored',end_tick=tick))
        self.history = {k:v for k,v in self.history.items() if k[0] != epoch}

    def censor_remaining(self, tick):
        self._close(lambda r:True, lambda r:dict(event='cutoff_censored',end_tick=tick))
        self.history.clear()

    def _close(self, predicate, result):
        kept=[]
        for row in self.pending:
            if predicate(row):
                row.update(result(row))
                self.records.append(row)
            else:
                kept.append(row)
        self.pending=kept


def attach(model, tracker, focal_id):
    original_choose = model.BattleWorld._choose
    original_build = model.BattleWorld._build
    original_die = model.BattleWorld._die
    original_step = model.BattleWorld.step

    def choose(world, agent, sensed):
        focal = agent.faction == focal_id and world.factions[focal_id].method == 'Lookahead'
        if not focal:
            return original_choose(world, agent, sensed)
        energy, epoch, tick, mode = agent.energy, world.episode, world.tick, world.mode
        eligible = 1 in world.eligible_indices(agent, sensed)
        original_choose(world, agent, sensed)
        tracker.observe(epoch, agent.uid, tick, energy, agent.action, eligible, mode)

    def build(world, agent):
        before = agent.births
        original_build(world, agent)
        if agent.faction == focal_id and agent.action == 'BUILD':
            tracker.birth(world.episode, agent.uid, world.tick, agent.births > before)

    def die(world, agent):
        if agent.faction == focal_id:
            tracker.die(world.episode, agent.uid, world.tick)
        return original_die(world, agent)

    def step(world):
        epoch = world.episode
        original_step(world)
        if world.episode != epoch:
            tracker.censor_epoch(epoch, world.tick)
        else:
            tracker.finish_tick(epoch, world.tick, world._alive, world.mode)

    model.BattleWorld._choose = choose
    model.BattleWorld._build = build
    model.BattleWorld._die = die
    model.BattleWorld.step = step


def prepare_world(seed, position, mode, observed=True, episode_ticks=1500):
    lab=load_lab()
    model=lab.load_model()
    lab.install(model, 'A')
    tracker=Tracker()
    if observed:
        attach(model, tracker, position)
    world=model.BattleWorld(seed=seed, max_agents=60, episode_ticks=episode_ticks, learning=True)
    old=next(f for f in world.factions if f.method == 'Lookahead')
    focal=world.factions[position]
    focal.method, old.method = old.method, focal.method
    world.set_mode(mode)
    return world, tracker


def run_world(seed,position,mode,episode_ticks):
    wall,cpu=time.perf_counter(),time.process_time()
    world,tracker=prepare_world(seed,position,mode,episode_ticks=episode_ticks)
    initial=world.episode
    while world.episode==initial and world.tick <= episode_ticks:
        world.step()
    if world.episode==initial:
        raise RuntimeError('epoch failed to close')
    tracker.censor_remaining(world.tick)
    snap=world.episodes[-1]
    return dict(seed=seed,position=position,initial_mode=mode,epoch_ticks=snap['episode_tick'],
                records=tracker.records, cpu_seconds=time.process_time()-cpu,
                wall_seconds=time.perf_counter()-wall,ledger_error=snap['ledger_error'])


def atomic(path,data):
    tmp=path.with_suffix(path.suffix+'.tmp')
    tmp.write_text(json.dumps(data,indent=2,allow_nan=False),encoding='utf-8')
    tmp.replace(path)


def run(output,seeds,positions,modes,ticks):
    if output.exists():
        raise FileExistsError('choose a new output path')
    output.parent.mkdir(parents=True,exist_ok=True)
    files={'runtime':RUNTIME,'prior_lab':PRIOR,'script':Path(__file__).resolve(),'registration':REGISTRATION}
    hashes={k:hashlib.sha256(v.read_bytes()).hexdigest() for k,v in files.items()}
    def verify():
        if any(hashlib.sha256(v.read_bytes()).hexdigest()!=hashes[k] for k,v in files.items()):
            raise RuntimeError('frozen input changed')
    result={'status':'starting','sha256':hashes,'seed_list':seeds,'positions':positions,
            'modes':modes,'episode_ticks':ticks,'worlds':[]}
    atomic(output,result)
    for seed in seeds:
        for pos in positions:
            for mode in modes:
                result.update(status='started_world',current=[seed,pos,mode])
                atomic(output,result)
                try:
                    verify(); result['worlds'].append(run_world(seed,pos,mode,ticks)); verify()
                except BaseException as exc:
                    result.update(status='failed',error=type(exc).__name__)
                    atomic(output,result); raise
                result['status']='completed_world'; atomic(output,result)
                print(seed,pos,mode,'completed',flush=True)
    result.update(status='completed_all',current=None);atomic(output,result)
    return result


def main(argv=None):
    parser=argparse.ArgumentParser(description='Observable 50-tick prediction diagnostic')
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args(argv)
    run(args.output,list(range(9401,9405)),list(range(6)),['Nugget rush','Scarcity','Siege'],1500)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
