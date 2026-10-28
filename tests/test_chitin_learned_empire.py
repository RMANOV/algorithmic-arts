import importlib
import copy
import random
import sys
import json
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "CHITIN"))
try:
    learned_empire = importlib.import_module("learned_empire")
except ModuleNotFoundError as exc:
    if exc.name != "learned_empire":
        raise
    learned_empire = None


class LearnedEmpireTests(unittest.TestCase):
    def test_cold_start_uses_imperial_choice_without_privileged_prediction(self):
        self.assertIsNotNone(learned_empire, "learned empire mode is not implemented")
        world = learned_empire.LearnedImperialWorld(
            seed=4821, auto=False, learning=False
        )
        actor = next(a for a in world.agents if a.faction == 1)
        world._rebuild_grid()
        observation = world._sense(actor)
        policy = learned_empire.LearnedCombinedPolicy()
        imperial = learned_empire.empire.LocalImperialPolicy("imperial")
        seed = 740
        expected = imperial.select(
            observation, world.memory_for(actor.uid), random.Random(seed)
        )
        actual = policy.select(
            observation, world.memory_for(actor.uid), random.Random(seed)
        )
        self.assertEqual(
            (actual.action, actual.target), (expected.action, expected.target)
        )
        self.assertEqual(actual.forecast["learned"]["model_status"], "unknown")
        self.assertIsNone(actual.forecast["learned"]["predicted_build_energy"])

    def controlled_world(self):
        world = learned_empire.LearnedImperialWorld(
            seed=4821, auto=False, learning=False
        )
        actor = next(a for a in world.agents if a.faction == 1)
        for other in world.agents:
            if other is not actor:
                other.x, other.y = 90.0, 50.0
                other.next_decision = 10000
        actor.x, actor.y = 10.0, 10.0
        actor.health, actor.energy, actor.age = 70.0, 90.0, 110
        actor.metal = learned_empire.engine.BODY_METAL + 2
        actor.merit = learned_empire.engine.BIRTH_MERIT + 1
        actor.last_birth = -1000
        world.hazards = []
        world.nodes = [
            learned_empire.engine.Node(10.0, 10.0, 20.0, 20.0),
            learned_empire.engine.Node(28.0, 10.0, 20.0, 20.0),
        ]
        world._rebuild_grid()
        world.metal_initial = world.metal_total()
        return world, actor

    def test_two_real_births_train_private_model_and_affect_physical_action(self):
        world, actor = self.controlled_world()
        for index in range(2):
            world.tick = 230 * index
            actor.health, actor.energy, actor.age = 70.0, 90.0, 110 + 230 * index
            actor.metal = learned_empire.engine.BODY_METAL + 2
            actor.merit = learned_empire.engine.BIRTH_MERIT + 1
            actor.pending_birth = None
            actor.next_decision = 0
            world._choose(actor, world._sense(actor))
            self.assertEqual(actor.action, "BUILD")
            old_births = actor.births
            world._build(actor)
            self.assertEqual(actor.births, old_births + 1)
        personal = world._local_policies[actor.uid]
        self.assertEqual(personal.learner.samples_count(world.tick), 2)
        self.assertEqual(world.session.counts["accepted_own_samples"], 2)
        other = next(
            a for a in world.agents if a is not actor and a.faction == actor.faction
        )
        world._rebuild_grid()
        world._choose(other, world._sense(other))
        self.assertIsNot(
            world._local_policies[actor.uid], world._local_policies[other.uid]
        )
        self.assertEqual(
            world._local_policies[other.uid].learner.samples_count(world.tick), 0
        )
        self.assertEqual(other.forecast["local"]["learned"]["model_status"], "unknown")
        # This configured preference is a decision goal, not a seeded physics
        # model: both samples above came from actual engine executions.
        personal.learner.post_build_goal = 30.0
        world.tick += 230
        actor.health, actor.energy, actor.age = 70.0, 74.0, 600
        actor.metal = learned_empire.engine.BODY_METAL + 2
        actor.merit = learned_empire.engine.BIRTH_MERIT + 1
        actor.pending_birth = None
        world._choose(actor, world._sense(actor))
        details = actor.forecast["local"]["learned"]
        self.assertEqual(details["model_status"], "observed")
        self.assertTrue(details["integration_applied"])
        self.assertTrue(details["changed_imperial_action"])
        self.assertEqual(details["imperial_action"], "MINE")
        self.assertEqual(actor.action, "BUILD")
        # The displaced MINE proposal carries a found-base intent; it must not
        # be executed alongside the learned BUILD action.
        self.assertNotIn("kind", world._imperial_intents[actor.uid])
        base_count = len(world.bases)
        before = actor.births
        world._build(actor)
        self.assertEqual(actor.births, before + 1)
        self.assertEqual(len(world.bases), base_count)
        self.assertGreaterEqual(world.session.counts["changed_with_attempt"], 1)
        self.assertGreaterEqual(world.session.counts["changed_with_effect"], 1)
        self.assertGreaterEqual(world.session.counts["accepted_own_samples"], 3)

    def test_actual_world_step_delivers_own_successful_feedback(self):
        world, actor = self.controlled_world()
        actor.next_decision = 0
        world.step()
        personal = world._local_policies[actor.uid]
        self.assertEqual(actor.births, 1)
        self.assertEqual(personal.learner.samples_count(world.tick), 1)
        self.assertEqual(world.session.counts["accepted_own_samples"], 1)
        self.assertEqual(world.session.feedback[-1]["actor_uid"], actor.uid)
        child = world._alive[actor.pending_birth]
        child_policy = world._local_policies[child.uid]
        self.assertEqual(child_policy.learner.owner_uid, child.uid)
        self.assertEqual(child_policy.learner.samples_count(world.tick), 1)
        self.assertEqual(child_policy.learner.samples[0].origin, "contact")
        self.assertEqual(child_policy.learner.samples[0].actor_uid, actor.uid)
        self.assertEqual(personal.learner.samples[0].origin, "own")
        self.assertEqual(world.session.counts["contact_deliveries"], 1)
        contact = world.session.snapshot()["contacts"][-1]
        self.assertEqual(
            (contact["sender_uid"], contact["recipient_uid"]), (actor.uid, child.uid)
        )
        self.assertEqual(contact["provenance"], "contact")
        self.assertNotIn("child_energy", contact)

    def test_trained_decision_ignores_selected_unseen_world_changes(self):
        world, actor = self.controlled_world()
        for index in range(2):
            world.tick = 230 * index
            actor.health, actor.energy, actor.age = 70.0, 90.0, 110 + 230 * index
            actor.metal = learned_empire.engine.BODY_METAL + 2
            actor.merit = learned_empire.engine.BIRTH_MERIT + 1
            actor.pending_birth = None
            actor.next_decision = 0
            world._choose(actor, world._sense(actor))
            world._build(actor)
        policy = world._local_policies[actor.uid]
        self.assertEqual(policy.learner.samples_count(world.tick), 2)
        world.tick += 230
        actor.health, actor.energy, actor.age = 70.0, 74.0, 600
        actor.metal = learned_empire.engine.BODY_METAL + 2
        actor.merit = learned_empire.engine.BIRTH_MERIT + 1
        actor.pending_birth = None
        actor.next_decision = 0
        policy.learner.post_build_goal = 30.0
        # Births above bypass normal step(), so refresh the common grid before
        # cloning; otherwise the two sides need not start with the same view.
        world._rebuild_grid()
        changed = copy.deepcopy(world)
        changed_actor = changed._alive[actor.uid]
        changed.nodes.append(learned_empire.engine.Node(85.0, 50.0, 25.0, 25.0))
        changed.bases.append(learned_empire.empire.imperial.Base(888, 2, 88.0, 50.0))
        changed.base_goals[888] = learned_empire.empire.Goal(
            "found", 90.0, 50.0, 0, 1000
        )
        changed.hazards.append(
            dict(x=90.0, y=50.0, radius=2.0, kind="flash", warning=True)
        )
        changed._rebuild_grid()
        self.assertEqual(world._sense(actor), changed._sense(changed_actor))
        self.assertEqual(world.memory_for(actor.uid), changed.memory_for(actor.uid))
        self.assertEqual(
            world._local_rng[actor.uid].getstate(),
            changed._local_rng[actor.uid].getstate(),
        )
        self.assertEqual(
            policy.learner.samples, changed._local_policies[actor.uid].learner.samples
        )
        world._choose(actor, world._sense(actor))
        changed._choose(changed_actor, changed._sense(changed_actor))
        self.assertTrue(actor.forecast["local"]["learned"]["integration_applied"])
        self.assertEqual(actor.forecast["local"]["learned"]["model_status"], "observed")
        self.assertTrue(actor.forecast["local"]["learned"]["changed_imperial_action"])
        self.assertEqual(
            (actor.action, actor.target, actor.forecast),
            (changed_actor.action, changed_actor.target, changed_actor.forecast),
        )

    def test_trained_native_step_ignores_selected_unseen_changes(self):
        world, actor = self.controlled_world()
        for index in range(2):
            world.tick = 230 * index
            actor.health, actor.energy, actor.age = 70.0, 90.0, 110 + 230 * index
            actor.metal = learned_empire.engine.BODY_METAL + 2
            actor.merit = learned_empire.engine.BIRTH_MERIT + 1
            actor.pending_birth = None
            actor.next_decision = 0
            world._choose(actor, world._sense(actor))
            world._build(actor)
        world.tick += 230
        actor.health, actor.energy, actor.age = 70.0, 74.0, 600
        actor.metal = learned_empire.engine.BODY_METAL + 2
        actor.merit = learned_empire.engine.BIRTH_MERIT + 1
        actor.pending_birth = None
        actor.next_decision = 0
        policy = world._local_policies[actor.uid]
        policy.learner.post_build_goal = 30.0
        self.assertEqual(policy.learner.samples_count(world.tick), 2)
        for other in world.agents:
            if other.uid != actor.uid:
                other.x, other.y = 90.0, 50.0
                other.next_decision = 10000
        # Add each object before cloning, so both worlds run the same native
        # environmental steps and agent count. Only distant fields differ.
        world.nodes[1].x, world.nodes[1].y = 78.0, 52.0
        world.bases.append(learned_empire.empire.imperial.Base(888, 2, 80.0, 42.0))
        world.base_goals[888] = learned_empire.empire.Goal("found", 80.0, 42.0, 0, 1000)
        hazard = world.spawn_hazard("flash")
        hazard.update(x=80.0, y=50.0, radius=2.0)
        world._rebuild_grid()
        world.metal_initial = world.metal_total()
        changed = copy.deepcopy(world)
        changed.nodes[1].x, changed.nodes[1].y = 83.0, 52.0
        changed.bases[-1].x, changed.bases[-1].y = 85.0, 42.0
        changed.base_goals[888] = learned_empire.empire.Goal(
            "found", 85.0, 42.0, 0, 1000
        )
        changed.hazards[-1].update(x=84.0, y=50.0)
        distant_actor = next(a for a in changed.agents if a.uid != actor.uid)
        distant_actor.x = 89.5
        changed._rebuild_grid()

        def actual_decision(w):
            captured = []
            choose = w._choose

            def observe(a, observation):
                if a.uid != actor.uid:
                    return choose(a, observation)
                personal = w._local_policies[a.uid]
                private = personal.learner
                before = (
                    observation,
                    w.memory_for(a.uid),
                    w._local_rng[a.uid].getstate(),
                    w.rng.getstate(),
                    copy.deepcopy(private.samples),
                    private.post_build_goal,
                    private.sample_ttl,
                    private.reserve,
                    private.owner_uid,
                    tuple(private._seen_decisions),
                    private.model_version,
                    copy.deepcopy(vars(personal.empire)),
                )
                choose(a, observation)
                captured.append(
                    (before, (a.action, a.target, copy.deepcopy(a.forecast)))
                )

            with patch.object(w, "_choose", side_effect=observe):
                w.step()
            self.assertEqual(len(captured), 1)
            return captured[0]

        baseline = actual_decision(world)
        altered = actual_decision(changed)
        # Compare inputs at the real decision, after native environment and
        # metabolism, before interpreting equality of the resulting choice.
        self.assertEqual(baseline[0], altered[0])
        self.assertEqual(baseline[1], altered[1])
        learned = baseline[1][2]["local"]["learned"]
        self.assertEqual(learned["model_status"], "observed")
        self.assertTrue(learned["integration_applied"])
        self.assertTrue(learned["changed_imperial_action"])

    def test_child_outside_contact_receives_no_model(self):
        world, actor = self.controlled_world()
        world._choose(actor, world._sense(actor))
        original = world._new_crab

        def born_away(*args, **kwargs):
            child = original(*args, **kwargs)
            child.x, child.y = 90.0, 50.0
            return child

        with patch.object(world, "_new_crab", side_effect=born_away):
            world._build(actor)
        child = world._alive[actor.pending_birth]
        self.assertNotIn(child.uid, world._local_policies)
        self.assertEqual(world.session.counts["contact_deliveries"], 0)

    def test_blocked_birth_does_not_train_and_another_actor_has_no_samples(self):
        world, actor = self.controlled_world()
        world.max_agents = len(world.agents)
        world._choose(actor, world._sense(actor))
        self.assertEqual(actor.action, "BUILD")
        world._build(actor)
        self.assertEqual(world.session.counts["blocked_birth_attempts"], 1)
        self.assertEqual(
            world._local_policies[actor.uid].learner.samples_count(world.tick), 0
        )
        other = next(
            a for a in world.agents if a is not actor and a.faction == actor.faction
        )
        other.x, other.y = 11.0, 10.0
        world._rebuild_grid()
        world._choose(other, world._sense(other))
        self.assertIsNot(
            world._local_policies[actor.uid], world._local_policies[other.uid]
        )
        self.assertEqual(
            world._local_policies[other.uid].learner.samples_count(world.tick), 0
        )

    def test_observed_enemy_reflex_cannot_be_overridden(self):
        world, actor = self.controlled_world()
        enemy = next(a for a in world.agents if a.faction != actor.faction)
        enemy.x, enemy.y, enemy.health = 10.5, 10.0, 70.0
        world._rebuild_grid()
        world._choose(actor, world._sense(actor))
        details = actor.forecast["local"]["learned"]
        self.assertEqual(actor.action, "RETREAT")
        self.assertFalse(details["integration_applied"])
        self.assertEqual(world.session.counts["changed_action"], 0)

    def test_dead_and_epoch_censored_are_kept_separate_on_overflow(self):
        session = learned_empire.LearnedSession()
        for i in range(learned_empire.MAX_RECORDS + 2):
            session.start(
                i, 1, 1, "MINE", (2.0, 2.0), 60.0, {"model_status": "unknown"}
            )
            if i == 0:
                session.death(i, 2)
            else:
                session.cutoff(2, "epoch_censored")
        snapshot = session.snapshot()
        self.assertEqual(snapshot["outcomes"]["death"], 1)
        self.assertEqual(
            snapshot["outcomes"]["epoch_censored"], learned_empire.MAX_RECORDS + 1
        )
        self.assertEqual(snapshot["records_dropped"], 2)

    def test_attempt_without_effect_is_not_counted_as_outcome(self):
        session = learned_empire.LearnedSession()
        details = {
            "model_status": "observed",
            "integration_applied": True,
            "changed_imperial_action": True,
        }
        session.start(9, 1, 1, "MINE", (2.0, 2.0), 60.0, details)
        session.attempt(9, 1, "mine")
        session.attempt(9, 1, "mine")
        self.assertEqual(session.counts["changed_with_attempt"], 1)
        self.assertEqual(session.counts["changed_with_effect"], 0)


class LearnedEmpireGuiTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.app = learned_empire.LearnedEmpireApp(
            seed=42, max_agents=60, root=self.root
        )
        self.cancel_timer()
        self.root.geometry("1280x800+10000+10000")
        self.root.deiconify()
        self.root.update()

    def cancel_timer(self):
        if self.app._after is not None:
            self.root.after_cancel(self.app._after)
            self.app._after = None

    def tearDown(self):
        self.cancel_timer()
        self.app.close()

    def test_gui_labels_clock_and_export_are_truthful(self):
        self.app.draw()
        self.assertIn(
            "ENGINEERED EMPIRE / LEGAL ACTIONS", self.app.metrics_label.cget("text")
        )
        self.assertIn("UNKNOWN", self.app.metrics_label.cget("text"))
        self.assertIn("EXPERIMENTAL", self.root.title())
        self.assertRegex(self.app.clock_label.cget("text"), r"^\d{2}:\d{2}:\d{2}$")
        self.assertRegex(
            self.app.date_label.cget("text"),
            r"^(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),",
        )
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "report.json")
            with patch("tkinter.filedialog.asksaveasfilename", return_value=path):
                self.app.export_json()
            with open(path, encoding="utf-8") as stream:
                exported = json.load(stream)
            self.assertIn("engineered", exported["scope"])
            self.assertIn("learned_session", exported)
            self.assertNotIn("missions", exported["world"]["imperial"])

    def test_four_metric_lines_are_visible_in_small_window(self):
        self.root.geometry("800x644+10000+10000")
        self.root.update()
        self.app.draw()
        self.root.update()
        self.assertGreaterEqual(
            self.app.metrics_label.winfo_height(),
            self.app.metrics_label.winfo_reqheight(),
        )

    def test_winner_and_extinction_restart_preserve_session(self):
        world = self.app.world
        self.app.session.start(
            123, 0, 1, "MINE", (1.0, 1.0), 60.0, {"model_status": "unknown"}
        )
        for actor in world.agents:
            if actor.faction != 1:
                actor.health = 0
        world.hazards = []
        world.step()
        self.assertEqual(world.terminal_winner, 1)
        self.app.frame()
        self.cancel_timer()
        self.assertEqual(world.episode, 2)
        self.assertFalse(self.app.session.pending)
        record = next(
            row for row in self.app.session.records if row["actor_uid"] == 123
        )
        self.assertEqual(record["outcome"], "winner_censored")
        for actor in world.agents:
            actor.health = 0
        world.step()
        self.assertTrue(world._imperial_done)
        self.assertIsNone(world.terminal_winner)
        self.app.frame()
        self.cancel_timer()
        self.assertIsNot(self.app.world, world)
        self.assertIs(self.app.world.session, self.app.session)
        self.assertIsNone(self.app.error)


if __name__ == "__main__":
    unittest.main()
