"""Independent shadow evidence, chronology and replay tests."""
import sys
import tempfile
import unittest
from pathlib import Path

LAB = Path(__file__).resolve().parents[1] / 'CHITIN' / 'lab' / 'ooda_shadow'
sys.path.insert(0, str(LAB))
import ledger
import shadow


class ShadowTests(unittest.TestCase):
    def make(self, directory, *, cutoff=10, action='MINE', outcome=None, receipt=True):
        path = Path(directory) / 'evidence.jsonl'
        stream = ledger.Ledger(path)
        obs = {'seed':42,'episode':1,'tick':10,'knowledge_cutoff_tick':10,'actor_uid':8,
               'runtime_sha256':{'imperial':'a'*64,'battle':'b'*64},
               'legal_actions':['MINE','RETREAT'],'model_version':'fixture','energy':80,'health':70,
               'observed_node':None,'observation_scope':'one actor, one decision; not a complete world ledger'}
        source = stream.append('observation',obs)
        for candidate in ('MINE','RETREAT',shadow.WAIT):
            stream.append('forecast',{'observation_hash':source,'action':candidate,
                'cutoff_tick':cutoff,'created_tick':10,'resolve_tick':15,'probability':None,
                'kind':'non_executable_wait_reference' if candidate == shadow.WAIT else 'unmodeled_schema_fixture',
                'rule':{'metric':'actor_alive','operator':'status_equals','value':True}})
        choice = {'actor_uid':8,'tick':10,'action':action,'decision_id':123,'source':'actual_model_selection'}
        stream.append('selection',choice)
        if outcome is not None:
            observed = dict({'actor_uid':8,'action':action,'source':'isolated_model_observation'},**outcome)
            ref = stream.append('outcome',observed)
            if receipt:
                witness = ledger.digest({'observation':obs,'selection':choice,'outcome':observed})
                stream.append('verification',{'outcome_hash':ref,
                     'method':'independent_deterministic_rerun','matches':True,
                     'primary_witness':witness,'rerun_witness':witness})
        return path

    def test_real_isolated_world_and_reproducible_evidence(self):
        with tempfile.TemporaryDirectory() as d:
            p, q = Path(d)/'a.jsonl', Path(d)/'b.jsonl'
            a, b = shadow.run(p,94240), shadow.run(q,94240)
            self.assertEqual(p.read_bytes(),q.read_bytes())
            self.assertEqual(a,b)
            self.assertIn(a['resolution'][a['selected']], ('verified_true','verified_false','censored'))
            self.assertEqual(a['resolution'][shadow.WAIT], 'excluded_unchosen')
            self.assertIsNone(a['probability_score'])
            self.assertEqual(shadow.replay(p,expected_head=a['head']),a)
            with self.assertRaises(FileExistsError):
                shadow.run(p,94240)

    def test_missing_source_is_unresolved_not_false(self):
        with tempfile.TemporaryDirectory() as d:
            p = self.make(d,outcome={'tick':15,'available':False,'coverage_complete':False,
                                    'censored':False,'actor_alive':None})
            result=shadow.replay(p)
            self.assertEqual(result['resolution']['MINE'],'unresolved')
            self.assertEqual(result['resolution']['RETREAT'],'excluded_unchosen')
            self.assertEqual(result['resolution'][shadow.WAIT],'excluded_unchosen')

    def test_early_unavailable_or_late_observation_is_not_horizon_outcome(self):
        with tempfile.TemporaryDirectory() as d:
            p=self.make(d,outcome={'tick':12,'available':False,'coverage_complete':False,
                                   'censored':False,'actor_alive':None})
            self.assertEqual(shadow.replay(p)['resolution']['MINE'],'unresolved')
        with tempfile.TemporaryDirectory() as d:
            p=self.make(d,outcome={'tick':16,'available':True,'coverage_complete':True,
                                   'censored':False,'actor_alive':False})
            self.assertEqual(shadow.replay(p)['resolution']['MINE'],'unresolved')

    def test_wait_is_non_executable_reference_and_malformed_legal_set_fails_closed(self):
        with tempfile.TemporaryDirectory() as d:
            p=self.make(d)
            forecasts=[e['payload'] for e in ledger.read_chain(p) if e['kind']=='forecast']
            wait=next(e for e in forecasts if e['action']==shadow.WAIT)
            self.assertEqual(wait['kind'],'non_executable_wait_reference')
            self.assertTrue(all(e['probability'] is None for e in forecasts))
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'bad.jsonl'; out=ledger.Ledger(p)
            out.append('observation',{'seed':42,'episode':1,'tick':10,'knowledge_cutoff_tick':10,
                'actor_uid':8,'runtime_sha256':{'imperial':'a'*64,'battle':'b'*64},'legal_actions':[{}]})
            with self.assertRaises(ledger.EvidenceError): shadow.replay(p)

    def test_early_end_is_censored_and_not_false(self):
        with tempfile.TemporaryDirectory() as d:
            p=self.make(d,outcome={'tick':13,'available':False,'coverage_complete':False,
                                   'censored':True,'actor_alive':None})
            self.assertEqual(shadow.replay(p)['resolution']['MINE'],'censored')

    def test_independent_replay_required_and_mismatch_invalidates(self):
        with tempfile.TemporaryDirectory() as d:
            o={'tick':15,'available':True,'coverage_complete':True,'censored':False,'actor_alive':True}
            p=self.make(d,outcome=o,receipt=False)
            self.assertEqual(shadow.replay(p)['resolution']['MINE'],'unverified')
            stream = object.__new__(ledger.Ledger)
            stream.path = p
            events=ledger.read_chain(p)
            ref=events[-1]['hash']
            witness=ledger.digest({'observation':events[0]['payload'],
                'selection':next(e['payload'] for e in events if e['kind']=='selection'),
                'outcome':events[-1]['payload']})
            stream.append('verification',{'outcome_hash':ref,'method':'independent_deterministic_rerun',
                                          'matches':False,'primary_witness':witness,'rerun_witness':'0'*64})
            self.assertEqual(shadow.replay(p)['resolution']['MINE'],'invalidated')

    def test_unselected_counterfactual_never_scored(self):
        with tempfile.TemporaryDirectory() as d:
            p=self.make(d,outcome={'tick':15,'available':True,'coverage_complete':True,
                                   'censored':False,'actor_alive':False})
            r=shadow.replay(p)
            self.assertEqual(r['resolution']['MINE'],'verified_false')
            self.assertEqual(r['resolution']['RETREAT'],'excluded_unchosen')
            self.assertEqual(r['resolution'][shadow.WAIT],'excluded_unchosen')

    def test_future_cutoff_and_illegal_selection_are_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p=self.make(d,cutoff=11)
            with self.assertRaises(ledger.EvidenceError): shadow.replay(p)
        with tempfile.TemporaryDirectory() as d:
            p=self.make(d,action='BUILD')
            with self.assertRaises(ledger.EvidenceError): shadow.replay(p)

    def test_future_field_is_rejected_and_incomplete_cohort_is_pending(self):
        obs={'seed':42,'episode':1,'tick':10,'knowledge_cutoff_tick':10,'actor_uid':8,
             'runtime_sha256':{'imperial':'a'*64,'battle':'b'*64},
             'legal_actions':['MINE','RETREAT'],'model_version':'fixture','energy':80,'health':70,
             'observed_node':None,'observation_scope':'one actor, one decision; not a complete world ledger'}
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'bad.jsonl'; out=ledger.Ledger(p)
            out.append('observation',dict(obs,future_tick_11='future'))
            with self.assertRaises(ledger.EvidenceError): shadow.replay(p)
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'partial.jsonl'; out=ledger.Ledger(p)
            source=out.append('observation',obs)
            out.append('forecast',{'observation_hash':source,'action':'MINE','cutoff_tick':10,
                'created_tick':10,'resolve_tick':15,'probability':None,'kind':'unmodeled_schema_fixture',
                'rule':{'metric':'actor_alive','operator':'status_equals','value':True}})
            result=shadow.replay(p)
            self.assertFalse(result['cohort_complete'])
            self.assertEqual(result['resolution']['MINE'],'pending_decision')
            self.assertIsNone(result['selected'])

    def test_nested_future_data_and_non_numeric_energy_are_rejected(self):
        obs={'seed':42,'episode':1,'tick':10,'knowledge_cutoff_tick':10,'actor_uid':8,
             'runtime_sha256':{'imperial':'a'*64,'battle':'b'*64},
             'legal_actions':['MINE'],'model_version':'fixture','energy':80,'health':70,
             'observed_node':None,'observation_scope':'one actor, one decision; not a complete world ledger'}
        for changed in ({'observed_node':{'x':1,'y':2,'amount':3,'future_tick_11':4}},
                        {'energy':{'future_tick_11':4}}, {'health':float('inf')}):
            with self.subTest(changed=changed), tempfile.TemporaryDirectory() as d:
                p=Path(d)/'bad.jsonl'; out=ledger.Ledger(p)
                if changed.get('health') == float('inf'):
                    with self.assertRaises(ledger.EvidenceError): out.append('observation',dict(obs,**changed))
                else:
                    out.append('observation',dict(obs,**changed))
                    with self.assertRaises(ledger.EvidenceError): shadow.replay(p)

    def test_tamper_and_truncated_tail_fail_closed(self):
        with tempfile.TemporaryDirectory() as d:
            p=self.make(d)
            before=p.read_bytes()
            p.write_bytes(before.replace(b'"seed":42',b'"seed":43',1))
            with self.assertRaises(ledger.EvidenceError): shadow.replay(p)
            p.write_bytes(before[:-1])
            with self.assertRaises(ledger.EvidenceError): shadow.replay(p)

    def test_trusted_head_detects_valid_rewritten_chain(self):
        with tempfile.TemporaryDirectory() as d:
            a=Path(d)/'a.jsonl'; b=Path(d)/'b.jsonl'
            first=shadow.run(a,94241)
            shadow.run(b,94242)
            a.write_bytes(b.read_bytes())
            with self.assertRaises(ledger.EvidenceError): shadow.replay(a,expected_head=first['head'])

    def test_bounds_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'a.jsonl'; out=ledger.Ledger(p)
            with self.assertRaises(ledger.EvidenceError): out.append('x',{'x':'x'*ledger.MAX_RECORD_BYTES})
            self.assertEqual(p.read_bytes(),b'')
            with self.assertRaises(FileExistsError): ledger.Ledger(p)
            p.write_bytes(b'x'*(ledger.MAX_BYTES+1))
            with self.assertRaises(ledger.EvidenceError): ledger.read_chain(p)


if __name__ == '__main__':
    unittest.main()
