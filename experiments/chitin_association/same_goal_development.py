"""Development-only arrival-latch diagnostic; frozen physics and D0/D1 stay intact.

Success means visit once per goal revision. Residency is reported independently.
This module deliberately exposes no held-out/evaluation mode.
"""
from __future__ import annotations

import argparse
from collections import Counter, deque
from dataclasses import asdict, dataclass, field
import gzip
import hashlib
import json
import math
from pathlib import Path
import random
import resource
import subprocess
import time

from . import experiment as base

SEEDS = tuple(range(261111100, 261111104))
ARMS = ("D0", "D1", "D2")
HORIZON = 400
ARRIVAL_RADIUS = 0.4  # Existing first-visit criterion, not a physical clearance.


@dataclass(frozen=True)
class Case:
    name: str
    geometry: str
    group: int = 2
    order: str = "shuffle"
    radius: float | None = None
    angle: float = 0.0
    corridor_width: float | None = None
    switch_tick: int | None = None


CASES = (
    Case("original_head_on", "head_on"),
    Case("original_oblique", "oblique"),
    Case("original_corridor", "corridor"),
    Case("original_wall", "wall"),
    Case("original_same_goal", "same_goal"),
    Case("same_goal_reversed", "same_goal", order="descending", radius=3.0, angle=math.pi/3),
    Case("same_goal_close", "same_goal", order="ascending", radius=0.3),
    Case("same_goal_three", "same_goal", group=3, radius=3.0, angle=0.3),
    Case("same_goal_six", "same_goal", group=6, radius=4.0, angle=0.5),
    Case("same_goal_revision", "same_goal", group=3, radius=3.0, switch_tick=200),
    Case("corridor_width_2", "corridor", order="ascending", corridor_width=2.0),
    Case("corridor_width_04", "corridor", order="descending", corridor_width=0.4),
)


@dataclass
class ArrivalController:
    arm: str
    goal_key: tuple | None = None
    visited: bool = False
    history: deque = field(default_factory=lambda: deque(maxlen=9))
    waypoint: tuple | None = None
    triggers: int = 0

    def target(self, world, actor, goal, revision, tick):
        key = (revision, tuple(goal))
        if key != self.goal_key:
            self.goal_key = key
            self.visited = False
            self.history.clear()
            self.waypoint = None
        if self.arm == "D2" and self.visited:
            return (actor.x, actor.y), False
        distance = math.dist((actor.x, actor.y), goal)
        self.history.append(distance)
        active = self.waypoint
        if active and (tick >= active[1] or math.dist((actor.x, actor.y), active[0]) < 0.3):
            self.waypoint = active = None
        close = [other for other in world._near(actor, 1.4) if other.faction == actor.faction]
        stalled = len(self.history) == 9 and self.history[0] - distance < 0.1
        if self.arm in ("D1", "D2") and not active and stalled and close and distance > 1.35:
            ux, uy = base.norm(goal[0]-actor.x, goal[1]-actor.y)
            target = (base.engine.clamp(actor.x+ux*0.7+uy*1.2, 0.5, 99.5),
                      base.engine.clamp(actor.y+uy*0.7-ux*1.2, 0.5, 61.5))
            self.waypoint = active = (target, tick+16)
            self.triggers += 1
        return active[0] if active else tuple(goal), bool(active)

    def step(self, world, actor, goal, revision, tick):
        target, waypoint_active = self.target(world, actor, goal, revision, tick)
        before = [actor.x, actor.y, actor.energy]
        visited_before = self.visited
        actor.target = target
        projection_before = world.stats["mountain_detours"]
        # Never bypass the original kernel, even after arrival. Separation,
        # projection and native movement-energy charging therefore still apply.
        base.engine.BattleWorld._move(world, actor)
        after = [actor.x, actor.y, actor.energy]
        distance = math.dist(after[:2], goal)
        if distance <= ARRIVAL_RADIUS:
            self.visited = True
            if self.arm == "D2":
                self.waypoint = None
        return {
            "tick": tick, "uid": actor.uid, "goal_revision": revision,
            "goal": list(goal), "proposed_target": list(target),
            "before": before, "after": after, "heading": actor.heading,
            "visited_before": visited_before, "visited_once": self.visited,
            "state_before": "HOLD" if self.arm == "D2" and visited_before else "SEEK",
            "state_after": "HOLD" if self.arm == "D2" and self.visited else "SEEK",
            "resident_now": distance <= ARRIVAL_RADIUS,
            "waiting_if_residency_required": self.visited and distance > ARRIVAL_RADIUS,
            "distance_to_goal": distance, "waypoint_active": waypoint_active,
            "path_increment": math.dist(before[:2], after[:2]),
            "energy_spent": before[2]-after[2],
            "mountain_projection": world.stats["mountain_detours"]-projection_before,
            "positions_after_move": [[a.uid, a.x, a.y] for a in world.agents],
        }


