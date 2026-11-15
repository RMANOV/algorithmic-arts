import copy
import json
import random
import sys
import tempfile
import unittest
import tkinter as tk
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "CHITIN"))
import battle_evolution as engine
import imperial

try:
    import local_empire as experiment
except ModuleNotFoundError as exc:
    if exc.name != "local_empire":
        raise
    experiment = None


class LocalEmpireTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(experiment, "local empire experiment is not implemented")
        self.world = experiment.LocalImperialWorld(seed=771, auto=False, learning=False)
        self.actor = self.world.agents[0]
        for other in self.world.agents[1:]:
            other.x, other.y = 90.0, 50.0
            other.next_decision = 1000
        self.actor.x, self.actor.y = 10.0, 10.0
        self.actor.health, self.actor.metal = 70.0, 8.0
        self.world.nodes = [
            engine.Node(10.0, 10.0, 20.0, 20.0),
            engine.Node(25.0, 10.0, 20.0, 20.0),
        ]
        self.world.hazards = []
        self.world._rebuild_grid()
        self.world.metal_initial = self.world.metal_total()

    def test_operations_require_real_contact_and_conserve_metal(self):
        w, a = self.world, self.actor
        base = w.found_base(a, w.nodes[0])
        self.assertIsNotNone(base)
        before = w.metal_total()
        a.x = 30.0
        self.assertEqual(w.contact_deposit(a, base.id, 2.0), 0.0)
        self.assertFalse(w.contact_claim(a, base.id, "mission", 1.0))
        self.assertEqual(w.contact_withdraw(a, base.id, 1.0), 0.0)
        a.x = 10.0
        self.assertEqual(w.contact_deposit(a, base.id, 2.0), 2.0)
        self.assertTrue(w.contact_claim(a, base.id, "mission", 1.0))
        self.assertFalse(w.contact_claim(a, base.id, "other", 1.5))
        self.assertEqual(w.contact_withdraw(a, base.id, 1.0, "mission"), 1.0)
        self.assertAlmostEqual(w.metal_total(), before)

    def test_goal_recovery_requires_contact_with_a_written_record(self):
        w, a = self.world, self.actor
        base = w.found_base(a, w.nodes[0])
        receiver = w.agents[1]
        receiver.faction = a.faction
        receiver.x, receiver.y = 70.0, 50.0
        goal = experiment.Goal("found", 25.0, 10.0, w.tick, w.tick + 100)
        self.assertTrue(w.write_goal(a, base.id, goal))
        self.assertIsNone(w.received_goal(receiver))
        w._die(a)
        self.assertIsNone(w.received_goal(receiver))
        receiver.x, receiver.y = base.x, base.y
        self.assertEqual(w.received_goal(receiver), goal)
        w.tick = goal.deadline + 1
        self.assertIsNone(w.received_goal(receiver))

    def test_unwritten_goal_is_not_inherited_by_death(self):
        w, a = self.world, self.actor
        receiver = w.agents[1]
        receiver.faction = a.faction
        receiver.x, receiver.y = a.x, a.y
        a.next_decision = 0
        w._rebuild_grid()
        w._choose(a, w._sense(a))
        w._die(a)
        self.assertIsNone(w.received_goal(receiver))

    def test_hidden_base_does_not_change_snapshot_or_choice(self):
        first = self.world
        second = copy.deepcopy(first)
        second.bases.append(imperial.Base(888, 2, 88.0, 50.0))
        o1 = first._sense(first.agents[0])
        o2 = second._sense(second.agents[0])
        self.assertEqual(o1, o2)
        p1 = copy.deepcopy(first.policy)
        p2 = copy.deepcopy(second.policy)
        self.assertEqual(
            p1.select(o1, (), random.Random(9)), p2.select(o2, (), random.Random(9))
        )

    def test_natural_step_founds_base_and_saves_reserve(self):
        w, a = self.world, self.actor
        a.next_decision = 0
        for _ in range(35):
            w.step()
            if any(base.owner == a.faction for base in w.bases):
                break
        own = [base for base in w.bases if base.owner == a.faction]
        self.assertTrue(own, "actual physical run should establish a local base")
        for _ in range(20):
            w.step()
        self.assertGreaterEqual(w.stats["imperial_metal_deposited"], 1.0)
        self.assertAlmostEqual(w.metal_total(), w.metal_initial, places=7)

    def test_goal_becomes_action_only_after_visiting_base(self):
        w, a = self.world, self.actor
        base = w.found_base(a, w.nodes[0])
        goal = experiment.Goal("found", 25.0, 10.0, w.tick, w.tick + 100)
        self.assertTrue(w.write_goal(a, base.id, goal))
        receiver = w.agents[1]
        receiver.faction = a.faction
        receiver.health, receiver.metal = 70.0, 5.0
        receiver.x, receiver.y = 50.0, 10.0
        far = w._sense(receiver)
        self.assertIsNone(far.received_goal)
        receiver.x, receiver.y = 10.0, 10.0
        near = w._sense(receiver)
        self.assertEqual(near.received_goal, goal)
        policy = experiment.LocalImperialPolicy()
        policy.select(near, (), random.Random(42))
        self.assertEqual(policy.goal, goal)

    def test_successor_physically_completes_recorded_goal_after_death(self):
        w, a = self.world, self.actor
        base = w.found_base(a, w.nodes[0])
        goal = experiment.Goal("found", 25.0, 10.0, w.tick, w.tick + 200)
        self.assertTrue(w.write_goal(a, base.id, goal))
        successor = w.agents[1]
        successor.faction = a.faction
        successor.x, successor.y = base.x, base.y
        successor.energy, successor.health, successor.metal = 85.0, 70.0, 6.0
        for other in w.agents:
            other.next_decision = 1000
            other.target = None
        successor.next_decision = 0
        w._die(a)
        w.metal_initial = w.metal_total()
        for _ in range(150):
            w.step()
            if any(abs(b.x - 25.0) < 1e-8 and abs(b.y - 10.0) < 1e-8 for b in w.bases):
                break
        self.assertTrue(
            any(abs(b.x - 25.0) < 1e-8 and abs(b.y - 10.0) < 1e-8 for b in w.bases)
        )
        self.assertTrue(
            any(
                e["kind"] == "found_succeeded" and e["uid"] == successor.uid
                for e in w.local_events
            )
        )
        self.assertAlmostEqual(w.metal_total(), w.metal_initial, places=7)

    def test_claims_expire_and_wrong_actor_cannot_withdraw(self):
        w, a = self.world, self.actor
        base = w.found_base(a, w.nodes[0])
        self.assertEqual(w.contact_deposit(a, base.id, 3.0), 3.0)
        self.assertTrue(w.contact_claim(a, base.id, "reserved", 2.0))
        other = w.agents[1]
        other.faction, other.x, other.y = a.faction, a.x, a.y
        self.assertEqual(w.contact_withdraw(other, base.id, 2.0, "reserved"), 0.0)
        a.next_decision = other.next_decision = 1000
        w.tick += experiment.CLAIM_TTL
        w.step()
        self.assertNotIn("reserved", base.claims)
        self.assertEqual(base.available, 3.0)

    def test_completed_goal_is_not_readopted_from_stale_base_record(self):
        w, a = self.world, self.actor
        base = w.found_base(a, w.nodes[0])
        goal = experiment.Goal("found", base.x, base.y, w.tick, w.tick + 100)
        self.assertTrue(w.write_goal(a, base.id, goal))
        policy = experiment.LocalImperialPolicy()
        policy.select(w._sense(a), (), random.Random(7))
        self.assertNotEqual(policy.goal, goal)

    def test_visible_options_are_ranked_without_hidden_sites(self):
        policy = experiment.LocalImperialPolicy(strategy="optionality")
        obs = self.world._sense(self.actor)
        selected = policy._choose_site(obs)
        hidden = copy.deepcopy(self.world)
        hidden.nodes.append(engine.Node(85.0, 50.0, 30.0, 30.0))
        self.assertEqual(selected, policy._choose_site(hidden._sense(hidden.agents[0])))

    def test_optionality_selects_known_site_with_more_known_options(self):
        w, a = self.world, self.actor
        a.x, a.y = 50.0, 30.0
        w.nodes = [
            engine.Node(40.0, 30.0, 10.0, 10.0),
            engine.Node(63.0, 30.0, 10.0, 10.0),
            engine.Node(38.0, 30.0, 10.0, 10.0),
            engine.Node(40.0, 32.0, 10.0, 10.0),
        ]
        obs = w._sense(a)
        first = experiment.LocalImperialPolicy("imperial")._choose_site(obs)
        options = experiment.LocalImperialPolicy("optionality")._choose_site(obs)
        self.assertEqual((first.x, first.y), (40.0, 30.0))
        self.assertNotEqual((options.x, options.y), (first.x, first.y))

    def test_optionality_does_not_count_sites_too_close_to_new_base(self):
        w, a = self.world, self.actor
        a.x, a.y = 50.0, 30.0
        points = [
            (59.6, 20.2),
            (43.9, 34.1),
            (57.4, 41.3),
            (62.2, 16.8),
            (53.4, 35.5),
            (50.2, 19.7),
            (49.2, 16.9),
            (51.5, 23.6),
        ]
        w.nodes = [engine.Node(x, y, 10.0, 10.0) for x, y in points]
        selected = experiment.LocalImperialPolicy("optionality")._choose_site(
            w._sense(a)
        )
        self.assertEqual((selected.x, selected.y), (43.9, 34.1))

    def test_rejected_foundation_invalidates_local_goal_and_avoids_repeat(self):
        w, a = self.world, self.actor
        goal = experiment.Goal("found", 25.0, 10.0, w.tick, w.tick + 200)
        policy = experiment.LocalImperialPolicy()
        policy.goal = goal
        w._local_policies[a.uid] = policy
        # Obstacle is consulted by the engine only at the attempted contact.
        w.bases.append(imperial.Base(900, 2, 34.0, 10.0))
        a.x, a.y = 25.0, 10.0
        w._imperial_intents[a.uid] = {"kind": "found", "target": [25.0, 10.0]}
        w._execute_intent(a)
        self.assertEqual(w.local_events[-1]["kind"], "found_rejected")
        self.assertIsNone(policy.goal)
        self.assertIn((25.0, 10.0), policy.rejected)
        obs = w._sense(a)
        policy.select(obs, (), random.Random(1))
        self.assertTrue(
            policy.goal is None or (policy.goal.x, policy.goal.y) != (25.0, 10.0)
        )

    def test_visible_moving_node_at_contact_can_found_without_teleport(self):
        w, a = self.world, self.actor
        policy = experiment.LocalImperialPolicy()
        policy.goal = experiment.Goal("found", 25.0, 10.0, w.tick, w.tick + 100)
        w._local_policies[a.uid] = policy
        # The node has shifted since the target was memorized, but remains
        # within the actor's actual founding reach at the decision boundary.
        w.nodes[1].x = 25.5
        a.x, a.y = 24.5, 10.0
        w._imperial_intents[a.uid] = {"kind": "found", "target": [25.0, 10.0]}
        w._execute_intent(a)
        self.assertTrue(any(abs(b.x - 25.5) < 1e-8 for b in w.bases))

    def test_goal_does_not_suppress_reproduction_with_energy_reserve(self):
        w, a = self.world, self.actor
        a.energy, a.health, a.age, a.metal, a.merit = 80.0, 70.0, 120, 6.0, 4.0
        policy = experiment.LocalImperialPolicy()
        policy.goal = experiment.Goal("found", 25.0, 10.0, w.tick, w.tick + 100)
        decision = policy.select(w._sense(a), (), random.Random(1))
        self.assertEqual(decision.action, "BUILD")
        self.assertIsNotNone(policy.goal)
        w._local_policies[a.uid] = policy
        w._choose(a, w._sense(a))
        w._build(a)
        self.assertEqual(a.births, 1)
        self.assertIsNotNone(policy.goal)

    def test_reproduction_yields_to_visible_nearby_enemy(self):
        w, a = self.world, self.actor
        a.energy, a.health, a.age, a.metal, a.merit = 80.0, 70.0, 120, 6.0, 4.0
        enemy = w.agents[-1]
        enemy.x, enemy.y = a.x + 1.0, a.y
        w._rebuild_grid()
        decision = experiment.LocalImperialPolicy().select(
            w._sense(a), (), random.Random(1)
        )
        self.assertEqual(decision.action, "RETREAT")

    def test_composed_world_has_instinct_imperial_and_ooda(self):
        self.assertTrue(
            hasattr(experiment, "IntegratedWorld"), "integrated world is missing"
        )
        journal = experiment.ImperialJournal()
        policy = experiment.CombinedPolicy(
            ooda_faction=1, instinct_faction=0, strategy="mixed"
        )
        world = experiment.IntegratedWorld(
            seed=771, auto=False, learning=False, policy=policy, journal=journal
        )
        focal = next(a for a in world.agents if a.faction == 1)
        instinct = next(a for a in world.agents if a.faction == 0)
        optional = next(a for a in world.agents if a.faction == 4)
        for a in world.agents:
            a.x, a.y = (90.0, 50.0)
            a.next_decision = 1000
        focal.x, focal.y = 20.0, 20.0
        focal.energy, focal.health, focal.age, focal.metal, focal.merit = (
            80.0,
            70.0,
            120,
            6.0,
            4.0,
        )
        focal.next_decision = 0
        world.hazards = []
        world._rebuild_grid()
        world.metal_initial = world.metal_total()
        world.step()
        self.assertEqual(journal.evaluations, 1)
        self.assertIsNotNone(journal.pending[0]["execution"])
        # Each actor gets a private policy with a locally selected strategy.
        world._choose(instinct, world._sense(instinct))
        world._choose(optional, world._sense(optional))
        self.assertIsNot(
            world._local_policies[focal.uid], world._local_policies[optional.uid]
        )
        self.assertEqual(
            world._local_policies[optional.uid].empire.strategy, "optionality"
        )
        self.assertFalse(world._local_policies[instinct.uid].uses_empire)

    def test_integrated_native_gui_uses_all_modes_and_exports_journal(self):
        self.assertTrue(
            hasattr(experiment, "IntegratedApp"), "integrated GUI is missing"
        )
        root = tk.Tk()
        root.withdraw()
        app = experiment.IntegratedApp(
            seed=771,
            max_agents=60,
            root=root,
            focal_faction=1,
            instinct_faction=0,
            strategy="mixed",
        )
        try:
            if app._after:
                root.after_cancel(app._after)
                app._after = None
            root.deiconify()
            root.update()
            world = app.world
            self.assertIsInstance(world, experiment.IntegratedWorld)
            self.assertIn("OODA + IMPERIAL + INSTINCT", root.title())
            focal = next(a for a in world.agents if a.faction == 1)
            for a in world.agents:
                a.x, a.y = 90.0, 50.0
                a.next_decision = 1000
            focal.x, focal.y = 20.0, 20.0
            focal.energy, focal.health, focal.age, focal.metal, focal.merit = (
                80.0,
                70.0,
                120,
                6.0,
                4.0,
            )
            focal.next_decision = 0
            world.hazards = []
            world._rebuild_grid()
            world.metal_initial = world.metal_total()
            world.step()
            app.draw()
            self.assertEqual(app.journal.evaluations, 1)
            self.assertIn("BASE HANDOFF ONLY", app.metrics_label.cget("text"))
            self.assertRegex(app.clock_label.cget("text"), r"^\d{2}:\d{2}:\d{2}$")
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "observed.json"
                before = copy.deepcopy(world.snapshot())
                with patch(
                    "tkinter.filedialog.asksaveasfilename", return_value=str(path)
                ):
                    app._key(SimpleNamespace(keysym="e"))
                payload = json.loads(path.read_text(encoding="utf8"))
                self.assertEqual(payload["ooda_session"]["evaluations"], 1)
                self.assertEqual(payload["instinct_faction"], 0)
                self.assertEqual(payload["strategy"], "mixed")
                self.assertNotIn("missions", payload["world"]["imperial"])
                self.assertFalse(
                    payload["world"]["imperial"]["legacy_missions_enabled"]
                )
                self.assertTrue(payload["world"]["imperial"]["local_imperial_enabled"])
                self.assertIn("bases", payload["world"]["imperial"])
                self.assertIn("base_goals", payload)
                self.assertIn("local_events", payload)
                self.assertEqual(world.snapshot(), before)
        finally:
            if app._after:
                root.after_cancel(app._after)
                app._after = None
            app.close()

    def test_integrated_history_changes_executed_action_without_losing_goal(self):
        branches = []
        for old_energy in (80.0, 76.0):
            self.assertTrue(
                hasattr(experiment, "ImperialJournal"),
                "imperial comparison journal is missing",
            )
            journal = experiment.ImperialJournal()
            policy = experiment.CombinedPolicy(
                ooda_faction=1, instinct_faction=0, strategy="mixed"
            )
            w = experiment.IntegratedWorld(
                seed=12002, auto=False, learning=False, policy=policy, journal=journal
            )
            actor = next(a for a in w.agents if a.faction == 1)
            for other in w.agents:
                other.x, other.y = (80.0, 55.0) if other is actor else (10.0, 10.0)
                other.next_decision = 1000
            actor.energy, actor.health, actor.age, actor.metal, actor.merit = (
                78.2,
                70.0,
                110,
                6.0,
                4.0,
            )
            actor.next_decision = 0
            w.hazards = []
            w.tick = w.episode_tick = 20
            w._rebuild_grid()
            w.metal_initial = w.metal_total()
            private = copy.deepcopy(policy)
            private.ooda.previous = (10, old_energy)
            w._local_policies[actor.uid] = private
            w.step()
            branches.append((w, actor, journal))
        decline, rise = branches
        self.assertEqual(
            decline[2].pending[0]["visible"]["observation"],
            rise[2].pending[0]["visible"]["observation"],
        )
        self.assertEqual(decline[2].pending[0]["action"], "MINE")
        self.assertEqual(rise[2].pending[0]["action"], "BUILD")
        self.assertTrue(rise[2].pending[0]["execution"]["successful"])
        self.assertIsNotNone(decline[2].pending[0]["execution"])
        self.assertEqual(rise[1].births, 1)
        self.assertEqual(decline[2].imperial_changed_action, 1)
        self.assertEqual(decline[2].pending[0]["imperial_proposed_action"], "BUILD")
        self.assertEqual(rise[2].imperial_changed_action, 0)

    def test_integrated_gui_preserves_policy_and_journal_across_transitions(self):
        root = tk.Tk()
        root.withdraw()
        app = experiment.IntegratedApp(
            seed=771,
            max_agents=60,
            root=root,
            focal_faction=1,
            instinct_faction=0,
            strategy="mixed",
        )
        try:
            if app._after:
                root.after_cancel(app._after)
                app._after = None
            root.deiconify()
            root.update()
            world = app.world
            for a in world.agents:
                if a.faction != 1:
                    a.health = 0
            world.hazards = []
            world.step()
            self.assertEqual(world.terminal_winner, 1)
            app.frame()
            if app._after:
                root.after_cancel(app._after)
                app._after = None
            self.assertEqual(world.episode, 2)
            self.assertIsInstance(world.policy, experiment.CombinedPolicy)
            self.assertEqual(world.policy.strategy, "mixed")
            self.assertIs(world.journal, app.journal)
            for a in world.agents:
                a.health = 0
            world.hazards = []
            world.step()
            app.frame()
            if app._after:
                root.after_cancel(app._after)
                app._after = None
            self.assertIsNot(world, app.world)
            self.assertIsInstance(app.world, experiment.IntegratedWorld)
            self.assertIs(app.world.journal, app.journal)
            self.assertEqual(app.world.policy.strategy, "mixed")
            self.assertIsNone(app.error)
        finally:
            if app._after:
                root.after_cancel(app._after)
                app._after = None
            app.close()

    def test_integrated_records_target_only_change_separately(self):
        class TargetPolicy:
            predictor_on = selector_on = True

            def select(self, obs, memory, rng):
                return experiment.local.Decision(
                    "MINE",
                    (12.0, 10.0),
                    "target experiment",
                    {
                        "lab_gate": "opportunity",
                        "imperial_proposed_action": "MINE",
                        "imperial_proposed_target": [11.0, 10.0],
                        "reactive_action": "MINE",
                        "reference_action": "MINE",
                        "observed_rate": 0.0,
                        "prior": (0, obs.energy),
                        "trend_available": True,
                        "prediction_source": "observed_trend",
                        "predictions": {"MINE": obs.energy},
                        "measured_predictions": {"MINE": obs.energy},
                        "reference_predictions": {"MINE": obs.energy},
                        "proposed_action": "MINE",
                    },
                )

        journal = experiment.ImperialJournal()
        w = experiment.IntegratedWorld(
            seed=771, auto=False, learning=False, policy=TargetPolicy(), journal=journal
        )
        actor = w.agents[0]
        actor.x, actor.y = 10.0, 10.0
        w._rebuild_grid()
        w._choose(actor, w._sense(actor))
        row = journal.pending[0]
        self.assertEqual(journal.imperial_changed_action, 0)
        self.assertEqual(journal.imperial_changed_target, 1)
        self.assertTrue(row["changed_from_imperial"])
        self.assertTrue(row["changed_imperial_target"])
        self.assertFalse(row["changed_imperial_action"])

    def test_full_step_ignores_unseen_goal_and_base(self):
        first = self.world
        second = copy.deepcopy(first)
        second.bases.append(imperial.Base(888, 2, 88.0, 50.0))
        second.base_goals[888] = experiment.Goal("found", 90.0, 50.0, 0, 100)
        second.metal_initial = second.metal_total()
        for world in (first, second):
            world.step()
        a, b = first.agents[0], second.agents[0]
        self.assertEqual(
            (a.action, a.target, a.trace["reason"]),
            (b.action, b.target, b.trace["reason"]),
        )

    def test_native_empire_app_survives_victory_and_extinction(self):
        self.assertTrue(
            hasattr(experiment, "EmpireApp"), "native local imperial app is missing"
        )
        previous = engine.BattleWorld
        engine.BattleWorld = partial(
            experiment.LocalImperialWorld, auto=False, learning=False
        )
        root = tk.Tk()
        root.withdraw()
        app = experiment.EmpireApp(seed=771, max_agents=60, root=root)
        try:
            if app._after:
                root.after_cancel(app._after)
                app._after = None
            root.deiconify()
            root.update()
            self.assertIn("LOCAL IMPERIAL", root.title())
            world = app.world
            for actor in world.agents:
                if actor.faction != 1:
                    actor.health = 0
            world.hazards = []
            world.step()
            app.frame()
            if app._after:
                root.after_cancel(app._after)
                app._after = None
            self.assertEqual(world.episode, 2)
            self.assertIn("WINS", app._notice)
            self.assertRegex(app.clock_label.cget("text"), r"^\d{2}:\d{2}:\d{2}$")
            current = app.world
            for actor in current.agents:
                actor.health = 0
            current.hazards = []
            current.step()
            app.frame()
            if app._after:
                root.after_cancel(app._after)
                app._after = None
            self.assertIsInstance(app.world, experiment.LocalImperialWorld)
            self.assertIsNot(app.world, current)
            self.assertIsNone(app.error)
        finally:
            engine.BattleWorld = previous
            if app._after:
                root.after_cancel(app._after)
                app._after = None
            app.close()


if __name__ == "__main__":
    unittest.main()
