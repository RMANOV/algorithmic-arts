"""Opt-in imperial policy learning from its own local physical experience.

The engine still enforces its actual constraints.  The policy does not inspect
the world, its constants, other actors' private state, or rejected causes.
This is an experiment for trusted Python policies, not a security sandbox.
"""

from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass, replace
import math
import statistics

import local_empire as empire
import local_world as local

GOAL_TTL = 600
REJECT_TTL = 60
OBSERVATION_TTL = 600
MAX_OBSERVATIONS = 8
MAX_REJECTIONS = 32
REPRODUCTION_PREFERENCE = 76.0  # Configured preference, not learned physics.


@dataclass(frozen=True)
class FoundingObservation:
    actor_uid: int
    tick: int
    target: tuple[float, float]
    metal_before: float
    metal_after: float
    origin: str = "own"


@dataclass(frozen=True)
class RejectionObservation:
    actor_uid: int
    tick: int
    target: tuple[float, float]
    context: tuple


class DiscoveryImperialPolicy(local.LocalPolicy):
    """Personal site selection; estimates are observations, never guarantees."""

    def __init__(self, strategy="imperial"):
        if strategy not in ("imperial", "optionality"):
            raise ValueError("unknown discovery strategy")
        self.strategy = strategy
        self.owner_uid = None
        self.goal = None
        self.goal_origin = None
        self.rejected = {}
        self.rejection_contexts = {}
        self.founding_observations = deque(maxlen=MAX_OBSERVATIONS)
        self._last_tick = 0

    def bind(self, uid):
        if self.owner_uid is None:
            self.owner_uid = uid
        elif self.owner_uid != uid:
            raise ValueError("policy belongs to another actor")

    def observe_founding(self, observation):
        if (
            not isinstance(observation, FoundingObservation)
            or self.owner_uid is None
            or observation.actor_uid != self.owner_uid
            or observation.origin != "own"
            or not isinstance(observation.tick, int)
            or isinstance(observation.tick, bool)
            or not all(
                isinstance(v, (int, float))
                and not isinstance(v, bool)
                and math.isfinite(v)
                for v in (observation.metal_before, observation.metal_after)
            )
            or observation.metal_before < observation.metal_after
            or observation.metal_after < 0
            or (
                self.founding_observations
                and observation.tick < self.founding_observations[-1].tick
            )
        ):
            return False
        self.founding_observations.append(observation)
        self._last_tick = max(self._last_tick, observation.tick)
        return True

    def estimated_founding_cost(self):
        observations = [
            item.metal_before - item.metal_after
            for item in self.founding_observations
            if 0 <= self._last_tick - item.tick <= OBSERVATION_TTL
        ]
        return statistics.median(observations) if observations else None

    def observed_feasible_options(self):
        # Positions seen or successful earlier are not guarantees about the future.
        return None

    def found_result(self, target, success, tick):
        """A failed physical attempt gives no specific explanation."""
        point = tuple(target)
        if self.goal and point == (self.goal.x, self.goal.y):
            self.goal = None
            self.goal_origin = None
        if not success:
            self.rejected[point] = tick + REJECT_TTL
            if len(self.rejected) > MAX_REJECTIONS:
                oldest = min(
                    self.rejected, key=lambda item: (self.rejected[item], item)
                )
                del self.rejected[oldest]
                self.rejection_contexts.pop(oldest, None)
        else:
            self.rejected.pop(point, None)
            self.rejection_contexts.pop(point, None)

    def cancel_stale_intent(self, target):
        if self.goal and tuple(target) == (self.goal.x, self.goal.y):
            self.goal = None
            self.goal_origin = None

    @staticmethod
    def _context(obs, target):
        """A small local fingerprint; no failure reason is inferred from it."""
        closest = min(
            obs.ore,
            key=lambda n: (n.x - target[0]) ** 2 + (n.y - target[1]) ** 2,
            default=None,
        )
        ore = (
            None
            if closest is None
            else (round(closest.x, 1), round(closest.y, 1), round(closest.amount, 1))
        )
        bases = tuple((b.id, round(b.x, 1), round(b.y, 1)) for b in obs.bases)
        enemies = tuple(e.uid for e in obs.enemies)
        hazards = tuple(
            (h.kind, h.warning, math.hypot(obs.x - h.x, obs.y - h.y) <= h.radius + 2)
            for h in obs.hazards
        )
        return (round(obs.metal, 1), round(obs.health), bases, ore, enemies, hazards)

    def observe_rejection(self, obs, target):
        if self.owner_uid != obs.uid or obs.tick < self._last_tick:
            return False
        point = tuple(target)
        self.rejection_contexts[point] = RejectionObservation(
            obs.uid, obs.tick, point, self._context(obs, point)
        )
        if len(self.rejection_contexts) > MAX_REJECTIONS:
            oldest = min(
                self.rejection_contexts,
                key=lambda item: (self.rejection_contexts[item].tick, item),
            )
            del self.rejection_contexts[oldest]
        self._last_tick = max(self._last_tick, obs.tick)
        return True

    def _can_try(self, obs, target):
        point = tuple(target)
        if point in self.rejected:
            return False
        prior = self.rejection_contexts.get(point)
        return prior is None or self._context(obs, point) != prior.context

    def _choose_site(self, obs):
        existing = {(b.x, b.y) for b in obs.bases}
        candidates = [
            n
            for n in obs.ore
            if n.amount > 0
            and self._can_try(obs, (n.x, n.y))
            and (n.x, n.y) not in existing
        ]
        if not candidates:
            return None
        if self.strategy == "optionality":
            # Only a proximity proxy over visible positions, not a forecast
            # that any other position is legally buildable.
            return min(
                candidates,
                key=lambda n: (
                    sum(math.hypot(n.x - p.x, n.y - p.y) for p in candidates),
                    math.hypot(obs.x - n.x, obs.y - n.y),
                    n.x,
                    n.y,
                ),
            )
        return min(
            candidates, key=lambda n: (math.hypot(obs.x - n.x, obs.y - n.y), n.x, n.y)
        )

    def select(self, obs, memory, rng, *, allow_reproduction=True):
        self.bind(obs.uid)
        self._last_tick = obs.tick
        self.rejected = {
            p: deadline for p, deadline in self.rejected.items() if obs.tick < deadline
        }
        self.rejection_contexts = {
            p: item
            for p, item in self.rejection_contexts.items()
            if 0 <= obs.tick - item.tick <= OBSERVATION_TTL
        }
        # Evaluate survival before considering reproduction, and never allow
        # the reflex fallback to silently bypass a deferred BUILD or reserve.
        reflex_obs = replace(
            obs, legal_actions=tuple(a for a in obs.legal_actions if a != "BUILD")
        )
        reflex = super().select(reflex_obs, memory, rng)
        if reflex.reason in ("visible hazard", "visible enemy"):
            return reflex
        nearby = [e for e in obs.enemies if math.hypot(obs.x - e.x, obs.y - e.y) < 3]
        if nearby:
            enemy = min(
                nearby, key=lambda e: (math.hypot(obs.x - e.x, obs.y - e.y), e.uid)
            )
            dx, dy = obs.x - enemy.x, obs.y - enemy.y
            length = math.hypot(dx, dy)
            if length < 1e-9:
                dx, dy, length = math.cos(obs.heading), math.sin(obs.heading), 1.0
            return local.Decision(
                "RETREAT",
                (obs.x + 6 * dx / length, obs.y + 6 * dy / length),
                "immediate visible enemy",
            )
        if (
            allow_reproduction
            and "BUILD" in obs.legal_actions
            and obs.energy >= REPRODUCTION_PREFERENCE
        ):
            return local.Decision(
                "BUILD", (obs.x, obs.y), "configured reproduction preference"
            )
        if self.goal and (
            obs.tick > self.goal.deadline
            or any(
                b.owner == obs.faction and (b.x, b.y) == (self.goal.x, self.goal.y)
                for b in obs.bases
            )
        ):
            self.goal = None
            self.goal_origin = None
        if (
            self.goal is None
            and obs.received_goal
            and obs.tick <= obs.received_goal.deadline
            and self._can_try(obs, (obs.received_goal.x, obs.received_goal.y))
            and not any(
                b.owner == obs.faction
                and (b.x, b.y) == (obs.received_goal.x, obs.received_goal.y)
                for b in obs.bases
            )
        ):
            self.goal = obs.received_goal
            self.goal_origin = "base_contact"
        homes = [
            b for b in obs.bases if b.owner == obs.faction and b.available is not None
        ]
        home = min(
            homes,
            key=lambda b: (math.hypot(obs.x - b.x, obs.y - b.y), b.id),
            default=None,
        )
        observed_cost = self.estimated_founding_cost()
        if (
            home
            and self.goal is None
            and observed_cost is not None
            and obs.metal > observed_cost
        ):
            return local.Decision(
                "RETREAT",
                (obs.x, obs.y),
                "deposit above observed cost",
                {
                    "kind": "deposit",
                    "base_id": home.id,
                    "amount": obs.metal - observed_cost,
                },
            )
        if self.goal is None:
            site = self._choose_site(obs)
            if site is not None:
                self.goal = empire.Goal(
                    "found", site.x, site.y, obs.tick, obs.tick + GOAL_TTL
                )
                self.goal_origin = "local_observation"
        if self.goal is None:
            return reflex
        checkpoint = asdict(self.goal) if home else None
        if (
            home
            and observed_cost is not None
            and obs.metal < observed_cost
            and home.available >= observed_cost - obs.metal
        ):
            return local.Decision(
                "RETREAT",
                (obs.x, obs.y),
                "withdraw observed cost estimate",
                {
                    "kind": "reserve_withdraw",
                    "base_id": home.id,
                    "amount": observed_cost - obs.metal,
                    "checkpoint": checkpoint,
                },
            )
        if observed_cost is not None and obs.metal < observed_cost:
            if checkpoint:
                return local.Decision(
                    reflex.action,
                    reflex.target,
                    reflex.reason,
                    {
                        "kind": "checkpoint",
                        "base_id": home.id,
                        "checkpoint": checkpoint,
                    },
                )
            return reflex
        return local.Decision(
            "MINE",
            (self.goal.x, self.goal.y),
            "explore observed site; future feasibility unknown",
            {
                "kind": "found",
                "target": [self.goal.x, self.goal.y],
                "base_id": home.id if home else None,
                "checkpoint": checkpoint,
            },
        )


