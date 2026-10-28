import sys
import tkinter as tk
import unittest
from functools import partial
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "CHITIN"))
import battle_evolution as engine
import local_world


class LocalNativeGuiTests(unittest.TestCase):
    def setUp(self):
        self.previous = engine.BattleWorld
        engine.BattleWorld = partial(local_world.LocalWorld, auto=False, learning=False)
        self.root = tk.Tk()
        self.root.withdraw()
        self.app = local_world.LocalApp(seed=9191, max_agents=60, root=self.root)
        self.cancel_timer()
        self.root.geometry("1280x800+10000+10000")
        self.root.deiconify()
        self.root.update()

    def cancel_timer(self):
        if self.app._after is not None:
            self.root.after_cancel(self.app._after)
            self.app._after = None

    def tearDown(self):
        engine.BattleWorld = self.previous
        self.cancel_timer()
        self.app.close()

    def test_native_clock_title_and_winner_transition(self):
        world = self.app.world
        self.assertIn("IMPERIAL MISSIONS AND COMMUNICATION DISABLED", self.root.title())
        for agent in world.agents:
            if agent.faction != 1:
                agent.health = 0
        world.hazards = []
        world.step()
        self.assertEqual(world.terminal_winner, 1)
        self.app.frame()
        self.cancel_timer()
        self.assertEqual(world.episode, 2)
        self.assertIn("WINS", self.app._notice)
        self.assertRegex(self.app.clock_label.cget("text"), r"^\d{2}:\d{2}:\d{2}$")
        self.assertRegex(
            self.app.date_label.cget("text"),
            r"^(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),",
        )
        self.assertIsNone(self.app.error)

    def test_local_actor_card_does_not_claim_command_or_link(self):
        self.assertIsInstance(self.app.view, local_world.LocalView)
        actor = self.app.world.agents[0]
        self.app.world._choose(actor, self.app.world._sense(actor))
        texts = []
        original = self.app.view.ink.text

        def capture(*args, **kwargs):
            texts.append(str(args[2]))
            return original(*args, **kwargs)

        self.app.view.ink.text = capture
        try:
            self.app.view._decision_card(actor, self.app.world, 1280, 800)
        finally:
            self.app.view.ink.text = original
        message = " ".join(texts)
        self.assertNotIn("LINK LOST", message)
        self.assertNotIn("COMMANDER", message)
        self.assertIn("LOCAL", message)


if __name__ == "__main__":
    unittest.main()
