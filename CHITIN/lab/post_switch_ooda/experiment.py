"""Development-only local warning/route experiment on actual CHITIN physics."""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
CHITIN = HERE.parents[1]
if str(CHITIN) not in sys.path:
    sys.path.insert(0, str(CHITIN))
import local_world as local

SWITCH = 500
HORIZON = 10
HISTORY_MAX_AGE = 30
REFLEX_REACH = 6.0
PROXIMITY_MARGIN = 4.0


def entry_distance(start, target, circle):
    """Distance to circle along the finite straight segment, or None."""
    x, y = start
    dx, dy = target[0] - x, target[1] - y
    length = math.hypot(dx, dy)
    if length <= 1e-12:
        return 0.0 if math.hypot(x - circle.x, y - circle.y) <= circle.radius else None
    ux, uy = dx / length, dy / length
    px, py = x - circle.x, y - circle.y
    projection = px * ux + py * uy
    constant = px * px + py * py - circle.radius * circle.radius
    disc = projection * projection - constant
    if disc < 0:
        return None
    first = -projection - math.sqrt(disc)
    second = -projection + math.sqrt(disc)
    if second < 0 or first > length:
        return None
    return max(0.0, first)


def retreat(obs, hazard):
    dx, dy = obs.x - hazard.x, obs.y - hazard.y
    length = math.hypot(dx, dy)
    if length < 1e-9:
        dx, dy, length = math.cos(obs.heading), math.sin(obs.heading), 1.0
    return local.Decision(
        "RETREAT",
        (
            max(1.0, min(99.0, obs.x + 10 * dx / length)),
            max(1.0, min(61.0, obs.y + 10 * dy / length)),
        ),
        "warning reflex",
    )


class RoutePolicy:
    """Private per-actor state; no world, cross-actor journal, or future input."""

    def __init__(self, faction, predictor_on, selector_on, *, pure=False):
        self.faction = faction
        self.predictor_on = predictor_on
        self.selector_on = selector_on
        self.pure = pure
        # The harness enables alternative selection after a shared warm-up.
        # The policy is never given the regime or a future discharge time.
        self.experimental_enabled = False
        self.previous = None
        self.native = local.LocalPolicy()

    def select(self, obs, memory, rng):
        native = self.native.select(obs, memory, rng)
        prior = self.previous
        self.previous = (obs.tick, obs.x, obs.y)
        if obs.faction != self.faction:
            return native
        history = prior is not None and 0 < obs.tick - prior[0] <= HISTORY_MAX_AGE
        warning = [h for h in obs.hazards if h.kind == "flash" and h.warning]
        warning.sort(key=lambda h: (math.hypot(obs.x - h.x, obs.y - h.y), h.x, h.y))
        # Existing imminent-hazard and visible-enemy reflex cannot be overridden.
        emergency = native.reason in ("visible hazard", "visible enemy")
        enemies = sorted(
            obs.enemies, key=lambda e: (math.hypot(obs.x - e.x, obs.y - e.y), e.uid)
        )
        nearby = [e for e in enemies if math.hypot(obs.x - e.x, obs.y - e.y) < 3]
        survival_enemy = (
            enemies[0] if enemies and obs.health < enemies[0].health * 0.88 else None
        )
        near_enemy = bool(nearby) or survival_enemy is not None
        candidate = None
        if warning and native.target is not None and native.action != "BUILD":
            points = [
                (entry_distance((obs.x, obs.y), native.target, h), h) for h in warning
            ]
            hits = [(distance, h) for distance, h in points if distance is not None]
            if hits:
                candidate = min(hits, key=lambda item: (item[0], item[1].x, item[1].y))
        near = next(
            (
                h
                for h in warning
                if math.hypot(obs.x - h.x, obs.y - h.y) <= h.radius + PROXIMITY_MARGIN
            ),
            None,
        )
        reflex = native
        if not emergency and near_enemy:
            enemy = survival_enemy or nearby[0]
            reflex = retreat(obs, enemy)
        if (
            not emergency
            and not near_enemy
            and (
                near is not None
                or (candidate is not None and candidate[0] <= REFLEX_REACH)
            )
        ):
            reflex = retreat(obs, near or candidate[1])
        observed_reach = None
        if history and not self.pure:
            observed_reach = (
                math.hypot(obs.x - prior[1], obs.y - prior[2])
                / (obs.tick - prior[0])
                * HORIZON
            )
        selected = reflex
        if (
            self.experimental_enabled
            and not self.pure
            and self.predictor_on
            and self.selector_on
            and history
            and not emergency
            and not near_enemy
            and near is None
            and candidate is not None
            and candidate[0] <= REFLEX_REACH
            and observed_reach < candidate[0]
        ):
            selected = native
        metadata = {
            "history_status": "observed" if history else "unknown",
            "previous_position": [prior[1], prior[2]] if history else None,
            "previous_tick": prior[0] if history else None,
            "observed_reach": observed_reach,
            "fixed_reach": REFLEX_REACH,
            "native_action": native.action,
            "native_target": list(native.target),
            "reflex_action": reflex.action,
            "reflex_target": list(reflex.target),
            "warning_count": len(warning),
            "warning_proximity": near is not None,
            "segment_entry_distance": candidate[0] if candidate else None,
            "emergency": emergency or near_enemy,
            "pure_reflex": self.pure,
            "experimental_enabled": self.experimental_enabled,
            "forecast_scope": "uncalibrated displacement, not flash timing",
        }
        return local.Decision(
            selected.action, selected.target, selected.reason, metadata
        )


