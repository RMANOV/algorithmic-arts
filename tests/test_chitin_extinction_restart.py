import sys
import unittest
from pathlib import Path
from functools import partial
import tkinter as tk

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'CHITIN'))
import battle_evolution as base
import imperial


def kill_everyone(world):
    for a in list(world.agents):
        world._die(a)
    world.step()
    assert world._imperial_done and not world.agents


class ExtinctionRestartTests(unittest.TestCase):
    def test_new_world_requires_actual_extinction(self):
        world=imperial.ImperialWorld(seed=42,max_agents=60)
        with self.assertRaises(ValueError):
            imperial.restart_after_extinction(world)
        world._imperial_done=True
        with self.assertRaises(ValueError):
            imperial.restart_after_extinction(world)

    def test_fresh_seed_state_summary_and_export(self):
        world=imperial.ImperialWorld(seed=42,max_agents=60,strategy='optionality',
                                     protect_last_reproducer=True,instinct_faction=3)
        initial=world.metal_initial
        kill_everyone(world)
        self.assertAlmostEqual(world.metal_total(),initial,places=7)
        fresh=imperial.restart_after_extinction(world)
        self.assertEqual(fresh.seed,43)
        self.assertEqual(fresh.world_run_number,2)
        self.assertEqual(fresh.strategy,'optionality')
        self.assertTrue(fresh.protect_last_reproducer)
        self.assertEqual(fresh.instinct_faction,3)
        self.assertEqual(fresh.factions[3].method,'Reflex')
        self.assertGreater(len(fresh.agents),0)
        self.assertFalse(fresh.bases)
        summary=fresh.recent_extinctions[-1]
        self.assertEqual(summary['seed'],42)
        self.assertEqual(summary['status'],'extinct')
        self.assertEqual(summary['final_population'],0)
        self.assertEqual(len(summary['faction_goals']),6)
        self.assertIn('deaths',summary['counters'])
        self.assertLessEqual(len(summary['recent_mission_events']),16)
        self.assertIn('not inherited',summary['new_world'])
        self.assertAlmostEqual(summary['metal_initial'],summary['metal_final'],places=7)
        self.assertEqual(fresh.export()['snapshot']['imperial']['recent_extinctions'][-1],summary)

    def _ready_reproducer(self,protect,second=False):
        world=imperial.ImperialWorld(seed=42,max_agents=60,protect_last_reproducer=protect)
        agent=next(a for a in world.agents if a.faction==0)
        node=next(n for n in world.nodes if n.amount>=10)
        node.amount-=5;agent.metal+=5
        agent.age=150;agent.energy=80;agent.health=70;agent.merit=4
        state=world.imperial_states[0]
        state.phase='FOUND_NEXT';state.assigned_uid=agent.uid;state.target_node=node
        state.target_xy=(agent.x+5,agent.y);state.reason='test mission'
        if second:
            peer=next(a for a in world.agents if a.faction==0 and a.uid!=agent.uid)
            node.amount-=5;peer.metal+=5
            peer.age=150;peer.energy=80;peer.health=70;peer.merit=4
        sensed=world._sense(agent)
        sensed['hazard']=None;sensed['enemy']=None;sensed['enemies']=[];sensed['pressure']=0
        return world,agent,sensed

    def test_guard_preserves_only_last_native_build_and_metal(self):
        w,a,s=self._ready_reproducer(True)
        before=w.metal_total()
        w._choose(a,s)
        self.assertEqual(a.action,'BUILD')
        self.assertIn('preserve native last-eligible BUILD',a.trace['reason'])
        self.assertEqual(w.stats['imperial_last_reproducer_guards'],1)
        self.assertEqual(a.chosen,1)
        w._build(a)
        self.assertEqual(a.births,1)
        self.assertAlmostEqual(w.metal_total(),before,places=7)

    def test_guard_off_or_two_eligible_allow_original_mission(self):
        for protect,second in ((False,False),(True,True)):
            w,a,s=self._ready_reproducer(protect,second)
            w._choose(a,s)
            self.assertEqual(a.action,'RETREAT')
            self.assertEqual(w.stats['imperial_last_reproducer_guards'],0)

    def test_guard_never_replaces_native_hazard_escape(self):
        w,a,s=self._ready_reproducer(True)
        s['hazard']=({'kind':'ice','x':a.x+1,'y':a.y},0.9)
        w._choose(a,s)
        self.assertEqual(a.action,'RETREAT')
        self.assertIn('environment avoidance',a.trace['reason'])
        self.assertEqual(w.stats['imperial_last_reproducer_guards'],0)

    def test_instinct_faction_is_reflex_in_any_position_without_missions_or_command(self):
        for faction in range(6):
            w=imperial.ImperialWorld(seed=42,max_agents=60,instinct_faction=faction)
            self.assertEqual(w.factions[faction].method,'Reflex')
            self.assertEqual(len({f.method for f in w.factions}),6)
            agent=next(a for a in w.agents if a.faction==faction)
            sensed=w._sense(agent)
            sensed['hazard']=None;sensed['enemy']=None;sensed['enemies']=[];sensed['pressure']=0
            w.imperial_states[faction].assigned_uid=agent.uid
            def forbidden(*args,**kwargs):
                raise AssertionError('instinct must not consult missions or commands')
            w._mission_proposal=forbidden
            w.command.bias=forbidden;w.command.target=forbidden
            w._choose(agent,sensed)
            self.assertIn(agent.action,('MINE','RETREAT'))
            self.assertNotIn('command',agent.trace)
            self.assertNotIn(agent.uid,w._agent_reports)

    def test_instinct_can_create_base_through_real_local_contact(self):
        w=imperial.ImperialWorld(seed=42,max_agents=60,instinct_faction=0)
        agent=next(a for a in w.agents if a.faction==0)
        node=next(n for n in w.nodes if n.amount>=5)
        agent.x=node.x+1.5;agent.y=node.y
        node.amount-=5;agent.metal+=5
        # At 1.5 units the shared build reach applies (mining reach is 1.35).
        # Move possible enemies away in controlled starting arrangement.
        for a in w.agents:
            if a.faction!=0:a.x,a.y=1,1
        w._rebuild_grid();before=w.metal_total()
        w._instinct_operations()
        self.assertEqual(len([b for b in w.bases if b.owner==0]),1)
        self.assertAlmostEqual(w.metal_total(),before,places=7)
        self.assertEqual(w.imperial_states[0].phase,'ASSESS')

    def test_history_bounded_across_multiple_extinctions(self):
        world=imperial.ImperialWorld(seed=200,max_agents=60)
        for _ in range(5):
            kill_everyone(world)
            world=imperial.restart_after_extinction(world)
        self.assertEqual(world.seed,205)
        self.assertEqual(world.world_run_number,6)
        self.assertEqual([r['seed'] for r in world.recent_extinctions],[202,203,204])
        self.assertTrue(all(r['status']=='extinct' for r in world.recent_extinctions))

    def test_manual_epoch_archives_physical_base_before_clearing(self):
        world=imperial.ImperialWorld(seed=42,max_agents=60)
        agent=next(a for a in world.agents if a.faction==0)
        node=next(n for n in world.nodes if n.amount>=8)
        agent.x=node.x; agent.y=node.y
        node.amount-=8; agent.metal+=8
        physical=world.found_base(agent,node)
        self.assertIsNotNone(physical)
        self.assertEqual(world.deposit_metal(agent,physical,4),4)
        before=world.metal_total(); count=len(world.episodes)
        world.advance_episode()
        self.assertEqual(len(world.episodes),count+1)
        old=world.episodes[-1]
        self.assertAlmostEqual(old['metal'],before,places=7)
        self.assertAlmostEqual(old['metal'],old['metal_initial'],places=7)
        self.assertEqual(len(old['imperial']['bases']),1)
        self.assertEqual(old['imperial']['bases'][0]['core_metal'],4)
        self.assertEqual(old['imperial']['bases'][0]['metal_stock'],4)
        self.assertEqual(world.bases,[])
        self.assertAlmostEqual(world.metal_total(),world.metal_initial,places=7)

    def test_native_gui_labels_instinct_faction_and_clock(self):
        original=base.BattleWorld
        base.BattleWorld=partial(imperial.ImperialWorld,instinct_faction=3)
        root=tk.Tk();root.withdraw()
        try:
            app=imperial.ImperialApp(seed=80,max_agents=60,root=root)
            root.after_cancel(app._after);app._after=None
            app.view=imperial.ImperialView(app.ink)
            root.geometry('1280x800+10000+10000');root.deiconify();root.update()
            app.draw();root.update()
            texts=[app.canvas.itemcget(item,'text') for item in app.canvas.find_all()
                   if app.canvas.type(item)=='text']
            self.assertIn('IMPERIAL EXPERIMENT · INSTINCT VERDANT',texts)
            self.assertRegex(app.clock_label.cget('text'),r'^\d{2}:\d{2}:\d{2}$')
            app.close()
        finally:
            base.BattleWorld=original
            try:root.destroy()
            except tk.TclError:pass

    def test_native_frame_after_extinction_starts_new_world_and_notice(self):
        original=base.BattleWorld
        base.BattleWorld=partial(imperial.ImperialWorld,strategy='imperial')
        root=tk.Tk();root.withdraw()
        try:
            app=imperial.ImperialApp(seed=80,max_agents=60,root=root)
            root.after_cancel(app._after);app._after=None
            app.view=imperial.ImperialView(app.ink)
            old=app.world
            kill_everyone(old)
            app.running=False
            app.frame()
            root.after_cancel(app._after);app._after=None
            self.assertIs(app.world,old,'paused screen must not silently create a new world')
            app.running=True
            app.frame()
            root.after_cancel(app._after);app._after=None
            self.assertIsNot(app.world,old)
            self.assertEqual(app.world.seed,81)
            self.assertGreater(len(app.world.agents),0)
            self.assertIn('WORLD 80 EXTINCT',app._notice)
            self.assertIn('NEW WORLD 81',app._notice)
            self.assertEqual(app.world.recent_extinctions[-1]['seed'],80)
            app.close()
        finally:
            base.BattleWorld=original
            try:root.destroy()
            except tk.TclError:pass


if __name__=='__main__':
    unittest.main()
