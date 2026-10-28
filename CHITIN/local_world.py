"""Experimental local-information controller over the Imperial physical engine.

Legacy global mission, command, learner and predictor are deliberately disabled.
Physical processes still use the complete world and can reject an action.
"""

from __future__ import annotations

from collections import deque
import copy
from dataclasses import dataclass
import hashlib
import math
import random

import battle_evolution as engine
import imperial

SENSOR_RADIUS = 18.0
MEMORY_TTL = 60
MEMORY_LIMIT = 32


@dataclass(frozen=True)
class SeenOre:
    x: float
    y: float
    amount: float


@dataclass(frozen=True)
class SeenAgent:
    uid: int
    x: float
    y: float
    health: float
    metal: float
    trophic: str


@dataclass(frozen=True)
class SeenHazard:
    x: float
    y: float
    radius: float
    kind: str
    warning: bool


@dataclass(frozen=True)
class MemoryEntry:
    tick: int
    kind: str
    x: float
    y: float
    value: float


@dataclass(frozen=True)
class Observation:
    tick: int
    uid: int
    faction: int
    x: float
    y: float
    energy: float
    health: float
    metal: float
    age: int
    merit: float
    trophic: str
    heading: float
    ore: tuple[SeenOre, ...]
    enemies: tuple[SeenAgent, ...]
    allies: tuple[SeenAgent, ...]
    hazards: tuple[SeenHazard, ...]
    legal_actions: tuple[str, ...]


@dataclass(frozen=True)
class Decision:
    action: str
    target: tuple[float, float]
    reason: str
    forecast: object = None


class LocalPolicy:
    def select(self, observation, memory, rng):
        """Override with another policy that only receives these three inputs."""
        o = observation
        imminent = [
            h
            for h in o.hazards
            if not h.warning and math.hypot(o.x - h.x, o.y - h.y) < h.radius + 2
        ]
        if imminent:
            h = min(
                imminent,
                key=lambda item: math.hypot(o.x - item.x, o.y - item.y) - item.radius,
            )
            dx, dy = o.x - h.x, o.y - h.y
            length = math.hypot(dx, dy)
            if length < 1e-9:
                dx, dy, length = math.cos(o.heading), math.sin(o.heading), 1.0
            return Decision(
                "RETREAT",
                (
                    engine.clamp(o.x + dx / length * 10, 1, 99),
                    engine.clamp(o.y + dy / length * 10, 1, 61),
                ),
                "visible hazard",
            )
        if "BUILD" in o.legal_actions:
            return Decision("BUILD", (o.x, o.y), "local reproduction threshold")
        if o.enemies:
            enemy = min(
                o.enemies, key=lambda e: (math.hypot(o.x - e.x, o.y - e.y), e.uid)
            )
            distance = math.hypot(o.x - enemy.x, o.y - enemy.y)
            if o.health < enemy.health * 0.88:
                if distance < 1e-9:
                    dx, dy, length = math.cos(o.heading), math.sin(o.heading), 1.0
                else:
                    dx, dy, length = o.x - enemy.x, o.y - enemy.y, distance
                return Decision(
                    "RETREAT",
                    (
                        engine.clamp(o.x + dx / length * 10, 1, 99),
                        engine.clamp(o.y + dy / length * 10, 1, 61),
                    ),
                    "visible enemy",
                )
            if o.trophic == "hunter" or distance < 6:
                return Decision("ATTACK", (enemy.x, enemy.y), "visible enemy")
        if o.ore:
            ore = min(o.ore, key=lambda n: (math.hypot(o.x - n.x, o.y - n.y), n.x, n.y))
            return Decision("MINE", (ore.x, ore.y), "visible ore")
        known = [m for m in memory if m.kind == "ore" and m.value > 0.05]
        if known:
            ore = min(
                known,
                key=lambda n: (math.hypot(o.x - n.x, o.y - n.y), -n.tick, n.x, n.y),
            )
            return Decision("MINE", (ore.x, ore.y), "remembered ore")
        angle = rng.random() * math.tau
        return Decision(
            "MINE",
            (
                engine.clamp(o.x + 12 * math.cos(angle), 1, 99),
                engine.clamp(o.y + 12 * math.sin(angle), 1, 61),
            ),
            "explore unknown",
        )


