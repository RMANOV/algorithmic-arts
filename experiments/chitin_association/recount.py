"""Independent arithmetic recount of immutable raw logs; does not import runner."""
import argparse
from collections import defaultdict
import gzip
import hashlib
import json
import math
from pathlib import Path
import statistics


def near(a,b,tol=1e-8):
    if abs(a-b)>tol:raise AssertionError((a,b))


def ci(values):
    # Frozen evaluation N16; two-sided Student t critical with15df.
    if len(values)!=16:raise AssertionError('Expected exactly16 seed clusters')
    mean=statistics.fmean(values);half=2.131449545559323*statistics.stdev(values)/4
    return {'n':16,'mean':mean,'sd':statistics.stdev(values),'ci95':[mean-half,mean+half]}


def recount(directory):
    root=Path(directory);receipt=json.loads((root/'receipt.json').read_text());freeze=json.loads((root/'freeze.json').read_text())
    assert receipt['status']=='complete' and freeze['source']['clean']
    assert hashlib.sha256((root/'raw.jsonl.gz').read_bytes()).hexdigest()==receipt['raw_sha256']
    expected=json.loads((root/'outcomes.json').read_text());traces={};outcomes=[];checked=0
    with gzip.open(root/'raw.jsonl.gz','rt',encoding='utf-8') as fh:
        for line in fh:
            row=json.loads(line)
            if row['type']!='outcome':traces[tuple(row['key'])]=row;continue
            o=row['row'];outcomes.append(o)
            if o['experiment']=='deadlock':
                key=(o['seed'],o['geometry'],o['arm']);t=traces.pop(key);arrivals={};cost=defaultdict(float);last={};min_gap=100.;start={};at_tick={}
                for x in t['rows']:
                    uid=x['uid'];tick=x['tick'];goal=x['goal'];before=x['before'];after=x['after']
                    if uid in last:assert before==last[uid]
                    last[uid]=after;start.setdefault(uid,before)
                    cost[uid]+=before[2]-after[2];assert before[2]>=after[2]-1e-10
                    d0=math.dist(before[:2],goal);d1=math.dist(after[:2],goal);near(d0-d1,x['progress'])
                    if d1<=.4:arrivals.setdefault(str(uid),tick+1)
                    at_tick[uid]=after[:2]
                    # End-of-tick gap matches evaluator, independent from its counter.
                    if len(at_tick)==2:
                        min_gap=min(min_gap,math.dist(*at_tick.values()));at_tick={}
                    checked+=1
                assert arrivals==o['arrival'];assert (len(arrivals)==2)==o['success_both'];near(min_gap,o['min_gap'])
                for uid,v in cost.items():near(v,o['spent_energy'][str(uid)])
            else:
                key=(o['seed'],o['scenario'],o['group'],o['arm']);t=traces.pop(key)
                founders=set(o['initial_founders']);survivors=[a['uid'] for a in t['final_agents'] if a['faction']==0 and a['uid'] in founders]
                assert sorted(survivors)==sorted(o['surviving_founders']);near(len(survivors)/len(founders),o['survival'])
                metal=o['remaining_ore']+o['remaining_reserve']+o['base_metal']+sum(6+a['metal'] for a in t['final_agents'])
                near(metal,o['initial_metal']);assert abs(o['metal_error'])<1e-7 and abs(o['food_error'])<1e-7
                movement=defaultdict(float)
                for x in t['motion']:
                    before=x['before'];after=x['after'];target=x['target'];moved=math.dist(before[:2],after[:2]);progress=math.dist(before[:2],target)-math.dist(after[:2],target) if target else 0.
                    movement['distance']+=moved;movement['movement_energy']+=before[2]-after[2];movement['positive_progress']+=max(0.,progress)
                    movement['movement_ticks']+=1;movement['close_contact_ticks']+=x['close_contact']
                    movement['no_progress_ticks']+=bool(moved>.02 and progress<.02 and target and math.dist(before[:2],target)>1.35)
                    if x['nearest_ally'] is not None:movement['nearest_distance_sum']+=x['nearest_ally'];movement['nearest_distance_count']+=1
                    checked+=1
                for k,v in o['motion'].items():near(v,movement[k])
                ids=set()
                for x in t['decisions']:
                    assert x['tick']==x['observed_at'];assert x['known_action_propensity'] is None;assert x['counterfactual_outcome'] is None
                    key=(x['uid'],x['tick']);assert key not in ids;ids.add(key)
                assert len(t['decisions'])==o['decisions']
    assert not traces and outcomes==expected and len(outcomes)==receipt['rows']
    # Complete matrix and identical starts, independent of runner's loops.
    grouped=defaultdict(dict);by_seed=defaultdict(list);cells=defaultdict(list)
    experiment=outcomes[0]['experiment']
    for o in outcomes:
        cell=(o['scenario'],o['group']) if experiment=='coordination' else (o['geometry'],)
        key=(o['seed'],*cell);assert o['arm'] not in grouped[key];grouped[key][o['arm']]=o
        cells[(cell,o['arm'])].append(o)
    for key,arms in grouped.items():
        assert len({r['initial_hash'] for r in arms.values()})==1
        if experiment=='coordination':
            assert set(arms)=={'A0','A1','A2','A1_alignment'}
            by_seed[key[0]].append(arms['A2']['survival']-arms['A1']['survival'])
        else:
            assert set(arms)=={'D0','D1','D_no_separation'}
            if key[1]!='same_goal':by_seed[key[0]].append(int(arms['D1']['success_both'])-int(arms['D0']['success_both']))
    seeds=list(range(261110900,261110916));assert sorted(by_seed)==seeds
    assert all(len(by_seed[s])==(8 if experiment=='coordination' else 4) for s in seeds)
    primary=ci([statistics.fmean(by_seed[s]) for s in seeds])
    summaries=[]
    for (cell,arm),rows in sorted(cells.items()):
        metric='survival' if experiment=='coordination' else 'success_both'
        summary={'cell':list(cell),'arm':arm,'n':len(rows),metric:statistics.fmean(x[metric] for x in rows),
                 'cpu_seconds':statistics.fmean(x['cpu_seconds'] for x in rows)}
        if experiment=='coordination':
            for key in ['births','mined','population']:summary[key]=statistics.fmean(x[key] for x in rows)
            for key in ['movement_energy','no_progress_ticks','close_contact_ticks']:summary[key]=statistics.fmean(x['motion'].get(key,0.) for x in rows)
        else:
            summary.update(mean_energy=statistics.fmean(sum(x['spent_energy'].values()) for x in rows),
                min_gap=min(x['min_gap'] for x in rows), failures=[x['seed'] for x in rows if not x['success_both']],
                uid1_mean_final_distance=statistics.fmean(x['final_distance']['1'] for x in rows),
                uid2_mean_final_distance=statistics.fmean(x['final_distance']['2'] for x in rows))
        summaries.append(summary)
    result={'status':'PASS','experiment':experiment,'outcome_rows':len(outcomes),'movement_rows_recounted':checked,'primary':primary,
            'cell_summaries':summaries,'raw_sha256':receipt['raw_sha256'],'method':'Independent raw-log arithmetic; no simulator/runner import; clustered t interval at16 independent seeds',
            'limitations':'Synthetic fixed scenarios, not deployment or current Windows acceptance; no equivalence claim'}
    (root/'recount.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps({'status':'PASS','rows':len(outcomes),'movements':checked,'primary':primary}))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('directory');a=p.parse_args();recount(a.directory)
