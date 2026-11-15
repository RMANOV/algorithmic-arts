"""Strict-local causal CHITIN experiment; importing performs no experiment."""

from __future__ import annotations

import math
import argparse
from collections import Counter
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
CHITIN = HERE.parents[1]
if str(CHITIN) not in sys.path:
    sys.path.insert(0, str(CHITIN))

import local_world


def predict_energy(energy, rate, horizon):
    # The BUILD split is from CHITIN's real physics. Continuing trend is a
    # deliberately simple observed-history hypothesis, not an oracle.
    build = max(0.0, min(100.0, (energy - 12.0) * 0.55 + rate * horizon))
    other = max(0.0, min(100.0, energy + rate * horizon))
    return {"BUILD": build, "MINE": other, "RETREAT": other, "GUARD": other}


def policy_choice(observation, rate, predictor_on, selector_on):
    energy = observation["energy"]
    legal = observation["legal_actions"]
    # Both models run in every arm. Masking the trend is the P intervention.
    measured = predict_energy(energy, rate, 5)
    reference = predict_energy(energy, 0.0, 5)
    used = measured if predictor_on else reference
    fallback = "MINE" if "MINE" in legal else "RETREAT"
    if "BUILD" in legal:
        ready = used["BUILD"] >= 36 if selector_on else energy >= 76
        chosen = "BUILD" if ready else fallback
    else:
        chosen = fallback
    return {
        "action": chosen,
        "measured_predictions": measured,
        "reference_predictions": reference,
        "used_predictions": used,
    }


class Journal:
    def __init__(self, horizon=5):
        self.horizon = horizon
        self.pending = []
        self.records = []

    def start(self, faction, uid, tick, action, predictions, energy, **metadata):
        if action not in predictions:
            raise ValueError("selected action has no forecast")
        row = {
            "faction": faction,
            "uid": uid,
            "tick": tick,
            "deadline": tick + self.horizon,
            "action": action,
            "initial_energy": energy,
            "predictions": dict(predictions),
            "selected_prediction": predictions[action],
            "execution": None,
            "subsequent_decisions": [],
        }
        row.update(metadata)
        self.pending.append(row)
        return row

    def execution(self, uid, tick, **execution):
        for row in self.pending:
            if row["uid"] == uid and row["tick"] == tick:
                row["execution"] = dict(execution)

    def _close(self, predicate, outcome):
        remaining = []
        for row in self.pending:
            if predicate(row):
                row.update(outcome(row))
                self.records.append(row)
            else:
                remaining.append(row)
        self.pending = remaining

    def death(self, uid, tick):
        self._close(
            lambda r: r["uid"] == uid and r["deadline"] < tick,
            lambda r: {"outcome": "missed_censored", "end_tick": tick},
        )
        self._close(
            lambda r: r["uid"] == uid, lambda r: {"outcome": "death", "end_tick": tick}
        )

    def finish_tick(self, tick, alive_energy):
        def result(row):
            if row["uid"] not in alive_energy:
                return {"outcome": "missing_censored", "end_tick": tick}
            return {
                "outcome": "observed",
                "end_tick": tick,
                "observed_energy": alive_energy[row["uid"]],
            }

        self._close(lambda r: r["deadline"] == tick, result)
        self._close(
            lambda r: r["deadline"] < tick,
            lambda r: {"outcome": "missed_censored", "end_tick": tick},
        )

    def cutoff(self, tick, reason="cutoff_censored"):
        self._close(lambda r: True, lambda r: {"outcome": reason, "end_tick": tick})


def nonbuild_target(obs, memory):
    if obs.ore:
        ore = min(
            obs.ore, key=lambda n: (math.hypot(obs.x - n.x, obs.y - n.y), n.x, n.y)
        )
        return (ore.x, ore.y)
    known = [m for m in memory if m.kind == "ore" and m.value > 0.05]
    if known:
        ore = min(
            known,
            key=lambda n: (math.hypot(obs.x - n.x, obs.y - n.y), -n.tick, n.x, n.y),
        )
        return (ore.x, ore.y)
    return (
        max(1.0, min(99.0, obs.x + 12 * math.cos(obs.heading))),
        max(1.0, min(61.0, obs.y + 12 * math.sin(obs.heading))),
    )