class LocalWorld(imperial.ImperialWorld):
    """Use immutable local observations as the only input to each policy.

    Memory is private to each actor; no implicit faction-wide communication.
    'Legal' means locally possible, not a guarantee against global physical
    limits such as maximum population or collision with an unseen obstacle.
    """

    def __init__(self, *args, policy=None, **kwargs):
        self.policy = policy if policy is not None else LocalPolicy()
        self._local_memory = {}
        self._local_rng = {}
        self._local_policies = {}
        self.terminal_winner = None
        super().__init__(*args, **kwargs)
        self.command = None
        self.forecaster = None

    def _advance_missions(self):
        # The original implementation consults all faction agents.
        return None

    def _instinct_operations(self):
        # The original implementation contains omniscient faction operations.
        return None

    def memory_for(self, uid):
        entries = self._local_memory.get(uid, ())
        return tuple(
            entry for entry in entries if 0 <= self.tick - entry.tick <= MEMORY_TTL
        )

    def remember(self, observation):
        # Re-observation of an empty location invalidates stale ore knowledge.
        visible_positions = {(ore.x, ore.y) for ore in observation.ore}
        entries = deque(
            (
                entry
                for entry in self.memory_for(observation.uid)
                if entry.kind != "ore"
                or math.hypot(entry.x - observation.x, entry.y - observation.y)
                > SENSOR_RADIUS
                or (entry.x, entry.y) in visible_positions
            ),
            maxlen=MEMORY_LIMIT,
        )
        for ore in observation.ore:
            # Refresh a position, without importing any unobserved node state.
            entries = deque(
                (e for e in entries if (e.kind, e.x, e.y) != ("ore", ore.x, ore.y)),
                maxlen=MEMORY_LIMIT,
            )
            entries.append(
                MemoryEntry(observation.tick, "ore", ore.x, ore.y, ore.amount)
            )
        self._local_memory[observation.uid] = entries

    def _sense(self, a):
        near = self._near(a, SENSOR_RADIUS)

        def seen(other):
            return SeenAgent(
                other.uid, other.x, other.y, other.health, other.metal, other.trophic
            )

        enemies = tuple(
            sorted(
                (seen(b) for b in near if b.faction != a.faction), key=lambda x: x.uid
            )
        )
        allies = tuple(
            sorted(
                (seen(b) for b in near if b.faction == a.faction), key=lambda x: x.uid
            )
        )
        ore = tuple(
            sorted(
                (
                    SeenOre(n.x, n.y, n.amount)
                    for n in self.nodes
                    if n.amount > 0.05 and engine.dist(a, n) <= SENSOR_RADIUS
                ),
                key=lambda n: (n.x, n.y, n.amount),
            )
        )
        hazards = tuple(
            sorted(
                (
                    SeenHazard(
                        h["x"], h["y"], h["radius"], h["kind"], bool(h["warning"])
                    )
                    for h in self.hazards
                    if math.hypot(a.x - h["x"], a.y - h["y"])
                    <= SENSOR_RADIUS + h["radius"]
                ),
                key=lambda h: (h.x, h.y, h.kind),
            )
        )
        # The global population cap is a physical rejection, not an observation.
        can_build = (
            a.age >= 110
            and a.health >= 42
            and a.energy >= 66
            and a.metal >= engine.BODY_METAL
            and a.merit >= engine.BIRTH_MERIT
            and self.tick - a.last_birth >= 220
            and a.pending_birth is None
        )
        legal = ["MINE", "RETREAT", "GUARD"]
        if can_build:
            legal.append("BUILD")
        if enemies:
            legal.extend(("ATTACK", "FLANK", "RAID"))
        if allies:
            legal.append("ESCORT")
        return Observation(
            self.tick,
            a.uid,
            a.faction,
            a.x,
            a.y,
            a.energy,
            a.health,
            a.metal,
            a.age,
            a.merit,
            a.trophic,
            a.heading,
            ore,
            enemies,
            allies,
            hazards,
            tuple(legal),
        )

    def _update(self, a, sensed, terminal=False):
        # No global learners or shared opponent histories in this mode.
        reward = engine.clamp(a.pending_reward, -4, 4)
        a.last_reward = reward
        self.factions[a.faction].reward += reward
        self.factions[a.faction].score += reward
        if a.pending_birth is not None and a.pending_birth in self.birth_transitions:
            child_id = a.pending_birth
            record = self.birth_transitions[child_id]
            eligible = (
                ()
                if terminal
                else tuple(
                    engine.ACTIONS.index(action) for action in sensed.legal_actions
                )
            )
            record.update(
                reward=record["reward"] + reward,
                next_state="local",
                next_eligible=eligible,
                terminal=terminal,
                ready=True,
                method="LOCAL",
            )
            a.pending_birth = None
            self._finish_birth(child_id)
        a.pending_reward = 0.0

    def _choose(self, a, observation):
        rng = self._local_rng.get(a.uid)
        if rng is None:
            # A private per-actor stream is independent of the world's shuffle
            # and of random draws caused by unseen organisms or environment.
            material = f"chitin-local-v1:{self.seed}:{self.episode}:{a.uid}".encode(
                "ascii"
            )
            rng = self._local_rng[a.uid] = random.Random(
                hashlib.sha256(material).digest()
            )
        actor_policy = self._local_policies.get(a.uid)
        if actor_policy is None:
            actor_policy = self._local_policies[a.uid] = copy.deepcopy(self.policy)
        self.remember(observation)
        decision = actor_policy.select(observation, self.memory_for(a.uid), rng)
        if (
            not isinstance(decision, Decision)
            or decision.action not in observation.legal_actions
            or not isinstance(decision.target, tuple)
            or len(decision.target) != 2
            or not all(
                isinstance(v, (int, float)) and math.isfinite(v)
                for v in decision.target
            )
        ):
            decision = Decision("RETREAT", (a.x, a.y), "invalid policy result")
        index = engine.ACTIONS.index(decision.action)
        a.state = "local"
        a.chosen = index
        a.action = decision.action
        a.target = decision.target
        a.forecast = {} if decision.forecast is None else {"local": decision.forecast}
        a.trace = {
            "scores": {},
            "eligible": list(observation.legal_actions),
            "reason": decision.reason,
            "reward": round(a.last_reward, 4),
            "method": "LOCAL",
            "context": "local",
            "hazard_knowledge": "visible only",
            "uncertainty": None,
        }
        a.next_decision = self.tick + 8 + rng.randrange(5)
        f = self.factions[a.faction]
        f.decisions += 1
        self.stats["decisions"] += 1
        a.decision_id = self.stats["decisions"]
        f.decisions_by_action[a.action] = f.decisions_by_action.get(a.action, 0) + 1

    def _die(self, a):
        super()._die(a)
        self._local_memory.pop(a.uid, None)
        self._local_rng.pop(a.uid, None)
        self._local_policies.pop(a.uid, None)

    def step(self):
        super().step()
        survivors = {a.faction for a in self.agents if self._living(a)}
        if len(survivors) == 1:
            self.terminal_winner = next(iter(survivors))
            self._imperial_done = True

    def advance_episode(self):
        if self._in_native_step:
            return
        self._local_memory.clear()
        self._local_rng.clear()
        self._local_policies.clear()
        self.terminal_winner = None
        super().advance_episode()
        for faction in self.factions:
            faction.method = "LOCAL"


