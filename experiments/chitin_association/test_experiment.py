import importlib.util
import json
import math
from pathlib import Path
import random
import sys
import unittest

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('association_experiment',HERE/'experiment.py')
lab=importlib.util.module_from_spec(spec);sys.modules[spec.name]=lab;spec.loader.exec_module(lab)


class ExperimentInvariants(unittest.TestCase):
    def test_reference_source_hashes_match(self):
        provenance=json.loads((HERE/'reference_windows/SOURCE_PROVENANCE.json').read_text())
        for row in provenance['files']:
            self.assertEqual(lab.hashlib.sha256((HERE/'reference_windows'/row['file']).read_bytes()).hexdigest(),row['sha256'])

    def test_equal_initial_worlds_all_arms(self):
        worlds=[lab.coordinate_world(261110001,'corridor',3,a) for a in lab.COORD_ARMS]
        self.assertEqual(len({h for w,h in worlds}),1)

    def test_target_only_policy_preserves_native_action(self):
        world,_=lab.coordinate_world(261110001,'threat',3,'A0')
        o=world._sense(world.agents[0])
        decisions=[lab.Coordination(arm).select(o,(),random.Random(7)) for arm in lab.COORD_ARMS]
        self.assertEqual(len({d.action for d in decisions}),1)

    def test_coordination_ledgers_and_available_observations(self):
        records=[]
        row=lab.run_coordination(261110001,'open',3,'A2',20,records.append)
        self.assertLess(abs(row['metal_error']),1e-7)
        self.assertLess(abs(row['food_error']),1e-7)
        for decision in records[0]['decisions']:
            self.assertEqual(decision['tick'],decision['observed_at'])
            self.assertIsNone(decision['counterfactual_outcome'])
            self.assertIsNone(decision['known_action_propensity'])

    def test_deadlock_witness_fixed_target(self):
        records=[]
        row=lab.run_pair(261110001,'head_on','D0',240,records.append)
        self.assertFalse(row['success_both'])
        self.assertGreater(sum(row['spent_energy'].values()),1.)
        for r in records[0]['rows']:
            self.assertEqual(r['goal'],r['proposed_target'])

    def test_pair_energy_recount(self):
        records=[]
        row=lab.run_pair(261110002,'head_on','D1',120,records.append)
        by_actor={1:0.,2:0.}
        for r in records[0]['rows']:
            by_actor[r['uid']]+=r['before'][2]-r['after'][2]
            self.assertGreaterEqual(r['before'][2]-r['after'][2],-1e-10)
        for uid,spent in by_actor.items():self.assertAlmostEqual(row['spent_energy'][uid],spent)

    def test_seed_domains_disjoint(self):
        values={lab.event_seed(1,2,d) for d in ['environment','hazard','encounter','turn_order']}
        self.assertEqual(len(values),4)

    def test_pair_repeatability_and_equal_inputs(self):
        a=lab.run_pair(261110002,'oblique','D1',30,lambda row:None)
        b=lab.run_pair(261110002,'oblique','D1',30,lambda row:None)
        for key in a:
            if key not in ('cpu_seconds','wall_seconds'):self.assertEqual(a[key],b[key])
        c=lab.run_pair(261110002,'oblique','D0',30,lambda row:None)
        self.assertEqual(a['initial_hash'],c['initial_hash'])


if __name__=='__main__':unittest.main()