class Journal:
    def __init__(self, horizon=HORIZON):
        self.horizon = horizon
        self.pending = []
        self.records = []

    def start(
        self,
        uid,
        tick,
        action,
        target,
        start_energy,
        start_health,
        snapshot,
        **metadata,
    ):
        # The decision's current tick includes the first physical movement.
        row = {
            "uid": uid,
            "tick": tick,
            "deadline": tick + self.horizon - 1,
            "action": action,
            "target": list(target),
            "start_energy": start_energy,
            "start_health": start_health,
            "snapshot": snapshot,
            "execution": {
                "move_distance": 0.0,
                "mined": 0.0,
                "flash_contacts": 0,
                "hazard_net_health_loss": 0.0,
            },
            "trajectory": [],
            "hazard_events": [],
            "subsequent_decisions": [],
        }
        row.update(metadata)
        self.pending.append(row)
        return row

    def _close(self, predicate, outcome):
        keep = []
        for row in self.pending:
            if predicate(row):
                row.update(outcome(row))
                self.records.append(row)
            else:
                keep.append(row)
        self.pending = keep

    def death(self, uid, tick):
        self._close(
            lambda r: r["uid"] == uid and tick > r["deadline"],
            lambda r: {"outcome": "missed_censored", "end_tick": tick},
        )
        self._close(
            lambda r: r["uid"] == uid, lambda r: {"outcome": "death", "end_tick": tick}
        )

    def finish(self, tick, alive):
        def result(row):
            actor = alive.get(row["uid"])
            if actor is None:
                return {"outcome": "missing_censored", "end_tick": tick}
            value = {
                "outcome": "observed",
                "end_tick": tick,
                "end_energy": actor.energy,
                "end_health": actor.health,
                "end_position": [actor.x, actor.y],
            }
            eligible = (
                row.get("forecast_action_was_selected") is True
                and row.get("observed_reach") is not None
                and row.get("segment_entry_distance") is not None
                and not row["subsequent_decisions"]
                and len(row["trajectory"]) == self.horizon
            )
            value["forecast_evaluable"] = eligible
            if eligible:
                circles = [
                    h
                    for h in row["snapshot"]["hazards"]
                    if h["kind"] == "flash" and h["warning"]
                ]
                value["predicted_entered_warning_radius"] = (
                    row["segment_entry_distance"] <= row["observed_reach"]
                )
                value["observed_entered_warning_radius"] = any(
                    math.hypot(p["x"] - h["x"], p["y"] - h["y"]) <= h["radius"]
                    for p in row["trajectory"]
                    for h in circles
                )
            return value

        self._close(lambda r: r["deadline"] == tick, result)
        self._close(
            lambda r: r["deadline"] < tick,
            lambda r: {"outcome": "missed_censored", "end_tick": tick},
        )

    def cutoff(self, tick, reason="cutoff_censored"):
        self._close(lambda r: True, lambda r: {"outcome": reason, "end_tick": tick})