class FactorialPolicy:
    """Only receives the same actor-visible inputs as the reactive policy."""

    def __init__(self, faction, predictor_on, selector_on, opponent="reflex"):
        if opponent not in ("reflex", "cautious"):
            raise ValueError("unknown opponent")
        self.faction = faction
        self.predictor_on = predictor_on
        self.selector_on = selector_on
        self.opponent = opponent
        self.previous = None
        self.reference = local_world.LocalPolicy()

    def select(self, obs, memory, rng):
        baseline = self.reference.select(obs, memory, rng)
        prior = self.previous
        self.previous = (obs.tick, obs.energy)
        if obs.faction != self.faction:
            if self.opponent == "cautious" and baseline.reason != "visible hazard":
                nearby = [
                    e for e in obs.enemies if math.hypot(obs.x - e.x, obs.y - e.y) < 8
                ]
                if nearby:
                    enemy = min(
                        nearby,
                        key=lambda e: (math.hypot(obs.x - e.x, obs.y - e.y), e.uid),
                    )
                    dx, dy = obs.x - enemy.x, obs.y - enemy.y
                    length = math.hypot(dx, dy)
                    if length < 1e-9:
                        dx, dy, length = (
                            math.cos(obs.heading),
                            math.sin(obs.heading),
                            1.0,
                        )
                    target = (
                        max(1.0, min(99.0, obs.x + 10 * dx / length)),
                        max(1.0, min(61.0, obs.y + 10 * dy / length)),
                    )
                    return local_world.Decision("RETREAT", target, "cautious opponent")
                if baseline.action == "BUILD" and obs.energy < 76:
                    return local_world.Decision(
                        "MINE", nonbuild_target(obs, memory), "cautious reserve"
                    )
            return baseline
        rate = 0.0
        available = (
            prior is not None and obs.tick > prior[0] and obs.tick - prior[0] <= 30
        )
        if available:
            rate = max(-0.2, min(0.2, (obs.energy - prior[1]) / (obs.tick - prior[0])))
        # Emergency behavior is shared and takes priority in every arm.
        if "BUILD" not in obs.legal_actions:
            return local_world.Decision(
                baseline.action,
                baseline.target,
                baseline.reason,
                {"lab_gate": "build_not_locally_eligible"},
            )
        if baseline.reason == "visible hazard":
            return local_world.Decision(
                baseline.action,
                baseline.target,
                baseline.reason,
                {"lab_gate": "visible_hazard"},
            )
        nearby = [e for e in obs.enemies if math.hypot(obs.x - e.x, obs.y - e.y) < 3]
        if nearby:
            enemy = min(
                nearby, key=lambda e: (math.hypot(obs.x - e.x, obs.y - e.y), e.uid)
            )
            dx, dy = obs.x - enemy.x, obs.y - enemy.y
            length = math.hypot(dx, dy)
            if length < 1e-9:
                dx, dy, length = math.cos(obs.heading), math.sin(obs.heading), 1.0
            target = (
                max(1.0, min(99.0, obs.x + 10 * dx / length)),
                max(1.0, min(61.0, obs.y + 10 * dy / length)),
            )
            return local_world.Decision(
                "RETREAT",
                target,
                "immediate visible enemy",
                {"lab_gate": "immediate_enemy"},
            )
        data = {
            "energy": obs.energy,
            "health": obs.health,
            "legal_actions": obs.legal_actions,
        }
        output = policy_choice(data, rate, self.predictor_on, self.selector_on)
        action = output["action"]
        reactive = policy_choice(data, rate, self.predictor_on, False)["action"]
        reference_action = policy_choice(data, rate, False, selector_on=True)["action"]
        if action == "BUILD":
            target = (obs.x, obs.y)
        else:
            target = nonbuild_target(obs, memory)
        telemetry = {
            "lab_gate": "opportunity",
            "observed_rate": rate if available else None,
            "prior": prior,
            "trend_available": available,
            "prediction_source": (
                "observed_trend"
                if self.predictor_on and available
                else "reference_fallback"
                if self.predictor_on
                else "reference_control"
            ),
            "predictions": output["used_predictions"],
            "measured_predictions": output["measured_predictions"],
            "reference_predictions": output["reference_predictions"],
            "reactive_action": reactive,
            "reference_action": reference_action,
            "proposed_action": action,
        }
        return local_world.Decision(
            action, target, "factorial reserve experiment", telemetry
        )


