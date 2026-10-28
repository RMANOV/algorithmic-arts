"""Opt-in live CHITIN experiment; bounded OODA gate, never an external agent."""

from __future__ import annotations

import argparse
from collections import deque
import copy
from functools import partial
import hashlib
import json
import math
from pathlib import Path
import sys
import time

import battle_evolution as model
import imperial

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "lab" / "ooda_shadow"))
import dsl
import unified_dsl as live_dsl

MAX_RECORDS = 256
HORIZON = 5
MAX_PREVIOUS_AGE = 30
MIN_POSITIVE_RATE = 0.005
WAIT_THRESHOLD = 45.0
MAX_GATE_ENERGY = 95.0

# The versioned program uses a real bounded Repeat/Add to forecast energy.
# Its rate is a hypothesis from this agent's observations, not a calibration.
PROGRAM = live_dsl.PROGRAM


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _program_hash():
    return hashlib.sha256(
        json.dumps(
            PROGRAM,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()


def forecast_input_digest(
    snapshot_hash, seed, episode, world_run, uid, tick, prior_tick, prior_energy, rate
):
    context = {
        "observation_hash": snapshot_hash,
        "seed": seed,
        "episode": episode,
        "world_run": world_run,
        "actor_uid": uid,
        "tick": tick,
        "prior_tick": prior_tick,
        "prior_energy": prior_energy,
        "observed_rate": rate,
    }
    return hashlib.sha256(
        json.dumps(
            context,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()


# Capture the versions once, when these modules are loaded. A later on-disk
# edit does not change the already-loaded policy in this running process.
SOURCE_VERSIONS = {
    "unified": _sha(__file__),
    "dsl": _sha(dsl.__file__),
    "live_dsl": _sha(live_dsl.__file__),
    "program": _program_hash(),
    "imperial": _sha(HERE / "imperial.py"),
    "battle": _sha(HERE / "battle_evolution.py"),
}


def _program_is_frozen():
    try:
        return _program_hash() == SOURCE_VERSIONS["program"]
    except (TypeError, ValueError, OverflowError, RecursionError):
        return False


class UnifiedWorld(imperial.ImperialWorld):
    """Same physical world, with an explicitly limited OODA intervention."""

    def __init__(self, *args, **kwargs):
        self.ooda_records = deque(maxlen=MAX_RECORDS)
        self.ooda_records_total = 0
        self.ooda_records_dropped = 0
        self.ooda_outcomes_total = {}
        self.ooda_pending = {}
        self.ooda_previous = {}
        self.ooda_used = set()
        self.ooda_draft = None
        self.ooda_total = 0
        self.ooda_evaluations = 0
        self.ooda_fallbacks = 0
        self.ooda_passive_evaluations = 0
        self.ooda_observer_opportunities = 0
        self.ooda_next_observation_tick = 0
        self.ooda_terminal = None
        self.terminal_history = deque(maxlen=3)
        self._ooda_hashes = {
            name: SOURCE_VERSIONS[name] for name in ("imperial", "battle")
        }
        super().__init__(*args, **kwargs)

    def _observation(self, agent, sensed, eligible):
        ore = sensed.get("food")  # The native 'food' field is ore, not nutrition.
        return {
            "seed": self.seed,
            "episode": self.episode,
            "tick": self.tick,
            "knowledge_cutoff_tick": self.tick,
            "actor_uid": agent.uid,
            "model_version": model.MODEL_VERSION,
            "runtime_sha256": dict(self._ooda_hashes),
            "legal_actions": [model.ACTIONS[i] for i in eligible],
            "energy": agent.energy,
            "health": agent.health,
            "observed_node": (
                {"x": ore.x, "y": ore.y, "amount": ore.amount} if ore else None
            ),
            "observation_scope": "one actor, one decision; not a complete world ledger",
        }

    def _choose(self, agent, sensed):
        self.ooda_draft = None
        passive = self._passive_observation(agent, sensed)
        super()._choose(agent, sensed)
        draft = self.ooda_draft
        if draft is None and passive is not None:
            draft = passive
            self.ooda_evaluations += 1
            self.ooda_passive_evaluations += 1
        if agent.faction != self.instinct_faction:
            self.ooda_previous[agent.uid] = (self.tick, agent.energy)
        else:
            self.ooda_previous.pop(agent.uid, None)
        if draft is not None:
            draft["actual_action"] = agent.action
            draft["actual_target"] = (
                list(agent.target) if agent.target is not None else None
            )
            draft["forecast_scope"] = (
                "action code only; targets and world dynamics are not modeled"
            )
            draft["decision_id"] = agent.decision_id
            if agent.action == draft["proposed_action"]:
                self.ooda_pending[agent.uid] = draft
            else:
                draft["outcome"] = "excluded_unchosen"
                self._record_ooda(draft)
        self.ooda_draft = None

    def _record_ooda(self, record):
        outcome = record.get("outcome", "unclassified")
        self.ooda_outcomes_total[outcome] = self.ooda_outcomes_total.get(outcome, 0) + 1
        if len(self.ooda_records) == self.ooda_records.maxlen:
            self.ooda_records_dropped += 1
        self.ooda_records.append(record)
        self.ooda_records_total += 1

    def _passive_observation(self, agent, sensed):
        """Bounded prediction before native choice; never changes that choice."""
        if (
            agent.faction == self.instinct_faction
            or agent.trophic != "forager"
            or not self._living(agent)
        ):
            return None
        self.ooda_observer_opportunities += 1
        if (
            self.tick < self.ooda_next_observation_tick
            or agent.uid in self.ooda_pending
        ):
            return None
        prior = self.ooda_previous.get(agent.uid)
        if (
            prior is None
            or self.tick <= prior[0]
            or self.tick - prior[0] > MAX_PREVIOUS_AGE
        ):
            return None
        rate = (agent.energy - prior[1]) / (self.tick - prior[0])
        if (
            not math.isfinite(rate)
            or rate <= MIN_POSITIVE_RATE
            or not _program_is_frozen()
        ):
            return None
        eligible = self.eligible_indices(agent, sensed)
        snapshot = self._observation(agent, sensed, eligible)
        snapshot_hash = hashlib.sha256(
            json.dumps(
                snapshot,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
                allow_nan=False,
            ).encode("utf-8")
        ).hexdigest()
        try:
            proposal = live_dsl.evaluate(PROGRAM, snapshot, rate)
        except Exception:
            return None
        if not isinstance(proposal, dict):
            return None
        candidates = proposal.get("candidates")
        goals = proposal.get("goals")
        executed = proposal.get("executed")
        if (
            not isinstance(candidates, list)
            or len(candidates) != 1
            or candidates[0] not in snapshot["legal_actions"]
            or not isinstance(goals, list)
            or len(goals) != 1
            or not isinstance(goals[0], dict)
            or not isinstance(executed, dict)
            or set(executed) != {"Seq", "If", "Repeat"}
            or any(
                not isinstance(v, int) or isinstance(v, bool) or v < 1
                for v in executed.values()
            )
        ):
            return None
        goal = goals[0]
        fuel = proposal.get("fuel_used")
        if (
            proposal.get("status") != "proposed"
            or proposal.get("version") != live_dsl.VERSION
            or proposal.get("observation_hash") != snapshot_hash
            or proposal.get("forecast_horizon") != HORIZON
            or not dsl.number(proposal.get("predicted_energy"))
            or not 0 <= proposal["predicted_energy"] <= 100
            or not isinstance(fuel, int)
            or isinstance(fuel, bool)
            or not 0 <= fuel <= live_dsl.MAX_FUEL
            or goal.get("actor_uid") != agent.uid
            or goal.get("seed") != self.seed
            or goal.get("episode") != self.episode
            or goal.get("knowledge_cutoff_tick") != self.tick
            or goal.get("deadline_tick") != self.tick + HORIZON
            or goal.get("observation_hash") != snapshot_hash
            or goal.get("metric") != "actor_alive"
            or goal.get("operator") != "status_equals"
            or goal.get("expected") is not True
            or goal.get("probability") is not None
            or snapshot["tick"] != self.tick
            or snapshot["actor_uid"] != agent.uid
            or agent.energy != snapshot["energy"]
            or agent.health != snapshot["health"]
            or not self._living(agent)
            or agent.faction == self.instinct_faction
            or agent.uid in self.ooda_pending
        ):
            return None
        self.ooda_next_observation_tick = self.tick + 25
        return {
            "world_run": self.world_run_number,
            "seed": self.seed,
            "episode": self.episode,
            "actor_uid": agent.uid,
            "faction": agent.faction,
            "tick": self.tick,
            "deadline": self.tick + HORIZON,
            "source_versions": dict(SOURCE_VERSIONS),
            "observation_hash": snapshot_hash,
            "forecast_input_hash": forecast_input_digest(
                snapshot_hash,
                self.seed,
                self.episode,
                self.world_run_number,
                agent.uid,
                self.tick,
                prior[0],
                prior[1],
                rate,
            ),
            "observed_energy": agent.energy,
            "start_position": [agent.x, agent.y],
            "prior_tick": prior[0],
            "prior_energy": prior[1],
            "observed_rate": rate,
            "predicted_energy": proposal["predicted_energy"],
            "forecast": "uncalibrated linear own-energy trend",
            "goal": goal,
            "program_executed": dict(executed),
            "fuel_used": fuel,
            "channel": "observer",
            "proposed_action": candidates[0],
            "decision_effect": "passive observation; native choice unchanged",
            "movement_note": "action and actual movement are observed after selection",
        }

    def _mission_proposal(self, agent, sensed, eligible):
        """A single optional decision; everything else uses the native mission."""
        state = self.imperial_states[agent.faction]
        enemy = sensed.get("enemy")
        hazard = sensed.get("hazard")
        danger = bool(
            enemy or (hazard and hazard[1] > 0.65) or sensed.get("pressure", 0) > 0
        )
        prior = self.ooda_previous.get(agent.uid)
        target = getattr(state, "target_node", None)
        target_xy = tuple(state.target_xy) if state.target_xy is not None else None
        mission_created = state.created_tick
        key = (
            self.world_run_number,
            self.episode,
            agent.faction,
            agent.uid,
            state.created_tick,
            id(target),
        )
        if (
            agent.faction == self.instinct_faction
            or state.phase != "SECURE"
            or state.assigned_uid != agent.uid
            or target is None
            or agent.trophic != "forager"
            or not self._living(agent)
            or not self._safe(agent)
            or danger
            or not 35 < agent.energy < MAX_GATE_ENERGY
            or agent.metal >= imperial.CORE_METAL
            or 0 not in eligible
            or 3 not in eligible
            or key in self.ooda_used
            or agent.uid in self.ooda_pending
            or state.target_xy is None
            or prior is None
            or self.tick <= prior[0]
            or self.tick - prior[0] > MAX_PREVIOUS_AGE
        ):
            return super()._mission_proposal(agent, sensed, eligible)
        rate = (agent.energy - prior[1]) / (self.tick - prior[0])
        if not math.isfinite(rate) or rate <= MIN_POSITIVE_RATE:
            return super()._mission_proposal(agent, sensed, eligible)
        if not _program_is_frozen():
            self.ooda_fallbacks += 1
            return super()._mission_proposal(agent, sensed, eligible)
        snapshot = self._observation(agent, sensed, eligible)
        snapshot_hash = hashlib.sha256(
            json.dumps(
                snapshot,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
                allow_nan=False,
            ).encode("utf-8")
        ).hexdigest()
        try:
            proposal = live_dsl.evaluate(PROGRAM, snapshot, rate)
        except Exception:
            self.ooda_fallbacks += 1
            return super()._mission_proposal(agent, sensed, eligible)
        # Recheck at the action boundary; a snapshot assertion alone is not authority.
        live = self.eligible_indices(agent, sensed)
        if not isinstance(proposal, dict):
            self.ooda_fallbacks += 1
            return super()._mission_proposal(agent, sensed, eligible)
        candidates = proposal.get("candidates", [])
        goals = proposal.get("goals", [])
        goal = (
            goals[0]
            if isinstance(goals, list)
            and len(goals) == 1
            and isinstance(goals[0], dict)
            else {}
        )
        fuel = proposal.get("fuel_used")
        executed = proposal.get("executed")
        if (
            not isinstance(executed, dict)
            or set(executed) != {"Seq", "If", "Repeat"}
            or any(
                not isinstance(v, int) or isinstance(v, bool) or v < 1
                for v in executed.values()
            )
        ):
            self.ooda_fallbacks += 1
            return super()._mission_proposal(agent, sensed, eligible)
        if (
            proposal.get("status") != "proposed"
            or candidates not in (["RETREAT"], ["MINE"])
            or proposal.get("version") != live_dsl.VERSION
            or proposal.get("forecast_horizon") != HORIZON
            or not dsl.number(proposal.get("predicted_energy"))
            or not 0 <= proposal["predicted_energy"] <= 100
            or proposal.get("observation_hash") != snapshot_hash
            or snapshot["tick"] != self.tick
            or snapshot["actor_uid"] != agent.uid
            or agent.energy != snapshot["energy"]
            or agent.health != snapshot["health"]
            or not self._living(agent)
            or agent.trophic != "forager"
            or agent.faction == self.instinct_faction
            or not self._safe(agent)
            or sensed.get("enemy") is not None
            or sensed.get("pressure", 0) > 0
            or (sensed.get("hazard") and sensed["hazard"][1] > 0.65)
            or state.phase != "SECURE"
            or state.assigned_uid != agent.uid
            or state.target_node is not target
            or state.created_tick != mission_created
            or state.target_xy is None
            or tuple(state.target_xy) != target_xy
            or agent.uid in self.ooda_pending
            or key in self.ooda_used
            or model.ACTIONS.index(candidates[0]) not in live
            or goal.get("actor_uid") != agent.uid
            or goal.get("seed") != self.seed
            or goal.get("episode") != self.episode
            or goal.get("observation_hash") != snapshot_hash
            or goal.get("knowledge_cutoff_tick") != self.tick
            or goal.get("deadline_tick") != self.tick + HORIZON
            or goal.get("metric") != "actor_alive"
            or goal.get("operator") != "status_equals"
            or goal.get("expected") is not True
            or goal.get("probability") is not None
            or not isinstance(fuel, int)
            or isinstance(fuel, bool)
            or not 0 <= fuel <= live_dsl.MAX_FUEL
            or any(not executed.get(k) for k in ("Seq", "If", "Repeat"))
        ):
            self.ooda_fallbacks += 1
            return super()._mission_proposal(agent, sensed, eligible)
        candidate = candidates[0]
        if candidate == "MINE":
            native = super()._mission_proposal(agent, sensed, eligible)
            if native is None or native[0] != 0:
                return native
        self.ooda_used.add(key)
        prediction = proposal["predicted_energy"]
        self.ooda_evaluations += 1
        if candidate == "RETREAT":
            self.ooda_total += 1
        self.ooda_draft = {
            "world_run": self.world_run_number,
            "seed": self.seed,
            "episode": self.episode,
            "actor_uid": agent.uid,
            "faction": agent.faction,
            "tick": self.tick,
            "deadline": self.tick + HORIZON,
            "source_versions": dict(SOURCE_VERSIONS),
            "observation_hash": proposal["observation_hash"],
            "observed_energy": agent.energy,
            "forecast_input_hash": forecast_input_digest(
                snapshot_hash,
                self.seed,
                self.episode,
                self.world_run_number,
                agent.uid,
                self.tick,
                prior[0],
                prior[1],
                rate,
            ),
            "start_position": [agent.x, agent.y],
            "prior_tick": prior[0],
            "prior_energy": prior[1],
            "observed_rate": rate,
            "predicted_energy": prediction,
            "forecast": "uncalibrated linear own-energy trend",
            "goal": goal,
            "program_executed": dict(proposal["executed"]),
            "fuel_used": proposal["fuel_used"],
            "proposed_action": candidate,
            "channel": "decision_gate",
            "decision_effect": "changed SECURE MINE to RETREAT"
            if candidate == "RETREAT"
            else "agrees with native SECURE MINE",
            "movement_note": "RETREAT targets current position; separation may still move the agent",
        }
        if candidate == "MINE":
            return native[0], native[1], native[2] + " · OODA agrees"
        return (
            3,
            (agent.x, agent.y),
            "OODA experiment · one bounded RETREAT at current target",
        )

    def _die(self, agent):
        was_alive = self._alive.get(agent.uid) is agent
        self.ooda_previous.pop(agent.uid, None)
        super()._die(agent)
        record = self.ooda_pending.get(agent.uid)
        if (
            was_alive
            and self._alive.get(agent.uid) is not agent
            and record is not None
            and record["world_run"] == self.world_run_number
            and record["episode"] == self.episode
            and self.tick <= record["deadline"]
        ):
            record.update(outcome="observed_dead", outcome_tick=self.tick)
            self._record_ooda(record)
            del self.ooda_pending[agent.uid]

    def _finish_ooda(self):
        for uid, record in list(self.ooda_pending.items()):
            if (
                record["world_run"] != self.world_run_number
                or record["episode"] != self.episode
            ):
                record["outcome"] = "censored_world_or_epoch_change"
            elif self.tick >= record["deadline"]:
                if self.tick != record["deadline"]:
                    record["outcome"] = "unresolved_missed_horizon"
                elif uid not in self._alive:
                    # Missing an actor is not itself evidence of an observed death.
                    record["outcome"] = "unresolved_actor_missing"
                else:
                    actual = self._alive[uid].energy
                    actor = self._alive[uid]
                    record.update(
                        outcome="observed_alive",
                        actual_energy=actual,
                        actual_position=[actor.x, actor.y],
                        displacement=math.hypot(
                            actor.x - record["start_position"][0],
                            actor.y - record["start_position"][1],
                        ),
                        absolute_error=abs(actual - record["predicted_energy"]),
                    )
            elif self._imperial_done:
                record["outcome"] = "censored_world_extinction"
            else:
                continue
            record["outcome_tick"] = self.tick
            self._record_ooda(record)
            del self.ooda_pending[uid]
        # Keep only live mission keys; old object ids must not leak unboundedly.
        live = set(self._alive)
        self.ooda_previous = {
            uid: value for uid, value in self.ooda_previous.items() if uid in live
        }
        keys = {
            (
                self.world_run_number,
                self.episode,
                s.faction,
                s.assigned_uid,
                s.created_tick,
                id(s.target_node),
            )
            for s in self.imperial_states
            if s.assigned_uid is not None and s.target_node is not None
        }
        self.ooda_used.intersection_update(keys)

    def step(self):
        if self.ooda_terminal is not None:
            return
        super().step()
        self._finish_ooda()
        survivors = {agent.faction for agent in self.agents if self._living(agent)}
        if len(survivors) == 1:
            winner = next(iter(survivors))
            self.ooda_terminal = {
                "kind": "winner",
                "winner_faction": winner,
                "winner_name": self.factions[winner].name,
                "seed": self.seed,
                "world_run": self.world_run_number,
                "episode": self.episode,
                "tick": self.tick,
                "surviving_population": sum(1 for a in self.agents if self._living(a)),
                "metal_total": self.metal_total(),
                "metal_initial": self.metal_initial,
                "food_free": self.nutrient,
                "food_stored": sum(b.food_stock for b in self.bases),
            }
            for record in self.ooda_pending.values():
                record.update(outcome="censored_victory", outcome_tick=self.tick)
                self._record_ooda(record)
            self.ooda_pending.clear()
            self._imperial_done = True
            self.terminal_history.append(
                {
                    "event": dict(self.ooda_terminal),
                    "snapshot": copy.deepcopy(self.snapshot()),
                }
            )

    def advance_episode(self):
        if self._in_native_step:
            return
        # N or a winner transition must never leave unobserved forecasts in the next epoch.
        for record in self.ooda_pending.values():
            record.update(outcome="censored_epoch_change", outcome_tick=self.tick)
            self._record_ooda(record)
        self.ooda_pending.clear()
        super().advance_episode()
        self.ooda_previous.clear()
        self.ooda_used.clear()
        self.ooda_draft = None
        self.ooda_terminal = None
        self.ooda_next_observation_tick = self.tick

    def snapshot(self):
        result = super().snapshot()
        # Some native initialisation calls snapshot before a new world is ready.
        if "imperial" in result:
            result["imperial"]["ooda"] = {
                "kind": "bounded live experimental gate",
                "prediction": "own-energy linear trend; uncalibrated",
                "evaluations": self.ooda_evaluations,
                "interventions": self.ooda_total,
                "passive_evaluations": self.ooda_passive_evaluations,
                "observer_opportunities": self.ooda_observer_opportunities,
                "fallbacks": self.ooda_fallbacks,
                "pending": len(self.ooda_pending),
                "recorded_total": self.ooda_records_total,
                "records_dropped": self.ooda_records_dropped,
                "outcomes_total": dict(self.ooda_outcomes_total),
                "retained_all_recorded_ooda_events": self.ooda_records_dropped == 0,
                "history_scope": "selected sampled OODA only; not complete world decisions",
                "source_versions": dict(SOURCE_VERSIONS),
                "records": list(self.ooda_records),
                "terminal": self.ooda_terminal,
                "past_winners": [dict(item["event"]) for item in self.terminal_history],
            }
        return result


def restart_unified(world):
    if not world._imperial_done or world.agents:
        raise ValueError("automatic restart requires actual extinction")
    world._finish_ooda()
    base = imperial.restart_after_extinction(world)
    fresh = UnifiedWorld(
        seed=base.seed,
        max_agents=base.max_agents,
        episode_ticks=base.episode_ticks,
        auto=base.auto,
        learning=base.learning,
        strategy=base.strategy,
        food_reserve=base.food_reserve_enabled,
        protect_last_reproducer=base.protect_last_reproducer,
        instinct_faction=base.instinct_faction,
    )
    fresh.world_run_number = base.world_run_number
    fresh.recent_extinctions = list(base.recent_extinctions)
    fresh.ooda_records.extend(world.ooda_records)
    fresh.ooda_records_total = world.ooda_records_total
    fresh.ooda_records_dropped = world.ooda_records_dropped
    fresh.ooda_outcomes_total = dict(world.ooda_outcomes_total)
    fresh.ooda_evaluations = world.ooda_evaluations
    fresh.ooda_total = world.ooda_total
    fresh.ooda_passive_evaluations = world.ooda_passive_evaluations
    fresh.ooda_observer_opportunities = world.ooda_observer_opportunities
    fresh.ooda_fallbacks = world.ooda_fallbacks
    fresh.terminal_history.extend(world.terminal_history)
    return fresh


class UnifiedApp(imperial.ImperialApp):
    def frame(self):
        if (
            not self.closed
            and self.running
            and self._visible
            and not self.error
            and self.root.state() != "iconic"
            and self.world._imperial_done
        ):
            if self.world.ooda_terminal is not None:
                winner = self.world.ooda_terminal["winner_name"]
                self.world.advance_episode()
                self._notice = f"{winner} WINS  ·  NEW EPOCH {self.world.episode}"
            else:
                old_seed = self.world.seed
                self.world = restart_unified(self.world)
                self._notice = (
                    f"WORLD {old_seed} EXTINCT  ·  NEW WORLD {self.world.seed}"
                )
            self.focus_uid = None
            self.credit = 0.0
            self._last = time.perf_counter()
            self._notice_until = time.perf_counter() + 15.0
        return super().frame()


def window_title(world, selected):
    title = (
        f"CHITIN — UNIFIED EXPERIMENT [{world.strategy}] | INSTINCT {world.instinct_faction} | "
        f"OODA observed {world.ooda_passive_evaluations} interventions {world.ooda_total}"
    )
    if selected is None:
        title += " | NO LIVING ORGANISMS"
    else:
        state = world.imperial_states[selected.faction]
        bases = [base for base in world.bases if base.owner == selected.faction]
        title += (
            f" | {world.factions[selected.faction].name} {state.phase}: {state.reason}"
            f" | goal {state.goal} | metal {sum(b.metal_stock for b in bases):.1f}"
            f" food {sum(b.food_stock for b in bases):.1f}"
        )
    if world.recent_extinctions:
        previous = world.recent_extinctions[-1]
        title += f" | world {previous['seed']} extinct → fresh {world.seed}"
    return title


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="CHITIN unified bounded OODA experiment"
    )
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--instinct-faction", type=int, choices=range(6), default=0)
    args = parser.parse_args(argv)
    model.BattleWorld = partial(
        UnifiedWorld, strategy="optionality", instinct_faction=args.instinct_faction
    )
    app = UnifiedApp(seed=args.seed, max_agents=60)
    app.view = imperial.ImperialView(app.ink)
    draw = app.draw

    def draw_unified():
        draw()
        uid = app.view.selected_uid
        selected = next((a for a in app.world.agents if a.uid == uid), None)
        title = window_title(app.world, selected)
        if app.root.title() != title:
            app.root.title(title)

    app.draw = draw_unified
    app.run()


if __name__ == "__main__":
    main()
