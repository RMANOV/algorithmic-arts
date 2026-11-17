"""C1: an opt-in hunting rule for hunters (``learned_empire.py --c1-hunters``).

Innate rules plus the hunter's private memory; nothing is learned and nothing
is shared between bugs. The rule receives what every local policy receives
(observation, memory, private rng) and returns only legal actions.

Its constants are designer knowledge read from the engine and from the other
bugs' present reflex (they flee below 0.88 x the health of their nearest
enemy). Against opponents with another rule the risk estimate does not hold.
It leans on three affordances of the local world: RETREAT as fast travel,
RAID for pursuit and GUARD as a fighting stance.

Evaluated on 2026-11-16 against the "seen enemy -> attack" reflex on identical
worlds (20 held-out seeds x 6 start episodes, faction 0): 3.6x kills per
hunter-tick and 1.8x net strike energy, with more hunters killed per tick.
The preregistered test was NOT passed (the pursuit-success hypothesis was not
confirmed) and no lasting hunter lineage appeared.
"""

from __future__ import annotations

import math

import battle_evolution as engine
import local_world as local

Decision = local.Decision

RAID_SPEED = 0.29 * 1.35  # hunter speed x the RAID/RETREAT multiplier (engine._move)
MY_HIT = 4.8  # nominal hunter hit (engine._fight)
HIT_ON_ME_SHIELDED = {"forager": 3.6 / 1.55, "hunter": 4.8 / 1.55}
FLEE_RATIO = 0.88  # a live bug runs below this share of its nearest enemy's health
HEALTH_FLOOR = 20.0  # health this hunter will not risk
GIVE_UP = 70  # ticks on one prey without any observed loss of its health
BAN = 100  # ticks a given-up prey is ignored
LOST_TTL = 40  # ticks a prey that left sight is followed by dead reckoning
SIGHTING_TTL = 90  # ticks a remembered sighting is worth walking to
BODY_METAL = 6.0  # metal a birth needs (engine.BODY_METAL)


def _distance(o, e):
    return math.hypot(o.x - e.x, o.y - e.y)


def _away(o, x, y):
    dx, dy = o.x - x, o.y - y
    length = math.hypot(dx, dy)
    if length < 1e-9:
        dx, dy, length = math.cos(o.heading), math.sin(o.heading), 1.0
    return (
        engine.clamp(o.x + dx / length * 10.0, 1, 99),
        engine.clamp(o.y + dy / length * 10.0, 1, 61),
    )


def _nearest_ore(o):
    return min(o.ore, key=lambda n: (math.hypot(o.x - n.x, o.y - n.y), n.x, n.y))