class MeasuredWorld(local_world.LocalWorld):
    """Physical observation is outside the policy and cannot feed it hidden state."""

    def __init__(self, *args, journal, **kwargs):
        self.journal = journal
        self._execution = {}
        self.deaths = Counter()
        self.death_events = []
        self.offspring_survived_45_ticks = Counter()
        self.matured_offspring = Counter()
        self.maturity_seen = set()
        self.maturity_events = []
        self.gate_counts = Counter()
        self.changed_from_reactive = 0
        self.changed_from_reference_prediction = 0
        super().__init__(*args, **kwargs)

    def _choose(self, agent, observation):
        open_rows = [
            r
            for r in self.journal.pending
            if r["uid"] == agent.uid and r["tick"] < self.tick <= r["deadline"]
        ]
        super()._choose(agent, observation)
        for row in open_rows:
            row["subsequent_decisions"].append(
                {"tick": self.tick, "action": agent.action, "target": agent.target}
            )
        metadata = agent.forecast.get("local")
        if not isinstance(metadata, dict) or "lab_gate" not in metadata:
            return
        gate = metadata["lab_gate"]
        self.gate_counts[gate] += 1
        if gate != "opportunity":
            return
        actual = agent.action
        self.changed_from_reactive += actual != metadata["reactive_action"]
        if (
            self.policy.predictor_on
            and self.policy.selector_on
            and actual != metadata["reference_action"]
        ):
            self.changed_from_reference_prediction += 1
        visible = {
            "observation": asdict(observation),
            "memory": [asdict(item) for item in self.memory_for(agent.uid)],
        }
        digest = hashlib.sha256(
            json.dumps(
                visible, sort_keys=True, separators=(",", ":"), allow_nan=False
            ).encode()
        ).hexdigest()
        self.journal.start(
            observation.faction,
            agent.uid,
            self.tick,
            actual,
            metadata["predictions"],
            observation.energy,
            observed_rate=metadata["observed_rate"],
            prior=metadata["prior"],
            trend_available=metadata["trend_available"],
            prediction_source=metadata["prediction_source"],
            target=agent.target,
            observation_hash=digest,
            visible=visible,
            measured_predictions=metadata["measured_predictions"],
            reference_predictions=metadata["reference_predictions"],
            reactive_action=metadata["reactive_action"],
            reference_action=metadata["reference_action"],
            proposed_action=metadata["proposed_action"],
            policy_override=actual != metadata["proposed_action"],
        )

    def _move(self, agent):
        monitored = any(
            r["uid"] == agent.uid and r["tick"] == self.tick
            for r in self.journal.pending
        )
        before = (agent.x, agent.y)
        super()._move(agent)
        if monitored:
            self._execution[agent.uid] = {
                "action": agent.action,
                "moved": math.hypot(agent.x - before[0], agent.y - before[1]),
                "mined": 0.0,
                "attempted": False,
                "successful": False,
            }

    def _mine(self, agent):
        before = agent.metal
        super()._mine(agent)
        if agent.uid in self._execution:
            self._execution[agent.uid]["mined"] = agent.metal - before

    def _build(self, agent):
        before = agent.births
        transitions_before = (
            set(self.birth_transitions) if agent.uid in self._execution else set()
        )
        super()._build(agent)
        row = self._execution.pop(agent.uid, None)
        if row is not None:
            row["attempted"] = agent.action == "BUILD"
            row["successful"] = agent.births > before
            born = [
                uid
                for uid in self.birth_transitions.keys() - transitions_before
                if self.birth_transitions[uid]["parent"] == agent.uid
            ]
            if row["successful"] and len(born) != 1:
                raise AssertionError("cannot uniquely identify executed birth")
            row["child_uid"] = born[0] if born else None
            self.journal.execution(agent.uid, self.tick, **row)

    def _die(self, agent):
        if agent.uid in self._alive:
            self.deaths[agent.faction] += 1
            self.death_events.append(
                {"uid": agent.uid, "faction": agent.faction, "tick": self.tick}
            )
        self.journal.death(agent.uid, self.tick)
        self._execution.pop(agent.uid, None)
        super()._die(agent)

    def _resolve_birth(self, child, survived):
        transition = self.birth_transitions.get(child.uid)
        if survived and transition and transition["outcome"] is None:
            self.offspring_survived_45_ticks[child.faction] += 1
        super()._resolve_birth(child, survived)

    def step(self):
        super().step()
        self.record_maturity(self.agents)
        self.journal.finish_tick(self.tick, {a.uid: a.energy for a in self.agents})

    def record_maturity(self, agents):
        for agent in agents:
            if (
                agent.parent is not None
                and agent.age >= 110
                and agent.uid not in self.maturity_seen
            ):
                self.maturity_seen.add(agent.uid)
                self.matured_offspring[agent.faction] += 1
                self.maturity_events.append(
                    {
                        "uid": agent.uid,
                        "parent_uid": agent.parent,
                        "faction": agent.faction,
                        "tick": self.tick,
                    }
                )


