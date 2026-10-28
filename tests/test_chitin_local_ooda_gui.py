import copy
import importlib
import json
import sys
import tempfile
from pathlib import Path
import tkinter as tk
from types import SimpleNamespace
import unittest
from unittest.mock import patch

CHITIN = Path(__file__).resolve().parents[1] / "CHITIN"
sys.path.insert(0, str(CHITIN))


class LocalOodaGuiTests(unittest.TestCase):
    def setUp(self):
        self.gui = importlib.import_module("local_ooda_gui")
        self.root = tk.Tk()
        self.root.withdraw()
        self.app = self.gui.OodaApp(seed=12002, max_agents=60, root=self.root)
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

    def test_actual_changed_choice_and_physical_effect_are_separate(self):
        world = self.app.world
        self.assertIsInstance(world, self.gui.lab.MeasuredWorld)
        actor = next(a for a in world.agents if a.faction == self.app.focal_faction)
        for other in world.agents:
            other.x, other.y = (80.0, 55.0) if other is actor else (10.0, 10.0)
        actor.energy, actor.health, actor.age = 78.2, 70.0, 110
        actor.metal = self.gui.local_world.engine.BODY_METAL
        actor.merit = self.gui.local_world.engine.BIRTH_MERIT
        actor.next_decision = 0
        world.tick = world.episode_tick = 20
        world.metal_initial = world.metal_total()
        policy = copy.deepcopy(world.policy)
        policy.previous = (10, 80.0)
        world._local_policies[actor.uid] = policy
        world.step()
        self.assertEqual(self.app.journal.evaluations, 1)
        self.assertEqual(self.app.journal.changed, 1)
        self.assertEqual(self.app.journal.changed_with_effect, 1)
        self.assertEqual(actor.action, "MINE")
        self.app.draw()
        self.assertIn(
            "CHANGED VS RESERVE-76 CONTROL 1", self.app.metrics_label.cget("text")
        )
        self.assertIn(
            "CHANGED WITH MOVE/MINE/BIRTH 1", self.app.metrics_label.cget("text")
        )
        self.assertIn("5-TICK OUTCOMES", self.app.metrics_label.cget("text"))
        self.assertIn("EXPERIMENT", self.root.title())
        self.assertRegex(self.app.clock_label.cget("text"), r"^\d{2}:\d{2}:\d{2}$")
        self.assertRegex(
            self.app.date_label.cget("text"),
            r"^(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),",
        )

    def test_winner_censors_pending_and_starts_new_epoch(self):
        world = self.app.world
        for actor in world.agents:
            if actor.faction != 1:
                actor.health = 0
        world.hazards = []
        world.step()
        self.assertEqual(world.terminal_winner, 1)
        self.app.journal.start(
            1, 987, world.tick, "MINE", {"MINE": 50.0}, 50.0, reactive_action="MINE"
        )
        self.app.frame()
        self.cancel_timer()
        self.assertIs(self.app.world, world)
        self.assertEqual(world.episode, 2)
        self.assertEqual(self.app.journal.outcomes["winner_censored"], 1)
        self.assertFalse(self.app.journal.pending)
        self.assertIsNone(self.app.error)

    def test_manual_restart_censors_pending_and_keeps_measured_policy(self):
        journal = self.app.journal
        world = self.app.world
        journal.start(
            0, 12345, world.tick, "BUILD", {"BUILD": 40.0}, 80.0, reactive_action="MINE"
        )
        journal.execution(
            12345,
            world.tick,
            action="BUILD",
            attempted=True,
            successful=False,
            moved=0.0,
            mined=0.0,
        )
        self.assertEqual(journal.changed, 1)
        self.assertEqual(journal.changed_with_effect, 0)
        self.assertEqual(journal.blocked_births, 1)
        self.app._key(SimpleNamespace(keysym="r"))
        self.assertIsInstance(self.app.world, self.gui.lab.MeasuredWorld)
        self.assertIsNot(self.app.world, world)
        self.assertEqual(journal.outcomes["manual_reset_censored"], 1)
        self.assertFalse(journal.pending)
        self.assertEqual(journal.blocked_births, 1)

    def test_refused_epoch_transition_does_not_censor_pending(self):
        world = self.app.world
        self.app.journal.start(
            0, 12345, world.tick, "MINE", {"MINE": 50.0}, 50.0, reactive_action="MINE"
        )
        world._in_native_step = True
        try:
            self.app._key(SimpleNamespace(keysym="n"))
        finally:
            world._in_native_step = False
        self.assertEqual(len(self.app.journal.pending), 1)
        self.assertEqual(self.app.journal.outcomes.get("manual_epoch_censored", 0), 0)

    def test_extinction_retains_overflow_and_uses_measured_world(self):
        journal = self.app.journal
        journal.records = self.gui.deque(maxlen=2)
        for uid, outcome in ((1, "death"), (2, "cutoff_censored"), (3, "death")):
            journal.start(
                1, uid, 10, "MINE", {"MINE": 50.0}, 50.0, reactive_action="MINE"
            )
            if outcome == "death":
                journal.death(uid, 11)
            else:
                journal.cutoff(11, outcome)
        self.assertEqual(len(journal.records), 2)
        self.assertEqual(journal.outcomes["death"], 2)
        self.assertEqual(journal.outcomes["cutoff_censored"], 1)
        old = self.app.world
        for actor in old.agents:
            actor.health = 0
        old.hazards = []
        old.step()
        self.assertTrue(old._imperial_done)
        self.assertIsNone(old.terminal_winner)
        self.app.frame()
        self.cancel_timer()
        self.assertIsInstance(self.app.world, self.gui.lab.MeasuredWorld)
        self.assertIsNot(self.app.world, old)
        self.assertIs(self.app.world.journal, journal)
        self.assertEqual(journal.outcomes["death"], 2)
        self.assertEqual(journal.outcomes["cutoff_censored"], 1)
        self.assertIsNone(self.app.error)

    def test_real_export_contains_session_counts_overflow_pending_and_world_context(
        self,
    ):
        journal = self.app.journal
        journal.records = self.gui.deque(maxlen=2)
        for uid, outcome in ((1, "death"), (2, "cutoff_censored"), (3, "death")):
            journal.start(
                0, uid, 10, "MINE", {"MINE": 50.0}, 50.0, reactive_action="MINE"
            )
            if outcome == "death":
                journal.death(uid, 11)
            else:
                journal.cutoff(11, outcome)
        initial_world = self.app.world.seed
        self.app._key(SimpleNamespace(keysym="r"))
        self.app._key(SimpleNamespace(keysym="n"))
        self.assertIn("missions", self.app.world.snapshot()["imperial"])
        self.app.journal.start(
            0, 4, 20, "MINE", {"MINE": 50.0}, 50.0, reactive_action="MINE"
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "export.json"
            with patch("tkinter.filedialog.asksaveasfilename", return_value=str(path)):
                self.app._key(SimpleNamespace(keysym="e"))
            content = json.loads(path.read_text(encoding="utf-8"))
        self.assertIn("missions", self.app.world.snapshot()["imperial"])
        session = content["ooda_session"]
        self.assertEqual(session["evaluations"], 4)
        self.assertEqual(session["outcomes"], {"death": 2, "cutoff_censored": 1})
        self.assertEqual(session["records_retained"], 2)
        self.assertEqual(session["records_dropped"], 1)
        self.assertEqual(session["pending_count"], 1)
        self.assertEqual(len(session["pending"]), 1)
        self.assertEqual(session["records"][0]["world_seed"], initial_world)
        self.assertEqual(session["pending"][0]["world_seed"], initial_world + 1)
        self.assertNotEqual(
            session["records"][0]["world_run"], session["pending"][0]["world_run"]
        )
        self.assertEqual(session["pending"][0]["world_episode"], 2)
        self.assertEqual(session["forecast_horizon_ticks"], 5)
        self.assertIn("not strategic advantage", session["scope"])
        self.assertFalse(content["world"]["imperial_missions_enabled"])
        self.assertFalse(content["world"]["communication_enabled"])
        snapshots = [content["world"]["snapshot"], *content["world"]["episodes"]]
        self.assertGreater(len(snapshots), 1)
        for snapshot in snapshots:
            imperial = snapshot["imperial"]
            self.assertFalse(imperial["imperial_missions_enabled"])
            self.assertFalse(imperial["communication_enabled"])
            self.assertNotEqual(imperial.get("strategy"), "imperial")
            self.assertNotIn("missions", imperial)


if __name__ == "__main__":
    unittest.main()
