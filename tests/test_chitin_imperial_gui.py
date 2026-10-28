import sys
import unittest
from pathlib import Path
from functools import partial
import tkinter as tk

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'CHITIN'))
import battle_evolution as base
import imperial


class ImperialNativeGuiTests(unittest.TestCase):
    def test_native_gui_uses_imperial_view_clock_and_physical_marker(self):
        original=base.BattleWorld
        base.BattleWorld=partial(imperial.ImperialWorld,strategy='optionality')
        root=tk.Tk();root.withdraw()
        try:
            app=base.BattleApp(seed=42,max_agents=60,root=root)
            app.view=imperial.ImperialView(app.ink)
            root.after_cancel(app._after); app._after=None
            root.geometry('1280x800+10000+10000');root.deiconify();root.update()
            agent=next(a for a in app.world.agents if a.faction==0)
            node=next(n for n in app.world.nodes if n.amount>=4)
            agent.x=node.x;agent.y=node.y
            node.amount-=4;agent.metal+=4
            physical_base=app.world.found_base(agent,node)
            self.assertIsNotNone(physical_base)
            before=app.world.snapshot()
            app.draw();root.update()
            self.assertEqual(before,app.world.snapshot())
            self.assertRegex(app.clock_label.cget('text'),r'^\d{2}:\d{2}:\d{2}$')
            self.assertEqual(app.world.strategy,'optionality')
            px,py=app.view.point(physical_base.x,physical_base.y)
            markers=[item for item in app.canvas.find_all() if app.canvas.type(item)=='oval'
                     and app.canvas.itemcget(item,'outline')==base.FACTION_COLORS[physical_base.owner]
                     and all(abs(a-b)<0.01 for a,b in zip(app.canvas.coords(item),(px-7,py-7,px+7,py+7)))]
            self.assertTrue(markers,'physical base marker missing from native canvas')
            self.assertTrue(any('IMPERIAL EXPERIMENT' in str(cmd[2].get('text',''))
                                for cmd in app.ink.commands) if app.ink.canvas is None else
                            any(app.canvas.itemcget(item,'text')=='IMPERIAL EXPERIMENT'
                                for item in app.canvas.find_all() if app.canvas.type(item)=='text'))
            count=sum(len(x) for x in app.ink.pool.values())
            for _ in range(5):app.draw();root.update()
            self.assertEqual(sum(len(x) for x in app.ink.pool.values()),count)
            app.close()
        finally:
            base.BattleWorld=original
            try:root.destroy()
            except tk.TclError:pass


if __name__=='__main__':
    unittest.main()