class MeasuredWorld(local.LocalWorld):
    def __init__(self, *args, journal, **kwargs):
        self.journal = journal
        self.focal_flash_contacts = 0
        self.focal_hazard_damage = 0.0
        self.focal_mined = 0.0
        self.focal_deaths = 0
        self.focal_decision_cpu_ns = 0
        self.focal_decision_calls = 0
        super().__init__(*args, **kwargs)

    def _choose(self, actor, obs):
        if self.tick > SWITCH:
            # Experimental activation is identical for both regimes and all
            # arms. No regime, future hazard timing or RNG is passed to policy.
            self.policy.experimental_enabled = True
            existing = self._local_policies.get(actor.uid)
            if existing is not None:
                existing.experimental_enabled = True
        measured = self.tick > SWITCH and actor.faction == self.policy.faction
        started = time.process_time_ns() if measured else None
        super()._choose(actor, obs)
        if measured:
            self.focal_decision_cpu_ns += time.process_time_ns() - started
            self.focal_decision_calls += 1
        for row in self.journal.pending:
            if row["uid"] == actor.uid:
                row["subsequent_decisions"].append(
                    {
                        "tick": self.tick,
                        "action": actor.action,
                        "target": list(actor.target),
                    }
                )
        if actor.faction != self.policy.faction or self.tick <= SWITCH:
            return
        metadata = actor.forecast.get("local") or {}
        metadata["forecast_action_was_selected"] = actor.action == metadata.get(
            "native_action"
        ) and list(actor.target) == metadata.get("native_target")
        self.journal.start(
            uid=actor.uid,
            tick=self.tick,
            action=actor.action,
            target=actor.target,
            start_energy=actor.energy,
            start_health=actor.health,
            snapshot=asdict(obs),
            **metadata,
        )

    def _move(self, actor):
        old = (actor.x, actor.y)
        super()._move(actor)
        distance = math.hypot(actor.x - old[0], actor.y - old[1])
        for row in self.journal.pending:
            if row["uid"] == actor.uid:
                row["execution"]["move_distance"] += distance
                row["trajectory"].append(
                    {"tick": self.tick, "x": actor.x, "y": actor.y}
                )

    def _mine(self, actor):
        before = actor.metal
        super()._mine(actor)
        if self.tick > SWITCH and actor.faction == self.policy.faction:
            self.focal_mined += actor.metal - before
        for row in self.journal.pending:
            if row["uid"] == actor.uid:
                row["execution"]["mined"] += actor.metal - before

    def _hazard_contact(self, actor):
        before_health = actor.health
        before_flash = self.stats["flash_damage_ticks"]
        super()._hazard_contact(actor)
        flash = self.stats["flash_damage_ticks"] - before_flash
        if self.tick > SWITCH and actor.faction == self.policy.faction:
            self.focal_flash_contacts += flash
            self.focal_hazard_damage += max(0.0, before_health - actor.health)
        for row in self.journal.pending:
            if row["uid"] == actor.uid:
                row["execution"]["flash_contacts"] += flash
                damage = max(0.0, before_health - actor.health)
                row["execution"]["hazard_net_health_loss"] += damage
                if flash or damage:
                    row["hazard_events"].append(
                        {
                            "tick": self.tick,
                            "flash_contacts": flash,
                            "net_health_loss": damage,
                        }
                    )

    def _die(self, actor):
        if actor.uid in self._alive:
            if self.tick > SWITCH and actor.faction == self.policy.faction:
                self.focal_deaths += 1
            self.journal.death(actor.uid, self.tick)
        super()._die(actor)

    def step(self):
        super().step()
        self.journal.finish(self.tick, self._alive)


def make_controlled_world(predictor_on, selector_on):
    """Explicitly artificial branch scene for tests, not natural evidence."""
    journal = Journal()
    world = MeasuredWorld(
        seed=27111,
        max_agents=60,
        auto=False,
        learning=False,
        policy=RoutePolicy(0, predictor_on, selector_on),
        journal=journal,
    )
    actor = next(a for a in world.agents if a.faction == 0)
    for a in world.agents:
        a.x, a.y = (29.0, 31.0) if a is actor else (90.0, 55.0)
    actor.energy = 55.0
    actor.health = 60.0
    actor.age = 99
    actor.next_decision = 0
    for node in world.nodes:
        node.x, node.y = (85.0, 52.0)
    world.nodes[0].x, world.nodes[0].y = 45.0, 31.0
    world.hazards = []
    hazard = world.spawn_hazard("flash")
    hazard.update(x=40.0, y=31.0, radius=5.0, age=30, warning=True)
    world.tick = world.episode_tick = 500
    world._rebuild_grid()
    policy = RoutePolicy(0, predictor_on, selector_on)
    policy.previous = (490, 27.0, 31.0)
    world._local_policies[actor.uid] = policy
    world.metal_initial = world.metal_total()
    return world


ARMS = (
    (False, False, False),
    (True, False, False),
    (False, True, False),
    (True, True, False),
    (False, False, True),
)