class HunterPolicy:
    """One hunter's decisions; the engine keeps a private copy per actor."""

    def __init__(self):
        self.reflex = local.LocalPolicy()
        self.track = {}  # enemy uid -> (tick, x, y, vx, vy, health)
        self.visited = {}  # 10-unit map cell -> last tick this hunter stood in it
        self.waypoint = None  # (x, y, deadline)
        self.target = None  # enemy uid being hunted
        self.chase_from = 0
        self.last_damage = 0
        self.banned = {}  # enemy uid -> tick until which it is ignored

    # ---- private memory ------------------------------------------------------------
    def _observe(self, o):
        fresh = {}
        for e in o.enemies:
            previous = self.track.get(e.uid)
            vx = vy = 0.0
            if previous is not None:
                dt = o.tick - previous[0]
                if 0 < dt <= 16:
                    vx, vy = (e.x - previous[1]) / dt, (e.y - previous[2]) / dt
                if e.uid == self.target and e.health < previous[5] - 1e-9:
                    self.last_damage = o.tick
            fresh[e.uid] = (o.tick, e.x, e.y, vx, vy, e.health)
        for uid, entry in self.track.items():
            if uid not in fresh and o.tick - entry[0] <= SIGHTING_TTL:
                fresh[uid] = entry
        self.track = fresh
        self.visited[(int(o.x // 10), int(o.y // 10))] = o.tick
        if self.banned:
            self.banned = {
                uid: until for uid, until in self.banned.items() if until > o.tick
            }

    def _fleeing(self, o, e):
        entry = self.track.get(e.uid)
        if entry is None:
            return False
        dx, dy = e.x - o.x, e.y - o.y
        length = math.hypot(dx, dy)
        if length < 1e-9:
            return False
        return (entry[3] * dx + entry[4] * dy) / length > 0.12

    def _lead(self, o, e):
        """Aim where the prey will be, at most one decision interval ahead."""
        entry = self.track.get(e.uid)
        if entry is None:
            return (e.x, e.y)
        t = min(12.0, _distance(o, e) / RAID_SPEED)
        return (
            engine.clamp(e.x + entry[3] * t, 1, 99),
            engine.clamp(e.y + entry[4] * t, 1, 61),
        )

    # ---- choice --------------------------------------------------------------------
    def _dangerous(self, o, e):
        """Would this prey cost more health than I can spare before it runs?

        Until it is weaker than FLEE_RATIO x my health it stands and hits back.
        """
        surplus = max(0.0, e.health - FLEE_RATIO * o.health)
        cost = surplus / MY_HIT * HIT_ON_ME_SHIELDED.get(e.trophic, 3.1)
        return cost > 0.0 and cost > o.health - HEALTH_FLOOR

    def _choose(self, o):
        best, best_score = None, math.inf
        for e in o.enemies:
            if e.uid in self.banned or self._dangerous(o, e):
                continue
            distance = _distance(o, e)
            score = distance + 0.05 * e.health
            if e.trophic == "hunter":
                score += 6.0  # runs as fast as I chase and drains me while it stands
            if self._fleeing(o, e) and distance > 4.0:
                score += 4.0  # a stern chase
            if o.metal < BODY_METAL:
                score -= 0.5 * min(
                    e.metal, BODY_METAL
                )  # salvage for an offspring's body
            if e.uid == self.target:
                score -= 3.0  # commitment
            if score < best_score or (score == best_score and e.uid < best.uid):
                best, best_score = e, score
        return best

    # ---- decision ------------------------------------------------------------------
    def select(self, o, memory, rng):
        # The reflex is asked first, as it would be without this rule: it owns the
        # hazard reaction and may draw once from the hunter's private rng.
        reflex = self.reflex.select(o, memory, rng)
        if reflex.reason == "visible hazard":
            return reflex
        self._observe(o)
        if "BUILD" in o.legal_actions:
            if not any(_distance(o, e) < 3.0 for e in o.enemies):
                return Decision("BUILD", (o.x, o.y), "hunter: reproduce")
        if o.metal < BODY_METAL and o.ore and o.health >= 42.0:
            # Body metal first: at the start, whenever energy is nearly full
            # (nothing more to take from prey), or while no prey is around.
            if o.age < 120 or o.energy >= 90.0 or not o.enemies:
                ore = _nearest_ore(o)
                threat = min((_distance(o, e) for e in o.enemies), default=math.inf)
                if math.hypot(o.x - ore.x, o.y - ore.y) < 8.0 and threat > 6.0:
                    return Decision("MINE", (ore.x, ore.y), "hunter: body metal")
        if o.enemies:
            decision = self._hunt(o)
            if decision is not None:
                return decision
        return self._no_prey(o, rng)

    def _hunt(self, o):
        for _ in range(len(o.enemies) + 1):
            prey = self._choose(o)
            if prey is None:
                break
            if prey.uid != self.target:
                self.target, self.chase_from, self.last_damage = (
                    prey.uid,
                    o.tick,
                    o.tick,
                )
            elif o.tick - max(self.chase_from, self.last_damage) > GIVE_UP:
                self.banned[prey.uid] = o.tick + BAN  # this chase is not paying
                self.target = None
                continue
            return self._strike(o, prey)
        threat = min(o.enemies, key=lambda e: (_distance(o, e), e.uid))
        if self._dangerous(o, threat) and _distance(o, threat) < 7.0:
            return Decision(
                "RETREAT", _away(o, threat.x, threat.y), "hunter: avoid a losing fight"
            )
        return None

    def _strike(self, o, e):
        if _distance(o, e) <= 1.9 and not self._fleeing(o, e):
            return Decision("GUARD", (e.x, e.y), "hunter: shielded melee")
        return Decision("RAID", self._lead(o, e), "hunter: pursue")

    def _no_prey(self, o, rng):
        if self.target is not None:
            entry = self.track.get(self.target)
            if entry is not None and 0 < o.tick - entry[0] <= LOST_TTL:
                dt = min(20.0, o.tick - entry[0] + 6.0)
                point = (
                    engine.clamp(entry[1] + entry[3] * dt, 1, 99),
                    engine.clamp(entry[2] + entry[4] * dt, 1, 61),
                )
                if math.hypot(o.x - point[0], o.y - point[1]) > 1.5:
                    return Decision("RETREAT", point, "hunter: follow lost prey")
            self.target = None
        if o.metal < BODY_METAL and o.ore:
            ore = _nearest_ore(o)
            if math.hypot(o.x - ore.x, o.y - ore.y) < 10.0:
                return Decision("MINE", (ore.x, ore.y), "hunter: body metal")
        return self._search(o, rng)

    def _search(self, o, rng):
        sightings = [
            entry
            for uid, entry in self.track.items()
            if uid not in self.banned
            and 0 < o.tick - entry[0] <= SIGHTING_TTL
            and math.hypot(o.x - entry[1], o.y - entry[2]) > 3.0
        ]
        if sightings:
            entry = min(
                sightings, key=lambda t: (math.hypot(o.x - t[1], o.y - t[2]), -t[0])
            )
            return Decision(
                "RETREAT", (entry[1], entry[2]), "hunter: go to last sighting"
            )
        waypoint = self.waypoint
        if (
            waypoint is None
            or o.tick > waypoint[2]
            or math.hypot(o.x - waypoint[0], o.y - waypoint[1]) < 4.0
        ):
            best = None
            for _ in range(8):
                angle = rng.random() * math.tau
                radius = rng.random() ** 0.5
                x = engine.clamp(50 + 44 * radius * math.cos(angle), 3, 97)
                y = engine.clamp(31 + 27 * radius * math.sin(angle), 3, 59)
                age = o.tick - self.visited.get((int(x // 10), int(y // 10)), -(10**6))
                score = min(age, 2000) - 6.0 * math.hypot(o.x - x, o.y - y)
                if best is None or score > best[0]:
                    best = (score, x, y)
            waypoint = self.waypoint = (best[1], best[2], o.tick + 160)
        return Decision("RETREAT", (waypoint[0], waypoint[1]), "hunter: search")
