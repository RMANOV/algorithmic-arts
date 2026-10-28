import sys
import math
import unittest
from pathlib import Path
from types import MethodType, SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "CHITIN"))
import imperial
import unified


class UnifiedTests(unittest.TestCase):
    def world(self):
        return unified.UnifiedWorld(
            seed=19421, max_agents=60, strategy="optionality", instinct_faction=0
        )

    def candidate(self, world):
        agent = next(
            a for a in world.agents if a.faction == 1 and a.trophic == "forager"
        )
        world.tick = 20
        world.ooda_next_observation_tick = 21
        world.hazards = []
        agent.energy = 40.0
        agent.health = 70.0
        agent.metal = 0.0
        state = world.imperial_states[1]
        state.phase = "SECURE"
        state.assigned_uid = agent.uid
        state.created_tick = 10
        state.target_node = world.nodes[0]
        state.target_xy = (state.target_node.x, state.target_node.y)
        world.ooda_previous[agent.uid] = (10, 39.0)
        sensed = world._sense(agent)
        sensed.update(enemy=None, enemies=[], pressure=0, hazard=None)
        return agent, state, sensed

    def test_real_ooda_decision_and_observed_energy(self):
        world = self.world()
        agent, state, sensed = self.candidate(world)
        world._choose(agent, sensed)
        self.assertEqual(agent.action, "RETREAT")
        self.assertEqual(agent.target, (agent.x, agent.y))
        self.assertEqual(world.ooda_total, 1)
        self.assertEqual(world.ooda_evaluations, 1)
        record = world.ooda_pending[agent.uid]
        self.assertEqual(record["source_versions"], unified.SOURCE_VERSIONS)
        self.assertEqual(
            set(record["source_versions"]),
            {"imperial", "battle", "unified", "dsl", "live_dsl", "program"},
        )
        self.assertTrue(all(len(v) == 64 for v in record["source_versions"].values()))
        self.assertEqual(record["actual_action"], "RETREAT")
        self.assertEqual(record["actual_target"], [agent.x, agent.y])
        self.assertEqual(
            record["forecast_scope"],
            "action code only; targets and world dynamics are not modeled",
        )
        self.assertEqual(
            record["forecast_input_hash"],
            unified.forecast_input_digest(
                record["observation_hash"],
                record["seed"],
                record["episode"],
                record["world_run"],
                record["actor_uid"],
                record["tick"],
                record["prior_tick"],
                record["prior_energy"],
                record["observed_rate"],
            ),
        )
        self.assertAlmostEqual(record["predicted_energy"], 40.5)
        self.assertEqual(record["program_executed"], {"Seq": 1, "If": 2, "Repeat": 1})
        self.assertIsNone(record["goal"]["probability"])
        agent.energy = 41
        world.tick = 25
        world._finish_ooda()
        observed = world.ooda_records[-1]
        self.assertEqual(observed["outcome"], "observed_alive")
        self.assertEqual(observed["actual_energy"], 41)
        self.assertAlmostEqual(observed["absolute_error"], 0.5)
        self.assertNotIn(agent.uid, world.ooda_pending)

    def test_forecast_lineage_changes_when_prior_observed_rate_changes(self):
        world = self.world()
        agent, state, sensed = self.candidate(world)
        snapshot = world._observation(
            agent, sensed, world.eligible_indices(agent, sensed)
        )
        a = unified.live_dsl.evaluate(unified.PROGRAM, snapshot, 0.1)
        b = unified.live_dsl.evaluate(unified.PROGRAM, snapshot, 0.2)
        self.assertEqual(a["observation_hash"], b["observation_hash"])
        self.assertNotEqual(a["predicted_energy"], b["predicted_energy"])
        ha = unified.forecast_input_digest(
            a["observation_hash"],
            world.seed,
            world.episode,
            world.world_run_number,
            agent.uid,
            world.tick,
            10,
            39,
            0.1,
        )
        hb = unified.forecast_input_digest(
            b["observation_hash"],
            world.seed,
            world.episode,
            world.world_run_number,
            agent.uid,
            world.tick,
            10,
            38,
            0.2,
        )
        self.assertNotEqual(ha, hb)

    def test_dsl_mine_branch_is_reachable_and_preserves_native_mission_target(self):
        world = self.world()
        agent, state, sensed = self.candidate(world)
        agent.energy = 47
        world.ooda_previous[agent.uid] = (10, 46)
        world._choose(agent, sensed)
        self.assertEqual(agent.action, "MINE")
        self.assertEqual(agent.target, state.target_xy)
        self.assertEqual(world.ooda_total, 0)
        self.assertEqual(world.ooda_evaluations, 1)
        self.assertEqual(
            world.ooda_pending[agent.uid]["decision_effect"],
            "agrees with native SECURE MINE",
        )

    def test_observed_rate_changes_live_choice_at_same_current_energy(self):
        choices = []
        for prior_energy in (44.4, 42.5):
            world = self.world()
            agent, state, sensed = self.candidate(world)
            agent.energy = 44.5
            world.ooda_previous[agent.uid] = (10, prior_energy)
            world._choose(agent, sensed)
            choices.append(
                (agent.action, world.ooda_pending[agent.uid]["predicted_energy"])
            )
        self.assertEqual([a for a, _ in choices], ["RETREAT", "MINE"])
        self.assertLess(choices[0][1], 45)
        self.assertGreater(choices[1][1], 45)

    def test_wait_at_most_once_for_same_mission(self):
        world = self.world()
        agent, state, sensed = self.candidate(world)
        world._choose(agent, sensed)
        world.tick = 30
        agent.energy = 41
        world._choose(agent, sensed)
        self.assertEqual(world.ooda_total, 1)
        self.assertEqual(agent.action, "MINE")

    def test_passive_unselected_prediction_is_excluded_without_actuation(self):
        world = self.world()
        agent, state, sensed = self.candidate(world)
        state.phase = "MAINTAIN"
        world.ooda_next_observation_tick = 0
        world.factions[agent.faction].method = "Utility"
        with patch.object(world, "_utility", return_value=[9, -5, -5, 0]):
            world._choose(agent, sensed)
        self.assertEqual(agent.action, "MINE")
        self.assertEqual(world.ooda_passive_evaluations, 1)
        self.assertEqual(world.ooda_total, 0)
        self.assertEqual(world.ooda_records[-1]["channel"], "observer")
        self.assertEqual(world.ooda_records[-1]["outcome"], "excluded_unchosen")
        self.assertNotIn("actual_energy", world.ooda_records[-1])

    def test_passive_observer_does_not_change_physics_or_either_rng(self):
        plain = self.world()
        observed = self.world()
        plain._mission_proposal = MethodType(
            imperial.ImperialWorld._mission_proposal, plain
        )
        observed._mission_proposal = MethodType(
            imperial.ImperialWorld._mission_proposal, observed
        )
        plain._passive_observation = lambda agent, sensed: None
        for _ in range(400):
            plain.step()
            observed.step()
            self.assertEqual(plain.rng.getstate(), observed.rng.getstate())
            self.assertEqual(plain.tie_rng.getstate(), observed.tie_rng.getstate())
            a = plain.snapshot()
            b = observed.snapshot()
            a["imperial"].pop("ooda")
            b["imperial"].pop("ooda")
            self.assertEqual(a, b)
            if plain._imperial_done:
                break

    def test_bounded_evidence_counts_discarded_records(self):
        world = self.world()
        for n in range(unified.MAX_RECORDS + 1):
            world._record_ooda({"n": n})
        report = world.snapshot()["imperial"]["ooda"]
        self.assertEqual(len(report["records"]), unified.MAX_RECORDS)
        self.assertEqual(report["recorded_total"], unified.MAX_RECORDS + 1)
        self.assertEqual(report["records_dropped"], 1)
        self.assertFalse(report["retained_all_recorded_ooda_events"])
        self.assertEqual(
            report["history_scope"],
            "selected sampled OODA only; not complete world decisions",
        )

    def test_outcome_totals_preserve_overflowed_deaths_and_censoring(self):
        with patch.object(unified, "MAX_RECORDS", 2):
            world = self.world()
            for outcome in (
                "observed_dead",
                "censored_epoch_change",
                "excluded_unchosen",
                "observed_dead",
            ):
                world._record_ooda({"outcome": outcome})
            report = world.snapshot()["imperial"]["ooda"]
        self.assertEqual(
            report["outcomes_total"],
            {"observed_dead": 2, "censored_epoch_change": 1, "excluded_unchosen": 1},
        )
        self.assertEqual(report["recorded_total"], 4)
        self.assertEqual(report["records_dropped"], 2)
        self.assertEqual(
            [r["outcome"] for r in report["records"]],
            ["excluded_unchosen", "observed_dead"],
        )

    def test_rejected_native_episode_transition_preserves_pending_outcome(self):
        world = self.world()
        agent, state, sensed = self.candidate(world)
        world._choose(agent, sensed)
        record = world.ooda_pending[agent.uid]
        previous = dict(world.ooda_previous)
        episode = world.episode
        world._in_native_step = True
        try:
            world.advance_episode()
        finally:
            world._in_native_step = False
        self.assertEqual(world.episode, episode)
        self.assertIs(world.ooda_pending[agent.uid], record)
        self.assertNotIn("outcome", record)
        self.assertEqual(world.ooda_previous, previous)
        self.assertEqual(world.ooda_records_total, 0)

    def test_title_preserves_actual_goal_reason_and_reserves(self):
        world = self.world()
        agent, state, sensed = self.candidate(world)
        state.goal = "save metal for construction"
        state.reason = "collect ore"
        base = imperial.Base(
            1, agent.faction, agent.x, agent.y, metal_stock=3.5, food_stock=2.1
        )
        world.bases.append(base)
        title = unified.window_title(world, agent)
        self.assertIn("UNIFIED EXPERIMENT", title)
        self.assertIn("INSTINCT 0", title)
        self.assertIn("OODA observed", title)
        self.assertIn("save metal for construction", title)
        self.assertIn("collect ore", title)
        self.assertIn("metal 3.5 food 2.1", title)

    def test_new_mission_does_not_overwrite_unresolved_cohort(self):
        world = self.world()
        agent, state, sensed = self.candidate(world)
        world._choose(agent, sensed)
        first = world.ooda_pending[agent.uid]
        state.created_tick = 19
        world.tick = 21
        agent.energy = 40.5
        world._choose(agent, sensed)
        self.assertEqual(world.ooda_evaluations, 1)
        self.assertIs(world.ooda_pending[agent.uid], first)

    def test_unresolved_and_invalid_dsl_fail_to_native(self):
        for reply in ({"status": "unresolved", "candidates": []}, None):
            world = self.world()
            agent, state, sensed = self.candidate(world)
            with patch.object(
                unified.live_dsl,
                "evaluate",
                side_effect=(
                    unified.dsl.DSLReject("budget") if reply is None else None
                ),
                return_value=reply,
            ):
                world._choose(agent, sensed)
            self.assertEqual(world.ooda_total, 0)
            self.assertEqual(agent.action, "MINE")

    def test_stale_forged_or_malformed_proposal_fails_to_native(self):
        for mutation in ("hash", "goal_deadline", "no_goal", "invalid_execution"):
            world = self.world()
            agent, state, sensed = self.candidate(world)
            actual = unified.live_dsl.evaluate

            def tamper(program, snapshot, rate):
                proposal = actual(program, snapshot, rate)
                if mutation == "hash":
                    proposal["observation_hash"] = "0" * 64
                elif mutation == "goal_deadline":
                    proposal["goals"][0]["deadline_tick"] += 1
                elif mutation == "no_goal":
                    proposal["goals"] = []
                else:
                    proposal["executed"] = "invalid"
                return proposal

            with patch.object(unified.live_dsl, "evaluate", side_effect=tamper):
                world._choose(agent, sensed)
            self.assertEqual(world.ooda_total, 0)
            self.assertEqual(world.ooda_evaluations, 0)
            self.assertEqual(world.ooda_fallbacks, 1)
            self.assertEqual(agent.action, "MINE")

    def test_action_boundary_rechecks_new_hazard_and_mission_target(self):
        for mutation in ("hazard", "target", "trophic"):
            world = self.world()
            agent, state, sensed = self.candidate(world)
            actual = unified.live_dsl.evaluate

            def tamper(program, snapshot, rate):
                proposal = actual(program, snapshot, rate)
                if mutation == "hazard":
                    sensed["hazard"] = (
                        {"kind": "ice", "x": agent.x + 1, "y": agent.y},
                        0.9,
                    )
                elif mutation == "target":
                    state.target_node = world.nodes[1]
                else:
                    agent.trophic = "hunter"
                return proposal

            with patch.object(unified.live_dsl, "evaluate", side_effect=tamper):
                world._choose(agent, sensed)
            self.assertEqual(world.ooda_total, 0)
            self.assertEqual(world.ooda_evaluations, 0)
            self.assertEqual(world.ooda_fallbacks, 1)

    def test_hunter_negative_rate_missing_history_and_instinct_do_not_intervene(self):
        world = self.world()
        agent, state, sensed = self.candidate(world)
        agent.trophic = "hunter"
        world._choose(agent, sensed)
        self.assertEqual(world.ooda_total, 0)
        agent.trophic = "forager"
        world.ooda_previous[agent.uid] = (10, 42)
        world._choose(agent, sensed)
        self.assertEqual(world.ooda_total, 0)
        world.ooda_previous.pop(agent.uid, None)
        world._choose(agent, sensed)
        self.assertEqual(world.ooda_total, 0)
        agent.faction = 0
        world._choose(agent, sensed)
        self.assertEqual(world.ooda_total, 0)
        self.assertNotIn(agent.uid, world.ooda_previous)

    def test_stale_prior_and_program_mutation_fail_closed(self):
        world = self.world()
        agent, state, sensed = self.candidate(world)
        world.ooda_previous[agent.uid] = (-11, 39)
        world._choose(agent, sensed)
        self.assertEqual(world.ooda_total, 0)
        world = self.world()
        agent, state, sensed = self.candidate(world)
        with patch.object(unified, "_program_hash", return_value="changed"):
            world._choose(agent, sensed)
        self.assertEqual(world.ooda_total, 0)
        self.assertEqual(world.ooda_fallbacks, 1)
        world = self.world()
        agent, state, sensed = self.candidate(world)
        with patch.object(unified, "PROGRAM", {"not_json": object()}):
            world._choose(agent, sensed)
        self.assertEqual(world.ooda_total, 0)
        self.assertEqual(world.ooda_fallbacks, 1)

    def test_retreat_at_current_target_can_move_due_to_separation(self):
        world = self.world()
        agent, state, sensed = self.candidate(world)
        world._choose(agent, sensed)
        neighbor = next(a for a in world.agents if a is not agent)
        neighbor.x = agent.x - 0.1
        neighbor.y = agent.y
        world._rebuild_grid()
        x, y, energy = agent.x, agent.y, agent.energy
        world._move(agent)
        self.assertGreater(math.hypot(agent.x - x, agent.y - y), 0)
        self.assertLess(agent.energy, energy)
        world.tick = 25
        world._finish_ooda()
        self.assertGreater(world.ooda_records[-1]["displacement"], 0)

    def test_emergency_overrides_and_eligibility_are_not_bypassed(self):
        world = self.world()
        agent, state, sensed = self.candidate(world)
        sensed["hazard"] = ({"kind": "ice", "x": agent.x + 1, "y": agent.y}, 0.9)
        world._choose(agent, sensed)
        self.assertEqual(agent.action, "RETREAT")
        self.assertEqual(world.ooda_total, 0)
        world = self.world()
        agent, state, sensed = self.candidate(world)
        sensed["food"] = None
        world._choose(agent, sensed)
        self.assertEqual(world.ooda_total, 0)

    def test_pending_death_and_censor_not_misreported(self):
        world = self.world()
        agent, state, sensed = self.candidate(world)
        world._choose(agent, sensed)
        world.tick = 22
        world._die(agent)
        world.tick = 25
        world._finish_ooda()
        self.assertEqual(world.ooda_records[-1]["outcome"], "observed_dead")
        self.assertNotIn("absolute_error", world.ooda_records[-1])
        world = self.world()
        agent, state, sensed = self.candidate(world)
        world._choose(agent, sensed)
        world.tick = 22
        world.advance_episode()
        self.assertEqual(world.ooda_records[-1]["outcome"], "censored_epoch_change")
        self.assertEqual(world.ooda_pending, {})

    def test_death_is_recorded_at_death_before_epoch_change(self):
        world = self.world()
        agent, state, sensed = self.candidate(world)
        world._choose(agent, sensed)
        world.tick = 22
        world._die(agent)
        self.assertNotIn(agent.uid, world.ooda_pending)
        self.assertEqual(world.ooda_records[-1]["outcome"], "observed_dead")
        self.assertEqual(world.ooda_records[-1]["outcome_tick"], 22)
        self.assertEqual(world.ooda_records_total, 1)
        world.advance_episode()
        self.assertEqual(world.ooda_records_total, 1)
        self.assertEqual(world.ooda_records[-1]["outcome"], "observed_dead")

    def test_unobserved_actor_removal_is_not_inferred_to_be_death(self):
        world = self.world()
        agent, state, sensed = self.candidate(world)
        world._choose(agent, sensed)
        world._alive.pop(agent.uid)
        world.tick = 25
        world._finish_ooda()
        self.assertEqual(world.ooda_records[-1]["outcome"], "unresolved_actor_missing")

    def test_death_after_missed_horizon_is_not_backdated(self):
        world = self.world()
        agent, state, sensed = self.candidate(world)
        world._choose(agent, sensed)
        world.tick = 26
        world._die(agent)
        world._finish_ooda()
        self.assertEqual(world.ooda_records[-1]["outcome"], "unresolved_missed_horizon")

    def test_last_reproducer_guard_keeps_actual_build(self):
        world = self.world()
        agent, state, sensed = self.candidate(world)
        world.protect_last_reproducer = True
        agent.energy = 90
        agent.age = 150
        agent.health = 70
        agent.metal = 6
        agent.merit = 4
        agent.last_birth = -1000
        for other in world.agents:
            if other.faction == agent.faction and other is not agent:
                other.merit = 0
        with (
            patch.object(world, "_utility", return_value=[-2, 10, -2, -2]),
            patch.object(world, "_lookahead", return_value=([-2, 10, -2, -2], "test")),
        ):
            world.factions[agent.faction].method = "Utility"
            world._choose(agent, sensed)
        self.assertEqual(agent.action, "BUILD")
        self.assertEqual(world.ooda_total, 0)

    def _two_to_one(self, winner=1, loser=4):
        world = self.world()
        for agent in world.agents:
            if agent.faction not in (winner, loser):
                agent.health = 0
            elif agent.faction == loser:
                agent.health = 0.01
                agent.age = 1800
                agent.energy = 80
            else:
                agent.health = 70
                agent.energy = 80
        world.hazards = []
        world.step()
        return world

    def test_winner_is_single_event_with_terminal_snapshot_and_new_epoch(self):
        for winner in (1, 3, 5):
            world = self._two_to_one(winner=winner, loser=(winner + 1) % 6)
            self.assertEqual(world.ooda_terminal["winner_faction"], winner)
            self.assertTrue(world._imperial_done)
            self.assertEqual(len(world.terminal_history), 1)
            terminal = world.terminal_history[-1]
            self.assertEqual(terminal["event"]["kind"], "winner")
            self.assertAlmostEqual(
                terminal["event"]["metal_total"], terminal["event"]["metal_initial"]
            )
            self.assertEqual(
                terminal["snapshot"]["imperial"]["ooda"]["terminal"]["winner_faction"],
                winner,
            )
            tick = world.tick
            world.step()
            self.assertEqual(world.tick, tick)
            self.assertEqual(len(world.terminal_history), 1)
            previous_epoch = world.episode
            world.advance_episode()
            self.assertEqual(world.episode, previous_epoch + 1)
            self.assertIsNone(world.ooda_terminal)
            self.assertFalse(world._imperial_done)
            self.assertEqual(world.strategy, "optionality")
            self.assertEqual(world.instinct_faction, 0)
            self.assertAlmostEqual(world.metal_total(), world.metal_initial)
            self.assertEqual(len(world.terminal_history), 1)
            self.assertEqual(
                world.snapshot()["imperial"]["ooda"]["past_winners"][-1][
                    "winner_faction"
                ],
                winner,
            )

    def test_single_faction_at_start_wins_and_extinction_is_not_victory(self):
        world = self.world()
        for agent in world.agents:
            if agent.faction != 2:
                agent.health = 0
            else:
                agent.energy = 80
                agent.health = 70
        world.hazards = []
        world.step()
        self.assertEqual(world.ooda_terminal["winner_faction"], 2)
        empty = self.world()
        for agent in empty.agents:
            agent.health = 0
        empty.step()
        self.assertTrue(empty._imperial_done)
        self.assertIsNone(empty.ooda_terminal)
        fresh = unified.restart_unified(empty)
        self.assertEqual(fresh.seed, empty.seed + 1)
        self.assertEqual(fresh.strategy, "optionality")
        self.assertEqual(fresh.instinct_faction, 0)
        self.assertEqual(fresh.recent_extinctions[-1]["status"], "extinct")
        self.assertAlmostEqual(fresh.metal_total(), fresh.metal_initial)

    def test_extinction_restart_preserves_outcome_and_sampling_counters(self):
        with patch.object(unified, "MAX_RECORDS", 2):
            old = self.world()
            for outcome in (
                "observed_dead",
                "censored_epoch_change",
                "excluded_unchosen",
                "observed_dead",
            ):
                old._record_ooda({"outcome": outcome})
            old.ooda_evaluations = 4
            old.ooda_total = 1
            old.ooda_passive_evaluations = 3
            old.ooda_observer_opportunities = 12
            old.ooda_fallbacks = 2
            for agent in old.agents:
                agent.health = 0
            old.step()
            self.assertTrue(old._imperial_done)
            self.assertEqual(old.agents, [])
            fresh = unified.restart_unified(old)
            report = fresh.snapshot()["imperial"]["ooda"]
            self.assertEqual(
                report["outcomes_total"],
                {
                    "observed_dead": 2,
                    "censored_epoch_change": 1,
                    "excluded_unchosen": 1,
                },
            )
            self.assertEqual(report["recorded_total"], 4)
            self.assertEqual(report["records_dropped"], 2)
            self.assertEqual(len(report["records"]), 2)
            self.assertEqual(
                (
                    report["evaluations"],
                    report["interventions"],
                    report["passive_evaluations"],
                    report["observer_opportunities"],
                    report["fallbacks"],
                ),
                (4, 1, 3, 12, 2),
            )
            fresh._record_ooda({"outcome": "observed_dead"})
            self.assertEqual(old.ooda_outcomes_total["observed_dead"], 2)
            self.assertEqual(fresh.ooda_outcomes_total["observed_dead"], 3)

    def test_paused_or_minimized_window_does_not_restart_winner(self):
        world = self._two_to_one()
        app = object.__new__(unified.UnifiedApp)
        app.closed = False
        app.running = False
        app._visible = True
        app.error = None
        app.root = SimpleNamespace(state=lambda: "normal")
        app.world = world
        app.focus_uid = None
        app.credit = 0
        app._last = 0
        app._notice = ""
        app._notice_until = 0
        with patch.object(imperial.ImperialApp, "frame", return_value=None):
            epoch = world.episode
            app.frame()
            self.assertEqual(world.episode, epoch)
            app.running = True
            app.root = SimpleNamespace(state=lambda: "iconic")
            app.frame()
            self.assertEqual(world.episode, epoch)
            app.root = SimpleNamespace(state=lambda: "normal")
            app.frame()
            self.assertEqual(world.episode, epoch + 1)
            self.assertIn("WINS", app._notice)


if __name__ == "__main__":
    unittest.main()