class LocalView(engine.BattleView):
    """The local experiment has no command/link/goal inheritance mechanism."""

    def _decision_card(self, a, world, w, h):
        ink = self.ink
        cw = 228 if w < 1000 or h < 650 else 262
        x, y = w - cw - 29, 128
        color = engine.FACTION_COLORS[a.faction]
        trace = getattr(a, "trace", {}) or {}
        ink.rect(x, y, cw, 175, fill="#08111b", outline="#284253")
        ink.rect(x, y, 3, 175, fill=color, outline="")
        ink.text(x + 14, y + 12, "LOCAL OBSERVATION / PRIVATE MEMORY", 9, "#7196ad")
        ink.text(x + 14, y + 33, f"#{a.uid} / LOCAL", 13, color, bold=True)
        ink.text(x + 14, y + 56, f"{a.trophic.upper()} · {a.action}", 10, "#a6c4cc")
        ink.text(
            x + 14,
            y + 76,
            f"ENERGY {a.energy:.0f} · HEALTH {a.health:.0f}",
            10,
            engine.VTEXT,
        )
        ink.text(
            x + 14,
            y + 96,
            f"MEMORY {len(world.memory_for(a.uid))} · TTL {MEMORY_TTL}",
            9,
            "#a6b7bf",
        )
        ink.text(
            x + 14,
            y + 117,
            "IMPERIAL MISSIONS / COMMUNICATION OFF",
            9,
            "#7d869b",
            width=cw - 28,
        )
        ink.text(
            x + 14,
            y + 141,
            str(trace.get("reason", "Observing the next decision"))[:80],
            9,
            engine.VMUTED,
            width=cw - 28,
        )


class LocalApp(engine.BattleApp):
    """Native display; victory and extinction trigger different transitions."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.view = LocalView(self.ink)
        self.root.title(
            "CHITIN — LOCAL EXPERIMENT | IMPERIAL MISSIONS AND COMMUNICATION DISABLED"
        )

    def frame(self):
        import time

        if (
            not self.closed
            and self.running
            and self._visible
            and not self.error
            and self.root.state() != "iconic"
            and self.world._imperial_done
        ):
            if self.world.terminal_winner is not None:
                name = self.world.factions[self.world.terminal_winner].name
                self.world.advance_episode()
                self._notice = f"{name} WINS  ·  NEW EPOCH {self.world.episode}"
            else:
                old = self.world
                self.world = LocalWorld(
                    seed=(old.seed + 1) % (2**32),
                    max_agents=old.max_agents,
                    episode_ticks=old.episode_ticks,
                    auto=False,
                    learning=False,
                    policy=old.policy,
                )
                self._notice = (
                    f"WORLD {old.seed} EXTINCT  ·  NEW WORLD {self.world.seed}"
                )
            self.focus_uid = None
            self.credit = 0.0
            self._last = time.perf_counter()
            self._notice_until = time.perf_counter() + 15.0
        return super().frame()


def main(argv=None):
    import argparse
    from functools import partial

    parser = argparse.ArgumentParser(description="CHITIN local observation experiment")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--steps",
        type=int,
        default=0,
        help="headless ticks; 0 opens the native display",
    )
    args = parser.parse_args(argv)
    if args.steps:
        world = LocalWorld(seed=args.seed, auto=False, learning=False)
        for _ in range(args.steps):
            world.step()
            if world._imperial_done:
                break
        print(
            "tick",
            world.tick,
            "decisions",
            world.stats["decisions"],
            "winner",
            world.terminal_winner,
            "extinct",
            not world.agents,
        )
        return 0
    engine.BattleWorld = partial(LocalWorld, auto=False, learning=False)
    app = LocalApp(seed=args.seed, max_agents=60)
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
