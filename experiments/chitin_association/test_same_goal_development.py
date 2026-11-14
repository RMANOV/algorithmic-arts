import hashlib
import math
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from experiments.chitin_association import experiment as base
from experiments.chitin_association import same_goal_development as candidate


class ArrivalLatchTests(unittest.TestCase):
    def test_old_same_goal_oscillates_after_visit_candidate_settles(self):
        case = candidate.CASES[4]
        old = candidate.run_case(261111100, case, "D1")
        new = candidate.run_case(261111100, case, "D2")
        self.assertTrue(old["visited_all_each_revision"])
        self.assertEqual(sum(old["late_nonzero_moves_last100"].values()), 200)
        self.assertTrue(new["visited_all_each_revision"])
        self.assertEqual(sum(new["late_nonzero_moves_last100"].values()), 0)
        self.assertLess(sum(new["spent_energy"].values()), sum(old["spent_energy"].values()))

    def test_hold_invokes_native_move_and_retains_separation_energy(self):
        world, goals, _ = base.pair_setup(261111100, "same_goal", "D0")
        actor, other = world.agents
        actor.x, actor.y = goals[actor.uid]
        other.x, other.y = actor.x+0.1, actor.y
        world._rebuild_grid()
        controller = candidate.ArrivalController("D2", goal_key=(0, tuple(goals[actor.uid])), visited=True)
        original = base.engine.BattleWorld._move
        calls = []
        def tracked(w, a):
            calls.append(a.uid)
            return original(w, a)
        with patch.object(base.engine.BattleWorld, "_move", tracked):
            row = controller.step(world, actor, goals[actor.uid], 0, 0)
        self.assertEqual(calls, [actor.uid])
        self.assertEqual(row["proposed_target"], row["before"][:2])
        self.assertGreater(row["path_increment"], 0)
        self.assertGreater(row["energy_spent"], 0)

    def test_goal_revision_or_coordinates_resumes_seek(self):
        world, goals, _ = base.pair_setup(261111100, "same_goal", "D0")
        actor = world.agents[0]
        controller = candidate.ArrivalController("D2")
        controller.target(world, actor, goals[actor.uid], 0, 0)
        controller.visited = True; controller.waypoint = ((1, 1), 1000)
        changed = (goals[actor.uid][0]+5, goals[actor.uid][1])
        row = controller.step(world, actor, changed, 1, 1)
        self.assertEqual(row["state_before"], "SEEK")
        self.assertFalse(row["visited_before"])
        self.assertIsNone(controller.waypoint)
        controller.visited = True
        controller.target(world, actor, changed, 2, 2)
        self.assertFalse(controller.visited)
        controller.visited = True
        controller.target(world, actor, (changed[0]+1, changed[1]), 2, 3)
        self.assertFalse(controller.visited)

    def test_visiting_is_not_residency(self):
        world, goals, _ = base.pair_setup(261111100, "same_goal", "D0")
        actor = world.agents[0]
        controller = candidate.ArrivalController("D2", goal_key=(0, tuple(goals[actor.uid])), visited=True)
        row = controller.step(world, actor, goals[actor.uid], 0, 0)
        self.assertTrue(row["visited_once"])
        self.assertFalse(row["resident_now"])
        self.assertTrue(row["waiting_if_residency_required"])

    def test_d0_d1_motion_matches_frozen_runner(self):
        for geometry in base.PAIR_GEOMETRIES:
            for arm in ("D0", "D1"):
                old = []; new = []
                base.run_pair(261111100, geometry, arm, 50, old.append)
                candidate.run_case(261111100, candidate.Case("parity", geometry), arm, 50, new.append)
                motion = [x for x in new if x["type"] == "motion"]
                self.assertEqual(len(old[0]["rows"]), len(motion))
                for a, b in zip(old[0]["rows"], motion):
                    for field in ("tick", "uid", "goal", "proposed_target", "before", "after", "heading", "waypoint_active"):
                        self.assertEqual(a[field], b[field], (geometry, arm, field))

    def test_ledger_and_group_calls(self):
        rows = []
        result = candidate.run_case(261111101, candidate.CASES[8], "D2", horizon=30, emit=rows.append)
        motion = [r for r in rows if r["type"] == "motion"]
        self.assertEqual(result["totals"]["movement_calls"], 6*30)
        self.assertEqual(len(motion), 6*30)
        for uid, debit in result["native_energy_debit"].items():
            self.assertAlmostEqual(debit, result["spent_energy"][uid], places=12)
        self.assertTrue(all(math.isfinite(r["minimum_gap_after_move"]) for r in motion))

    def test_protocol_excludes_heldout(self):
        p = candidate.protocol()
        self.assertEqual(p["runs"], 144)
        self.assertEqual(len(p["cases"]), 12)
        self.assertFalse(set(p["seeds"]) & set(p["held_out_seeds_forbidden"]))

    def test_frozen_sources_unchanged(self):
        repo = base.HERE.parents[1]
        paths = [base.HERE/"experiment.py", *base.REFERENCE.rglob("*.py")]
        for path in paths:
            rel = path.relative_to(repo)
            original = subprocess.check_output(["git", "-C", str(repo), "show", "00f3a4c:"+str(rel)])
            self.assertEqual(hashlib.sha256(path.read_bytes()).digest(), hashlib.sha256(original).digest())


if __name__ == "__main__":
    unittest.main()
