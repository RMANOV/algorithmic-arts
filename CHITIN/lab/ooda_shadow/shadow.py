"""Offline CHITIN observation/prediction/feedback fixture; no live authority."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path
from types import MethodType

HERE = Path(__file__).resolve().parent
CHITIN = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(CHITIN))
from ledger import EvidenceError, Ledger, read_chain, digest
import imperial

WAIT = '__WAIT_BASELINE__'
HORIZON = 5
MAX_TICKS = 50


def source_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _integer(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _number(value):
    return isinstance(value, (int,float)) and not isinstance(value,bool) and math.isfinite(value)


def replay(path, expected_head=None):
    """Rebuild derived judgments only; never executes an action or invokes a model."""
    events = read_chain(path)
    if not events:
        raise EvidenceError('empty evidence')
    if expected_head is not None and events[-1]['hash'] != expected_head:
        raise EvidenceError('trusted head mismatch')
    obs = None
    forecasts = {}
    selection = None
    outcome = None
    receipt = None
    for event in events:
        p, kind = event['payload'], event['kind']
        if not isinstance(p, dict):
            raise EvidenceError('invalid payload')
        if kind == 'observation':
            if obs is not None or forecasts or selection is not None:
                raise EvidenceError('duplicate or reordered observation')
            actions = p.get('legal_actions')
            hashes = p.get('runtime_sha256')
            allowed = {'seed','episode','tick','knowledge_cutoff_tick','actor_uid','model_version',
                       'runtime_sha256','legal_actions','energy','health','observed_node','observation_scope'}
            node = p.get('observed_node')
            node_ok = (node is None or (isinstance(node,dict) and set(node) == {'x','y','amount'}
                       and all(_number(node[x]) for x in ('x','y','amount')) and node['amount'] >= 0))
            if (set(p) != allowed or not isinstance(p.get('model_version'),str) or len(p['model_version']) > 128
                    or p.get('observation_scope') != 'one actor, one decision; not a complete world ledger'
                    or not _number(p.get('energy')) or not _number(p.get('health')) or not node_ok
                    or not _integer(p.get('tick')) or p['tick'] < 0 or p.get('knowledge_cutoff_tick') != p['tick']
                    or not _integer(p.get('knowledge_cutoff_tick')) or not _integer(p.get('episode')) or p['episode'] < 1
                    or not _integer(p.get('actor_uid')) or p['actor_uid'] < 1
                    or not _integer(p.get('seed')) or not 0 <= p['seed'] < 2**32
                    or not isinstance(actions, list) or not actions
                    or len(actions) > 8 or any(not isinstance(x,str) or x not in imperial.ACTIONS for x in actions)
                    or len(set(actions)) != len(actions)
                    or not isinstance(hashes,dict) or set(hashes) != {'imperial','battle'}
                    or any(not isinstance(x,str) or len(x) != 64 or any(c not in '0123456789abcdef' for c in x)
                           for x in hashes.values())):
                raise EvidenceError('invalid observation or knowledge cutoff')
            obs = (event['hash'],p)
        elif kind == 'forecast':
            if obs is None or selection is not None:
                raise EvidenceError('forecast outside cohort')
            action = p.get('action')
            if (set(p) != {'observation_hash','action','cutoff_tick','created_tick','resolve_tick','probability','kind','rule'}
                    or not isinstance(action,str) or action in forecasts or action not in obs[1]['legal_actions']+[WAIT]
                    or p.get('observation_hash') != obs[0] or p.get('cutoff_tick') != obs[1]['tick']
                    or not _integer(p.get('cutoff_tick')) or not _integer(p.get('created_tick'))
                    or p.get('created_tick') != obs[1]['tick']
                    or not _integer(p.get('resolve_tick')) or p['resolve_tick'] != obs[1]['tick']+HORIZON
                    or p.get('rule') != {'metric':'actor_alive','operator':'status_equals','value':True}
                    or not isinstance(p.get('rule'),dict) or p['rule'].get('value') is not True
                    or p.get('kind') != ('non_executable_wait_reference' if action == WAIT else 'unmodeled_schema_fixture')
                    or p.get('probability') is not None):
                raise EvidenceError('invalid forecast or future knowledge')
            forecasts[action] = p
        elif kind == 'selection':
            if (set(p) != {'actor_uid','tick','action','decision_id','source'}
                    or obs is None or selection is not None or set(forecasts) != set(obs[1]['legal_actions']+[WAIT])
                    or p.get('action') not in obs[1]['legal_actions'] or p.get('tick') != obs[1]['tick']
                    or not _integer(p.get('tick')) or not _integer(p.get('actor_uid'))
                    or p.get('actor_uid') != obs[1]['actor_uid'] or not _integer(p.get('decision_id'))
                    or p['decision_id'] < 1 or p.get('source') != 'actual_model_selection'):
                raise EvidenceError('invalid selection or incomplete forecast cohort')
            selection = p
        elif kind == 'outcome':
            if (set(p) != {'actor_uid','tick','action','available','coverage_complete','censored','actor_alive','source'}
                    or selection is None or outcome is not None or p.get('action') != selection['action']
                    or not _integer(p.get('actor_uid')) or p.get('actor_uid') != selection['actor_uid'] or not _integer(p.get('tick'))
                    or p['tick'] < selection['tick'] or not isinstance(p.get('available'),bool)
                    or not isinstance(p.get('coverage_complete'),bool) or not isinstance(p.get('censored'),bool)
                    or p.get('source') != 'isolated_model_observation'):
                raise EvidenceError('invalid outcome')
            if p['available'] and not isinstance(p.get('actor_alive'),bool):
                raise EvidenceError('available outcome lacks boolean observation')
            if not p['available'] and p.get('actor_alive') is not None:
                raise EvidenceError('unavailable outcome cannot assert alive')
            outcome = (event['hash'],p)
        elif kind == 'verification':
            witness = digest({'observation':obs[1],'selection':selection,'outcome':outcome[1]}) if outcome else None
            repeated = p.get('rerun_witness')
            if (set(p) != {'outcome_hash','method','matches','primary_witness','rerun_witness'}
                    or outcome is None or receipt is not None or p.get('outcome_hash') != outcome[0]
                    or p.get('method') != 'independent_deterministic_rerun'
                    or p.get('primary_witness') != witness or not isinstance(repeated,str)
                    or len(repeated) != 64 or any(c not in '0123456789abcdef' for c in repeated)
                    or not isinstance(p.get('matches'),bool) or p['matches'] != (repeated == witness)):
                raise EvidenceError('invalid verification receipt')
            receipt = p
        else:
            raise EvidenceError('unknown event type')
    if obs is None:
        raise EvidenceError('missing observation')
    status = {action:('excluded_unchosen' if selection is not None else 'pending_decision') for action in forecasts}
    if selection is not None:
        result = 'unresolved'
        if outcome is not None:
            o = outcome[1]
            if o['censored']:
                result = 'censored'
            elif (not o['available'] or not o['coverage_complete']
                  or o['tick'] != forecasts[selection['action']]['resolve_tick']):
                result = 'unresolved'
            elif receipt is None:
                result = 'unverified'
            elif not receipt['matches']:
                result = 'invalidated'
            else:
                result = 'verified_true' if o['actor_alive'] else 'verified_false'
        status[selection['action']] = result
    return {'head':events[-1]['hash'], 'records':len(events),
            'selected':selection['action'] if selection else None, 'resolution':status,
            'cohort_complete':set(forecasts) == set(obs[1]['legal_actions']+[WAIT]),
            'probability_score':None, 'integrity':('matches_caller_supplied_head' if expected_head else 'self_consistent_unanchored'),
            'verification':'receipt of rerun only; no external source or actor verification'}


def _observation(world, agent, sensed, hashes):
    legal = [imperial.ACTIONS[i] for i in world.eligible_indices(agent,sensed)]
    node = sensed.get('food')
    return {'seed':world.seed, 'episode':world.episode, 'tick':world.tick,
            'knowledge_cutoff_tick':world.tick, 'actor_uid':agent.uid,
            'model_version':imperial.MODEL_VERSION, 'runtime_sha256':hashes,
            'legal_actions':legal, 'energy':agent.energy, 'health':agent.health,
            'observed_node':({'x':node.x,'y':node.y,'amount':node.amount} if node else None),
            'observation_scope':'one actor, one decision; not a complete world ledger'}


def _capture(seed, ledger=None):
    """A new in-process world only; never connects to the open GUI instance."""
    hashes = {'imperial':source_hash(CHITIN/'imperial.py'),
              'battle':source_hash(CHITIN/'battle_evolution.py')}
    world = imperial.ImperialWorld(seed=seed,max_agents=60,strategy='imperial')
    old_choose = world._choose
    captured = {}

    def observe_choose(self, agent, sensed):
        if captured:
            return old_choose(agent,sensed)
        obs = _observation(self,agent,sensed,hashes)
        captured['observation'] = obs
        if ledger is not None:
            obs_hash = ledger.append('observation',obs)
            for action in obs['legal_actions']+[WAIT]:
                ledger.append('forecast',{'observation_hash':obs_hash,'action':action,
                    'cutoff_tick':obs['tick'],'created_tick':obs['tick'],
                    'resolve_tick':obs['tick']+HORIZON,'probability':None,
                    'kind':'non_executable_wait_reference' if action == WAIT else 'unmodeled_schema_fixture',
                    'rule':{'metric':'actor_alive','operator':'status_equals','value':True}})
        old_choose(agent,sensed)
        chosen = {'actor_uid':agent.uid,'tick':self.tick,'action':agent.action,
                  'decision_id':agent.decision_id,'source':'actual_model_selection'}
        captured['selection'] = chosen
        if ledger is not None:
            ledger.append('selection',chosen)

    world._choose = MethodType(observe_choose,world)
    while world.tick < MAX_TICKS and not world._imperial_done:
        world.step()
        if captured and world.tick >= captured['observation']['tick']+HORIZON:
            break
    if not captured or 'selection' not in captured:
        raise EvidenceError('no decision observed within bounded run')
    uid = captured['observation']['actor_uid']
    complete = world.tick >= captured['observation']['tick']+HORIZON
    captured['outcome'] = {'actor_uid':uid,'tick':world.tick,
        'action':captured['selection']['action'], 'available':complete,
        'coverage_complete':complete,'censored':not complete,
        'actor_alive':(uid in world._alive) if complete else None,
        'source':'isolated_model_observation'}
    if hashes != {'imperial':source_hash(CHITIN/'imperial.py'),
                  'battle':source_hash(CHITIN/'battle_evolution.py')}:
        raise EvidenceError('runtime changed during run')
    return captured


def run(path, seed=42):
    if not _integer(seed) or not 0 <= seed < 2**32:
        raise EvidenceError('invalid seed')
    evidence = Ledger(path)
    first = _capture(seed,evidence)
    outcome_hash = evidence.append('outcome',first['outcome'])
    # A fresh world replays the identical initial conditions without touching the
    # live GUI. This validates determinism, not independent external truth.
    second = _capture(seed)
    first_hash, second_hash = digest(first), digest(second)
    head=evidence.append('verification',{'outcome_hash':outcome_hash,
                    'method':'independent_deterministic_rerun','matches':first_hash == second_hash,
                    'primary_witness':first_hash,'rerun_witness':second_hash})
    return replay(path,expected_head=head)


def main(argv=None):
    parser=argparse.ArgumentParser(description='Isolated CHITIN OODA shadow evidence fixture')
    parser.add_argument('--out',required=True,help='NEW local JSONL file; no overwrite')
    parser.add_argument('--seed',type=int,default=42)
    args=parser.parse_args(argv)
    print(json.dumps(run(args.out,args.seed),indent=2))


if __name__ == '__main__':
    main()