def setup(seed, case):
    world, goals, _ = base.pair_setup(seed, case.geometry, "D0")
    center = (sum(a.x for a in world.agents)/2, sum(a.y for a in world.agents)/2)
    if case.radius is not None:
        world.agents = []; world._alive = {}; world._grid = {}; world.uid_counter = 0
        for i in range(case.group):
            angle = case.angle + math.tau*i/case.group
            world._new_crab(0, center[0]+case.radius*math.cos(angle),
                           center[1]+case.radius*math.sin(angle), trophic="forager")
        goals = {a.uid: center for a in world.agents}
    if case.corridor_width is not None:
        offset = 5.0+case.corridor_width/2  # radius 4 plus projection margin 1.
        world.hazards = [base.mountain(1, center[0], center[1]-offset),
                        base.mountain(2, center[0], center[1]+offset)]
    for actor in world.agents:
        actor.action = "MINE"
        actor.target = goals[actor.uid]
    world._rebuild_grid(); world.stats.clear()
    fingerprint = base.digest({"positions": [[a.uid, a.x, a.y, a.energy] for a in world.agents],
                               "goals": goals, "hazards": world.hazards})
    return world, goals, fingerprint


def run_case(seed, case, arm, horizon=HORIZON, emit=lambda row: None):
    if arm not in ARMS:
        raise ValueError("unknown arm")
    world, goals, fingerprint = setup(seed, case)
    controllers = {a.uid: ArrivalController(arm) for a in world.agents}
    arrivals = {}; totals = Counter(); resident_ticks = Counter(); waiting_ticks = Counter()
    late_moves = Counter(); paths = Counter(); energy = Counter(); flips = Counter()
    last_heading = {}; min_gap = math.inf; revision = 0
    initial_energy = {a.uid: a.energy for a in world.agents}
    cpu, wall = time.process_time(), time.perf_counter()
    for tick in range(horizon):
        world.tick = tick
        if tick == case.switch_tick:
            revision += 1
            goals = {uid: (goal[0]+5.0, goal[1]) for uid, goal in goals.items()}
        order = list(world.agents)
        if case.order == "shuffle":
            random.Random(base.event_seed(seed, tick, "turn_order")).shuffle(order)
        else:
            order.sort(key=lambda a: a.uid, reverse=case.order == "descending")
        for actor in order:
            row = controllers[actor.uid].step(world, actor, goals[actor.uid], revision, tick)
            row.update({"type": "motion", "key": [seed, case.name, arm]})
            if row["visited_once"]:
                arrivals.setdefault(f"{revision}:{actor.uid}", tick+1)
            resident_ticks[actor.uid] += row["resident_now"]
            waiting_ticks[actor.uid] += row["waiting_if_residency_required"]
            if tick >= horizon-100:
                late_moves[actor.uid] += row["path_increment"] > 1e-8
            paths[actor.uid] += row["path_increment"]
            energy[actor.uid] += row["energy_spent"]
            if actor.uid in last_heading:
                delta = abs((actor.heading-last_heading[actor.uid]+math.pi)%math.tau-math.pi)
                flips[actor.uid] += delta > math.pi/2
            last_heading[actor.uid] = actor.heading
            gaps = [base.engine.dist(a, b) for i, a in enumerate(world.agents) for b in world.agents[i+1:]]
            min_gap = min(min_gap, *gaps)
            row["minimum_gap_after_move"] = min(gaps)
            totals["movement_calls"] += 1
            totals["mountain_projections"] += row["mountain_projection"]
            emit(row)
    result = {
        "seed": seed, "case": case.name, "arm": arm, "group": len(world.agents),
        "horizon": horizon, "goal_revisions": revision+1, "initial_hash": fingerprint,
        "visited_all_each_revision": len(arrivals) == len(world.agents)*(revision+1),
        "arrival_ticks_by_revision_uid": arrivals,
        "resident_at_end": {a.uid: math.dist((a.x, a.y), goals[a.uid]) <= ARRIVAL_RADIUS for a in world.agents},
        "resident_ticks": dict(resident_ticks), "waiting_if_residency_required_ticks": dict(waiting_ticks),
        "late_nonzero_moves_last100": dict(late_moves), "path": dict(paths),
        "spent_energy": dict(energy), "native_energy_debit": {a.uid: initial_energy[a.uid]-a.energy for a in world.agents},
        "heading_flips": dict(flips), "min_gap_after_each_move": min_gap,
        "waypoint_triggers": {uid: c.triggers for uid, c in controllers.items()},
        "totals": dict(totals), "cpu_seconds": time.process_time()-cpu,
        "wall_seconds": time.perf_counter()-wall,
        "scope": "movement subsystem; visit-once success; occupancy and continuous safety unproven",
    }
    emit({"type": "outcome", "key": [seed, case.name, arm], "row": result})
    return result


