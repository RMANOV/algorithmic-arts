"""Registered first-epoch paired exploratory trial; no production changes."""
import ctypes
import hashlib
import importlib.util
import json
import statistics
import sys
import time
from pathlib import Path

ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x00004000)
SRC = Path(r'C:\Users\rmanov\algorithmic-arts\CHITIN\battle_evolution.py')
OUT = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('chitin_lab', SRC)
m = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = m
spec.loader.exec_module(m)
digest = hashlib.sha256(SRC.read_bytes()).hexdigest()
assert digest.startswith('a8f7f74ab9ca00d24369c985281b5340d2df461d14c')

original_choose = m.BattleWorld._choose
original_die = m.BattleWorld._die
original_target = m.predictive_target
original_lookahead = m.BattleWorld._lookahead

def target(world, a, sensed, action, default):
    return default

def scoring(world, a, sensed, utility):
    scores = list(utility)
    world._lab_gate = False
    if (world._lab_arm == 'B' and a.trophic == 'forager' and
            a.uid in world._lab_previous and 1 in world.eligible_indices(a, sensed)):
        rate = max(-.2, min(0., world._lab_previous[a.uid]))
        reserve = (a.energy - 12.) * .45 + 110. * rate
        if reserve < 15.:
            scores[1] = -1000.
            world._lab_gate = True
    return scores, 'laboratory birth reserve gate' if world._lab_gate else 'laboratory utility baseline'

def close(world, a, event):
    pending = world._lab_pending.pop(a.uid, None)
    if pending is not None:
        pending.update(event=event, end_tick=world.tick,
                       energy_delta=round(a.energy - pending['energy'], 5),
                       health_delta=round(a.health - pending['health'], 5))
        world._lab_events.append(pending)
        if event == 'next_decision' and world.tick > pending['tick']:
            world._lab_previous[a.uid] = pending['energy_delta'] / (world.tick - pending['tick'])

def choose(world, a, sensed):
    if world.factions[a.faction].method != 'Lookahead':
        return original_choose(world, a, sensed)
    close(world, a, 'next_decision')
    eligible = world.eligible_indices(a, sensed)
    utility = world._utility(a, sensed)
    best = max(utility[i] for i in eligible)
    tops = [m.ACTIONS[i] for i in eligible if abs(utility[i]-best) <= 1e-10]
    world._lab_gate = False
    original_choose(world, a, sensed)
    world._lab_pending[a.uid] = dict(tick=world.tick, uid=a.uid, action=a.action,
        baseline_tops=tops, gate=world._lab_gate, changed=(a.action not in tops),
        energy=a.energy, health=a.health)

def die(world, a):
    close(world, a, 'death')
    return original_die(world, a)

m.predictive_target = target
m.BattleWorld._lookahead = scoring
m.BattleWorld._choose = choose
m.BattleWorld._die = die

def trial(seed, arm):
    start_wall, start_cpu = time.perf_counter(), time.process_time()
    w = m.BattleWorld(seed=seed, max_agents=60, episode_ticks=1500, learning=True)
    w._lab_arm = arm
    w._lab_pending = {}
    w._lab_events = []
    w._lab_previous = {}
    initial_episode = w.episode
    initial_id = next(f.id for f in w.factions if f.method == 'Lookahead')
    while w.episode == initial_episode and w.tick < 1501:
        w.step()
    if w.episode == initial_episode:
        raise RuntimeError('first epoch did not close')
    # Last epoch was captured before reset; do not use new epoch faction state.
    snap = w.episodes[-1]
    # The reset may have removed agents. Mark all pending censored, never as deaths.
    for record in w._lab_pending.values():
        record['event'] = 'censored_epoch'
        w._lab_events.append(record)
    faction = next(f for f in snap['factions'] if f['id'] == initial_id)
    assert faction['method'] == 'Lookahead'
    return dict(seed=seed, arm=arm, epoch_tick=snap['episode_tick'],
                faction=faction, population=snap['populations'][initial_id],
                events=w._lab_events, cpu_seconds=time.process_time()-start_cpu,
                wall_seconds=time.perf_counter()-start_wall,
                ledger_error=snap['ledger_error'])

results=[]
def save(status, seed, arm, error=None):
    partial = OUT / 'results.partial.json'
    partial.write_text(json.dumps({'runtime_sha256':digest, 'status':status,
                                  'current_seed':seed, 'current_arm':arm,
                                  'error':error, 'trials':results},indent=2),encoding='utf-8')
    partial.replace(OUT / 'results.json')

for seed in range(8101, 8109):
    for arm in ('A','B'):
        save('started', seed, arm)
        try:
            row=trial(seed,arm)
        except BaseException as exc:
            save('failed', seed, arm, type(exc).__name__)
            raise
        results.append(row)
        save('completed_trial', seed, arm)
        print(seed, arm, 'gates', sum(e['gate'] for e in row['events']), 'pop', row['population'], flush=True)

def avg(xs):
    return statistics.mean(xs) if xs else None

pairs=[]
for i in range(0,len(results),2):
    a,b=results[i:i+2]
    pairs.append(dict(seed=a['seed'], population_diff=b['population']-a['population'],
                      births_diff=b['faction']['births']-a['faction']['births'],
                      score_diff=b['faction']['score']-a['faction']['score']))
gated=[e for x in results if x['arm']=='B' for e in x['events'] if e['gate']]
summary=dict(runtime_sha256=digest, n_seeds=len(pairs), gated_decisions=len(gated),
             gated_actual_action_changed=sum(e['changed'] for e in gated),
             gated_deaths_before_next_decision=sum(e['event']=='death' for e in gated),
             gated_censored=sum(e['event']=='censored_epoch' for e in gated),
             mean_population_diff=avg([x['population_diff'] for x in pairs]),
             mean_births_diff=avg([x['births_diff'] for x in pairs]),
             mean_score_diff=avg([x['score_diff'] for x in pairs]),
             cpu_seconds_by_arm={arm:sum(x['cpu_seconds'] for x in results if x['arm']==arm) for arm in ('A','B')},
             pairs=pairs)
(OUT / 'summary.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
save('completed_all', None, None)
print(json.dumps(summary,indent=2),flush=True)