class DiscoveryImperialWorld(empire.LocalImperialWorld):
    """Deliver one actor's factual physical outcome only to that actor."""

    def __init__(self, *args, strategy="imperial", policy=None, **kwargs):
        super().__init__(
            *args,
            strategy=strategy,
            policy=policy or DiscoveryImperialPolicy(strategy),
            **kwargs,
        )

    def _execute_intent(self, agent):
        intent = self._imperial_intents.get(agent.uid)
        kind = intent.get("kind") if isinstance(intent, dict) else None
        target = tuple(intent.get("target", ())) if kind == "found" else ()
        observed = self._sense(agent) if kind == "found" and len(target) == 2 else None
        policy = self._local_policies.get(agent.uid)
        bind = getattr(policy, "bind", None)
        if kind == "found" and callable(bind):
            # Reject a mismatched owner before the physical action or any
            # callback can mutate another actor's private state.
            bind(agent.uid)
        can_try = getattr(policy, "_can_try", None)
        if (
            observed is not None
            and callable(can_try)
            and math.hypot(agent.x - target[0], agent.y - target[1])
            <= empire.imperial.BASE_REACH
            and not can_try(observed, target)
        ):
            # Recheck the actual contact context; observing a change en route
            # is not proof that the earlier failed context has changed here.
            self._imperial_intents.pop(agent.uid, None)
            cancel = getattr(policy, "cancel_stale_intent", None)
            if callable(cancel):
                cancel(target)
            self.local_events.append(
                {
                    "tick": self.tick,
                    "kind": "retry_suppressed_same_context",
                    "uid": agent.uid,
                    "target": list(target),
                }
            )
            return
        before = agent.metal
        previous = self.local_events[-1] if self.local_events else None
        super()._execute_intent(agent)
        event = self.local_events[-1] if self.local_events else None
        if (
            kind != "found"
            or observed is None
            or event is None
            or event is previous
            or event.get("kind") not in ("found_succeeded", "found_rejected")
            or event.get("uid") != agent.uid
            or event.get("tick") != self.tick
            or tuple(event.get("target", ())) != target
        ):
            return
        observe = getattr(policy, "observe_founding", None)
        rejection = getattr(policy, "observe_rejection", None)
        if callable(bind):
            bind(agent.uid)
            if event.get("kind") == "found_succeeded" and callable(observe):
                observe(
                    FoundingObservation(
                        agent.uid, self.tick, target, before, agent.metal
                    )
                )
            elif event.get("kind") == "found_rejected" and callable(rejection):
                rejection(observed, target)
