import copy
import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'CHITIN'))
import unified
import unified_dsl


class UnifiedDSLTests(unittest.TestCase):
    def snapshot(self):
        world=unified.UnifiedWorld(seed=42,max_agents=60,strategy='optionality',instinct_faction=0)
        actor=next(a for a in world.agents if a.faction==1 and a.trophic=='forager')
        actor.energy=40
        sensed=world._sense(actor)
        return world._observation(actor,sensed,world.eligible_indices(actor,sensed))

    def test_iteration_really_changes_numeric_forecast_and_horizon(self):
        snapshot=self.snapshot()
        five=unified_dsl.evaluate(unified_dsl.PROGRAM,snapshot,.1)
        four_program=copy.deepcopy(unified_dsl.PROGRAM)
        four_program['steps'][3]['count']=4
        four_program['steps'][-1]['horizon']=4
        four=unified_dsl.evaluate(four_program,snapshot,.1)
        self.assertAlmostEqual(five['predicted_energy'],40.5)
        self.assertAlmostEqual(four['predicted_energy'],40.4)
        self.assertEqual(five['forecast_horizon'],5)
        self.assertEqual(four['forecast_horizon'],4)
        self.assertEqual(five['candidates'],['RETREAT'])

    def test_rate_changes_forecast_and_finite_clamp(self):
        snapshot=self.snapshot()
        self.assertGreater(unified_dsl.evaluate(unified_dsl.PROGRAM,snapshot,.2)['predicted_energy'],
                           unified_dsl.evaluate(unified_dsl.PROGRAM,snapshot,.1)['predicted_energy'])
        snapshot['energy']=99
        self.assertEqual(unified_dsl.evaluate(unified_dsl.PROGRAM,snapshot,2)['predicted_energy'],100)

    def test_prediction_changes_choice_at_same_current_energy_and_legal_actions(self):
        snapshot=self.snapshot();snapshot['energy']=44.5
        low=unified_dsl.evaluate(unified_dsl.PROGRAM,snapshot,.01)
        high=unified_dsl.evaluate(unified_dsl.PROGRAM,snapshot,.2)
        self.assertLess(low['predicted_energy'],45)
        self.assertGreater(high['predicted_energy'],45)
        self.assertEqual(low['candidates'],['RETREAT'])
        self.assertEqual(high['candidates'],['MINE'])

    def test_missing_or_nonpositive_rate_unresolved_no_partial_output(self):
        for rate in (None,0,-.1,math.nan,math.inf,True):
            result=unified_dsl.evaluate(unified_dsl.PROGRAM,self.snapshot(),rate)
            self.assertEqual(result['status'],'unresolved')
            self.assertEqual(result['candidates'],[])
            self.assertEqual(result['goals'],[])

    def test_missing_observed_energy_unresolved(self):
        snapshot=self.snapshot();snapshot.pop('energy')
        result=unified_dsl.evaluate(unified_dsl.PROGRAM,snapshot,.1)
        self.assertEqual(result['status'],'unresolved')
        self.assertEqual(result['candidates'],[])

    def test_mismatched_actual_updates_and_horizon_rejected(self):
        program=copy.deepcopy(unified_dsl.PROGRAM)
        program['steps'][3]['count']=4
        with self.assertRaises(unified.dsl.DSLReject):
            unified_dsl.evaluate(program,self.snapshot(),.1)

    def test_global_fuel_bounds_nested_iterations(self):
        with self.assertRaisesRegex(unified.dsl.DSLReject,'budget'):
            unified_dsl.evaluate(unified_dsl.PROGRAM,self.snapshot(),.1,fuel=4)
        program=copy.deepcopy(unified_dsl.PROGRAM)
        addition=program['steps'][3]['body']
        program['steps'][3]={'op':'Repeat','count':8,'body':{'op':'Repeat','count':8,
                                  'body':{'op':'Repeat','count':8,'body':addition}}}
        with self.assertRaises(unified.dsl.DSLReject):
            unified_dsl.evaluate(program,self.snapshot(),.1)

    def test_other_variable_cannot_fake_forecast_updates(self):
        program=copy.deepcopy(unified_dsl.PROGRAM)
        program['steps'][3]['body']['into']='energy'
        with self.assertRaises(unified.dsl.DSLReject):
            unified_dsl.evaluate(program,self.snapshot(),.1)

    def test_five_adds_in_one_loop_iteration_do_not_claim_five_ticks(self):
        program=copy.deepcopy(unified_dsl.PROGRAM)
        addition=program['steps'][3]['body']
        program['steps'][3]={'op':'Repeat','count':1,'body':{'op':'Seq','steps':[addition]*5}}
        with self.assertRaises(unified.dsl.DSLReject):
            unified_dsl.evaluate(program,self.snapshot(),.1)

    def test_forecast_cannot_be_reinitialized_after_loop(self):
        program=copy.deepcopy(unified_dsl.PROGRAM)
        program['steps'].insert(4,{'op':'Read','field':'energy','into':'projected'})
        with self.assertRaises(unified.dsl.DSLReject):
            unified_dsl.evaluate(program,self.snapshot(),.1)

    def test_unallowed_operators_and_hidden_future_fields_rejected(self):
        program=copy.deepcopy(unified_dsl.PROGRAM)
        program['steps'][3]['body']={'op':'Exec','cmd':'arbitrary'}
        with self.assertRaises(unified.dsl.DSLReject):
            unified_dsl.evaluate(program,self.snapshot(),.1)
        snapshot=self.snapshot();snapshot['observed_node']['future']=1
        with self.assertRaises(unified.dsl.DSLReject):
            unified_dsl.evaluate(unified_dsl.PROGRAM,snapshot,.1)

    def test_high_energy_selects_legal_mine_deterministically(self):
        snapshot=self.snapshot();snapshot['energy']=50
        one=unified_dsl.evaluate(unified_dsl.PROGRAM,snapshot,.1)
        two=unified_dsl.evaluate(unified_dsl.PROGRAM,snapshot,.1)
        self.assertEqual(one,two);self.assertEqual(one['candidates'],['MINE'])
        snapshot['legal_actions']=[a for a in snapshot['legal_actions'] if a!='MINE']
        with self.assertRaises(unified.dsl.DSLReject):
            unified_dsl.evaluate(unified_dsl.PROGRAM,snapshot,.1)


if __name__=='__main__':
    unittest.main()
