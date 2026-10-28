"""Independent adversarial checks for physical imperial resources and succession."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'CHITIN'))
import imperial as m


class ImperialAdversarial(unittest.TestCase):
    def world(self, seed=94201):
        w = m.ImperialWorld(seed=seed, auto=False, max_agents=60)
        w.hazards = []
        return w

    def give_metal(self, w, agent, target):
        """Move real ore into cargo, preserving the independently measured ledger."""
        amount = target - agent.metal
        self.assertGreaterEqual(amount, 0)
        node = next(n for n in w.nodes if n.amount >= amount)
        before = w.metal_total()
        node.amount -= amount
        agent.metal += amount
        self.assertAlmostEqual(w.metal_total(), before, places=8)

    def base_with_stock(self, faction=0, stock=8):
        w = self.world()
        a = next(a for a in w.agents if a.faction == faction)
        node = w.nodes[0]
        a.x, a.y = node.x, node.y
        self.give_metal(w, a, m.CORE_METAL + stock)
        before = w.metal_total()
        base = w.found_base(a, node)
        self.assertIsNotNone(base)
        self.assertAlmostEqual(w.deposit_metal(a, base, stock), stock)
        self.assertAlmostEqual(w.metal_total(), before, places=8)
        return w, a, base

    def test_all_six_factions_pay_real_metal_for_a_base(self):
        for faction in range(6):
            with self.subTest(faction=faction):
                w = self.world(seed=94210 + faction)
                a = next(a for a in w.agents if a.faction == faction)
                node = w.nodes[0]
                a.x, a.y = node.x, node.y
                before = w.metal_total()
                self.assertIsNone(w.found_base(a, node))
                self.assertEqual(len(w.bases), 0)
                self.give_metal(w, a, m.CORE_METAL)
                base = w.found_base(a, node)
                self.assertIsNotNone(base)
                self.assertEqual(base.owner, faction)
                self.assertAlmostEqual(base.core_metal, m.CORE_METAL)
                self.assertAlmostEqual(w.metal_total(), before, places=8)
                self.assertIsNone(w.found_base(a, node))
                self.assertEqual(len(w.bases), 1)

    def test_claims_are_physical_stock_not_a_second_balance(self):
        w, worker, base = self.base_with_stock(stock=8)
        before = w.metal_total()
        self.assertTrue(w.claim_metal(base, 'mission-one', 4))
        self.assertTrue(w.claim_metal(base, 'mission-two', 3))
        self.assertFalse(w.claim_metal(base, 'overspend', 2))
        self.assertAlmostEqual(base.available, 1)
        self.assertAlmostEqual(w.withdraw_metal(worker, base, 9), 1)
        self.assertAlmostEqual(base.metal_stock, 7)
        self.assertAlmostEqual(sum(base.claims.values()), 7)
        self.assertEqual(w.withdraw_metal(worker, base, 1), 0)
        self.assertAlmostEqual(w.withdraw_metal(worker, base, 2, 'mission-one'), 2)
        self.assertAlmostEqual(base.claims['mission-one'], 2)
        self.assertAlmostEqual(base.metal_stock, 5)
        self.assertAlmostEqual(w.release_claim(base, 'mission-one'), 2)
        self.assertAlmostEqual(base.available, 2)
        self.assertAlmostEqual(w.metal_total(), before, places=8)
        self.assertLessEqual(sum(base.claims.values()), base.metal_stock + 1e-8)

    def test_outsider_cannot_deposit_or_steal_claimed_stock(self):
        w, _, base = self.base_with_stock(stock=8)
        enemy = next(a for a in w.agents if a.faction != base.owner)
        enemy.x, enemy.y = base.x, base.y
        self.assertTrue(w.claim_metal(base, 'own-mission', 4))
        before = w.metal_total(), enemy.metal, base.metal_stock
        self.assertEqual(w.withdraw_metal(enemy, base, 3), 0)
        self.assertEqual(w.withdraw_metal(enemy, base, 3, 'own-mission'), 0)
        self.assertEqual(w.deposit_metal(enemy, base, 1), 0)
        self.assertEqual((w.metal_total(), enemy.metal, base.metal_stock), before)

    def test_worker_death_before_withdrawal_releases_claim_but_keeps_goal(self):
        w, worker, base = self.base_with_stock(stock=8)
        state = w.imperial_states[worker.faction]
        state.goal, state.phase = 'found connected base', 'ASSIGN'
        state.assigned_uid, state.source_base_id, state.claim_id = worker.uid, base.id, 'build'
        self.assertTrue(w.claim_metal(base, state.claim_id, 4))
        before = w.metal_total()
        w._die(worker)
        self.assertEqual(state.goal, 'found connected base')
        self.assertIsNone(state.assigned_uid)
        self.assertNotIn('build', base.claims)
        self.assertAlmostEqual(base.metal_stock, 8)
        self.assertAlmostEqual(w.metal_total(), before, places=8)

    def test_worker_death_after_withdrawal_releases_only_remaining_claim(self):
        w, worker, base = self.base_with_stock(stock=8)
        state = w.imperial_states[worker.faction]
        state.goal, state.phase = 'found connected base', 'ASSIGN'
        state.assigned_uid, state.source_base_id, state.claim_id = worker.uid, base.id, 'build'
        self.assertTrue(w.claim_metal(base, state.claim_id, 4))
        self.assertAlmostEqual(w.withdraw_metal(worker, base, 2, 'build'), 2)
        self.assertAlmostEqual(base.claims['build'], 2)
        before = w.metal_total()
        nearest = min(w.nodes, key=lambda n: ((n.x-worker.x)**2 + (n.y-worker.y)**2))
        ore_before = nearest.amount
        expected_salvage = m.BODY_METAL + worker.metal
        w._die(worker)
        self.assertEqual(state.goal, 'found connected base')
        self.assertNotIn('build', base.claims)
        self.assertAlmostEqual(base.metal_stock, 6)
        self.assertAlmostEqual(nearest.amount - ore_before, expected_salvage)
        self.assertAlmostEqual(w.metal_total(), before, places=8)

    def test_one_base_ration_limit_and_no_foreign_access(self):
        w, worker, base = self.base_with_stock(stock=0)
        ally = next(a for a in w.agents if a.faction == base.owner and a.uid != worker.uid)
        enemy = next(a for a in w.agents if a.faction != base.owner)
        for a in (worker, ally, enemy):
            a.x, a.y, a.energy = base.x, base.y, 10
        w.nutrient -= 3
        base.food_stock += 3
        food_before = w.nutrient + base.food_stock
        consumed_before = w.stats['nutrient_consumed']
        # Foreigners cannot claim base ration even while standing on the base.
        w._metabolize(enemy)
        self.assertAlmostEqual(base.food_stock, 3)
        w._metabolize(worker)
        w._metabolize(ally)
        self.assertAlmostEqual(3 - base.food_stock, m.FOOD_RATE)
        food_after = w.nutrient + base.food_stock
        consumed = w.stats['nutrient_consumed'] - consumed_before
        self.assertAlmostEqual(food_before - food_after, consumed, places=8)

    def test_full_food_capacity_cannot_regenerate_extra_and_empty_pool_cannot_deposit(self):
        w, worker, base = self.base_with_stock(stock=0)
        worker.energy = 80
        base.food_stock = m.BASE_FOOD_CAPACITY
        w.nutrient = m.FOOD_CAPACITY - base.food_stock
        before = w.nutrient + base.food_stock
        self.assertAlmostEqual(w._ecology_step(), 0)
        self.assertAlmostEqual(w.nutrient + base.food_stock, before)
        w.nutrient, base.food_stock = 0, 0
        w._food_distribution_tick = -1
        w._deposit_foods()
        self.assertEqual(base.food_stock, 0)
        self.assertEqual(w.nutrient, 0)

    def test_extinction_returns_base_resources_to_world_once(self):
        w, worker, base = self.base_with_stock(stock=8)
        w.nutrient -= 5
        base.food_stock = 5
        metal_before = w.metal_total()
        food_before = w.nutrient + base.food_stock
        members = [a for a in w.agents if a.faction == worker.faction]
        for member in members:
            w._die(member)
        self.assertNotIn(base, w.bases)
        self.assertEqual(w.imperial_states[worker.faction].phase, 'ABANDONED')
        self.assertAlmostEqual(w.metal_total(), metal_before, places=8)
        self.assertAlmostEqual(w.nutrient, food_before, places=8)
        # Repeated cleanup must not duplicate food or metal.
        w._abandon_extinct()
        self.assertAlmostEqual(w.metal_total(), metal_before, places=8)
        self.assertAlmostEqual(w.nutrient, food_before, places=8)

    def test_goal_and_funded_mission_are_reassigned_to_a_new_generation(self):
        w, old_worker, base = self.base_with_stock(stock=8)
        state = w.imperial_states[old_worker.faction]
        for a in list(w.agents):
            if a.faction == old_worker.faction and a.uid != old_worker.uid:
                w._die(a)
        # Create the descendant with physical body and initial cargo paid from ore.
        node = max(w.nodes, key=lambda n: n.amount)
        node.amount -= m.BODY_METAL + 1
        descendant = w._new_crab(old_worker.faction, base.x, base.y,
                                 generation=1, parent=old_worker.uid)
        self.assertAlmostEqual(w.metal_total(), w.metal_initial, places=8)
        target = next(n for n in w.nodes if n is not w.nodes[0])
        target.x = base.x + (12 if base.x < 80 else -12)
        target.y = base.y
        w._report_observation(descendant, {'food': target})
        state.goal, state.phase = 'found connected second base', 'ASSIGN'
        state.assigned_uid, state.source_base_id = old_worker.uid, base.id
        state.claim_id, state.target_node = 'old-worker', target
        self.assertTrue(w.claim_metal(base, state.claim_id, 4))
        w._die(old_worker)
        self.assertEqual(state.goal, 'found connected second base')
        w._advance_missions()
        self.assertEqual(state.goal, 'found connected second base')
        self.assertEqual(state.assigned_uid, descendant.uid)
        self.assertEqual(state.phase, 'ASSIGN')
        self.assertEqual(descendant.generation, 1)
        self.assertEqual(sum(base.claims.values()), 4)
        self.assertAlmostEqual(w.metal_total(), w.metal_initial, places=8)

    def test_hunger_pauses_expansion_releases_claim_and_feeds_real_energy(self):
        w, worker, base = self.base_with_stock(stock=8)
        hungry = next(a for a in w.agents if a.faction == worker.faction and a.uid != worker.uid)
        hungry.x, hungry.y, hungry.energy = base.x, base.y, 5
        w.nutrient -= 1
        base.food_stock = 1
        state = w.imperial_states[worker.faction]
        state.goal, state.phase = 'found connected second base', 'ASSIGN'
        state.assigned_uid, state.source_base_id, state.claim_id = worker.uid, base.id, 'expansion'
        state.deadline = 100
        self.assertTrue(w.claim_metal(base, state.claim_id, 4))
        metal_before = w.metal_total()
        w._advance_missions()
        self.assertEqual(state.phase, 'PAUSED_EMERGENCY')
        self.assertEqual(state.goal, 'found connected second base')
        self.assertNotIn('expansion', base.claims)
        self.assertEqual(base.metal_stock, 8)
        food_before = base.food_stock
        energy_before = hungry.energy
        w._metabolize(hungry)
        self.assertAlmostEqual(food_before - base.food_stock, m.FOOD_RATE)
        self.assertGreater(hungry.energy, energy_before)
        self.assertAlmostEqual(w.metal_total(), metal_before, places=8)

    def test_no_real_progress_times_out_and_releases_unspent_escrow(self):
        w, worker, base = self.base_with_stock(stock=8)
        state = w.imperial_states[worker.faction]
        target = next(n for n in w.nodes if n is not w.nodes[0])
        target.x = base.x + (12 if base.x < 80 else -12)
        target.y = base.y
        w._report_observation(worker, {'food': target})
        state.goal, state.phase = 'found connected second base', 'FOUND_NEXT'
        state.assigned_uid, state.source_base_id, state.claim_id = worker.uid, base.id, 'stalled'
        state.target_node = target
        state.deadline, state.last_progress_tick = m.STALL_TICKS + 100, 0
        state.closest_distance = abs(worker.x - target.x)
        self.assertTrue(w.claim_metal(base, state.claim_id, 4))
        w.tick = m.STALL_TICKS
        metal_before = w.metal_total()
        w._advance_missions()
        self.assertEqual(state.phase, 'REPLAN')
        self.assertIsNone(state.assigned_uid)
        self.assertNotIn('stalled', base.claims)
        self.assertEqual(state.retries, 1)
        self.assertAlmostEqual(w.metal_total(), metal_before, places=8)

    def test_leader_succession_does_not_erase_faction_objective(self):
        w, worker, base = self.base_with_stock(stock=8)
        replacement = next(a for a in w.agents if a.faction == worker.faction and a.uid != worker.uid)
        target = next(n for n in w.nodes if n is not w.nodes[0])
        target.x = base.x + (12 if base.x < 80 else -12)
        target.y = base.y
        w._report_observation(worker, {'food': target})
        state = w.imperial_states[worker.faction]
        state.goal, state.phase = 'found connected second base', 'FOUND_NEXT'
        state.assigned_uid, state.target_node = worker.uid, target
        state.deadline, state.last_progress_tick = 1000, 0
        w.command.leaders[worker.faction] = worker.uid
        w.command.leaders[worker.faction] = replacement.uid
        w._advance_missions()
        self.assertEqual(state.goal, 'found connected second base')
        self.assertEqual(state.assigned_uid, worker.uid)
        self.assertEqual(state.phase, 'FOUND_NEXT')

    def test_worker_who_fills_cargo_in_transit_does_not_block_claim(self):
        w, worker, base = self.base_with_stock(stock=8)
        state = w.imperial_states[worker.faction]
        target = next(n for n in w.nodes if n is not w.nodes[0])
        target.x = base.x + (12 if base.x < 80 else -12)
        target.y = base.y
        w._report_observation(worker, {'food': target})
        state.goal, state.phase = 'found connected second base', 'ASSIGN'
        state.assigned_uid, state.source_base_id, state.claim_id = worker.uid, base.id, 'expansion'
        state.target_node, state.target_xy = target, (target.x, target.y)
        state.deadline, state.last_progress_tick = 1000, 0
        self.assertTrue(w.claim_metal(base, state.claim_id, 4))
        # Opportunistic mining during transit can fill cargo after assignment.
        self.give_metal(w, worker, 14)
        before = w.metal_total()
        w._advance_missions()
        self.assertEqual(state.phase, 'FOUND_NEXT')
        self.assertGreaterEqual(worker.metal, m.CORE_METAL)
        self.assertNotIn('expansion', base.claims)
        self.assertAlmostEqual(w.metal_total(), before, places=8)

    def test_hazard_overrides_mission_and_decision_trace_matches_action(self):
        w, worker, base = self.base_with_stock(stock=8)
        target = next(n for n in w.nodes if n is not w.nodes[0])
        target.x = base.x + (12 if base.x < 80 else -12)
        target.y = base.y
        state = w.imperial_states[worker.faction]
        state.goal, state.phase = 'found connected second base', 'FOUND_NEXT'
        state.assigned_uid, state.target_node = worker.uid, target
        sensed = w._sense(worker)
        sensed['hazard'] = ({'kind': 'ice', 'x': worker.x + 1, 'y': worker.y}, 0.9)
        f = w.factions[worker.faction]
        decisions_before = f.decisions
        retreat_before = f.decisions_by_action.get('RETREAT', 0)
        w._choose(worker, sensed)
        self.assertEqual(worker.action, 'RETREAT')
        self.assertEqual(m.ACTIONS[worker.chosen], worker.action)
        self.assertIn('environment avoidance', worker.trace['reason'])
        self.assertIn(worker.action, worker.trace['eligible'])
        self.assertEqual(f.decisions, decisions_before + 1)
        self.assertEqual(f.decisions_by_action['RETREAT'], retreat_before + 1)
        self.assertNotEqual(worker.target, (target.x, target.y))

    def test_continuity_does_not_roll_over_at_native_episode_limit(self):
        w = m.ImperialWorld(seed=94227, auto=True, max_agents=60, episode_ticks=120)
        for _ in range(130):
            w.step()
        self.assertEqual(w.episode, 1)
        self.assertEqual(w.tick, 130)
        self.assertAlmostEqual(w.metal_total(), w.metal_initial, places=7)
        self.assertAlmostEqual(w.food_audit['residual'], 0, places=7)

    def test_explicit_new_episode_resets_empire_and_reprovisions_ledger(self):
        w, worker, base = self.base_with_stock(stock=8)
        w.nutrient -= 2
        base.food_stock = 2
        state = w.imperial_states[worker.faction]
        state.goal, state.phase, state.assigned_uid = 'found connected second base', 'ASSIGN', worker.uid
        self.assertTrue(w.claim_metal(base, 'old-claim', 4))
        previous_episode = w.episode
        w.advance_episode()
        self.assertEqual(w.episode, previous_episode + 1)
        self.assertEqual(w.bases, [])
        self.assertTrue(all(s.phase == 'ASSESS' and s.assigned_uid is None for s in w.imperial_states))
        self.assertAlmostEqual(w.metal_total(), w.metal_initial, places=8)
        self.assertLessEqual(w.nutrient, m.FOOD_CAPACITY)

    def test_imperial_instance_does_not_modify_legacy_world_or_its_rng(self):
        a = m.BattleWorld(seed=94233, max_agents=60, episode_ticks=300)
        b = m.BattleWorld(seed=94233, max_agents=60, episode_ticks=300)
        experiment = m.ImperialWorld(seed=94234, max_agents=60, episode_ticks=300)
        for _ in range(150):
            a.step()
            experiment.step()
            b.step()
        self.assertEqual(a.snapshot(), b.snapshot())
        self.assertEqual(a.rng.getstate(), b.rng.getstate())
        self.assertEqual(a.tie_rng.getstate(), b.tie_rng.getstate())
        self.assertNotIn('imperial', a.snapshot())
        self.assertIn('imperial', experiment.snapshot())

    def option_fixture(self):
        w = m.ImperialWorld(seed=94255, auto=False, max_agents=60, strategy='optionality')
        w.hazards = []
        worker = next(a for a in w.agents if a.faction == 0)
        worker.x, worker.y, worker.energy = 25, 25, 80
        return w, worker

    def observe_node(self, w, worker, node, hazard=None):
        sensed = w._sense(worker)
        sensed.update(food=node, enemy=None, pressure=0, hazard=hazard)
        w._report_observation(worker, sensed)

    def test_equal_predicted_sets_keep_nearest_without_reward(self):
        w, worker = self.option_fixture()
        near, far = w.nodes[:2]
        near.x, near.y = 28, 25
        far.x, far.y = 40, 25
        self.observe_node(w, worker, near)
        self.observe_node(w, worker, far)
        before = worker.energy, worker.metal, w.factions[worker.faction].score, w.metal_total()
        selected = w._candidate_nodes(worker.faction, worker, require_site=False)
        self.assertIs(selected[0], near)
        self.assertEqual((worker.energy, worker.metal, w.factions[worker.faction].score, w.metal_total()), before)
        self.assertEqual(w._option_proposals[worker.uid]['target'], [near.x, near.y])

    def test_full_cargo_cannot_falsely_count_future_mining(self):
        w, worker = self.option_fixture()
        node = w.nodes[0]
        node.x, node.y = 28, 25
        self.give_metal(w, worker, 15)
        self.observe_node(w, worker, node)
        w._candidate_nodes(worker.faction, worker, require_site=False)
        options = w._option_proposals[worker.uid]['estimated_options']
        self.assertNotIn('mine_reported_ore', options)
        self.assertNotIn('mine_alternative_reported_ore', options)
        self.assertNotIn('distinct_observed_ore_destination', options)

    def test_known_immediate_hazard_cannot_be_counted_as_a_safe_future(self):
        w, worker = self.option_fixture()
        node = w.nodes[0]
        node.x, node.y = 28, 25
        hazard = ({'kind': 'ice', 'x': 26, 'y': 25}, .9)
        self.observe_node(w, worker, node, hazard=hazard)
        self.assertEqual(w._candidate_nodes(worker.faction, worker, require_site=False), [])
        self.assertNotIn(worker.uid, w._option_proposals)

    def test_observed_depletion_or_expiry_cannot_supply_a_future_target(self):
        w, worker = self.option_fixture()
        node = w.nodes[0]
        node.x, node.y = 28, 25
        self.observe_node(w, worker, node)
        self.assertTrue(w._candidate_nodes(worker.faction, worker, require_site=False))
        node.amount = 0
        self.observe_node(w, worker, node)
        self.assertEqual(w._candidate_nodes(worker.faction, worker, require_site=False), [])
        node.amount = 1
        self.observe_node(w, worker, node)
        w.tick += 81
        self.assertEqual(w._candidate_nodes(worker.faction, worker, require_site=False), [])

    def test_unaffordable_travel_is_not_a_future_option(self):
        w, worker = self.option_fixture()
        worker.energy = 36
        node = w.nodes[0]
        node.x, node.y = 65, 25
        self.observe_node(w, worker, node)
        self.assertEqual(w._candidate_nodes(worker.faction, worker, require_site=False), [])
        self.assertNotIn(worker.uid, w._option_proposals)

    def test_coincident_ore_records_do_not_inflate_opportunities(self):
        w, worker = self.option_fixture()
        first, duplicate = w.nodes[:2]
        first.x = duplicate.x = 28
        first.y = duplicate.y = 25
        self.observe_node(w, worker, first)
        self.observe_node(w, worker, duplicate)
        self.assertTrue(w._candidate_nodes(worker.faction, worker, require_site=False))
        self.assertNotIn('distinct_observed_ore_destination',
                         w._option_proposals[worker.uid]['estimated_options'])

    def test_dead_worker_cannot_receive_future_option_proposal(self):
        w, worker = self.option_fixture()
        node = w.nodes[0]
        node.x, node.y = 28, 25
        self.observe_node(w, worker, node)
        w._die(worker)
        self.assertEqual(w._candidate_nodes(worker.faction, worker, require_site=False), [])
        self.assertNotIn(worker.uid, w._option_proposals)

    def test_optionality_can_choose_distinct_observed_opportunity_over_nearest(self):
        w, worker = self.option_fixture()
        near, mid, alternative = w.nodes[:3]
        near.x, near.y = 28, 25
        mid.x, mid.y = 40, 25
        alternative.x, alternative.y = 44, 25
        for node in (near, mid, alternative):
            self.observe_node(w, worker, node)
        w.strategy = 'imperial'
        ordinary = w._candidate_nodes(worker.faction, worker, require_site=False)
        self.assertIs(ordinary[0], near)
        w.strategy = 'optionality'
        options = w._candidate_nodes(worker.faction, worker, require_site=False)
        self.assertIs(options[0], mid)
        self.assertIn('distinct_observed_ore_destination',
                      w._option_proposals[worker.uid]['estimated_options'])
        self.assertEqual(w.factions[worker.faction].score, 0)

    def test_predicted_opportunity_is_not_a_claim_about_real_next_choice(self):
        w, worker = self.option_fixture()
        node = w.nodes[0]
        node.x, node.y = 28, 25
        sensed = w._sense(worker)
        sensed.update(food=node, enemy=None, pressure=0, hazard=None)
        w._report_observation(worker, sensed)
        self.assertTrue(w._candidate_nodes(worker.faction, worker, require_site=False))
        state = w.imperial_states[worker.faction]
        state.phase, state.assigned_uid = 'FOUND_FIRST', worker.uid
        state.target_node, state.target_xy = node, (node.x, node.y)
        w._choose(worker, sensed)
        self.assertEqual(worker.action, 'MINE')
        self.assertIn(worker.uid, w._option_pending)
        next_sensed = w._sense(worker)
        next_sensed.update(food=None, enemy=None, pressure=0, hazard=None)
        w._report_observation(worker, next_sensed)
        # A subsequent decision before arrival is not an observed arrival.
        self.assertIn(worker.uid, w._option_pending)
        self.assertEqual(len(w.option_traces), 0)
        pending = w._option_pending[worker.uid]
        self.assertNotIn('MINE', pending['observed_next_eligible'])
        self.assertGreater(pending['next_distance_to_target'], m.BASE_REACH)
        # Controlled transition to the planned coordinate, then independent
        # observation: a forecast can be disproved when its resource is gone.
        worker.x, worker.y = node.x, node.y
        arrival_sensed = w._sense(worker)
        arrival_sensed.update(food=None, enemy=None, pressure=0, hazard=None)
        w._report_observation(worker, arrival_sensed)
        trace = w.option_traces[-1]
        self.assertIn('mine_reported_ore', trace['estimated_options'])
        self.assertNotIn('MINE', trace['observed_next_eligible'])
        self.assertNotIn('MINE', trace['arrival_eligible'])
        self.assertNotIn('mine_reported_ore', trace['arrival_physical_options'])
        self.assertEqual(trace['outcome'], 'arrived_planned_coordinate')
        self.assertEqual(trace['arrival_position'], [node.x, node.y])


if __name__ == '__main__':
    unittest.main()