def trial(seed, role, regime, arm, ticks):
    journal = Journal()
    policy = RoutePolicy(role, arm[0], arm[1], pure=arm[2])
    cpu, wall = time.process_time(), time.perf_counter()
    world = MeasuredWorld(
        seed=seed,
        max_agents=60,
        auto=False,
        learning=False,
        episode_ticks=ticks,
        policy=policy,
        journal=journal,
    )
    switched = False
    while world.tick < ticks and not world._imperial_done:
        if regime == "tempest" and world.tick == SWITCH:
            world.set_mode("Tempest")
            switched = True
        world.step()
    reason = (
        "winner_censored"
        if world.terminal_winner is not None
        else "extinction_censored"
        if world._imperial_done
        else "cutoff_censored"
    )
    journal.cutoff(world.tick, reason)
    if journal.pending:
        raise AssertionError("unclosed journal")
    return {
        "seed": seed,
        "role": role,
        "regime": regime,
        "arm": list(arm),
        "ticks_requested": ticks,
        "ticks_completed": world.tick,
        "regime_switch_applied": switched,
        "winner": world.terminal_winner,
        "termination": (
            "winner"
            if world.terminal_winner is not None
            else "extinction"
            if world._imperial_done
            else "cutoff"
        ),
        "cpu_seconds": time.process_time() - cpu,
        "wall_seconds": time.perf_counter() - wall,
        "metal_error": world.last_ledger_error,
        "focal_post_switch_flash_contacts_unique": world.focal_flash_contacts,
        "focal_post_switch_hazard_net_health_loss_unique": world.focal_hazard_damage,
        "focal_post_switch_mined_unique": world.focal_mined,
        "focal_post_switch_deaths_unique": world.focal_deaths,
        "focal_decision_cpu_ns": world.focal_decision_cpu_ns,
        "focal_decision_calls": world.focal_decision_calls,
        "focal_population_end": sum(a.faction == role for a in world.agents),
        "outcomes": dict(Counter(r["outcome"] for r in journal.records)),
        "records": journal.records,
    }


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(output, seeds, roles, regimes, ticks):
    output = Path(output)
    raw = output.with_suffix(output.suffix + ".trials.jsonl")
    if output.exists() or raw.exists():
        raise FileExistsError("evidence already exists")
    sources = {
        "experiment": Path(__file__),
        "prereg": HERE / "PREREGISTRATION.md",
        "analysis": HERE / "analyze.py",
        "local_world": CHITIN / "local_world.py",
        "imperial": CHITIN / "imperial.py",
        "physics": CHITIN / "battle_evolution.py",
    }
    before = {k: sha(v) for k, v in sources.items()}
    manifest = {
        "status": "running",
        "sha256_before": before,
        "seeds": seeds,
        "roles": roles,
        "regimes": regimes,
        "ticks": ticks,
        "trial_count": 0,
        "trials_file": raw.name,
    }
    output.parent.mkdir(parents=True, exist_ok=True)

    def save():
        tmp = output.with_suffix(output.suffix + ".tmp")
        tmp.write_text(
            json.dumps(manifest, indent=2, allow_nan=False), encoding="utf-8"
        )
        tmp.replace(output)

    save()
    try:
        with raw.open("x", encoding="utf-8", newline="\n") as stream:
            for seed in seeds:
                for role in roles:
                    for regime in regimes:
                        offset = (seed + role) % len(ARMS)
                        for arm in ARMS[offset:] + ARMS[:offset]:
                            if before != {k: sha(v) for k, v in sources.items()}:
                                raise RuntimeError("source drift")
                            record = trial(seed, role, regime, arm, ticks)
                            stream.write(
                                json.dumps(
                                    record, allow_nan=False, separators=(",", ":")
                                )
                                + "\n"
                            )
                            stream.flush()
                            os.fsync(stream.fileno())
                            manifest["trial_count"] += 1
                            save()
                            print(seed, role, regime, arm, flush=True)
        manifest["sha256_after"] = {k: sha(v) for k, v in sources.items()}
        if manifest["sha256_after"] != before:
            raise RuntimeError("source drift after run")
        manifest["trials_sha256"] = sha(raw)
        manifest["status"] = "complete"
    except BaseException as exc:
        manifest["status"] = "failed"
        manifest["error"] = type(exc).__name__ + ": " + str(exc)
        save()
        raise
    save()
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--seeds", nargs="+", type=int, default=[25011, 25012, 25013, 25014]
    )
    parser.add_argument("--roles", nargs="+", type=int, default=[0, 1])
    parser.add_argument(
        "--regimes",
        nargs="+",
        choices=("stable", "tempest"),
        default=["stable", "tempest"],
    )
    parser.add_argument("--ticks", type=int, default=750)
    args = parser.parse_args(argv)
    run(args.output, args.seeds, args.roles, args.regimes, args.ticks)


if __name__ == "__main__":
    main()
