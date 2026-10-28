"""Preregistered descriptive same-physics tournament; does not run on import."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import sys
import time

DIR=Path(__file__).resolve().parent
CHITIN=DIR.parents[1]
sys.path.insert(0,str(CHITIN))
import imperial

SEEDS=(9501,9502)
POSITIONS=tuple(range(6))
HORIZON=2500


def swap_method(world,position,method):
    chosen=world.factions[position]
    old=next(f for f in world.factions if f.method==method)
    if chosen is not old:
        chosen.method,old.method=old.method,chosen.method
        chosen.policy,old.policy=old.policy,chosen.policy


def run_world(study,seed,position,arm):
    wall,cpu=time.perf_counter(),time.process_time()
    if study=='guard':
        world=imperial.ImperialWorld(seed=seed,max_agents=60,protect_last_reproducer=(arm=='on'))
        swap_method(world,position,'Lookahead')
    else:
        world=imperial.ImperialWorld(seed=seed,max_agents=60,instinct_faction=(position if arm=='instinct' else None))
        if arm=='planner':
            swap_method(world,position,'Reflex')
    start_methods=[f.method for f in world.factions]
    extinct_at={};milestones={};max_metal_error=0.;max_food_error=0.
    while world.tick<HORIZON and not world._imperial_done:
        world.step()
        max_metal_error=max(max_metal_error,abs(world.metal_total()-world.metal_initial))
        max_food_error=max(max_food_error,abs(world.food_audit.get('residual',0)))
        alive={a.faction for a in world.agents}
        for faction in range(6):
            if faction not in alive and faction not in extinct_at:extinct_at[faction]=world.tick
        if world.tick in (1000,2000,2500):
            milestones[str(world.tick)]={'populations':[sum(a.faction==i for a in world.agents) for i in range(6)],
                'births':[f.births for f in world.factions], 'deaths':[f.losses for f in world.factions],
                'starvation_ticks_global':world.stats.get('starvation_ticks',0),
                'starvation_deaths_global':world.stats.get('starvation_deaths',0),
                'free_food':world.nutrient, 'stored_food':sum(b.food_stock for b in world.bases),
                'metal_total':world.metal_total(), 'territory':world.territory()}
    stats=world.stats
    births=[f.births for f in world.factions]
    births_at_1000=milestones.get('1000',{}).get('births')
    after_1000=[births[i]-births_at_1000[i] for i in range(6)] if births_at_1000 else None
    return {'study':study,'seed':seed,'position':position,'arm':arm,'start_methods':start_methods,
       'tick':world.tick,'extinction_tick':world.tick if world._imperial_done else None,
       'horizon_censored':not world._imperial_done,'faction_extinct_at':extinct_at,
       'final_population':[sum(a.faction==i for a in world.agents) for i in range(6)],
       'births':births,'births_after_1000':after_1000,'milestones':milestones,
       'starvation_ticks':stats.get('starvation_ticks',0),'starvation_deaths':stats.get('starvation_deaths',0),
       'energy_spent':stats.get('energy_spent',0),'nutrient_consumed':stats.get('nutrient_consumed',0),
       'food_reserved':stats.get('imperial_food_reserved',0),'food_rationed':stats.get('imperial_food_rationed',0),
       'final_free_food':world.nutrient,'final_stored_food':sum(b.food_stock for b in world.bases),
       'final_metal_total':world.metal_total(),'metal_initial':world.metal_initial,
       'last_reproducer_guard_activations':stats.get('imperial_last_reproducer_guards',0),
       'bases_founded':stats.get('imperial_bases_founded',0),'bases_alive':len(world.bases),
       'metal_error_max':max_metal_error,'food_error_max':max_food_error,
       'territory':world.territory(),'cpu_seconds':time.process_time()-cpu,'wall_seconds':time.perf_counter()-wall}


def atomic(path,data):
    temp=path.with_suffix(path.suffix+'.tmp')
    temp.write_text(json.dumps(data,indent=2,allow_nan=False),encoding='utf-8')
    temp.replace(path)


def run(output):
    if output.exists():raise FileExistsError('choose unused evidence path')
    output.parent.mkdir(parents=True,exist_ok=True)
    files={'imperial':CHITIN/'imperial.py','runtime':CHITIN/'battle_evolution.py',
           'runner':Path(__file__).resolve(),'registration':DIR/'PREREGISTRATION.md'}
    hashes={k:hashlib.sha256(p.read_bytes()).hexdigest() for k,p in files.items()}
    def verify():
        if any(hashlib.sha256(path.read_bytes()).hexdigest()!=hashes[name] for name,path in files.items()):
            raise RuntimeError('frozen input changed')
    result={'status':'starting','sha256':hashes,'seed_list':SEEDS,'positions':POSITIONS,'horizon':HORIZON,'worlds':[]}
    atomic(output,result)
    for study,arms in (('guard',('off','on')),('instinct',('planner','instinct'))):
        for seed in SEEDS:
            for position in POSITIONS:
                for arm in arms:
                    result.update(status='started_world',current=[study,seed,position,arm]);atomic(output,result)
                    try:
                        verify(); result['worlds'].append(run_world(study,seed,position,arm)); verify()
                    except BaseException as exc:
                        result.update(status='failed',error=type(exc).__name__);atomic(output,result);raise
                    result['status']='completed_world';atomic(output,result)
                    print(study,seed,position,arm,'completed',flush=True)
    result.update(status='completed_all',current=None);atomic(output,result)
    return result


def main(argv=None):
    p=argparse.ArgumentParser(description='Descriptive CHITIN reflex and guard experiment')
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args(argv);run(a.output);return 0


if __name__=='__main__':
    raise SystemExit(main())
