import copy
from dataclasses import replace
import importlib.util
from pathlib import Path
import random
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'CHITIN'))
import local_world as local


class ContextFilterTests(unittest.TestCase):
    def setUp(self):
        module = ROOT / 'CHITIN' / 'context_filter.py'
        self.assertTrue(module.exists(), 'approved own-history filter is missing')
        import context_filter
        self.mod = context_filter

    def obs(self, **changes):
        obs = local.Observation(100, 7, 0, 20., 31., 60., 65., 0., 120,
            0., 'forager', 0., (local.SeenOre(24., 31., 10.),), (), (), (),
            ('MINE', 'RETREAT', 'GUARD'))
        return replace(obs, **changes)

    def feedback(self, serial, *, obs=None, action='MINE', target=(24., 31.),
                 gain=1., mined=1., outcome='observed', uid=7, duration=10):
        obs = obs or self.obs(tick=serial * 20, uid=uid)
        return self.mod.IntervalFeedback(uid, serial, obs.tick,
            obs.tick + duration - 1, action, obs, target, obs.energy + gain,
            obs.health, mined, 0, outcome, True, 0, (target[0], target[1]))

    def test_unknown_and_foreign_actions_are_not_zero_or_borrowed(self):
        p = self.mod.ContextPolicy()
        p.observe_interval(self.feedback(1))
        prediction = p.predict(self.obs(), 'RETREAT', (10., 31.))
        self.assertEqual(prediction['status'], 'unknown')
        self.assertIsNone(prediction['utility'])
        self.assertFalse(p.observe_interval(self.feedback(2, uid=8)))

    def test_completed_horizon_is_learned_and_censoring_is_not_training(self):
        p = self.mod.ContextPolicy()
        p.observe_interval(self.feedback(1, duration=8))
        p.observe_interval(self.feedback(2, duration=12))
        self.assertEqual(p.horizon_estimate(), 10.)
        self.assertFalse(p.observe_interval(self.feedback(3, outcome='cutoff_censored')))
        self.assertEqual(len(p.samples), 2)

    def test_build_uses_own_horizon_without_repeating_one_time_cost(self):
        p = self.mod.ContextPolicy()
        p.observe_interval(self.feedback(1,action='BUILD',duration=1,gain=-40.,mined=0.))
        p.observe_interval(self.feedback(2,action='BUILD',duration=1,gain=-40.,mined=0.))
        p.observe_interval(self.feedback(3,action='MINE',duration=10,gain=1.,mined=0.))
        p.observe_interval(self.feedback(4,action='MINE',duration=10,gain=1.,mined=0.))
        prediction = p.predict(self.obs(),'BUILD',(20.,31.))
        self.assertEqual(prediction['energy_delta'],-40.)
        self.assertEqual(prediction['horizon_estimate'],1.)
        self.assertEqual(p.horizon_estimate('MINE'),10.)

    def test_reference_is_literal_mean_of_completed_interval_totals(self):
        p = self.mod.ContextPolicy()
        p.observe_interval(self.feedback(1,duration=8,gain=2.,mined=0.))
        p.observe_interval(self.feedback(2,duration=12,gain=4.,mined=0.))
        prediction = p.predict(self.obs(),'MINE',(24.,31.),filtered=False)
        self.assertEqual(prediction['energy_delta'],3.)
        self.assertEqual(prediction['utility'],3.)

    def test_predicted_utility_averages_observed_losses_before_health_clipping(self):
        p = self.mod.ContextPolicy()
        for serial, change in [(1,.36),(2,-.36)]:
            obs = self.obs(tick=serial*20,health=50.)
            feedback = self.feedback(serial,obs=obs,gain=0.,mined=0.,duration=8)
            p.observe_interval(replace(feedback,end_health=obs.health+change))
        for filtered in (False,True):
            prediction = p.predict(self.obs(health=50.),'MINE',(24.,31.),filtered=filtered)
            self.assertEqual(prediction['health_delta'],0.)
            self.assertAlmostEqual(prediction['utility'],-.18)
        last = p.predict(self.obs(health=50.),'MINE',(24.,31.),filtered=False,last=True)
        self.assertAlmostEqual(last['utility'],-.36)

    def test_bounded_history_and_exact_once_feedback(self):
        p = self.mod.ContextPolicy()
        for serial in range(1, 80):
            self.assertTrue(p.observe_interval(self.feedback(serial)))
        self.assertEqual(len(p.samples), 64)
        self.assertFalse(p.observe_interval(self.feedback(79)))
        self.assertFalse(p.observe_interval(self.feedback(1)))

    def test_filter_shrinks_to_own_action_mean_and_exposes_weights(self):
        p = self.mod.ContextPolicy()
        for serial, (distance, gain) in enumerate([(4., 5.), (4., 5.),
                                                  (16., -4.), (16., -4.)], 1):
            obs = self.obs(tick=serial * 20, ore=(local.SeenOre(20.+distance,31.,10.),))
            p.observe_interval(self.feedback(serial, obs=obs,
                target=(20.+distance,31.), gain=gain, mined=0.))
        filtered = p.predict(self.obs(), 'MINE', (24.,31.))
        reference = p.predict(self.obs(), 'MINE', (24.,31.), filtered=False)
        self.assertGreater(filtered['utility'], reference['utility'])
        self.assertLess(filtered['utility'], 5.)
        self.assertAlmostEqual(sum(filtered['context_weights']), 1.)

    def test_one_matching_context_among_many_cannot_enable_selector(self):
        p = self.mod.ContextPolicy()
        p.observe_interval(self.feedback(1))
        for serial in range(2,65):
            distant = self.obs(tick=serial*20,energy=20.,health=20.,
                ore=(local.SeenOre(38.,31.,10.),),
                enemies=(local.SeenAgent(90,25.,31.,70.,0.,'hunter'),),
                hazards=(local.SeenHazard(30.,31.,5.,'flash',True),))
            p.observe_interval(self.feedback(serial,obs=distant,target=(38.,31.)))
        prediction = p.predict(self.obs(),'MINE',(24.,31.))
        self.assertEqual(prediction['count'],64)
        self.assertFalse(prediction['supported'])
        self.assertLess(prediction['effective_samples'],2.)
        self.assertEqual(prediction['status'],'own_mean_fallback')

    def test_pure_and_factorial_baseline_actions_and_rng_are_identical(self):
        for obs in [self.obs(), self.obs(ore=()), self.obs(energy=70.,
                legal_actions=('MINE','RETREAT','GUARD','BUILD'))]:
            a = self.mod.ContextPolicy(pure=True)
            b = self.mod.ContextPolicy(predictor_on=False, selector_on=False)
            ra, rb = random.Random(12), random.Random(12)
            da, db = a.select(obs, (), ra), b.select(obs, (), rb)
            self.assertEqual((da.action,da.target), (db.action,db.target))
            self.assertEqual(ra.getstate(),rb.getstate())
            self.assertEqual(da.forecast['filtered_predictions'], {})

    def test_forecast_does_not_consume_rng(self):
        p = self.mod.ContextPolicy()
        for serial in range(1, 5):
            p.observe_interval(self.feedback(serial))
        rng = random.Random(99)
        state = rng.getstate()
        p.select(self.obs(), (), rng)
        self.assertEqual(state, rng.getstate())

    def test_pure_control_skips_estimator_and_history_horizon(self):
        p = self.mod.ContextPolicy(pure=True)
        def unexpected(*args, **kwargs):
            self.fail('pure control called an estimator')
        p.predict = unexpected
        p.horizon_estimate = unexpected
        decision = p.select(self.obs(), (), random.Random(2))
        self.assertEqual(decision.action,'MINE')
        self.assertIsNone(decision.forecast['horizon_estimate'])

    def test_observed_context_changes_target_and_obeys_warmup(self):
        p = self.mod.ContextPolicy(enabled_after=500)
        # The nearest route repeatedly performed worse than the visible farther one.
        for serial in range(1, 13):
            distance = 4. if serial <= 6 else 10.
            obs = self.obs(tick=serial*20,
                ore=(local.SeenOre(20.+distance,31.,10.),))
            p.observe_interval(self.feedback(serial,obs=obs,target=(20.+distance,31.),
                gain=-8. if serial <= 6 else 8.,mined=0.))
        obs = self.obs(tick=501, ore=(local.SeenOre(24.,31.,10.),
                                    local.SeenOre(30.,31.,10.)))
        first = p.select(replace(obs,tick=500), (), random.Random(1))
        chosen = p.select(obs, (), random.Random(1))
        self.assertEqual(first.target, (24.,31.))
        self.assertEqual(chosen.target, (30.,31.))
        self.assertTrue(chosen.forecast['changed'])
        self.assertEqual(chosen.forecast['model_status'], 'observed')

    def test_observation_and_private_history_determine_decision(self):
        p = self.mod.ContextPolicy()
        for serial in range(1,5):
            p.observe_interval(self.feedback(serial))
        q = copy.deepcopy(p)
        a = p.select(self.obs(), (), random.Random(2))
        b = q.select(self.obs(), (), random.Random(2))
        self.assertEqual(a,b)
        self.assertNotIn('next_decision', repr(a.forecast))

    def test_native_interval_closes_at_previous_tick_before_new_hazards(self):
        world = self.mod.ContextWorld(seed=5101101,auto=False,learning=False)
        actor = next(a for a in world.agents if a.faction == 0)
        actor.next_decision = 0
        world.step()
        first = world.pending[actor.uid]
        actor.next_decision = world.tick+1
        world._last_snapshot[actor.uid]['energy'] = 55.
        actor.energy = 30.
        old_health = world._last_snapshot[actor.uid]['health']
        contact = world._hazard_contact
        def pre_choice_hazard(a):
            contact(a)
            if a.uid == actor.uid:
                a.health -= 5.
        world._hazard_contact = pre_choice_hazard
        world.step()
        row = next(r for r in world.records if r['uid']==actor.uid)
        self.assertEqual(row['end_tick'], first['start_tick'])
        self.assertEqual(row['end_energy'],55.)
        self.assertEqual(row['end_health'],old_health)
        self.assertLess(world.pending[actor.uid]['start_health'],old_health)
        self.assertEqual(row['outcome'],'observed')
        self.assertEqual(world._local_policies[actor.uid].horizon_estimate(),1.)

    def test_native_death_and_cutoff_accounting(self):
        world = self.mod.ContextWorld(seed=5101101,auto=False,learning=False)
        actor = next(a for a in world.agents if a.faction == 0)
        for focal in world.agents:
            if focal.faction == 0:
                focal.next_decision = 0
        world.step()
        world._die(actor)
        self.assertEqual(world.records[-1]['outcome'], 'death')
        self.assertNotIn(actor.uid, world.pending)
        world.cutoff('cutoff_censored')
        self.assertFalse(world.pending)
        self.assertTrue(any(r['outcome']=='cutoff_censored' for r in world.records))
        self.assertEqual(world.deaths[0],1)

    def test_native_selected_action_executes_and_all_choices_have_metadata(self):
        world = self.mod.ContextWorld(seed=5101101,auto=False,learning=False)
        actor = next(a for a in world.agents if a.faction == 0)
        actor.next_decision = 0
        before = (actor.x, actor.y)
        world.step()
        self.assertEqual(world.pending[actor.uid]['action'], actor.action)
        self.assertIn('baseline_action', world.pending[actor.uid]['metadata'])
        self.assertNotEqual((actor.x,actor.y),before)

    def test_mature_offspring_is_recorded_once_at_end_tick(self):
        world = self.mod.ContextWorld(seed=5101101,auto=False,learning=False)
        actor = next(a for a in world.agents if a.faction == 0)
        actor.parent = 999
        actor.age = 109
        world.step()
        self.assertEqual(world.matured_offspring[0],1)
        world.step()
        self.assertEqual(world.matured_offspring[0],1)

    def test_learned_target_change_is_executed_by_native_step(self):
        world = self.mod.ContextWorld(seed=5101101,auto=False,learning=False)
        actor = next(a for a in world.agents if a.faction == 0)
        for a in world.agents:
            a.x,a.y = (20.,31.) if a is actor else (90.,55.)
        actor.energy,actor.health,actor.age,actor.next_decision = 60.,65.,120,0
        for node in world.nodes:
            node.x,node.y = 90.,55.
        world.nodes[0].x,world.nodes[0].y = 24.,31.
        world.nodes[1].x,world.nodes[1].y = 30.,31.
        world.tick = world.episode_tick = 500
        world.hazards = []
        world._rebuild_grid()
        world.metal_initial = world.metal_total()
        p = self.mod.ContextPolicy(enabled_after=500)
        for serial in range(1,13):
            d = 4. if serial <= 6 else 10.
            obs = self.obs(uid=actor.uid,tick=serial*20,trophic=actor.trophic,
                ore=(local.SeenOre(20.+d,31.,10.),))
            p.observe_interval(self.feedback(serial,uid=actor.uid,obs=obs,
                target=(20.+d,31.),gain=-8. if serial<=6 else 8.,mined=0.))
        world._local_policies[actor.uid] = p
        world.step()
        self.assertEqual(actor.target,(30.,31.))
        self.assertTrue(world.pending[actor.uid]['metadata']['changed'])
        self.assertGreater(actor.x,20.)

    def test_pure_native_feedback_does_not_train_unused_model(self):
        world = self.mod.ContextWorld(seed=5101101,auto=False,learning=False,
                                     policy=self.mod.ContextPolicy(pure=True))
        actor = next(a for a in world.agents if a.faction == 0)
        actor.next_decision = 0
        world.step()
        actor.next_decision = world.tick+1
        world.step()
        self.assertEqual(len(world._local_policies[actor.uid].samples),0)


if __name__ == '__main__':
    unittest.main()
