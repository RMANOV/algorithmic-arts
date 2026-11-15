import copy
import importlib
import importlib.util
import random
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "CHITIN"))
import local_world as local


class SelfLearnedTests(unittest.TestCase):
    def module(self):
        spec = importlib.util.find_spec("self_learned")
        self.assertIsNotNone(spec, "self_learned mode has not been implemented")
        return importlib.import_module("self_learned")

    @staticmethod
    def observation(uid=7, tick=20, energy=76):
        return local.Observation(
            tick,
            uid,
            0,
            50.0,
            30.0,
            energy,
            70.0,
            6.0,
            120,
            4.0,
            "forager",
            0.0,
            (),
            (),
            (),
            (),
            ("MINE", "RETREAT", "BUILD"),
        )

    def test_unknown_model_uses_the_same_reactive_reserve_control(self):
        mod = self.module()
        policy = mod.LearnedPolicy()
        decision = policy.select(self.observation(energy=76), (), random.Random(1))
        self.assertEqual(decision.action, "BUILD")
        self.assertEqual(decision.forecast["model_status"], "unknown")
        self.assertIsNone(decision.forecast["predicted_build_energy"])
        self.assertEqual(decision.forecast["control_action"], decision.action)
        self.assertIsNone(decision.forecast["child_prediction"])

    def test_only_observed_successful_own_build_updates_private_model(self):
        mod = self.module()
        policy = mod.LearnedPolicy()
        policy.select(self.observation(), (), random.Random(1))
        policy.observe(mod.BuildFeedback(7, 21, 1, "MINE", True, 80.0, 40.0))
        policy.observe(mod.BuildFeedback(7, 22, 2, "BUILD", False, 80.0, 40.0))
        policy.observe(mod.BuildFeedback(8, 23, 3, "BUILD", True, 80.0, 40.0))
        self.assertEqual(policy.samples_count(23), 0)
        policy.observe(mod.BuildFeedback(7, 24, 4, "BUILD", True, 80.0, 40.0))
        policy.observe(mod.BuildFeedback(7, 25, 5, "BUILD", True, 90.0, 45.0))
        policy.observe(mod.BuildFeedback(7, 25, 5, "BUILD", True, 90.0, 45.0))
        self.assertEqual(policy.samples_count(25), 2)
        decision = policy.select(
            self.observation(tick=26, energy=76), (), random.Random(1)
        )
        self.assertEqual(decision.forecast["model_status"], "observed")
        self.assertAlmostEqual(decision.forecast["predicted_build_energy"], 38.0)
        self.assertEqual(len(decision.forecast["sample_provenance"]), 2)
        self.assertIsNone(decision.forecast["child_prediction"])

    def test_observed_different_physics_changes_forecast_not_prior_choice(self):
        mod = self.module()
        first, second = mod.LearnedPolicy(), mod.LearnedPolicy()
        obs = self.observation(energy=76)
        self.assertEqual(
            first.select(obs, (), random.Random(3)),
            second.select(obs, (), random.Random(3)),
        )
        for seq, tick in enumerate((21, 22), 1):
            first.observe(mod.BuildFeedback(7, tick, seq, "BUILD", True, 100.0, 30.0))
            second.observe(mod.BuildFeedback(7, tick, seq, "BUILD", True, 100.0, 80.0))
        a = first.select(self.observation(tick=23, energy=76), (), random.Random(3))
        b = second.select(self.observation(tick=23, energy=76), (), random.Random(3))
        self.assertAlmostEqual(a.forecast["predicted_build_energy"], 22.8)
        self.assertAlmostEqual(b.forecast["predicted_build_energy"], 60.8)
        self.assertEqual((a.action, b.action), ("MINE", "BUILD"))
        self.assertEqual(
            (a.forecast["control_action"], b.forecast["control_action"]),
            ("BUILD", "BUILD"),
        )

    def test_expired_observations_restore_unknown_fallback(self):
        mod = self.module()
        policy = mod.LearnedPolicy(sample_ttl=4)
        policy.select(self.observation(tick=20), (), random.Random(1))
        for seq, tick in enumerate((21, 22), 1):
            policy.observe(mod.BuildFeedback(7, tick, seq, "BUILD", True, 80.0, 24.0))
        self.assertEqual(
            policy.select(self.observation(tick=23), (), random.Random(1)).action,
            "MINE",
        )
        decision = policy.select(self.observation(tick=27), (), random.Random(1))
        self.assertEqual(decision.action, "BUILD")
        self.assertEqual(decision.forecast["model_status"], "unknown")

    def test_one_own_experience_is_limited_and_explicitly_uncalibrated(self):
        mod = self.module()
        policy = mod.LearnedPolicy()
        policy.select(self.observation(tick=20, energy=80.0), (), random.Random(1))
        policy.observe(mod.BuildFeedback(7, 21, 1, "BUILD", True, 80.0, 30.0))
        near = policy.select(
            self.observation(tick=22, energy=80.0), (), random.Random(1)
        )
        self.assertEqual(near.forecast["model_status"], "single_sample")
        self.assertFalse(near.forecast["calibrated"])
        self.assertTrue(near.forecast["model_applied"])
        self.assertEqual(near.action, "MINE")
        self.assertEqual(near.forecast["control_action"], "BUILD")
        far = policy.select(
            self.observation(tick=23, energy=77.5), (), random.Random(1)
        )
        self.assertEqual(far.forecast["model_status"], "single_sample")
        self.assertFalse(far.forecast["model_applied"])
        self.assertIsNone(far.forecast["predicted_build_energy"])
        self.assertEqual(far.action, "BUILD")

    def test_single_sample_never_overrides_visible_emergency(self):
        mod = self.module()
        policy = mod.LearnedPolicy()
        policy.select(self.observation(tick=20, energy=80.0), (), random.Random(1))
        policy.observe(mod.BuildFeedback(7, 21, 1, "BUILD", True, 80.0, 30.0))
        enemy = local.SeenAgent(8, 52.0, 30.0, 70.0, 0.0, "hunter")
        obs = local.Observation(
            22,
            7,
            0,
            50.0,
            30.0,
            80.0,
            42.0,
            6.0,
            120,
            4.0,
            "forager",
            0.0,
            (),
            (enemy,),
            (),
            (),
            ("MINE", "RETREAT", "BUILD", "ATTACK"),
        )
        decision = policy.select(obs, (), random.Random(1))
        self.assertEqual(decision.action, "RETREAT")
        self.assertFalse(decision.forecast["model_applied"])

    def test_single_sample_gates_are_counted_independently_and_jointly(self):
        mod = self.module()
        world = mod.SelfLearnedWorld(
            seed=777, max_agents=60, auto=False, learning=False
        )
        actor = world.agents[0]
        for a in world.agents:
            a.x, a.y = (80.0, 55.0) if a is actor else (10.0, 10.0)
        actor.age, actor.health, actor.energy, actor.metal, actor.merit = (
            120,
            70.0,
            80.0,
            8.0,
            4.0,
        )
        world._rebuild_grid()
        world._choose(actor, world._sense(actor))
        policy = world._local_policies[actor.uid]
        policy.observe(
            mod.BuildFeedback(actor.uid, world.tick, 70, "BUILD", True, 80.0, 30.0)
        )
        world._choose(actor, world._sense(actor))
        totals = world.decision_totals
        self.assertEqual(totals["single_sample_evaluations"], 1)
        self.assertEqual(totals["single_build_eligible"], 1)
        self.assertEqual(totals["single_safe"], 1)
        self.assertEqual(totals["single_context_match"], 1)
        self.assertEqual(totals["single_build_safe_context"], 1)
        self.assertEqual(totals["single_age_0_110"], 1)

    def test_immediate_enemy_reflex_takes_priority_over_learned_birth(self):
        mod = self.module()
        policy = mod.LearnedPolicy()
        obs = self.observation(tick=20, energy=70.0)
        policy.select(obs, (), random.Random(1))
        for seq, tick in enumerate((21, 22), 1):
            policy.observe(mod.BuildFeedback(7, tick, seq, "BUILD", True, 100.0, 80.0))
        enemy = local.SeenAgent(8, 52.0, 30.0, 70.0, 0.0, "hunter")
        obs = local.Observation(
            23,
            7,
            0,
            50.0,
            30.0,
            70.0,
            42.0,
            6.0,
            120,
            4.0,
            "forager",
            0.0,
            (),
            (enemy,),
            (),
            (),
            ("MINE", "RETREAT", "BUILD", "ATTACK"),
        )
        decision = policy.select(obs, (), random.Random(1))
        self.assertEqual(decision.action, "RETREAT")
        self.assertEqual(decision.forecast["control_action"], "RETREAT")

    def test_hidden_actor_does_not_change_private_provenance_or_actual_step(self):
        mod = self.module()
        world = mod.SelfLearnedWorld(
            seed=774, max_agents=60, auto=False, learning=False
        )
        actor = world.agents[0]
        for a in world.agents:
            a.x, a.y = (5.0, 5.0) if a is actor else (90.0, 50.0)
            a.next_decision = 1000
        actor.next_decision = 0
        actor.age, actor.health, actor.energy, actor.metal, actor.merit = (
            120,
            70.0,
            76.0,
            8.0,
            4.0,
        )
        world.nodes = []
        world.hazards = []
        world._rebuild_grid()
        world.metal_initial = world.metal_total()
        policy = mod.LearnedPolicy()
        policy.select(world._sense(actor), (), random.Random(1))
        policy.observe(mod.BuildFeedback(actor.uid, 0, 1, "BUILD", True, 90.0, 30.0))
        policy.observe(mod.BuildFeedback(actor.uid, 0, 2, "BUILD", True, 90.0, 30.0))
        world._local_policies[actor.uid] = policy
        world._actor_serials[actor.uid] = 2
        second = copy.deepcopy(world)
        import battle_evolution as engine

        extra = engine.Crab(999999, 3, 90.0, 50.0, 0.0)
        extra.next_decision = 0
        second.agents.append(extra)
        second._alive[extra.uid] = extra
        second._rebuild_grid()
        second.metal_initial = second.metal_total()
        world._metabolize = lambda a: None
        second._metabolize = lambda a: None
        self.assertEqual(world._sense(actor), second._sense(second._alive[actor.uid]))
        for w in (world, second):
            w.step()
        a, b = world._alive[actor.uid], second._alive[actor.uid]
        self.assertEqual(
            (a.action, a.target, a.forecast), (b.action, b.target, b.forecast)
        )

    def test_physical_step_teaches_only_executing_organism(self):
        mod = self.module()
        world = mod.SelfLearnedWorld(
            seed=771, max_agents=60, auto=False, learning=False
        )
        actor = world.agents[0]
        for a in world.agents:
            a.x, a.y = (80.0, 55.0) if a is actor else (10.0, 10.0)
            a.next_decision = 1000
        actor.next_decision = 0
        actor.age, actor.health, actor.energy, actor.metal, actor.merit = (
            120,
            70.0,
            90.0,
            8.0,
            4.0,
        )
        world.metal_initial = world.metal_total()
        world.step()
        self.assertEqual(actor.births, 1)
        policy = world._local_policies[actor.uid]
        self.assertEqual(policy.samples_count(world.tick), 1)
        feedback = world.feedback_events[-1]
        self.assertTrue(feedback.success)
        self.assertEqual(feedback.actor_uid, actor.uid)
        self.assertNotEqual(feedback.energy_before, feedback.energy_after)
        child_uid = actor.pending_birth
        self.assertTrue(
            all(
                p.samples_count(world.tick) == 0
                for uid, p in world._local_policies.items()
                if uid not in (actor.uid, child_uid)
            )
        )

    def test_newborn_receives_parent_sample_only_at_actual_birth_contact(self):
        mod = self.module()
        world = mod.SelfLearnedWorld(
            seed=778, max_agents=60, auto=False, learning=False
        )
        actor = world.agents[0]
        for a in world.agents:
            a.x, a.y = (80.0, 55.0) if a is actor else (10.0, 10.0)
        actor.age, actor.health, actor.energy, actor.metal, actor.merit = (
            120,
            70.0,
            90.0,
            8.0,
            4.0,
        )
        world._rebuild_grid()
        world._choose(actor, world._sense(actor))
        world._build(actor)
        child_uid = actor.pending_birth
        child_policy = world._local_policies[child_uid]
        self.assertEqual(child_policy.owner_uid, child_uid)
        self.assertEqual(child_policy.samples_count(world.tick), 1)
        self.assertEqual(child_policy.samples[0].origin, "contact")
        self.assertEqual(child_policy.samples[0].actor_uid, actor.uid)
        parent_policy = world._local_policies[actor.uid]
        self.assertEqual(parent_policy.samples[0].origin, "own")
        self.assertEqual(world.decision_totals["contact_deliveries"], 1)
        child_obs = world._sense(world._alive[child_uid])
        child_decision = child_policy.select(child_obs, (), random.Random(1))
        self.assertIsNone(child_decision.forecast["child_prediction"])
        self.assertEqual(child_decision.forecast["sample_provenance"][0][0], "contact")
        child_obs = self.observation(
            uid=child_uid, tick=world.tick, energy=child_policy.samples[0].energy_before
        )
        applied = child_policy.select(child_obs, (), random.Random(1))
        self.assertTrue(applied.forecast["model_applied"])
        self.assertTrue(applied.forecast["assumes_contact_transferability"])
        self.assertEqual(
            applied.forecast["sample_provenance"][0][0:2], ("contact", actor.uid)
        )
        self.assertEqual(applied.reason, "observed BUILD estimate")

    def test_no_parent_sample_delivery_when_newborn_is_not_in_contact(self):
        mod = self.module()
        world = mod.SelfLearnedWorld(
            seed=779, max_agents=60, auto=False, learning=False
        )
        actor = world.agents[0]
        for a in world.agents:
            a.x, a.y = (80.0, 55.0) if a is actor else (10.0, 10.0)
        actor.age, actor.health, actor.energy, actor.metal, actor.merit = (
            120,
            70.0,
            90.0,
            8.0,
            4.0,
        )
        world._rebuild_grid()
        world._choose(actor, world._sense(actor))
        original = world._new_crab

        def born_far(*args, **kwargs):
            child = original(*args, **kwargs)
            child.x -= 10.0
            return child

        with patch.object(world, "_new_crab", side_effect=born_far):
            world._build(actor)
        self.assertNotIn(actor.pending_birth, world._local_policies)
        self.assertEqual(world.decision_totals["contact_deliveries"], 0)

    def test_physically_rejected_birth_never_teaches_split(self):
        mod = self.module()
        world = mod.SelfLearnedWorld(
            seed=775, max_agents=24, auto=False, learning=False
        )
        actor = world.agents[0]
        for a in world.agents:
            a.x, a.y = (80.0, 55.0) if a is actor else (10.0, 10.0)
        actor.age, actor.health, actor.energy, actor.metal, actor.merit = (
            120,
            70.0,
            90.0,
            8.0,
            4.0,
        )
        world._rebuild_grid()
        world._choose(actor, world._sense(actor))
        self.assertEqual(actor.action, "BUILD")
        world._build(actor)
        self.assertFalse(world.feedback_events[-1].success)
        self.assertEqual(world._local_policies[actor.uid].samples_count(world.tick), 0)

    def test_altered_physics_is_learned_only_after_actual_birth(self):
        mod = self.module()
        import battle_evolution as engine

        original = engine.BattleWorld._build
        worlds = []
        for coefficient in (0.3, 0.8):
            world = mod.SelfLearnedWorld(
                seed=776, max_agents=60, auto=False, learning=False
            )
            actor = world.agents[0]
            for a in world.agents:
                a.x, a.y = (80.0, 55.0) if a is actor else (10.0, 10.0)
            world._rebuild_grid()
            actor.age, actor.health, actor.energy, actor.metal, actor.merit = (
                120,
                70.0,
                90.0,
                8.0,
                4.0,
            )
            world._choose(actor, world._sense(actor))
            self.assertEqual(actor.action, "BUILD")
            self.assertEqual(actor.forecast["local"]["model_status"], "unknown")

            def altered(w, a):
                before = a.energy
                count = a.births
                original(w, a)
                if a.births > count:
                    a.energy = before * coefficient

            with patch.object(engine.BattleWorld, "_build", new=altered):
                world._build(actor)
                self.assertEqual(
                    world._local_policies[actor.uid].samples_count(world.tick), 1
                )
                # A new input outside the one-sample context uses the same
                # reactive fallback in both altered-physics worlds.
                actor.energy, actor.metal, actor.merit = 88.0, 8.0, 4.0
                actor.last_birth = world.tick - 1000
                actor.pending_birth = None
                world.tick += 1
                world._choose(actor, world._sense(actor))
                world._build(actor)
            actor.energy, actor.metal, actor.merit = 76.0, 8.0, 4.0
            actor.last_birth = world.tick - 1000
            actor.pending_birth = None
            world.tick += 1
            result = world._local_policies[actor.uid].select(
                world._sense(actor), (), random.Random(3)
            )
            worlds.append(result)
        self.assertAlmostEqual(worlds[0].forecast["predicted_build_energy"], 22.8)
        self.assertAlmostEqual(worlds[1].forecast["predicted_build_energy"], 60.8)
        self.assertEqual((worlds[0].action, worlds[1].action), ("MINE", "BUILD"))

    def test_real_physics_can_change_decision_after_two_own_observations(self):
        mod = self.module()
        world = mod.SelfLearnedWorld(
            seed=772, max_agents=60, auto=False, learning=False
        )
        actor = world.agents[0]
        for a in world.agents:
            a.x, a.y = (80.0, 55.0) if a is actor else (10.0, 10.0)
            a.next_decision = 1000
        for _ in range(2):
            actor.age, actor.health, actor.energy, actor.metal, actor.merit = (
                120,
                70.0,
                90.0,
                8.0,
                4.0,
            )
            actor.last_birth = world.tick - 1000
            actor.pending_birth = None
            actor.next_decision = 0
            world.metal_initial = world.metal_total()
            world.step()
        policy = world._local_policies[actor.uid]
        self.assertEqual(policy.samples_count(world.tick), 2)
        actor.age, actor.health, actor.energy, actor.metal, actor.merit = (
            120,
            70.0,
            76.1,
            8.0,
            4.0,
        )
        actor.last_birth = world.tick - 1000
        actor.pending_birth = None
        obs = world._sense(actor)
        control = mod.LearnedPolicy().select(obs, (), random.Random(8))
        learned = policy.select(obs, (), random.Random(8))
        self.assertEqual(control.action, "BUILD")
        self.assertEqual(learned.action, "MINE")
        self.assertEqual(learned.forecast["control_action"], "BUILD")
        self.assertEqual(learned.forecast["model_status"], "observed")

    def test_death_clears_actor_private_model(self):
        mod = self.module()
        world = mod.SelfLearnedWorld(
            seed=773, max_agents=60, auto=False, learning=False
        )
        actor = world.agents[0]
        world._choose(actor, world._sense(actor))
        self.assertIn(actor.uid, world._local_policies)
        world._die(actor)
        self.assertNotIn(actor.uid, world._local_policies)
        self.assertNotIn(actor.uid, world._chosen_contracts)


if __name__ == "__main__":
    unittest.main()
