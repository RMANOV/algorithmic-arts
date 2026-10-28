"""One offline DSL proposal recorded before an isolated model decision."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from types import MethodType

import dsl
import ledger
import shadow

PROGRAM = {'op':'Seq','steps':[
    {'op':'Read','field':'energy','into':'energy'},
    {'op':'Repeat','count':2,'body':{'op':'Read','field':'tick','into':'now'}},
    {'op':'If','predicate':{'op':'ge','var':'energy','value':20},
     'then':{'op':'If','predicate':{'op':'is_legal','action':'MINE'},
             'then':{'op':'Propose','action':'MINE'},'else':{'op':'Propose','action':'RETREAT'}},
     'else':{'op':'Propose','action':'RETREAT'}},
    {'op':'Goal','metric':'actor_alive','operator':'status_equals','value':True,'horizon':5},
]}


def replay(path,expected_head=None):
    """Reconstruct the proposal and observed outcome; never execute a world."""
    events=ledger.read_chain(path)
    if len(events)!=4 or [x['kind'] for x in events] != ['dsl_observation','dsl_proposal','actual_selection','observed_outcome']:
        raise ledger.EvidenceError('missing or reordered demo evidence')
    if expected_head is not None and events[-1]['hash']!=expected_head:
        raise ledger.EvidenceError('caller-supplied head mismatch')
    obs, proposal, selected, outcome=[event['payload'] for event in events]
    if (not isinstance(proposal,dict) or set(proposal)!={'observation_hash','program','result'}
            or proposal['observation_hash']!=events[0]['hash']):
        raise ledger.EvidenceError('invalid proposal provenance')
    try:
        expected=dsl.evaluate(proposal['program'],obs)
    except dsl.DSLReject as exc:
        raise ledger.EvidenceError('invalid typed program') from exc
    if (expected != proposal['result'] or expected['status']!='proposed'
            or len(expected['goals'])!=1 or len(expected['candidates'])!=1):
        raise ledger.EvidenceError('proposal differs from deterministic replay')
    if (not isinstance(selected,dict) or set(selected)!={'uid','tick','action','decision_id'}
            or not isinstance(selected['uid'],int) or isinstance(selected['uid'],bool)
            or not isinstance(selected['tick'],int) or isinstance(selected['tick'],bool)
            or selected['uid']!=obs.get('actor_uid') or selected['tick']!=obs['tick']
            or selected['action'] not in obs['legal_actions']
            or not isinstance(selected['decision_id'],int) or isinstance(selected['decision_id'],bool)
            or selected['decision_id']<1):
        raise ledger.EvidenceError('invalid actual action')
    if (not isinstance(outcome,dict) or set(outcome)!={'tick','actor_alive','censored'}
            or not isinstance(outcome['tick'],int) or isinstance(outcome['tick'],bool)
            or outcome['tick']<selected['tick'] or not isinstance(outcome['censored'],bool)
            or (outcome['actor_alive'] is not None and not isinstance(outcome['actor_alive'],bool))
            or (outcome['censored'] and outcome['actor_alive'] is not None)):
        raise ledger.EvidenceError('invalid observation result')
    deadline=expected['goals'][0]['deadline_tick']
    if selected['action'] not in expected['candidates']:
        status='excluded_unchosen';met=None
    elif outcome['censored']:
        status='censored';met=None
    elif outcome['tick']!=deadline or outcome['actor_alive'] is None:
        status='unresolved';met=None
    else:
        status='observed_goal_condition';met=outcome['actor_alive'] is True
    return {'head':events[-1]['hash'],'dsl_version':dsl.VERSION,'proposal':expected,
            'actual_action':selected['action'],'actual_actor_alive':outcome['actor_alive'],
            'outcome_status':status,'goal_condition_met':met,
            'interpretation':'fixed goal condition, not a calibrated prediction or causal advantage'}


def run(path,seed=42):
    if not isinstance(seed,int) or isinstance(seed,bool) or not 0<=seed<2**32:
        raise dsl.DSLReject('invalid seed')
    output=ledger.Ledger(path)
    model=shadow.imperial
    hashes={'imperial':shadow.source_hash(shadow.CHITIN/'imperial.py'),
            'battle':shadow.source_hash(shadow.CHITIN/'battle_evolution.py')}
    world=model.ImperialWorld(seed=seed,max_agents=60,strategy='imperial')
    original=world._choose
    captured={}

    def observe(self,agent,sensed):
        if captured:return original(agent,sensed)
        snapshot=shadow._observation(self,agent,sensed,hashes)
        proposal=dsl.evaluate(PROGRAM,snapshot)
        if proposal['status']!='proposed':raise dsl.DSLReject('proposal unresolved')
        first=output.append('dsl_observation',snapshot)
        output.append('dsl_proposal',{'observation_hash':first,'program':PROGRAM,'result':proposal})
        captured.update(snapshot=snapshot,proposal=proposal)
        original(agent,sensed)
        captured['selection']={'uid':agent.uid,'tick':self.tick,'action':agent.action,'decision_id':agent.decision_id}
        output.append('actual_selection',captured['selection'])

    world._choose=MethodType(observe,world)
    while world.tick<shadow.MAX_TICKS and not world._imperial_done:
        world.step()
        if captured and world.tick>=captured['proposal']['goals'][0]['deadline_tick']:
            break
    if 'selection' not in captured:raise ledger.EvidenceError('no actual decision observed')
    complete=world.tick==captured['proposal']['goals'][0]['deadline_tick']
    if hashes != {'imperial':shadow.source_hash(shadow.CHITIN/'imperial.py'),
                  'battle':shadow.source_hash(shadow.CHITIN/'battle_evolution.py')}:
        raise ledger.EvidenceError('runtime changed during demo')
    output.append('observed_outcome',{'tick':world.tick,'actor_alive':(captured['selection']['uid'] in world._alive)
                  if complete else None,'censored':not complete})
    return replay(path)


def main(argv=None):
    parser=argparse.ArgumentParser(description='Offline typed DSL shadow demonstration')
    parser.add_argument('--out',required=True,help='new local JSONL file; never overwritten')
    parser.add_argument('--seed',type=int,default=42)
    args=parser.parse_args(argv)
    print(json.dumps(run(Path(args.out),args.seed),indent=2))


if __name__=='__main__':
    main()
