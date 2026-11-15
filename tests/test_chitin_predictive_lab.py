import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

LAB = Path(__file__).resolve().parents[1] / 'CHITIN' / 'lab' / 'predictive_lab.py'
spec = importlib.util.spec_from_file_location('predictive_lab_test_module', LAB)
lab = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = lab
spec.loader.exec_module(lab)


class TestLab(unittest.TestCase):
    def test_reactive_reserve_and_only_eligible_build(self):
        utility = [1, 9, 2, 0]
        scores, why, forecast = lab.compute_scores(utility, (0, 1, 2, 3), 79, 60, 0, None, 20, False)
        self.assertEqual(why, 'reactive_reserve')
        self.assertEqual(scores, [1, -1000, 2, 0])
        self.assertIsNone(forecast)
        scores, why, _ = lab.compute_scores(utility, (0, 2, 3), 10, 10, 3, None, 20, True)
        self.assertIsNone(why)
        self.assertEqual(scores, utility)

    def test_forecast_requires_previous_observation(self):
        utility = [1, 9, 2, 0]
        self.assertIsNone(lab.compute_scores(utility, (0, 1, 2, 3), 80, 60, 0, None, 20, True)[1])
        scores, why, forecast = lab.compute_scores(utility, (0, 1, 2, 3), 80, 60, 0, (10, 90), 20, True)
        self.assertEqual(why, 'forecast_reserve')
        self.assertAlmostEqual(forecast, 27.4)
        self.assertEqual(scores, [1, -1000, 2, 0])
        baseline, _, _ = lab.compute_scores(utility, (0, 1, 2, 3), 80, 60, 0, (10, 90), 20, False)
        self.assertEqual(baseline, utility)

    def test_shadow_preserves_actual_world_and_rng(self):
        plain = lab.load_model()
        shadow = lab.load_model()
        lab.install(shadow, 'shadow')
        a = plain.BattleWorld(seed=9321, max_agents=60, episode_ticks=300)
        b = shadow.BattleWorld(seed=9321, max_agents=60, episode_ticks=300)
        for _ in range(180):
            a.step()
            b.step()
        self.assertEqual(a.rng.getstate(), b.rng.getstate())
        self.assertEqual(a.tie_rng.getstate(), b.tie_rng.getstate())
        self.assertEqual(a.snapshot(), b.snapshot())
        self.assertEqual([(x.uid, x.action, x.target, x.trace) for x in a.agents],
                         [(x.uid, x.action, x.target, x.trace) for x in b.agents])

    def test_hazard_override_clears_prior_veto(self):
        model = lab.load_model()
        lab.install(model, 'B')
        world = model.BattleWorld(seed=9322, max_agents=60, episode_ticks=300)
        agent = next(a for a in world.agents if world.factions[a.faction].method == 'Lookahead')
        world._lab_previous, world._lab_pending, world._lab_events = {}, {}, []
        world._lab_veto, world._lab_forecast = 'forecast_reserve', 12
        sensed = world._sense(agent)
        sensed['hazard'] = ({'kind':'ice', 'x':agent.x+1, 'y':agent.y}, 0.9)
        world._choose(agent, sensed)
        self.assertEqual(agent.action, 'RETREAT')
        self.assertIsNone(world._lab_pending[agent.uid]['veto'])
        self.assertIsNone(world._lab_pending[agent.uid]['forecast'])

    def test_shadow_memory_is_cleared_when_epoch_changes(self):
        model = lab.load_model()
        lab.install(model, 'shadow')
        world = model.BattleWorld(seed=9323, max_agents=60, episode_ticks=300)
        agent = next(a for a in world.agents if world.factions[a.faction].method == 'Lookahead')
        world._lab_previous = {999999: (0, 80)}
        world._lab_pending, world._lab_events = {}, []
        world._lab_forecast_gates, world._lab_epoch = 2, world.episode - 1
        sensed = world._sense(agent)
        sensed['hazard'] = ({'kind':'ice', 'x':agent.x+1, 'y':agent.y}, 0.9)
        world._choose(agent, sensed)
        self.assertNotIn(999999, world._lab_previous)
        self.assertEqual(world._lab_forecast_gates, 2)

    def test_output_refuses_overwrite_before_simulation(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'evidence.json'
            target.write_text('preserve', encoding='utf-8')
            with self.assertRaises(FileExistsError):
                lab.run(target, 9201, 1, 300)
            self.assertEqual(target.read_text(encoding='utf-8'), 'preserve')


if __name__ == '__main__':
    unittest.main()
