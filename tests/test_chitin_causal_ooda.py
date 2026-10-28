import importlib.util
import copy
import contextlib
import io
import json
import random
import tempfile
from types import SimpleNamespace
from unittest.mock import patch
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT / "CHITIN" / "lab" / "causal_ooda" / "experiment.py"
spec = importlib.util.spec_from_file_location("chitin_causal_ooda_test", LAB)
lab = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = lab
spec.loader.exec_module(lab)
analysis_spec = importlib.util.spec_from_file_location(
    "chitin_causal_analysis_test", LAB.with_name("analyze.py")
)
analyzer = importlib.util.module_from_spec(analysis_spec)
sys.modules[analysis_spec.name] = analyzer
analysis_spec.loader.exec_module(analyzer)
merge_spec = importlib.util.spec_from_file_location(
    "chitin_causal_merge_test", LAB.with_name("merge.py")
)
merger = importlib.util.module_from_spec(merge_spec)
sys.modules[merge_spec.name] = merger
merge_spec.loader.exec_module(merger)


class CausalPolicyTests(unittest.TestCase):
    def test_action_conditioned_predictions(self):
        predicted = lab.predict_energy(80, -0.2, 5)
        self.assertAlmostEqual(predicted["BUILD"], 36.4)
        self.assertAlmostEqual(predicted["MINE"], 79.0)
        self.assertAlmostEqual(predicted["RETREAT"], 79.0)

    def test_four_arm_effects_are_separate(self):
        # Both selectors see same local data; trend changes only forecast arm.
        observation = {
            "energy": 78.0,
            "health": 60.0,
            "legal_actions": ("BUILD", "MINE", "RETREAT"),
        }
        decisions = {
            (p, s): lab.policy_choice(observation, -0.2, p, s)
            for p in (False, True)
            for s in (False, True)
        }
        self.assertEqual(decisions[(False, False)]["action"], "BUILD")
        self.assertEqual(decisions[(True, False)]["action"], "BUILD")
        self.assertEqual(decisions[(False, True)]["action"], "BUILD")
        self.assertEqual(decisions[(True, True)]["action"], "MINE")
        self.assertNotEqual(
            decisions[(False, True)]["used_predictions"],
            decisions[(True, True)]["used_predictions"],
        )

    def test_death_takes_priority_over_later_cutoff(self):
        journal = lab.Journal(horizon=5)
        journal.start(1, 9, 10, "BUILD", {"BUILD": 40.0}, 80.0)
        journal.execution(
            9, 10, action="BUILD", attempted=True, successful=True, moved=0.0, mined=0.0
        )
        journal.death(9, 12)
        journal.cutoff(13)
        self.assertEqual(journal.records[0]["outcome"], "death")
        self.assertTrue(journal.records[0]["execution"]["successful"])
        self.assertEqual(len(journal.records), 1)

    def test_unchosen_prediction_is_never_observed(self):
        journal = lab.Journal(horizon=5)
        journal.start(1, 9, 10, "MINE", {"BUILD": 30.0, "MINE": 60.0}, 60.0)
        journal.finish_tick(15, {9: 61.0})
        row = journal.records[0]
        self.assertEqual(row["outcome"], "observed")
        self.assertEqual(row["observed_energy"], 61.0)
        self.assertEqual(row["selected_prediction"], 60.0)
        self.assertNotIn("observed_unselected", row)

    def test_death_after_missed_deadline_is_not_attributed_to_forecast(self):
        journal = lab.Journal(horizon=5)
        journal.start(1, 9, 10, "MINE", {"MINE": 60.0}, 60.0)
        journal.death(9, 16)
        self.assertEqual(journal.records[0]["outcome"], "missed_censored")

    def test_missing_and_cutoff_are_not_deaths(self):
        journal = lab.Journal(horizon=5)
        journal.start(1, 9, 10, "MINE", {"MINE": 60.0}, 60.0)
        journal.finish_tick(15, {})
        journal.start(1, 10, 16, "MINE", {"MINE": 60.0}, 60.0)
        journal.cutoff(17)
        self.assertEqual(
            [r["outcome"] for r in journal.records],
            ["missing_censored", "cutoff_censored"],
        )

    def test_cautious_opponent_uses_only_visible_enemy(self):
        enemy = lab.local_world.SeenAgent(2, 52.0, 30.0, 70.0, 0.0, "forager")
        obs = lab.local_world.Observation(
            10,
            1,
            1,
            50.0,
            30.0,
            90.0,
            70.0,
            6.0,
            120,
            4.0,
            "forager",
            0.0,
            (),
            (enemy,),
            (),
            (),
            ("MINE", "RETREAT", "BUILD"),
        )
        reflex = lab.FactorialPolicy(0, True, True, opponent="reflex")
        cautious = lab.FactorialPolicy(0, True, True, opponent="cautious")
        self.assertEqual(reflex.select(obs, (), random.Random(1)).action, "BUILD")
        self.assertEqual(cautious.select(obs, (), random.Random(1)).action, "RETREAT")

    def test_policy_copy_has_actor_private_history_and_no_journal(self):
        prototype = lab.FactorialPolicy(0, True, True)
        first = copy.deepcopy(prototype)
        second = copy.deepcopy(prototype)
        first.previous = (10, 80.0)
        self.assertIsNone(second.previous)
        self.assertFalse(hasattr(first, "journal"))

    def test_maturity_count_unique_and_not_credited_to_founders(self):
        journal = lab.Journal()
        world = lab.MeasuredWorld(
            seed=12001,
            max_agents=60,
            episode_ticks=120,
            auto=False,
            learning=False,
            policy=lab.FactorialPolicy(0, True, True),
            journal=journal,
        )
        founder = SimpleNamespace(uid=1001, faction=0, parent=None, age=110)
        juvenile = SimpleNamespace(uid=1002, faction=0, parent=1, age=109)
        mature = SimpleNamespace(uid=1003, faction=0, parent=1, age=110)
        world.record_maturity([founder, juvenile, mature])
        world.record_maturity([founder, juvenile, mature])
        self.assertEqual(world.matured_offspring[0], 1)
        self.assertEqual([e["uid"] for e in world.maturity_events], [1003])

    def test_absent_and_expired_trend_are_labelled_reference_fallback(self):
        obs = lab.local_world.Observation(
            50,
            1,
            0,
            50.0,
            30.0,
            90.0,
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
        policy = lab.FactorialPolicy(0, True, True)
        fresh = policy.select(obs, (), random.Random(1)).forecast
        self.assertFalse(fresh["trend_available"])
        self.assertIsNone(fresh["observed_rate"])
        self.assertEqual(fresh["prediction_source"], "reference_fallback")
        policy.previous = (10, 80.0)
        stale = policy.select(obs, (), random.Random(1)).forecast
        self.assertFalse(stale["trend_available"])
        self.assertEqual(stale["prediction_source"], "reference_fallback")
        policy.previous = (40, 80.0)
        available = policy.select(obs, (), random.Random(1)).forecast
        self.assertTrue(available["trend_available"])
        self.assertEqual(available["prediction_source"], "observed_trend")

    def test_failed_build_is_counted_but_excluded_from_error_and_censor_not_zero(self):
        row = {
            "outcome": "observed",
            "execution": {"action": "BUILD", "successful": False},
            "action": "BUILD",
            "policy_override": False,
            "trend_available": True,
            "observed_energy": 70.0,
            "measured_predictions": {"BUILD": 30.0},
            "reference_predictions": {"BUILD": 31.0},
        }
        trials = []
        for p in (False, True):
            for s in (False, True):
                trials.append(
                    {
                        "seed": 1,
                        "role": 0,
                        "regime": "stable",
                        "opponent": "reflex",
                        "predictor_on": p,
                        "selector_on": s,
                        "records": [row],
                        "opportunities": 1,
                        "changed_from_reactive": 0,
                        "changed_from_reference_prediction": 0,
                        "population": 1,
                        "deaths": 0,
                        "births": 0,
                        "offspring_survived_45_ticks": 0,
                        "matured_per_founder": None,
                        "focal_extinct": False,
                        "cpu_seconds": 0.1,
                        "cpu_per_executed_tick": 0.0002,
                        "ticks_requested": 1000,
                        "ticks_completed": 500,
                        "wall_seconds": 0.2,
                        "termination": "winner",
                    }
                )
        data = {
            "status": "complete",
            "sha256_before": {"a": "b"},
            "sha256_after": {"a": "b"},
            "trials": trials,
            "seeds": [1],
            "roles": [0],
            "regimes": ["stable"],
            "opponents": ["reflex"],
            "ticks": 1000,
        }
        result = analyzer.analysis(data)
        arm = result["arms"]["P1S1"]
        self.assertEqual(arm["outcomes_and_execution"]["build_execution_failed"], 1)
        self.assertIsNone(arm["measured_forecast_mae"])
        self.assertEqual(arm["winner_early_censored"], 1)
        self.assertIsNone(
            result["paired"]["combined_minus_control"]["matured_per_founder"]["mean"]
        )
        self.assertFalse(
            result["registered_decision"]["passed_registered_observed_gates"]
        )

    def test_predictor_mae_is_paired_and_resampled_by_seed(self):
        records = []
        for seed in (1, 2):
            for p in (False, True):
                for s in (False, True):
                    observation = {
                        "outcome": "observed",
                        "execution": {"action": "MINE", "successful": False},
                        "action": "MINE",
                        "policy_override": False,
                        "trend_available": True,
                        "observed_energy": 60.0,
                        "measured_predictions": {"MINE": 61.0},
                        "reference_predictions": {"MINE": 63.0},
                    }
                    records.append(
                        {
                            "seed": seed,
                            "role": 0,
                            "regime": "stable",
                            "opponent": "reflex",
                            "predictor_on": p,
                            "selector_on": s,
                            "records": [observation],
                            "opportunities": 1,
                            "changed_from_reactive": 0,
                            "changed_from_reference_prediction": 0,
                            "population": 1,
                            "deaths": 0,
                            "births": 0,
                            "offspring_survived_45_ticks": 0,
                            "matured_per_founder": 0.0,
                            "focal_extinct": False,
                            "cpu_seconds": 0.1,
                            "cpu_per_executed_tick": 0.0001,
                            "ticks_requested": 1000,
                            "ticks_completed": 1000,
                            "wall_seconds": 0.2,
                            "termination": "cutoff",
                        }
                    )
        data = {
            "status": "complete",
            "sha256_before": {"a": "b"},
            "sha256_after": {"a": "b"},
            "trials": records,
            "seeds": [1, 2],
            "roles": [0],
            "regimes": ["stable"],
            "opponents": ["reflex"],
            "ticks": 1000,
        }
        result = analyzer.analysis(data)
        interval = result["paired_predictor_mae_by_arm_action"]["P1S1:MINE"]
        self.assertEqual(interval["mean_reference_minus_measured_mae"], 2.0)
        self.assertEqual(interval["seed_bootstrap_95_percentile"], [2.0, 2.0])
        self.assertEqual(interval["observed_executed_records"], 2)
        trial = next(
            t
            for t in records
            if t["seed"] == 1 and t["predictor_on"] and t["selector_on"]
        )
        trial["records"] = [
            {
                "tick": 10,
                "outcome": "observed",
                "execution": {"action": "BUILD", "successful": True, "child_uid": 77},
                "action": "BUILD",
                "reference_action": "MINE",
                "policy_override": False,
                "trend_available": True,
                "observed_energy": 60.0,
                "measured_predictions": {"BUILD": 61.0},
                "reference_predictions": {"BUILD": 63.0},
            }
        ]
        trial["maturity_events"] = [
            {"uid": 77, "parent_uid": 3, "faction": 0, "tick": 120}
        ]
        trial["death_events"] = []
        linked = analyzer.analysis(data)["arms"]["P1S1"][
            "prediction_change_birth_links"
        ]
        self.assertEqual(linked["executed_births"], 1)
        self.assertEqual(linked["child_reached_age_110"], 1)
        trial["maturity_events"] = []
        trial["death_events"] = [{"uid": 77, "faction": 0, "tick": 120}]
        linked = analyzer.analysis(data)["arms"]["P1S1"][
            "prediction_change_birth_links"
        ]
        self.assertEqual(linked["child_died_before_observed_110"], 1)

    def test_trial_evidence_is_append_only_and_manifest_checked(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "manifest.json"
            with (
                patch.object(lab, "trial", return_value={"result": "test"}),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                manifest = lab.run(output, [12001], 1000, [0], ["stable"], ["reflex"])
            self.assertEqual(manifest["status"], "complete")
            self.assertEqual(manifest["trial_count"], 4)
            evidence = output.parent / manifest["trials_file"]
            self.assertEqual(len(evidence.read_text(encoding="utf-8").splitlines()), 4)
            self.assertEqual(lab.sha(evidence), manifest["trials_sha256"])
            self.assertEqual(len(analyzer.load_evidence(output)["trials"]), 4)
            altered = json.loads(output.read_text(encoding="utf-8"))
            altered["sha256_before"]["analysis"] = "0" * 64
            altered["sha256_after"]["analysis"] = "0" * 64
            output.write_text(json.dumps(altered), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "analyzer hash"):
                analyzer.load_evidence(output)
            with self.assertRaises(FileExistsError):
                lab.run(output, [12001], 1000, [0], ["stable"], ["reflex"])

    def test_shard_merge_checks_provenance_and_is_order_independent(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            hashes = {k: merger.sha(p) for k, p in merger.source_paths().items()}
            sources = []
            for seed in (16001, 16002):
                shard = root / str(seed)
                shard.mkdir()
                raw = shard / "trials.jsonl"
                rows = [
                    {
                        "seed": seed,
                        "role": 0,
                        "regime": "stable",
                        "opponent": "reflex",
                        "predictor_on": p,
                        "selector_on": s,
                    }
                    for p in (False, True)
                    for s in (False, True)
                ]
                raw.write_text(
                    "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8"
                )
                manifest = {
                    "status": "complete",
                    "sha256_before": hashes,
                    "sha256_after": hashes,
                    "seeds": [seed],
                    "roles": [0],
                    "regimes": ["stable"],
                    "opponents": ["reflex"],
                    "ticks": 1000,
                    "trial_count": 4,
                    "trials_file": raw.name,
                    "trials_sha256": merger.sha(raw),
                }
                path = shard / "manifest.json"
                path.write_text(json.dumps(manifest), encoding="utf-8")
                sources.append(path)
            first = merger.merge_manifests(
                sources, root / "merged1.json", require_registered=False
            )
            second = merger.merge_manifests(
                sources[::-1], root / "merged2.json", require_registered=False
            )
            self.assertEqual(first["trial_count"], 8)
            self.assertEqual(first["seeds"], [16001, 16002])
            self.assertEqual(first["trials_sha256"], second["trials_sha256"])
            with self.assertRaises(ValueError):
                merger.merge_manifests(
                    [sources[0], sources[0]],
                    root / "bad.json",
                    require_registered=False,
                )
            with self.assertRaises(FileExistsError):
                merger.merge_manifests(
                    sources, root / "merged1.json", require_registered=False
                )
            changed = json.loads(sources[1].read_text(encoding="utf-8"))
            changed["seeds"] = [16001]
            sources[1].write_text(json.dumps(changed), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "seeds overlap"):
                merger.merge_manifests(
                    sources, root / "overlap.json", require_registered=False
                )
            self.assertFalse((root / "overlap.json").exists())
            changed["seeds"] = [16002]
            changed["sha256_before"] = dict(hashes, analysis="0" * 64)
            changed["sha256_after"] = changed["sha256_before"]
            sources[1].write_text(json.dumps(changed), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "frozen sources"):
                merger.merge_manifests(
                    sources, root / "changed.json", require_registered=False
                )
            self.assertFalse((root / "changed.json").exists())

    def test_selected_birth_is_physically_executed(self):
        journal = lab.Journal()
        policy = lab.FactorialPolicy(0, True, True)
        world = lab.MeasuredWorld(
            seed=12001,
            max_agents=60,
            episode_ticks=120,
            auto=False,
            learning=False,
            policy=policy,
            journal=journal,
        )
        actor = next(a for a in world.agents if a.faction == 0)
        for other in world.agents:
            other.x, other.y = (80.0, 55.0) if other is actor else (10.0, 10.0)
        actor.energy = 90.0
        actor.health = 70.0
        actor.age = 110
        actor.metal = lab.local_world.engine.BODY_METAL
        actor.merit = lab.local_world.engine.BIRTH_MERIT
        actor.next_decision = 0
        world.metal_initial = world.metal_total()
        world.step()
        self.assertEqual(world.gate_counts["opportunity"], 1)
        row = journal.pending[0]
        self.assertEqual(row["action"], "BUILD")
        self.assertTrue(row["execution"]["attempted"])
        self.assertTrue(row["execution"]["successful"])
        self.assertIn(row["execution"]["child_uid"], world._alive)
        self.assertEqual(world._alive[row["execution"]["child_uid"]].parent, actor.uid)
        self.assertEqual(actor.births, 1)
        for _ in range(5):
            world.step()
        self.assertEqual(journal.records[0]["outcome"], "observed")
        self.assertIn("observed_energy", journal.records[0])
        self.assertTrue(journal.records[0]["subsequent_decisions"])

    def test_history_changes_real_choice_and_birth_in_paired_worlds(self):
        worlds = []
        for old_energy in (80.0, 76.0):
            journal = lab.Journal()
            policy = lab.FactorialPolicy(0, True, True)
            world = lab.MeasuredWorld(
                seed=12002,
                max_agents=60,
                episode_ticks=120,
                auto=False,
                learning=False,
                policy=policy,
                journal=journal,
            )
            actor = next(a for a in world.agents if a.faction == 0)
            for other in world.agents:
                other.x, other.y = (80.0, 55.0) if other is actor else (10.0, 10.0)
            actor.energy, actor.health, actor.age = 78.2, 70.0, 110
            actor.metal = lab.local_world.engine.BODY_METAL
            actor.merit = lab.local_world.engine.BIRTH_MERIT
            actor.next_decision = 0
            world.tick = world.episode_tick = 20
            world.metal_initial = world.metal_total()
            private_policy = copy.deepcopy(policy)
            private_policy.previous = (10, old_energy)
            world._local_policies[actor.uid] = private_policy
            world.step()
            worlds.append((world, actor, journal))
        declining, rising = worlds
        self.assertEqual(
            declining[2].pending[0]["visible"]["observation"],
            rising[2].pending[0]["visible"]["observation"],
        )
        self.assertNotEqual(
            declining[2].pending[0]["prior"], rising[2].pending[0]["prior"]
        )
        self.assertNotEqual(
            declining[2].pending[0]["predictions"]["BUILD"],
            rising[2].pending[0]["predictions"]["BUILD"],
        )
        self.assertEqual(declining[2].pending[0]["action"], "MINE")
        self.assertEqual(declining[2].pending[0]["reference_action"], "BUILD")
        self.assertEqual(rising[2].pending[0]["action"], "BUILD")
        self.assertEqual(declining[1].births, 0)
        self.assertEqual(rising[1].births, 1)
        self.assertTrue(rising[2].pending[0]["execution"]["successful"])
        child_uid = rising[2].pending[0]["execution"]["child_uid"]
        self.assertGreater(declining[1].energy, rising[1].energy)
        for _ in range(45):
            declining[0].step()
            rising[0].step()
        self.assertGreaterEqual(rising[0].offspring_survived_45_ticks[0], 1)
        for _ in range(65):
            rising[0].step()
        self.assertIn(child_uid, [e["uid"] for e in rising[0].maturity_events])


if __name__ == "__main__":
    unittest.main()
