import random
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "CHITIN"))
import battle_evolution as engine
import local_world as local


class LocalWorldTests(unittest.TestCase):
    def setUp(self):
        self.world = local.LocalWorld(seed=771, auto=False, learning=False)
        self.actor = self.world.agents[0]
        self.actor.x, self.actor.y = 10.0, 10.0
        self.world.nodes = [engine.Node(90.0, 55.0, 10.0, 10.0)]
        self.world.hazards = []
        self.world._rebuild_grid()
        self.world.metal_initial = self.world.metal_total()

    def decision(self):
        observation = self.world._sense(self.actor)
        memory = self.world.memory_for(self.actor.uid)
        return observation, self.world.policy.select(
            observation, memory, random.Random(11)
        )

    def test_unseen_world_does_not_change_observation_or_decision(self):
        first = self.decision()
        self.world.nodes[0].amount = 0.0
        self.world.nodes.append(engine.Node(80.0, 50.0, 100.0, 100.0))
        self.world.nutrient = 1.0
        self.world.mode = "Scarcity"
        self.world.level = 6
        self.world.hazards.append(
            {"kind": "flash", "x": 90.0, "y": 50.0, "radius": 3.0, "warning": 0}
        )
        self.world._rebuild_grid()
        self.assertEqual(first, self.decision())

    def test_visible_ore_changes_action_and_target(self):
        _, prior = self.decision()
        self.world.nodes.append(engine.Node(12.0, 10.0, 10.0, 10.0))
        _, after = self.decision()
        self.assertNotEqual(prior, after)
        self.assertEqual(after.action, "MINE")
        self.assertEqual(after.target, (12.0, 10.0))

    def test_memory_expires_and_is_per_actor(self):
        self.world.nodes.append(engine.Node(12.0, 10.0, 10.0, 10.0))
        obs = self.world._sense(self.actor)
        self.world.remember(obs)
        self.assertTrue(self.world.memory_for(self.actor.uid))
        self.assertFalse(self.world.memory_for(self.actor.uid + 10000))
        self.world.tick += local.MEMORY_TTL + 1
        self.assertFalse(self.world.memory_for(self.actor.uid))

    def test_real_engine_uses_local_decisions_without_legacy_command(self):
        self.assertIsNone(self.world.command)
        self.assertIsNone(self.world.forecaster)
        self.world.step()
        self.assertGreater(self.world.stats["decisions"], 0)
        self.assertTrue(
            all(
                a.trace.get("method") == "LOCAL"
                for a in self.world.agents
                if a.decision_id
            )
        )

    def test_actual_step_target_ignores_unseen_ore_with_same_rng(self):
        first = self.world
        second = copy.deepcopy(first)
        second.nodes[0].x = 75.0
        second.nodes[0].y = 50.0
        for world in (first, second):
            for agent in world.agents:
                agent.next_decision = 1000
            world.agents[0].next_decision = 0
            world._rebuild_grid()
            world.step()
        a, b = first.agents[0], second.agents[0]
        self.assertEqual(
            (a.action, a.target, a.trace["reason"]),
            (b.action, b.target, b.trace["reason"]),
        )

    def test_actual_step_target_ignores_extra_unseen_actor(self):
        first = self.world
        for other in first.agents[1:]:
            other.x, other.y = 90.0, 50.0
            other.next_decision = 1000
        self.actor.x, self.actor.y = 5.0, 5.0
        self.actor.next_decision = 0
        first._rebuild_grid()
        second = copy.deepcopy(first)
        extra = engine.Crab(999999, 3, 90.0, 50.0, 0.0)
        extra.next_decision = 1000
        second.agents.append(extra)
        second._alive[extra.uid] = extra
        second._rebuild_grid()
        second.metal_initial = second.metal_total()
        first._metabolize = lambda agent: None
        second._metabolize = lambda agent: None
        self.assertEqual(first.rng.getstate(), second.rng.getstate())
        self.assertEqual(first._sense(first.agents[0]), second._sense(second.agents[0]))
        for world in (first, second):
            world.step()
        a, b = first.agents[0], second.agents[0]
        self.assertEqual((a.action, a.target), (b.action, b.target))

    def test_guarded_epoch_does_not_clear_private_memory(self):
        self.world.nodes.append(engine.Node(12.0, 10.0, 10.0, 10.0))
        self.world.remember(self.world._sense(self.actor))
        before = self.world.memory_for(self.actor.uid)
        self.world._in_native_step = True
        self.world.advance_episode()
        self.assertEqual(self.world.memory_for(self.actor.uid), before)

    def test_mutable_policy_state_is_never_shared_between_actors(self):
        class StatefulPolicy:
            def __init__(self):
                self.seen = []

            def select(self, obs, memory, rng):
                prior = tuple(self.seen)
                self.seen.append(obs.uid)
                return local.Decision("RETREAT", (obs.x, obs.y), str(prior))

        self.world.policy = StatefulPolicy()
        a, b = self.world.agents[:2]
        self.world._choose(a, self.world._sense(a))
        self.world._choose(b, self.world._sense(b))
        self.assertEqual(a.trace["reason"], "()")
        self.assertEqual(b.trace["reason"], "()")

    def test_observed_empty_position_invalidates_stale_ore_memory(self):
        node = engine.Node(12.0, 10.0, 10.0, 10.0)
        self.world.nodes.append(node)
        self.world.remember(self.world._sense(self.actor))
        node.amount = 0.0
        self.world.tick += 1
        self.world.remember(self.world._sense(self.actor))
        self.assertFalse(self.world.memory_for(self.actor.uid))

    def test_birth_feedback_resolves_without_global_learner(self):
        a = self.actor
        a.age, a.health, a.energy, a.metal, a.merit = 120, 70, 80, 8, 4
        a.action, a.state, a.trace = "BUILD", "local", {"scores": {}}
        self.world.metal_initial = self.world.metal_total()
        self.world._build(a)
        child_id = a.pending_birth
        self.assertIsNotNone(child_id)
        self.world._update(a, self.world._sense(a))
        self.assertIsNone(a.pending_birth)
        self.world._resolve_birth(self.world._alive[child_id], True)
        self.assertNotIn(child_id, self.world.birth_transitions)
        self.assertEqual(a.surviving_children, 1)

    def test_single_survivor_becomes_winner_and_new_epoch_resets_memory(self):
        for agent in list(self.world.agents):
            if agent.faction != self.actor.faction:
                self.world._die(agent)
        self.world.metal_initial = self.world.metal_total()
        self.world.step()
        self.assertTrue(self.world._imperial_done)
        self.assertEqual(self.world.terminal_winner, self.actor.faction)
        old_episode = self.world.episode
        self.world.advance_episode()
        self.assertEqual(self.world.episode, old_episode + 1)
        self.assertFalse(self.world._imperial_done)
        self.assertIsNone(self.world.terminal_winner)
        self.assertFalse(self.world._local_memory)


if __name__ == "__main__":
    unittest.main()
