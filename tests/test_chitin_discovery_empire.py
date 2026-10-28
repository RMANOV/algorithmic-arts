import copy
import random
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "CHITIN"))
import battle_evolution as engine
import imperial
import local_empire as existing

try:
    import discovery_empire as discovery
except ModuleNotFoundError as exc:
    if exc.name != "discovery_empire":
        raise
    discovery = None


class DiscoveryImperialTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(discovery, "discovery world not implemented")
        self.w = discovery.DiscoveryImperialWorld(seed=772, auto=False, learning=False)
        self.a = self.w.agents[0]
        for other in self.w.agents[1:]:
            other.x, other.y = 90.0, 50.0
            other.next_decision = 1000
        self.a.x = self.a.y = 10.0
        self.a.health, self.a.energy, self.a.metal = 70.0, 80.0, 9.0
        self.w.nodes = [
            engine.Node(10.0, 10.0, 20.0, 20.0),
            engine.Node(25.0, 10.0, 20.0, 20.0),
        ]
        self.w.hazards = []
        self.w._rebuild_grid()
        self.w.metal_initial = self.w.metal_total()

    def test_unknown_cost_and_hidden_physics_do_not_change_initial_decision(self):
        obs = self.w._sense(self.a)
        with patch.object(imperial, "CORE_METAL", 4.0):
            first = discovery.DiscoveryImperialPolicy().select(
                obs, (), random.Random(8)
            )
        with patch.object(imperial, "CORE_METAL", 7.0):
            policy = discovery.DiscoveryImperialPolicy()
            second = policy.select(obs, (), random.Random(8))
        self.assertEqual(first, second)
        self.assertIsNone(policy.estimated_founding_cost())

    def test_actual_success_teaches_actor_the_changed_physical_cost(self):
        w, a = self.w, self.a
        policy = discovery.DiscoveryImperialPolicy()
        w._local_policies[a.uid] = policy
        base_type = imperial.Base
        with (
            patch.object(imperial, "CORE_METAL", 7.0),
            patch.object(
                imperial,
                "Base",
                side_effect=lambda *args: base_type(*args, core_metal=7.0),
            ),
        ):
            w.metal_initial = w.metal_total()
            before = w.metal_total()
            w._imperial_intents[a.uid] = {"kind": "found", "target": [10.0, 10.0]}
            w._execute_intent(a)
            self.assertEqual(policy.estimated_founding_cost(), 7.0)
            self.assertEqual(policy.founding_observations[-1].origin, "own")
            self.assertAlmostEqual(w.metal_total(), before, places=7)

    def test_rejection_is_not_a_cost_observation_and_does_not_repeat_site(self):
        w, a = self.w, self.a
        policy = discovery.DiscoveryImperialPolicy()
        w._local_policies[a.uid] = policy
        a.metal = 0.0
        w._imperial_intents[a.uid] = {"kind": "found", "target": [10.0, 10.0]}
        w._execute_intent(a)
        self.assertIsNone(policy.estimated_founding_cost())
        self.assertEqual(len(policy.founding_observations), 0)
        self.assertIn((10.0, 10.0), policy.rejected)
        obs = w._sense(a)
        decision = policy.select(obs, (), random.Random(8))
        self.assertNotEqual(tuple(decision.target), (10.0, 10.0))

    def test_retry_requires_changed_locally_observed_context_after_cooldown(self):
        w, a = self.w, self.a
        policy = discovery.DiscoveryImperialPolicy()
        w._local_policies[a.uid] = policy
        a.metal = 0.0
        w._imperial_intents[a.uid] = {"kind": "found", "target": [10.0, 10.0]}
        w._execute_intent(a)
        self.assertIsNone(policy.estimated_founding_cost())
        w.tick += discovery.REJECT_TTL + 1
        old = policy.select(w._sense(a), (), random.Random(8))
        self.assertNotEqual(tuple(old.target), (10.0, 10.0))
        policy.goal = None
        policy.goal_origin = None
        a.metal += 0.55  # An observed change, not a claim about the reason for failure.
        changed = policy.select(w._sense(a), (), random.Random(8))
        self.assertEqual(tuple(changed.target), (10.0, 10.0))

    def test_recheck_at_contact_suppresses_same_context_physical_retry(self):
        w, a = self.w, self.a
        policy = discovery.DiscoveryImperialPolicy()
        w._local_policies[a.uid] = policy
        a.metal = 0.0
        w._imperial_intents[a.uid] = {"kind": "found", "target": [10.0, 10.0]}
        w._execute_intent(a)
        before = sum(e["kind"] == "found_rejected" for e in w.local_events)
        w.tick += discovery.REJECT_TTL + 1
        policy.select(w._sense(a), (), random.Random(8))
        w._imperial_intents[a.uid] = {"kind": "found", "target": [10.0, 10.0]}
        w._execute_intent(a)
        after = sum(e["kind"] == "found_rejected" for e in w.local_events)
        self.assertEqual(after, before)
        a.metal += 0.55
        w._imperial_intents[a.uid] = {"kind": "found", "target": [10.0, 10.0]}
        w._execute_intent(a)
        self.assertEqual(
            sum(e["kind"] == "found_rejected" for e in w.local_events), before + 1
        )

    def test_wrong_policy_owner_is_rejected_before_physics_or_callback(self):
        w, a = self.w, self.a
        policy = discovery.DiscoveryImperialPolicy()
        policy.bind(a.uid + 100)
        w._local_policies[a.uid] = policy
        a.metal = 0.0
        w._imperial_intents[a.uid] = {"kind": "found", "target": [10.0, 10.0]}
        with self.assertRaises(ValueError):
            w._execute_intent(a)
        self.assertEqual(policy.rejected, {})
        self.assertEqual(len(policy.rejection_contexts), 0)
        self.assertFalse(any(e.get("kind") == "found_rejected" for e in w.local_events))

    def test_success_during_real_world_step_is_personal_observation(self):
        w, a = self.w, self.a
        a.next_decision = 0
        w.step()
        policy = w._local_policies[a.uid]
        self.assertIsInstance(policy, discovery.DiscoveryImperialPolicy)
        self.assertEqual(policy.estimated_founding_cost(), imperial.CORE_METAL)
        self.assertEqual(policy.founding_observations[-1].actor_uid, a.uid)
        self.assertAlmostEqual(w.metal_total(), w.metal_initial, places=7)

    def test_observed_cost_can_change_a_future_target_without_hidden_input(self):
        w, a = self.w, self.a
        learned = discovery.DiscoveryImperialPolicy()
        w._local_policies[a.uid] = learned
        w._imperial_intents[a.uid] = {"kind": "found", "target": [10.0, 10.0]}
        w._execute_intent(a)
        self.assertIsNotNone(learned.estimated_founding_cost())
        a.metal = 1.0
        obs = w._sense(a)
        observed = learned.select(obs, (), random.Random(8))
        unknown = discovery.DiscoveryImperialPolicy().select(obs, (), random.Random(8))
        self.assertEqual(observed.action, unknown.action)
        self.assertNotEqual(observed.target, unknown.target)

    def test_cost_expires_and_does_not_transfer_to_unobserving_actor(self):
        w, a = self.w, self.a
        first = discovery.DiscoveryImperialPolicy()
        w._local_policies[a.uid] = first
        w._imperial_intents[a.uid] = {"kind": "found", "target": [10.0, 10.0]}
        w._execute_intent(a)
        self.assertIsNotNone(first.estimated_founding_cost())
        second = discovery.DiscoveryImperialPolicy()
        self.assertIsNone(second.estimated_founding_cost())
        w.tick += discovery.OBSERVATION_TTL + 1
        first.select(w._sense(a), (), random.Random(8))
        self.assertIsNone(first.estimated_founding_cost())

    def test_hidden_base_and_other_memory_do_not_change_choice(self):
        w1 = self.w
        w2 = copy.deepcopy(w1)
        w2.bases.append(imperial.Base(900, 1, 88.0, 50.0))
        obs1 = w1._sense(w1.agents[0])
        obs2 = w2._sense(w2.agents[0])
        self.assertEqual(obs1, obs2)
        p1, p2 = (
            discovery.DiscoveryImperialPolicy(),
            discovery.DiscoveryImperialPolicy(),
        )
        self.assertEqual(
            p1.select(obs1, (), random.Random(8)), p2.select(obs2, (), random.Random(8))
        )

    def test_real_step_with_hidden_world_changes_preserves_actor_choice(self):
        first = self.w
        actor = first.agents[0]
        second = copy.deepcopy(first)
        second.nodes.append(engine.Node(88.0, 50.0, 10.0, 10.0))
        second.bases.append(imperial.Base(900, 1, 88.0, 50.0))
        random_state = second.rng.getstate()
        hidden = second._new_crab(1, 89.0, 50.0)
        second.rng.setstate(random_state)
        hidden.next_decision = 1000
        first._rebuild_grid()
        second._rebuild_grid()
        first.metal_initial = first.metal_total()
        second.metal_initial = second.metal_total()
        actor.next_decision = 0
        second.agents[0].next_decision = 0
        self.assertEqual(first._sense(actor), second._sense(second.agents[0]))
        first.step()
        second.step()
        self.assertEqual(
            (actor.action, actor.target),
            (second.agents[0].action, second.agents[0].target),
        )
        self.assertEqual(
            first._local_policies[actor.uid].estimated_founding_cost(),
            second._local_policies[second.agents[0].uid].estimated_founding_cost(),
        )

    def test_goal_inheritance_requires_a_recorded_base_and_real_contact(self):
        w, a = self.w, self.a
        base = w.found_base(a, w.nodes[0])
        goal = existing.Goal("found", 25.0, 10.0, w.tick, w.tick + 100)
        self.assertTrue(w.write_goal(a, base.id, goal))
        child = w.agents[1]
        child.faction, child.x, child.y = a.faction, 70.0, 50.0
        w._die(a)
        self.assertIsNone(w.received_goal(child))
        child.x, child.y = base.x, base.y
        self.assertEqual(w.received_goal(child), goal)
        policy = discovery.DiscoveryImperialPolicy()
        policy.select(w._sense(child), (), random.Random(4))
        self.assertEqual(policy.goal, goal)
        self.assertEqual(policy.goal_origin, "base_contact")

    def test_rejection_memory_is_bounded_and_does_not_infer_its_cause(self):
        policy = discovery.DiscoveryImperialPolicy()
        for i in range(discovery.MAX_REJECTIONS + 7):
            policy.found_result((float(i), 0.0), False, i)
        self.assertEqual(len(policy.rejected), discovery.MAX_REJECTIONS)
        self.assertIsNone(policy.estimated_founding_cost())

    def test_future_options_are_unknown_without_experience(self):
        policy = discovery.DiscoveryImperialPolicy("optionality")
        self.assertIsNone(policy.observed_feasible_options())
        policy.select(self.w._sense(self.a), (), random.Random(3))
        self.assertIsNone(policy.observed_feasible_options())

    def test_optionality_is_distinct_visible_geometry_not_physical_oracle(self):
        w, a = self.w, self.a
        a.x, a.y = 50.0, 30.0
        w.nodes = [
            engine.Node(x, y, 10.0, 10.0)
            for x, y in [(44.0, 30.0), (60.0, 30.0), (61.0, 31.0), (62.0, 29.0)]
        ]
        obs = w._sense(a)
        nearest = discovery.DiscoveryImperialPolicy("imperial")._choose_site(obs)
        concentrated = discovery.DiscoveryImperialPolicy("optionality")._choose_site(
            obs
        )
        self.assertEqual((nearest.x, nearest.y), (44.0, 30.0))
        self.assertNotEqual((concentrated.x, concentrated.y), (nearest.x, nearest.y))
        self.assertIsNone(
            discovery.DiscoveryImperialPolicy("optionality").observed_feasible_options()
        )

    def test_explicit_deferred_reproduction_never_returns_build(self):
        w, a = self.w, self.a
        w.tick = 300
        a.age = 120
        a.health = 70
        a.energy = 90
        a.metal = engine.BODY_METAL
        a.merit = engine.BIRTH_MERIT
        a.last_birth = 0
        w.nodes = []
        obs = w._sense(a)
        self.assertIn("BUILD", obs.legal_actions)
        decision = discovery.DiscoveryImperialPolicy().select(
            obs, (), random.Random(4), allow_reproduction=False
        )
        self.assertNotEqual(decision.action, "BUILD")
        a.energy = 70
        low = w._sense(a)
        self.assertIn("BUILD", low.legal_actions)
        decision = discovery.DiscoveryImperialPolicy().select(
            low, (), random.Random(4), allow_reproduction=True
        )
        self.assertNotEqual(decision.action, "BUILD")

    def test_visible_stronger_enemy_precedes_locally_eligible_build(self):
        w, a = self.w, self.a
        w.tick = 300
        a.age = 120
        a.health = 45
        a.energy = 85
        a.metal = engine.BODY_METAL
        a.merit = engine.BIRTH_MERIT
        a.last_birth = 0
        enemy = next(x for x in w.agents if x.faction != a.faction)
        enemy.x, enemy.y = 15.0, 10.0
        enemy.health = 70
        w._rebuild_grid()
        obs = w._sense(a)
        self.assertIn("BUILD", obs.legal_actions)
        self.assertTrue(obs.enemies)
        decision = discovery.DiscoveryImperialPolicy().select(obs, (), random.Random(4))
        self.assertEqual(decision.action, "RETREAT")


if __name__ == "__main__":
    unittest.main()
