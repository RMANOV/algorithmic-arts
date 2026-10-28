import importlib.util
import json
import tempfile
from dataclasses import replace
from pathlib import Path
import random
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / "CHITIN" / "lab" / "post_switch_ooda" / "experiment.py"
spec = importlib.util.spec_from_file_location("chitin_post_switch_test", PATH)
lab = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = lab
spec.loader.exec_module(lab)
ANALYSIS_PATH = PATH.parent / "analyze.py"
analysis_spec = importlib.util.spec_from_file_location(
    "chitin_post_switch_analysis_test", ANALYSIS_PATH
)
analysis = importlib.util.module_from_spec(analysis_spec)
sys.modules[analysis_spec.name] = analysis
analysis_spec.loader.exec_module(analysis)


class PostSwitchTests(unittest.TestCase):
    def observation(self):
        return lab.local.Observation(
            501,
            7,
            0,
            29.0,
            31.0,
            55.0,
            60.0,
            0.0,
            100,
            0.0,
            "forager",
            0.0,
            (lab.local.SeenOre(45.0, 31.0, 10.0),),
            (),
            (),
            (lab.local.SeenHazard(40.0, 31.0, 5.0, "flash", True),),
            ("MINE", "RETREAT", "GUARD"),
        )

    def test_unknown_history_falls_back_to_same_reflex(self):
        obs = self.observation()
        baseline = lab.RoutePolicy(0, False, True)
        candidate = lab.RoutePolicy(0, True, True)
        baseline.experimental_enabled = candidate.experimental_enabled = True
        a = baseline.select(obs, (), random.Random(9))
        b = candidate.select(obs, (), random.Random(9))
        self.assertEqual((a.action, a.target), (b.action, b.target))
        self.assertEqual(b.forecast["history_status"], "unknown")

    def test_observed_speed_can_change_decision_without_hidden_world(self):
        obs = self.observation()
        baseline = lab.RoutePolicy(0, False, True)
        candidate = lab.RoutePolicy(0, True, True)
        baseline.experimental_enabled = candidate.experimental_enabled = True
        baseline.previous = (491, 27.0, 31.0)
        candidate.previous = (491, 27.0, 31.0)
        a = baseline.select(obs, (), random.Random(9))
        b = candidate.select(obs, (), random.Random(9))
        self.assertEqual(a.action, "RETREAT")
        self.assertEqual(b.action, "MINE")
        self.assertEqual(b.forecast["history_status"], "observed")
        self.assertEqual(b.forecast["previous_position"], [27.0, 31.0])

    def test_death_and_cutoff_are_distinct_and_never_unobserved_counterfactuals(self):
        journal = lab.Journal(horizon=5)
        journal.start(
            uid=7,
            tick=501,
            action="MINE",
            target=(45.0, 31.0),
            start_energy=55.0,
            start_health=60.0,
            snapshot={},
        )
        journal.death(7, 503)
        journal.cutoff(504)
        self.assertEqual(journal.records[0]["outcome"], "death")
        self.assertEqual(len(journal.records), 1)
        self.assertNotIn("unselected_outcome", journal.records[0])
        journal.start(
            uid=8,
            tick=504,
            action="MINE",
            target=(45.0, 31.0),
            start_energy=55.0,
            start_health=60.0,
            snapshot={},
        )
        journal.cutoff(505)
        self.assertEqual(journal.records[-1]["outcome"], "cutoff_censored")

    def test_real_world_step_applies_selected_path(self):
        world = lab.make_controlled_world(predictor_on=True, selector_on=True)
        actor = next(a for a in world.agents if a.faction == 0)
        previous = (actor.x, actor.y)
        world.step()
        self.assertEqual(actor.action, "MINE")
        self.assertGreater(actor.x, previous[0])
        self.assertTrue(world.journal.pending[0]["execution"]["move_distance"] > 0)

    def test_emergency_overrides_model_and_birth_for_both_policies(self):
        obs = self.observation()
        nearby = lab.local.SeenAgent(12, 30.0, 31.0, 70.0, 0.0, "hunter")
        obs = replace(
            obs,
            enemies=(nearby,),
            energy=80.0,
            legal_actions=("MINE", "RETREAT", "GUARD", "BUILD", "ATTACK"),
        )
        for predictor in (False, True):
            policy = lab.RoutePolicy(0, predictor, True)
            policy.experimental_enabled = True
            policy.previous = (491, 27.0, 31.0)
            chosen = policy.select(obs, (), random.Random(9))
            self.assertEqual(chosen.action, "RETREAT")

        distant = replace(nearby, x=34.0)
        weak = replace(obs, enemies=(distant,), health=45.0)
        policy = lab.RoutePolicy(0, True, True)
        policy.experimental_enabled = True
        self.assertEqual(policy.select(weak, (), random.Random(9)).action, "RETREAT")

    def test_observed_branch_executes_opposite_movement_to_strong_reflex(self):
        reference = lab.make_controlled_world(False, True)
        candidate = lab.make_controlled_world(True, True)
        a = next(a for a in reference.agents if a.faction == 0)
        b = next(a for a in candidate.agents if a.faction == 0)
        self.assertEqual((a.x, a.y), (b.x, b.y))
        reference.step()
        candidate.step()
        self.assertEqual(a.action, "RETREAT")
        self.assertEqual(b.action, "MINE")
        self.assertLess(a.x, 29.0)
        self.assertGreater(b.x, 29.0)
        self.assertGreater(
            reference.journal.pending[0]["execution"]["move_distance"], 0
        )
        self.assertGreater(
            candidate.journal.pending[0]["execution"]["move_distance"], 0
        )

    def test_missed_horizon_not_relabelled_as_late_death(self):
        journal = lab.Journal(horizon=5)
        journal.start(
            uid=7,
            tick=501,
            action="MINE",
            target=(45.0, 31.0),
            start_energy=55.0,
            start_health=60.0,
            snapshot={},
        )
        journal.death(7, 507)
        self.assertEqual(journal.records[0]["outcome"], "missed_censored")

    def test_real_horizon_is_exactly_ten_slots_including_decision_tick(self):
        world = lab.make_controlled_world(True, True)
        actor = next(a for a in world.agents if a.faction == 0)
        for _ in range(10):
            world.step()
        first = next(
            r
            for r in world.journal.records
            if r["uid"] == actor.uid and r["tick"] == 501
        )
        self.assertEqual(first["deadline"], 510)
        self.assertEqual(first["end_tick"], 510)
        self.assertEqual(first["outcome"], "observed")
        self.assertEqual(
            [p["tick"] for p in first["trajectory"]], list(range(501, 511))
        )

    def test_death_on_last_slot_is_observed_not_censored(self):
        journal = lab.Journal(horizon=5)
        journal.start(
            uid=7,
            tick=501,
            action="MINE",
            target=(45.0, 31.0),
            start_energy=55.0,
            start_health=60.0,
            snapshot={},
        )
        journal.death(7, 505)
        self.assertEqual(journal.records[0]["outcome"], "death")

    def test_unselected_forecast_is_not_scored_as_observed(self):
        journal = lab.Journal(horizon=1)
        row = journal.start(
            uid=7,
            tick=501,
            action="RETREAT",
            target=(20.0, 31.0),
            start_energy=55.0,
            start_health=60.0,
            snapshot={"hazards": []},
            forecast_action_was_selected=False,
            observed_reach=2.0,
            segment_entry_distance=1.0,
        )
        row["trajectory"].append({"tick": 501, "x": 28.0, "y": 31.0})
        actor = type(
            "Actor", (), {"energy": 54.0, "health": 60.0, "x": 28.0, "y": 31.0}
        )()
        journal.finish(501, {7: actor})
        self.assertFalse(journal.records[0]["forecast_evaluable"])
        self.assertNotIn("observed_entered_warning_radius", journal.records[0])

    def test_segment_must_intersect_finite_visible_target(self):
        circle = lab.local.SeenHazard(40.0, 31.0, 5.0, "flash", True)
        self.assertEqual(lab.entry_distance((29.0, 31.0), (45.0, 31.0), circle), 6.0)
        self.assertIsNone(lab.entry_distance((29.0, 31.0), (30.0, 31.0), circle))

    def test_overlapping_decision_windows_do_not_duplicate_world_damage(self):
        world = lab.make_controlled_world(True, True)
        actor = next(a for a in world.agents if a.faction == 0)
        world.journal.start(
            uid=actor.uid,
            tick=500,
            action="MINE",
            target=(45.0, 31.0),
            start_energy=55.0,
            start_health=60.0,
            snapshot={},
        )
        world.journal.start(
            uid=actor.uid,
            tick=501,
            action="MINE",
            target=(45.0, 31.0),
            start_energy=55.0,
            start_health=60.0,
            snapshot={},
        )
        actor.x, actor.y = 40.0, 31.0
        world.tick = 501
        world.hazards[0].update(age=56, warning=False)
        world._hazard_contact(actor)
        self.assertEqual(world.focal_flash_contacts, 1)
        self.assertEqual(
            sum(row["execution"]["flash_contacts"] for row in world.journal.pending), 2
        )

    def test_all_arms_have_identical_physics_and_rng_until_treatment(self):
        worlds = []
        for arm in lab.ARMS:
            policy = lab.RoutePolicy(0, arm[0], arm[1], pure=arm[2])
            worlds.append(
                lab.MeasuredWorld(
                    seed=25011,
                    max_agents=60,
                    auto=False,
                    learning=False,
                    policy=policy,
                    journal=lab.Journal(),
                )
            )
        for world in worlds:
            for _ in range(500):
                world.step()
                if world._imperial_done:
                    break
            self.assertEqual(world.tick, 500)

        def signature(world):
            return (
                world.tick,
                world.rng.getstate(),
                tuple(
                    (a.uid, a.x, a.y, a.energy, a.health, a.action, a.target)
                    for a in world.agents
                ),
                tuple((n.x, n.y, n.amount) for n in world.nodes),
                tuple(
                    sorted(
                        (uid, rng.getstate()) for uid, rng in world._local_rng.items()
                    )
                ),
            )

        base = signature(worlds[0])
        self.assertTrue(all(signature(w) == base for w in worlds[1:]))

    def test_analysis_rejects_incomplete_factorial_matrix(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.json"
            raw = path.with_suffix(".json.trials.jsonl")
            rows = []
            for arm in lab.ARMS:
                rows.append(
                    {
                        "seed": 1,
                        "role": 0,
                        "regime": "stable",
                        "arm": list(arm),
                        "records": [],
                        "outcomes": {},
                        "focal_decision_calls": 0,
                        "focal_decision_cpu_ns": 0,
                        "focal_post_switch_flash_contacts_unique": 0,
                        "focal_post_switch_hazard_net_health_loss_unique": 0.0,
                        "focal_post_switch_deaths_unique": 0,
                        "focal_post_switch_mined_unique": 0.0,
                        "cpu_seconds": 1.0,
                        "wall_seconds": 1.0,
                        "winner": None,
                        "regime_switch_applied": False,
                        "ticks_completed": 750,
                        "termination": "cutoff",
                    }
                )

            def write(current):
                raw.write_text(
                    "".join(json.dumps(x) + "\n" for x in current), encoding="utf-8"
                )
                version = {"analysis": analysis.sha(ANALYSIS_PATH)}
                manifest = {
                    "status": "complete",
                    "sha256_before": version,
                    "sha256_after": version,
                    "trials_file": raw.name,
                    "trials_sha256": analysis.sha(raw),
                    "trial_count": len(current),
                    "seeds": [1],
                    "roles": [0],
                    "regimes": ["stable"],
                    "ticks": 750,
                }
                path.write_text(json.dumps(manifest), encoding="utf-8")

            write(rows)
            self.assertEqual(analysis.analyze(path)["worlds"], 5)
            self.assertFalse(analysis.analyze(path)["registered_development_grid"])
            rows[-2]["ticks_completed"] = 700
            rows[-2]["termination"] = "winner"
            rows[-2]["winner"] = 0
            write(rows)
            pair = analysis.analyze(path)["paired_against_true_reflex"]["stable"][0]
            self.assertFalse(pair["full_equal_window"])
            self.assertEqual(pair["candidate_termination"], "winner")
            self.assertIsNone(pair["flash_contact_difference"])
            write(rows[:-1])
            with self.assertRaisesRegex(ValueError, "incomplete factorial matrix"):
                analysis.analyze(path)


if __name__ == "__main__":
    unittest.main()
