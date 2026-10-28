"""Skeptical tests for a bounded read-only proposal language."""
import copy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

LAB=Path(__file__).resolve().parents[1]/'CHITIN'/'lab'/'ooda_shadow'
sys.path.insert(0,str(LAB))
import dsl
import dsl_demo
import ledger


def snapshot():
    return {'seed':42,'episode':1,'tick':10,'knowledge_cutoff_tick':10,'actor_uid':8,
            'model_version':'fixture','runtime_sha256':{'imperial':'a'*64,'battle':'b'*64},
            'legal_actions':['MINE','RETREAT'],'energy':80,'health':70,'observed_node':None,
            'observation_scope':'one actor, one decision; not a complete world ledger'}


def base_program():
    return copy.deepcopy(dsl_demo.PROGRAM)


class DSLTests(unittest.TestCase):
    def test_sequence_branch_loop_are_executed_and_output_is_non_authoritative(self):
        program=base_program(); obs=snapshot()
        a=copy.deepcopy(program); b=copy.deepcopy(obs)
        first=dsl.evaluate(program,obs)
        self.assertEqual(first,dsl.evaluate(program,obs))
        self.assertEqual(program,a); self.assertEqual(obs,b)
        self.assertEqual(first['status'],'proposed')
        self.assertEqual(first['candidates'],['MINE'])
        self.assertTrue(all(first['executed'].values()))
        self.assertEqual(first['reason'],'no execution authority')
        self.assertEqual(first['goals'][0]['actor_uid'],8)
        self.assertEqual(first['goals'][0]['deadline_tick'],15)
        self.assertEqual(first['goals'][0]['observation_hash'],first['observation_hash'])
        self.assertIsNone(first['goals'][0]['probability'])

    def test_missing_fact_is_unknown_never_else_and_partial_output_is_withheld(self):
        p=base_program()
        p['steps'][0]={'op':'Read','field':'observed_node.amount','into':'energy'}
        p['steps'].insert(2,{'op':'Propose','action':'MINE'})
        result=dsl.evaluate(p,snapshot())
        self.assertEqual(result['status'],'unresolved')
        self.assertEqual(result['reason'],'unknown predicate')
        self.assertEqual(result['candidates'],[])
        self.assertEqual(result['goals'],[])

    def test_missing_actor_identity_and_future_cutoff_are_rejected(self):
        for mutation in ({'actor_uid':None},{'knowledge_cutoff_tick':11},{'runtime_sha256':None}):
            obs=snapshot(); obs.update(mutation)
            with self.subTest(mutation=mutation), self.assertRaises(dsl.DSLReject):
                dsl.evaluate(base_program(),obs)
        obs=snapshot(); del obs['actor_uid']
        with self.assertRaises(dsl.DSLReject): dsl.evaluate(base_program(),obs)

    def test_nested_future_and_malformed_metadata_are_rejected(self):
        for mutation in ({'model_version':{'future_tick':11}},
                         {'runtime_sha256':{'imperial':'a'*64,'battle':'b'*64,'future':'c'*64}},
                         {'observed_node':{'x':1,'y':2,'amount':3,'future':11}},
                         {'energy':{'future':11}}, {'health':float('nan')}):
            obs=snapshot();obs.update(mutation)
            with self.subTest(mutation=mutation), self.assertRaises(dsl.DSLReject):
                dsl.evaluate(base_program(),obs)

    def test_unsupported_operation_in_unselected_branch_is_still_rejected(self):
        p=base_program()
        p['steps'][2]['else']={'op':'Python','code':'print(1)'}
        with self.assertRaises(dsl.DSLReject):dsl.evaluate(p,snapshot())

    def test_illegal_action_cannot_be_proposed(self):
        p=base_program()
        p['steps'][2]['then']['then']={'op':'Propose','action':'BUILD'}
        with self.assertRaises(dsl.DSLReject):dsl.evaluate(p,snapshot())

    def test_iteration_cap_and_shared_global_budget(self):
        p=base_program();p['steps'][1]['count']=9
        with self.assertRaises(dsl.DSLReject):dsl.evaluate(p,snapshot())
        p=base_program()
        nested={'op':'Read','field':'tick','into':'now'}
        for _ in range(3):nested={'op':'Repeat','count':8,'body':nested}
        p['steps'][1]=nested
        with self.assertRaisesRegex(dsl.DSLReject,'global execution budget'):
            dsl.evaluate(p,snapshot())

    def test_unbounded_or_missing_goal_is_rejected(self):
        for change in ({'horizon':0},{'horizon':101},{'horizon':True},{'metric':'unknown'}):
            p=base_program();p['steps'][-1].update(change)
            with self.subTest(change=change), self.assertRaises(dsl.DSLReject):dsl.evaluate(p,snapshot())
        p=base_program();del p['steps'][-1]['horizon']
        with self.assertRaises(dsl.DSLReject):dsl.evaluate(p,snapshot())

    def test_structure_cannot_be_missing_or_only_unexecuted(self):
        p=base_program();p['steps'].pop(1)
        with self.assertRaises(dsl.DSLReject):dsl.evaluate(p,snapshot())
        p=base_program();p['steps'][1]['count']=0
        with self.assertRaises(dsl.DSLReject):dsl.evaluate(p,snapshot())

    def test_real_isolated_model_proposal_is_prior_to_actual_action(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'demo.jsonl'; q=Path(d)/'demo2.jsonl'
            first=dsl_demo.run(p,94240); second=dsl_demo.run(q,94240)
            self.assertEqual(first,second)
            self.assertEqual(p.read_bytes(),q.read_bytes())
            events=ledger.read_chain(p)
            self.assertEqual([x['kind'] for x in events],['dsl_observation','dsl_proposal','actual_selection','observed_outcome'])
            self.assertEqual(first['proposal']['observation_hash'],ledger.digest(events[0]['payload']))
            self.assertIn(first['actual_action'],events[0]['payload']['legal_actions'])
            self.assertEqual(events[1]['payload']['observation_hash'],events[0]['hash'])
            self.assertEqual(events[1]['payload']['result']['goals'][0]['knowledge_cutoff_tick'],events[0]['payload']['tick'])
            if first['actual_action'] not in first['proposal']['candidates']:
                self.assertEqual(first['outcome_status'],'excluded_unchosen')
                self.assertIsNone(first['goal_condition_met'])
            self.assertIsNone(first['proposal']['goals'][0]['probability'])
            self.assertEqual(dsl_demo.replay(p,expected_head=first['head']),first)

    def test_demo_tamper_or_existing_file_fails_closed(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'demo.jsonl';result=dsl_demo.run(p,94240)
            with self.assertRaises(FileExistsError):dsl_demo.run(p,94240)
            data=p.read_bytes();p.write_bytes(data.replace(b'"seed":94240',b'"seed":94241',1))
            with self.assertRaises(ledger.EvidenceError):dsl_demo.replay(p,expected_head=result['head'])

    def test_source_change_leaves_no_completed_outcome(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'changed.jsonl'
            original=dsl_demo.shadow.source_hash
            calls=[]
            def changing(path):
                calls.append(path)
                return '0'*64 if len(calls)>2 and path.name=='imperial.py' else original(path)
            with patch.object(dsl_demo.shadow,'source_hash',side_effect=changing):
                with self.assertRaisesRegex(ledger.EvidenceError,'runtime changed'):
                    dsl_demo.run(p,94240)
            self.assertEqual([x['kind'] for x in ledger.read_chain(p)],
                             ['dsl_observation','dsl_proposal','actual_selection'])
            with self.assertRaises(ledger.EvidenceError):dsl_demo.replay(p)

    def test_bool_actor_or_tick_is_not_a_valid_integer_identity(self):
        for key in ('uid','tick'):
            with self.subTest(key=key), tempfile.TemporaryDirectory() as d:
                p=Path(d)/'bad.jsonl'; out=ledger.Ledger(p)
                obs=snapshot();obs.update(tick=1,knowledge_cutoff_tick=1,actor_uid=1)
                ref=out.append('dsl_observation',obs)
                out.append('dsl_proposal',{'observation_hash':ref,'program':base_program(),
                                           'result':dsl.evaluate(base_program(),obs)})
                choice={'uid':1,'tick':1,'action':'MINE','decision_id':1};choice[key]=True
                out.append('actual_selection',choice)
                out.append('observed_outcome',{'tick':6,'actor_alive':True,'censored':False})
                with self.assertRaises(ledger.EvidenceError):dsl_demo.replay(p)

    def test_unchosen_candidate_is_excluded_even_when_actual_episode_is_censored(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'censored.jsonl';out=ledger.Ledger(p);obs=snapshot()
            ref=out.append('dsl_observation',obs)
            out.append('dsl_proposal',{'observation_hash':ref,'program':base_program(),
                                       'result':dsl.evaluate(base_program(),obs)})
            out.append('actual_selection',{'uid':8,'tick':10,'action':'RETREAT','decision_id':1})
            out.append('observed_outcome',{'tick':11,'actor_alive':None,'censored':True})
            result=dsl_demo.replay(p)
            self.assertEqual(result['outcome_status'],'excluded_unchosen')
            self.assertIsNone(result['goal_condition_met'])

    def test_demo_never_silently_drops_additional_goals(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'multiple.jsonl';out=ledger.Ledger(p);obs=snapshot();program=base_program()
            program['steps'].append({'op':'Goal','metric':'actor_alive','operator':'status_equals','value':True,'horizon':6})
            ref=out.append('dsl_observation',obs)
            out.append('dsl_proposal',{'observation_hash':ref,'program':program,'result':dsl.evaluate(program,obs)})
            out.append('actual_selection',{'uid':8,'tick':10,'action':'MINE','decision_id':1})
            out.append('observed_outcome',{'tick':15,'actor_alive':True,'censored':False})
            with self.assertRaises(ledger.EvidenceError):dsl_demo.replay(p)


if __name__=='__main__':
    unittest.main()