ARMS = ((False, False), (True, False), (False, True), (True, True))


def trial(seed, role, arm, ticks, regime="stable", opponent="reflex"):
    if regime not in ("stable", "scarcity_switch", "tempest_switch"):
        raise ValueError("unknown regime")
    journal = Journal()
    policy = FactorialPolicy(role, *arm, opponent=opponent)
    wall_start, cpu_start = time.perf_counter(), time.process_time()
    world = MeasuredWorld(
        seed=seed,
        max_agents=60,
        episode_ticks=max(120, ticks),
        auto=False,
        learning=False,
        policy=policy,
        journal=journal,
    )
    founders = sum(a.faction == role and a.parent is None for a in world.agents)
    if not founders:
        raise AssertionError("no initial founders for the focal faction")
    switched = False
    while world.tick < ticks and not world._imperial_done:
        if regime in ("scarcity_switch", "tempest_switch") and world.tick == 500:
            world.set_mode("Scarcity" if regime == "scarcity_switch" else "Tempest")
            switched = True
        world.step()
    terminal_reason = (
        "winner_censored"
        if world.terminal_winner is not None
        else "extinction_censored"
        if world._imperial_done
        else "cutoff_censored"
    )
    journal.cutoff(world.tick, terminal_reason)
    if journal.pending:
        raise AssertionError("unclosed outcome records")
    if len(journal.records) != world.gate_counts["opportunity"]:
        raise AssertionError("outcomes do not account for every opportunity")
    focal = [a for a in world.agents if a.faction == role]
    faction = world.factions[role]
    elapsed_cpu = time.process_time() - cpu_start
    elapsed_wall = time.perf_counter() - wall_start
    return {
        "seed": seed,
        "role": role,
        "predictor_on": arm[0],
        "selector_on": arm[1],
        "ticks_requested": ticks,
        "ticks_completed": world.tick,
        "regime": regime,
        "opponent": opponent,
        "regime_switch_applied": switched,
        "termination": "winner"
        if world.terminal_winner is not None
        else "extinction"
        if world._imperial_done
        else "cutoff",
        "winner": world.terminal_winner,
        "opportunities": world.gate_counts["opportunity"],
        "gate_counts": dict(world.gate_counts),
        "changed_from_reactive": world.changed_from_reactive,
        "changed_from_reference_prediction": world.changed_from_reference_prediction,
        "outcomes": dict(Counter(r["outcome"] for r in journal.records)),
        "population": len(focal),
        "births": faction.births,
        "deaths": world.deaths[role],
        "death_events": world.death_events,
        "focal_extinct": not focal,
        "initial_founders": founders,
        "offspring_matured_110": world.matured_offspring[role],
        "maturity_events": world.maturity_events,
        "matured_per_founder": world.matured_offspring[role] / founders
        if ticks == 1000 and world.tick == 1000
        else None,
        "matured_per_founder_censored": ticks != 1000 or world.tick < 1000,
        "offspring_survived_45_ticks": world.offspring_survived_45_ticks[role],
        "cpu_seconds": elapsed_cpu,
        "cpu_per_executed_tick": elapsed_cpu / world.tick if world.tick else None,
        "wall_seconds": elapsed_wall,
        "metal_ledger_error": world.last_ledger_error,
        "records": journal.records,
    }


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(output, seeds, ticks, roles, regimes, opponents):
    trials_path = output.with_suffix(output.suffix + ".trials.jsonl")
    if output.exists() or trials_path.exists():
        raise FileExistsError("refusing to overwrite a previous run")
    paths = {
        "experiment": Path(__file__).resolve(),
        "registration": HERE / "PREREGISTRATION.md",
        "analysis": HERE / "analyze.py",
        "merge": HERE / "merge.py",
        "local_world": CHITIN / "local_world.py",
        "imperial": CHITIN / "imperial.py",
        "physics": CHITIN / "battle_evolution.py",
    }
    hashes = {k: sha(p) for k, p in paths.items()}
    result = {
        "status": "running",
        "sha256_before": hashes,
        "seeds": seeds,
        "roles": roles,
        "ticks": ticks,
        "regimes": regimes,
        "opponents": opponents,
        "trials_file": trials_path.name,
        "trial_count": 0,
    }

    def save():
        output.parent.mkdir(parents=True, exist_ok=True)
        temporary = output.with_suffix(output.suffix + ".tmp")
        temporary.write_text(
            json.dumps(result, indent=2, allow_nan=False), encoding="utf-8"
        )
        temporary.replace(output)

    output.parent.mkdir(parents=True, exist_ok=True)
    stream = trials_path.open("x", encoding="utf-8", newline="\n")
    save()
    try:
        for seed in seeds:
            for role in roles:
                for regime in regimes:
                    for opponent in opponents:
                        offset = (seed + role) % len(ARMS)
                        for arm in ARMS[offset:] + ARMS[:offset]:
                            if any(sha(paths[k]) != v for k, v in hashes.items()):
                                raise RuntimeError(
                                    "source hash changed during experiment"
                                )
                            row = trial(seed, role, arm, ticks, regime, opponent)
                            stream.write(
                                json.dumps(row, allow_nan=False, separators=(",", ":"))
                                + "\n"
                            )
                            stream.flush()
                            os.fsync(stream.fileno())
                            result["trial_count"] += 1
                            save()
                            print(
                                "completed",
                                seed,
                                role,
                                regime,
                                opponent,
                                arm,
                                flush=True,
                            )
        result["sha256_after"] = {k: sha(v) for k, v in paths.items()}
        if result["sha256_after"] != hashes:
            raise RuntimeError("source hash changed after experiment")
        stream.close()
        result["trials_sha256"] = sha(trials_path)
        result["status"] = "complete"
    except BaseException as exc:
        stream.close()
        result["status"] = "failed"
        result["error"] = type(exc).__name__ + ": " + str(exc)
        save()
        raise
    save()
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--seeds", type=int, nargs="+", default=[12001, 12002, 12003, 12004]
    )
    parser.add_argument("--ticks", type=int, default=1000)
    parser.add_argument("--roles", type=int, nargs="+", default=list(range(6)))
    parser.add_argument(
        "--regimes",
        nargs="+",
        choices=("stable", "scarcity_switch", "tempest_switch"),
        default=["stable", "scarcity_switch"],
    )
    parser.add_argument(
        "--opponents",
        nargs="+",
        choices=("reflex", "cautious"),
        default=["reflex", "cautious"],
    )
    args = parser.parse_args()
    if args.ticks < 1 or any(r not in range(6) for r in args.roles):
        parser.error("ticks must be positive and roles within 0..5")
    run(args.output, args.seeds, args.ticks, args.roles, args.regimes, args.opponents)


if __name__ == "__main__":
    main()
