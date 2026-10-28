import sys
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'CHITIN'))
import imperial as m


class ImperialRuntimeTests(unittest.TestCase):
    def test_full_step_hunger_food_ration_conserves_pool(self):
        w=m.ImperialWorld(seed=41,max_agents=60)
        founder=next(a for a in w.agents if a.faction==0 and a.trophic=='forager')
        hungry=next(a for a in w.agents if a.faction==0 and a.trophic=='hunter')
        node=next(n for n in w.nodes if n.amount>4)
        founder.x=hungry.x=node.x; founder.y=hungry.y=node.y
        founder.energy=70; hungry.energy=20.01
        node.amount-=4; founder.metal+=4
        base=w.found_base(founder,node)
        self.assertIsNotNone(base)
        for _ in range(4):
            w.step()
        self.assertGreater(w.stats['imperial_food_reserved'],0)
        self.assertGreater(w.stats['imperial_food_rationed'],0)
        self.assertLess(abs(w.food_audit['residual']),1e-7)
        self.assertLess(abs(w.metal_total()-w.metal_initial),1e-7)
        self.assertGreaterEqual(base.food_stock,0)

    def test_real_death_in_step_releases_old_claim_and_retains_goal(self):
        w=m.ImperialWorld(seed=42,max_agents=60)
        agent=next(a for a in w.agents if a.faction==0)
        node=next(n for n in w.nodes if n.amount>12)
        agent.x,agent.y=node.x,node.y
        node.amount-=12; agent.metal+=12
        base=w.found_base(agent,node)
        self.assertIsNotNone(base)
        self.assertEqual(w.deposit_metal(agent,base,8),8)
        state=w.imperial_states[0]
        state.assigned_uid=agent.uid;state.source_base_id=base.id
        state.claim_id='old';state.goal='found connected second base';state.phase='ASSIGN'
        state.deadline=1000;state.last_progress_tick=w.tick
        self.assertTrue(w.claim_metal(base,'old',4))
        agent.health=0
        w.step()
        self.assertNotIn(agent.uid,w._alive)
        self.assertNotIn('old',base.claims)
        self.assertEqual(state.goal,'found connected second base')
        self.assertLess(abs(w.metal_total()-w.metal_initial),1e-7)

    def test_food_navigation_never_replaces_low_health_enemy_override(self):
        w=m.ImperialWorld(seed=42,max_agents=60)
        agent=next(a for a in w.agents if a.faction==0)
        enemy=next(a for a in w.agents if a.faction==1)
        node=next(n for n in w.nodes if n.amount>4)
        agent.x,agent.y=node.x,node.y
        node.amount-=4;agent.metal+=4
        base=w.found_base(agent,node)
        self.assertIsNotNone(base)
        w.nutrient-=1;base.food_stock=1
        agent.x=base.x-5;agent.energy=10;agent.health=10
        enemy.x,enemy.y=agent.x+13,agent.y
        sensed=w._sense(agent)
        sensed['enemy']=enemy;sensed['pressure']=0;sensed['hazard']=None
        w._choose(agent,sensed)
        self.assertEqual(agent.action,'RETREAT')
        self.assertIn('survival override',agent.trace['reason'])
        self.assertNotEqual(agent.target,(base.x,base.y))

    def test_legacy_source_remains_hash_fixed(self):
        import hashlib
        source=Path(m.__file__).with_name('battle_evolution.py')
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(),
                         'e70d900e338550de3e301adfe4d9b3f20d5e5617f17b690cbc5de73a8f78922e')


if __name__=='__main__':
    unittest.main()
