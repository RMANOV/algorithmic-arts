"""Descriptive X/Y/R contract export from frozen raw data; no new experiment."""
from collections import Counter, defaultdict
import gzip
import json
import math
from pathlib import Path
import sys


def run(directory):
    root=Path(directory);counts=defaultdict(Counter);relations=defaultdict(Counter);seen=set();censored=Counter()
    with gzip.open(root/'X.jsonl.gz','wt') as xfile,gzip.open(root/'Y.jsonl.gz','wt') as yfile,gzip.open(root/'raw.jsonl.gz','rt') as raw:
        for line in raw:
            trace=json.loads(line)
            if trace['type']!='coordination_trace':continue
            seed,scenario,group,arm=trace['key']
            for row in trace['intervals']:
                if row['decision_id'] is None:
                    censored['death_before_first_choice']+=1;continue
                obs=row['start_observation'];metadata=row['metadata']
                key=f"{seed}/{scenario}/{group}/{arm}/{row['uid']}/{row['start_tick']}"
                assert key not in seen;seen.add(key)
                assert obs['tick']==row['start_tick']
                assert metadata['baseline_action']==row['action']
                change=math.dist(row['target'],metadata['baseline_target'])>1e-8
                counts[arm]['decisions']+=1;counts[arm]['actual_steering_changes']+=change
                counts[arm]['legacy_changed_true']+=bool(metadata['changed'])
                close=min((math.hypot(a['x']-obs['x'],a['y']-obs['y']) for a in obs['allies']),default=None)
                features={'local_enemies_seen':len(obs['enemies']),'local_allies_seen':len(obs['allies']),
                    'nearest_seen_ally':close,'crowded':close is not None and close<1.8,
                    'mountain_nearby':any(h['kind']=='mountain' and math.hypot(obs['x']-h['x'],obs['y']-h['y'])<h['radius']+4 for h in obs['hazards'])}
                x={'decision_id':key,'decision_time':obs['tick'],'available_at':obs['tick'],'time_unit':'simulation_tick',
                   'scope':[scenario,group,arm],'features':features,'candidate_set':{'baseline':metadata['baseline_target'],'selected':row['target']},
                   'chosen_action':row['action'],'chosen_target':row['target'],'action_constraints':obs['legal_actions'],
                   'known_action_propensity':None,'objective_version':'CHITIN-association-20261110-v1-evaluation',
                   'intervention_id':arm,'evidence_status':'observed_simulation','unknown_fields':['off_policy_value','information_optimum']}
                y={'decision_id':key,'evaluation_time':row['end_tick'],'outcome_status':row['outcome'],'arrived':row['arrived'],
                   'energy_delta':row['energy_delta'],'health_delta':row['health_delta'],'mined':row['mined'],'births':row['births'],
                   'feedback_missing_reason':None if row['outcome'] in ('observed','death') else row['outcome']}
                xfile.write(json.dumps(x,separators=(',',':'))+'\n');yfile.write(json.dumps(y,separators=(',',':'))+'\n')
                relation_key=(arm,scenario,bool(obs['enemies']))
                relations[relation_key]['all_intervals']+=1
                if row['outcome'] in ('observed','death'):
                    relations[relation_key]['observed_support']+=1
                    relations[relation_key]['arrived']+=row['arrived']
                    relations[relation_key]['exposure_ticks']+=row['end_tick']-row['start_tick']+1
                else:relations[relation_key]['censored']+=1
    result={'status':'PASS','decision_rows':len(seen),'mechanism_counts':dict(counts),'censored':dict(censored),
            'legacy_metadata_note':'metadata.changed belongs to unmodified old ContextPolicy; actual target versus baseline target is authoritative for new steering.',
            'analysis_status':'Descriptive contract export, not a new selected hypothesis or causal relationship estimate'}
    (root/'mechanism-audit.json').write_text(json.dumps(result,indent=2)+'\n')
    matrix=[]
    for (arm,scenario,enemy),v in sorted(relations.items()):
        matrix.append({'relation_type':'local_enemy_observed_precedes_action_interval_arrival','context':{'arm':arm,'scenario':scenario,'enemy_seen':enemy},
                       'temporal_lag':'variable observed action interval','units':'simulation ticks','support':dict(v),
                       'observed_arrival_frequency':v['arrived']/v['observed_support'] if v['observed_support'] else None,
                       'causal_status':'not_identified; policy-selected dependent intervals','uncertainty':'not_estimated; no IID interval inference',
                       'provenance':'raw.jsonl.gz interval observation and settlement; fixed descriptive export'})
    (root/'R.json').write_text(json.dumps(matrix,indent=2)+'\n');print(json.dumps(result))


if __name__=='__main__':run(sys.argv[1])
