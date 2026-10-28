import sys
import unittest
from functools import partial
from pathlib import Path
import tkinter as tk

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'CHITIN'))
import battle_evolution as model
import imperial
import unified


class UnifiedNativeGuiTests(unittest.TestCase):
    def setUp(self):
        self.previous=model.BattleWorld
        model.BattleWorld=partial(unified.UnifiedWorld,strategy='optionality',instinct_faction=0)
        self.root=tk.Tk();self.root.withdraw()
        self.app=unified.UnifiedApp(seed=19711,max_agents=60,root=self.root)
        self.app.view=imperial.ImperialView(self.app.ink)
        self.cancel_timer()
        self.root.geometry('1280x800+10000+10000');self.root.deiconify();self.root.update()

    def cancel_timer(self):
        if self.app._after is not None:
            self.root.after_cancel(self.app._after);self.app._after=None

    def tearDown(self):
        model.BattleWorld=self.previous
        self.cancel_timer()
        self.app.close()

    def test_real_winner_frame_advances_once_and_shows_english_clock(self):
        world=self.app.world
        winner=world.factions[1].name
        for agent in world.agents:
            if agent.faction!=1:agent.health=0
        world.hazards=[]
        world.step()
        self.assertEqual(world.ooda_terminal['winner_faction'],1)
        self.assertEqual(world.episode,1)
        self.app.frame();self.cancel_timer()
        self.assertEqual(world.episode,2)
        self.assertIn(winner,self.app._notice)
        self.assertIn('WINS',self.app._notice)
        self.assertEqual(world.terminal_history[-1]['event']['winner_faction'],1)
        self.assertEqual(world.episodes[-1]['imperial']['ooda']['terminal']['winner_faction'],1)
        self.assertEqual(world.strategy,'optionality');self.assertEqual(world.instinct_faction,0)
        self.assertRegex(self.app.clock_label.cget('text'),r'^\d{2}:\d{2}:\d{2}$')
        self.app.frame();self.cancel_timer()
        self.assertEqual(world.episode,2)

    def test_real_extinction_frame_creates_separate_fresh_world(self):
        old=self.app.world
        for agent in old.agents:agent.health=0
        old.step()
        self.assertTrue(old._imperial_done);self.assertIsNone(old.ooda_terminal)
        self.app.frame();self.cancel_timer()
        fresh=self.app.world
        self.assertIsNot(fresh,old)
        self.assertEqual(fresh.seed,old.seed+1)
        self.assertEqual(fresh.episode,1)
        self.assertIn('EXTINCT',self.app._notice)
        self.assertEqual(fresh.recent_extinctions[-1]['status'],'extinct')
        self.assertEqual(fresh.strategy,'optionality');self.assertEqual(fresh.instinct_faction,0)
        self.assertAlmostEqual(fresh.metal_total(),fresh.metal_initial)


if __name__=='__main__':
    unittest.main()