def protocol():
    return {"phase": "development_only", "seeds": SEEDS, "cases": [asdict(c) for c in CASES],
            "arms": ARMS, "horizon": HORIZON, "runs": len(SEEDS)*len(CASES)*len(ARMS),
            "success": "each actor visits radius0.4 once per explicit goal revision",
            "hold_rule": "continue native move with own current position as target",
            "cpu_cap_seconds": 120, "wall_cap_seconds": 180, "ram_cap_bytes": 1024**3,
            "held_out_seeds_forbidden": list(range(261111900, 261111916)),
            "safety": "after-each-actor positions only; kernel substeps/swept paths unavailable; no safe-clearance threshold",
            "independence": "4 seed clusters; fixed cases deliberately differ geometrically; not144 independent worlds",
            "evaluation": "not run and not selectable from this module"}


def execute(output):
    out = Path(output).resolve(); repo = base.HERE.parents[1]
    if out == repo or repo in out.parents:
        raise ValueError("results must be outside worktree")
    if subprocess.check_output(["git", "-C", str(repo), "status", "--porcelain"], text=True).strip():
        raise RuntimeError("commit source before development freeze")
    out.mkdir(parents=True, exist_ok=False)
    identity = base.source_identity()
    base.write(out/"freeze.json", {"source": identity, "protocol": protocol(), "created_utc": time.time()})
    resource.setrlimit(resource.RLIMIT_CPU, (120, 120))
    resource.setrlimit(resource.RLIMIT_AS, (1024**3, 1024**3))
    started_cpu, started_wall = time.process_time(), time.perf_counter()
    outcomes = []
    try:
        with gzip.open(out/"raw.jsonl.gz", "wt", encoding="utf-8") as raw:
            def emit(row):
                if time.perf_counter()-started_wall > 180:
                    raise TimeoutError("development wall cap")
                raw.write(base.canonical(row)+"\n")
            for seed in SEEDS:
                for case in CASES:
                    for arm in ARMS:
                        outcomes.append(run_case(seed, case, arm, emit=emit))
                print("development seed", seed, "runs", len(outcomes), flush=True)
        base.write(out/"outcomes.json", outcomes)
        base.write(out/"receipt.json", {"status": "complete_development", "runs": len(outcomes),
            "cpu_seconds": time.process_time()-started_cpu, "wall_seconds": time.perf_counter()-started_wall,
            "max_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            "raw_sha256": hashlib.sha256((out/"raw.jsonl.gz").read_bytes()).hexdigest(),
            "runtime_model_calls": 0, "source": identity})
    except BaseException as error:
        base.write(out/"invalid.json", {"error": repr(error), "completed_runs": len(outcomes)})
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    execute(parser.parse_args().output)
