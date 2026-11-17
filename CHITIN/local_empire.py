"""Opt-in imperial strategy with physically local information and handoffs.

This is a separate experiment; it does not modify the registered OODA pilot.
The engine enforces physical outcomes; trusted policies see immutable local
values, not the world. It is not a sandbox for arbitrary Python policies.
"""

from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass
import math

import battle_evolution as engine
import imperial
import local_world as local
import local_ooda_gui as live

GOAL_TTL = 600
CLAIM_TTL = 30
REJECTED_SITE_TTL = 60
RESERVE_ON_AGENT = 2.0
REPRODUCTION_RESERVE = 76.0


@dataclass(frozen=True)
class Goal:
    kind: str
    x: float
    y: float
    created: int
    deadline: int


@dataclass(frozen=True)
class SeenBase:
    id: int
    owner: int
    x: float
    y: float
    available: float | None


@dataclass(frozen=True)
class EmpireObservation(local.Observation):
    bases: tuple[SeenBase, ...]
    received_goal: Goal | None


class LocalImperialPolicy(local.LocalPolicy):
    """Choose a site from observations, then save, travel and found a base."""

    def __init__(self, strategy="imperial"):
        if strategy not in ("imperial", "optionality"):
            raise ValueError("unknown local imperial strategy")
        self.strategy = strategy
        self.goal = None
        self.rejected = {}

    def found_result(self, target, success, tick):
        """Receive the outcome of this actor's physically attempted action."""
        point = tuple(target)
        if self.goal and point == (self.goal.x, self.goal.y):
            self.goal = None
        if not success:
            self.rejected[point] = tick + REJECTED_SITE_TTL

    def _choose_site(self, obs):
        candidates = [
            n
            for n in obs.ore
            if n.amount > 0.05
            and (n.x, n.y) not in self.rejected
            and all(
                math.hypot(n.x - b.x, n.y - b.y) >= imperial.BASE_MIN_SPACING
                for b in obs.bases
            )
        ]
        if not candidates:
            return None
        if self.strategy == "optionality":
            # Count known nearby ore options, not imagined future resource value.
            def key(n):
                options = sum(
                    1
                    for other in obs.ore
                    if other != n
                    and imperial.BASE_MIN_SPACING
                    <= math.hypot(n.x - other.x, n.y - other.y)
                    <= imperial.BASE_LINK_DISTANCE
                    and all(
                        math.hypot(other.x - b.x, other.y - b.y)
                        >= imperial.BASE_MIN_SPACING
                        for b in obs.bases
                    )
                )
                return (-options, math.hypot(obs.x - n.x, obs.y - n.y), n.x, n.y)
        else:

            def key(n):
                return (math.hypot(obs.x - n.x, obs.y - n.y), n.x, n.y)

        return min(candidates, key=key)

    def select(self, obs, memory, rng, *, allow_reproduction=True):
        base_action = super().select(obs, memory, rng)
        if base_action.reason in ("visible hazard", "visible enemy"):
            return base_action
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
                (
                    engine.clamp(obs.x + dx / length * 10, 1, 99),
                    engine.clamp(obs.y + dy / length * 10, 1, 61),
                ),
                "immediate visible enemy",
            )
        self.rejected = {
            point: deadline
            for point, deadline in self.rejected.items()
            if obs.tick < deadline
        }
        # This fixed development threshold is an experimental safeguard, not
        # a claim that the threshold is optimal or will improve survival.
        if (
            allow_reproduction
            and "BUILD" in obs.legal_actions
            and obs.energy >= REPRODUCTION_RESERVE
        ):
            return local.Decision(
                "BUILD", (obs.x, obs.y), "local reproduction reserve threshold"
            )
        if self.goal and (
            obs.tick > self.goal.deadline
            or any(
                b.owner == obs.faction
                and math.hypot(b.x - self.goal.x, b.y - self.goal.y) < 1e-8
                for b in obs.bases
            )
        ):
            self.goal = None
        if (
            self.goal is None
            and obs.received_goal
            and obs.tick <= obs.received_goal.deadline
            and (obs.received_goal.x, obs.received_goal.y) not in self.rejected
            and not any(
                b.owner == obs.faction
                and math.hypot(b.x - obs.received_goal.x, b.y - obs.received_goal.y)
                < 1e-8
                for b in obs.bases
            )
        ):
            self.goal = obs.received_goal
        own = [b for b in obs.bases if b.owner == obs.faction]
        contact = [b for b in own if b.available is not None]
        home = min(
            contact,
            key=lambda b: (math.hypot(obs.x - b.x, obs.y - b.y), b.id),
            default=None,
        )
        # Do not re-deposit the funding of an active mission: doing so causes
        # a reserve-withdraw/deposit loop and the goal is never executed.
        if home and self.goal is None and obs.metal > imperial.CORE_METAL:
            intent = {
                "kind": "deposit",
                "base_id": home.id,
                "amount": obs.metal - RESERVE_ON_AGENT,
            }
            return local.Decision(
                "RETREAT", (obs.x, obs.y), "local reserve deposit", intent
            )
        if self.goal is None:
            site = self._choose_site(obs)
            if site is not None:
                self.goal = Goal("found", site.x, site.y, obs.tick, obs.tick + GOAL_TTL)
        if self.goal is None:
            return base_action
        checkpoint = asdict(self.goal) if home else None
        if (
            home
            and obs.metal < imperial.CORE_METAL
            and home.available >= imperial.CORE_METAL - obs.metal
        ):
            intent = {
                "kind": "reserve_withdraw",
                "base_id": home.id,
                "amount": imperial.CORE_METAL - obs.metal,
                "checkpoint": checkpoint,
            }
            return local.Decision(
                "RETREAT", (obs.x, obs.y), "claim local reserve", intent
            )
        if obs.metal < imperial.CORE_METAL:
            # Gather only from a visible or previously observed resource.
            gather = super().select(obs, memory, rng)
            if checkpoint:
                return local.Decision(
                    gather.action,
                    gather.target,
                    gather.reason,
                    {
                        "kind": "checkpoint",
                        "base_id": home.id,
                        "checkpoint": checkpoint,
                    },
                )
            return gather
        intent = {
            "kind": "found",
            "target": [self.goal.x, self.goal.y],
            "base_id": home.id if home else None,
            "checkpoint": checkpoint,
        }
        return local.Decision(
            "MINE",
            (self.goal.x, self.goal.y),
            "local imperial goal: establish base",
            intent,
        )


class LocalImperialWorld(local.LocalWorld):
    def __init__(self, *args, strategy="imperial", policy=None, **kwargs):
        self.base_goals = {}
        self.claim_owners = {}
        self._imperial_intents = {}
        self.local_events = deque(maxlen=256)
        super().__init__(
            *args,
            strategy=strategy,
            policy=policy or LocalImperialPolicy(strategy),
            **kwargs,
        )

    def _sense(self, agent):
        obs = super()._sense(agent)
        visible = tuple(
            sorted(
                (
                    SeenBase(
                        b.id,
                        b.owner,
                        b.x,
                        b.y,
                        b.available if self._near_base(agent, b) else None,
                    )
                    for b in self.bases
                    if math.hypot(agent.x - b.x, agent.y - b.y) <= local.SENSOR_RADIUS
                ),
                key=lambda b: b.id,
            )
        )
        return EmpireObservation(
            **vars(obs), bases=visible, received_goal=self.received_goal(agent)
        )

    def _base(self, base_id):
        return next((b for b in self.bases if b.id == base_id), None)

    def received_goal(self, actor):
        for base in sorted(self.bases, key=lambda b: b.id):
            if self._near_base(actor, base):
                goal = self.base_goals.get(base.id)
                if goal and goal.created <= self.tick <= goal.deadline:
                    return goal
        return None

    def write_goal(self, actor, base_id, goal):
        base = self._base(base_id)
        if (
            base is None
            or not self._near_base(actor, base)
            or not isinstance(goal, Goal)
            or goal.kind != "found"
            or not all(math.isfinite(v) for v in (goal.x, goal.y))
            or not (1 <= goal.x <= 99 and 1 <= goal.y <= 61)
            or not (goal.created <= self.tick <= goal.deadline)
            or goal.deadline - goal.created > GOAL_TTL
        ):
            return False
        self.base_goals[base.id] = goal
        self.local_events.append(
            {
                "tick": self.tick,
                "kind": "goal_recorded",
                "uid": actor.uid,
                "base": base.id,
            }
        )
        return True

    def contact_deposit(self, actor, base_id, amount):
        base = self._base(base_id)
        return (
            self.deposit_metal(actor, base, amount)
            if base and self._near_base(actor, base)
            else 0.0
        )

    def contact_claim(self, actor, base_id, claim_id, amount):
        base = self._base(base_id)
        if base is None or not self._near_base(actor, base):
            return False
        if not self.claim_metal(base, claim_id, amount):
            return False
        self.claim_owners[(base.id, claim_id)] = (actor.uid, self.tick + CLAIM_TTL)
        return True

    def contact_withdraw(self, actor, base_id, amount, claim_id=None):
        base = self._base(base_id)
        if base is None or not self._near_base(actor, base):
            return 0.0
        if claim_id is not None:
            owner = self.claim_owners.get((base.id, claim_id))
            if owner is None or owner[0] != actor.uid or self.tick >= owner[1]:
                return 0.0
        moved = self.withdraw_metal(actor, base, amount, claim_id)
        if claim_id is not None and claim_id not in base.claims:
            self.claim_owners.pop((base.id, claim_id), None)
        return moved

    def _choose(self, agent, obs):
        super()._choose(agent, obs)
        forecast = agent.forecast.get("local")
        self._imperial_intents[agent.uid] = (
            forecast if isinstance(forecast, dict) else None
        )

    def _execute_intent(self, agent):
        intent = self._imperial_intents.get(agent.uid)
        if not intent or not self._living(agent):
            return
        base_id = intent.get("base_id")
        checkpoint = intent.get("checkpoint")
        if checkpoint:
            goal = Goal(**checkpoint)
            if self.write_goal(agent, base_id, goal):
                intent["checkpoint"] = None
        kind = intent.get("kind")
        if kind == "deposit":
            self.contact_deposit(agent, base_id, intent["amount"])
            self._imperial_intents.pop(agent.uid, None)
        elif kind == "reserve_withdraw":
            claim = f"local-{agent.uid}-{self.tick}"
            if self.contact_claim(agent, base_id, claim, intent["amount"]):
                self.contact_withdraw(agent, base_id, intent["amount"], claim)
            self._imperial_intents.pop(agent.uid, None)
        elif kind == "found":
            target = intent.get("target", ())
            if (
                len(target) != 2
                or math.hypot(agent.x - target[0], agent.y - target[1])
                > imperial.BASE_REACH
            ):
                return
            # World objects are resolved only at the moment of physical contact.
            candidates = [
                n
                for n in self.nodes
                if n.amount > 0.05
                and math.hypot(n.x - target[0], n.y - target[1]) <= imperial.BASE_REACH
                and math.hypot(n.x - agent.x, n.y - agent.y) <= imperial.BASE_REACH
            ]
            node = min(
                candidates,
                key=lambda n: (math.hypot(n.x - target[0], n.y - target[1]), n.x, n.y),
                default=None,
            )
            base = self.found_base(agent, node) if node is not None else None
            self.local_events.append(
                {
                    "tick": self.tick,
                    "kind": "found_succeeded" if base else "found_rejected",
                    "uid": agent.uid,
                    "target": list(target),
                }
            )
            actor_policy = self._local_policies.get(agent.uid)
            result_handler = getattr(actor_policy, "found_result", None)
            if callable(result_handler):
                result_handler(target, base is not None, self.tick)
            self._imperial_intents.pop(agent.uid, None)
        elif kind == "checkpoint":
            self._imperial_intents.pop(agent.uid, None)

    def _build(self, agent):
        super()._build(agent)
        self._execute_intent(agent)

    def _die(self, agent):
        for (base_id, claim_id), (uid, _) in list(self.claim_owners.items()):
            if uid == agent.uid:
                base = self._base(base_id)
                if base is not None:
                    self.release_claim(base, claim_id)
                self.claim_owners.pop((base_id, claim_id), None)
        self._imperial_intents.pop(agent.uid, None)
        super()._die(agent)

    def step(self):
        for (base_id, claim_id), (uid, deadline) in list(self.claim_owners.items()):
            if self.tick >= deadline or self._base(base_id) is None:
                base = self._base(base_id)
                if base is not None:
                    self.release_claim(base, claim_id)
                self.claim_owners.pop((base_id, claim_id), None)
        super().step()
        live_bases = {base.id for base in self.bases}
        self.base_goals = {
            bid: goal
            for bid, goal in self.base_goals.items()
            if bid in live_bases and self.tick <= goal.deadline
        }

    def advance_episode(self):
        if self._in_native_step:
            return
        self.base_goals.clear()
        self.claim_owners.clear()
        self._imperial_intents.clear()
        super().advance_episode()


class CombinedPolicy:
    """Private per-actor composition; never receives world or journal objects."""

    predictor_on = True
    selector_on = True

    def __init__(self, ooda_faction=1, instinct_faction=0, strategy="mixed"):
        if ooda_faction not in range(6) or instinct_faction not in range(6):
            raise ValueError("invalid faction")
        if ooda_faction == instinct_faction or strategy not in (
            "imperial",
            "optionality",
            "mixed",
        ):
            raise ValueError("choose distinct factions and a valid strategy")
        self.ooda_faction = ooda_faction
        self.instinct_faction = instinct_faction
        self.strategy = strategy
        self.empire = None
        self.uses_empire = None
        self.reflex = local.LocalPolicy()
        self.ooda = live.lab.FactorialPolicy(
            ooda_faction, True, True, opponent="reflex"
        )

    def found_result(self, target, success, tick):
        if self.empire:
            self.empire.found_result(target, success, tick)

    def select(self, obs, memory, rng):
        if obs.faction == self.instinct_faction:
            self.uses_empire = False
            return self.reflex.select(obs, memory, rng)
        self.uses_empire = True
        if self.empire is None:
            selected = (
                ("optionality" if obs.faction >= 4 else "imperial")
                if self.strategy == "mixed"
                else self.strategy
            )
            self.empire = LocalImperialPolicy(selected)
        proposed = self.empire.select(obs, memory, rng)
        if obs.faction != self.ooda_faction:
            return proposed
        imperial_action, imperial_target = proposed.action, tuple(proposed.target)
        predictive = self.ooda.select(obs, memory, rng)
        telemetry = predictive.forecast if isinstance(predictive.forecast, dict) else {}
        if telemetry.get("lab_gate") != "opportunity" or proposed.reason in (
            "visible hazard",
            "visible enemy",
            "immediate visible enemy",
            "local reserve deposit",
            "claim local reserve",
        ):
            return proposed
        telemetry = dict(
            telemetry,
            imperial_proposed_action=imperial_action,
            imperial_proposed_target=list(imperial_target),
        )
        if predictive.action == "BUILD":
            return local.Decision(
                predictive.action, predictive.target, predictive.reason, telemetry
            )
        if proposed.action == "BUILD":
            proposed = self.empire.select(obs, memory, rng, allow_reproduction=False)
            if proposed.action == "BUILD":
                return local.Decision(
                    predictive.action, predictive.target, predictive.reason, telemetry
                )
        if proposed.action != "MINE":
            return proposed
        # Forecast and chosen action agree; the locally chosen imperial target
        # and any physical intent remain separate, observable facts.
        details = dict(telemetry)
        if isinstance(proposed.forecast, dict):
            details.update(proposed.forecast)
        return local.Decision(
            "MINE", proposed.target, "OODA + " + proposed.reason, details
        )


class ImperialJournal(live.LiveJournal):
    """Measure changes against reserve control and the actual imperial proposal."""

    def __init__(self):
        super().__init__()
        self.imperial_changed_action = 0
        self.imperial_changed_target = 0
        self.imperial_changed_with_effect = 0

    def execution(self, uid, tick, **execution):
        rows = [
            r
            for r in self.pending
            if r["uid"] == uid and r["tick"] == tick and r["execution"] is None
        ]
        super().execution(uid, tick, **execution)
        effect = (
            execution.get("moved", 0) > 0
            or execution.get("mined", 0) > 0
            or execution.get("successful", False)
        )
        self.imperial_changed_with_effect += sum(
            bool(r.get("changed_from_imperial")) and effect for r in rows
        )

    def snapshot(self):
        result = super().snapshot()
        result.update(
            imperial_changed_action=self.imperial_changed_action,
            imperial_changed_target=self.imperial_changed_target,
            imperial_changed_with_observed_effect=self.imperial_changed_with_effect,
        )
        return result


class IntegratedWorld(live.lab.MeasuredWorld, LocalImperialWorld):
    """Same physical engine with measured OODA and local imperial intents."""

    def _choose(self, agent, observation):
        super()._choose(agent, observation)
        metadata = agent.forecast.get("local")
        if not isinstance(metadata, dict) or metadata.get("lab_gate") != "opportunity":
            return
        if not isinstance(self.journal, ImperialJournal):
            raise TypeError("integrated world requires ImperialJournal")
        row = next(
            (
                r
                for r in reversed(self.journal.pending)
                if r["uid"] == agent.uid and r["tick"] == self.tick
            ),
            None,
        )
        if row is None:
            raise AssertionError("missing integrated decision record")
        action = metadata["imperial_proposed_action"]
        target = metadata["imperial_proposed_target"]
        changed_action = agent.action != action
        changed_target = list(agent.target) != list(target)
        row.update(
            imperial_proposed_action=action,
            imperial_proposed_target=list(target),
            changed_imperial_action=changed_action,
            changed_imperial_target=changed_target,
            changed_from_imperial=changed_action or changed_target,
        )
        self.journal.imperial_changed_action += changed_action
        self.journal.imperial_changed_target += changed_target


class EmpireView(local.LocalView):
    def _decision_card(self, agent, world, width, height):
        ink = self.ink
        cw = 228 if width < 1000 or height < 650 else 262
        x, y = width - cw - 29, 128
        color = engine.FACTION_COLORS[agent.faction]
        policy = world._local_policies.get(agent.uid)
        imperial_policy = getattr(policy, "empire", None) or policy
        goal = getattr(imperial_policy, "goal", None)
        strategy = getattr(policy, "card_label", None) or (
            "INSTINCT"
            if getattr(policy, "uses_empire", True) is False
            else getattr(imperial_policy, "strategy", world.strategy).upper()
        )
        ink.rect(x, y, cw, 175, fill="#08111b", outline="#284253")
        ink.rect(x, y, 3, 175, fill=color, outline="")
        ink.text(x + 14, y + 12, "LOCAL GOALS / BASE HANDOFF", 9, "#7196ad")
        ink.text(x + 14, y + 33, f"#{agent.uid} / {strategy}", 13, color, bold=True)
        ink.text(
            x + 14, y + 56, f"{agent.trophic.upper()} · {agent.action}", 10, "#a6c4cc"
        )
        ink.text(
            x + 14,
            y + 76,
            f"ENERGY {agent.energy:.0f} · METAL {agent.metal:.1f}",
            10,
            engine.VTEXT,
        )
        goal_text = f"{goal.kind} ({goal.x:.0f}, {goal.y:.0f})" if goal else "none"
        ink.text(
            x + 14, y + 96, f"PERSONAL GOAL: {goal_text}", 9, "#a6b7bf", width=cw - 28
        )
        ink.text(
            x + 14,
            y + 117,
            "BASE HANDOFF ONLY · EXPERIMENTAL",
            9,
            "#7d869b",
            width=cw - 28,
        )
        ink.text(
            x + 14,
            y + 141,
            str(agent.trace.get("reason", "Observing the next decision"))[:80],
            9,
            engine.VMUTED,
            width=cw - 28,
        )


class EmpireApp(engine.BattleApp):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.view = EmpireView(self.ink)
        self.root.title("CHITIN — LOCAL IMPERIAL EXPERIMENT | OODA NOT INTEGRATED")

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
                self.world = LocalImperialWorld(
                    seed=(old.seed + 1) % (2**32),
                    max_agents=old.max_agents,
                    episode_ticks=old.episode_ticks,
                    auto=False,
                    learning=False,
                    strategy=old.strategy,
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


class IntegratedApp(live.OodaApp):
    def __init__(self, *args, instinct_faction=0, strategy="mixed", **kwargs):
        self.instinct_faction = instinct_faction
        self.empire_strategy = strategy
        super().__init__(*args, **kwargs)
        journal = ImperialJournal()
        journal.context = dict(self.journal.context)
        self.journal = journal
        self.world.journal = journal
        self.view = EmpireView(self.ink)
        self.root.title("CHITIN — LOCAL OODA + IMPERIAL + INSTINCT | EXPERIMENTAL")

    def _new_world(self, seed, max_agents, episode_ticks):
        policy = CombinedPolicy(
            self.focal_faction, self.instinct_faction, self.empire_strategy
        )
        world = IntegratedWorld(
            seed=seed,
            max_agents=max_agents,
            episode_ticks=episode_ticks,
            auto=False,
            learning=False,
            strategy="imperial",
            policy=policy,
            journal=self.journal,
        )
        self._world_run += 1
        self._set_context(world)
        return world

    def draw(self):
        super().draw()
        if self.closed:
            return
        j = self.journal
        alive = j.outcomes.get("observed", 0)
        dead = j.outcomes.get("death", 0)
        censored = sum(
            count
            for name, count in j.outcomes.items()
            if name not in ("observed", "death")
        )
        self.metrics_label.configure(
            text=(
                f"EXPERIMENT · OODA {self.focal_faction} · INSTINCT {self.instinct_faction} · STRATEGY {self.empire_strategy.upper()} · BASE HANDOFF ONLY\n"
                f"EVALUATIONS {j.evaluations} · VS RESERVE-76 {j.changed} · IMPERIAL ACTION {j.imperial_changed_action} / TARGET {j.imperial_changed_target} · EFFECTS {j.imperial_changed_with_effect}\n"
                f"BIRTHS {j.births} / BLOCKED {j.blocked_births} · 5-TICK OUTCOMES ALIVE {alive} / DEATH {dead} / CENSORED {censored}"
            )
        )

    def export_json(self):
        import json
        import time
        from tkinter import filedialog

        self._activity_revision += 1
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Export local imperial experiment",
            defaultextension=".json",
            initialfile=f"chitin-local-imperial-{self.world.seed}-{self.world.tick}.json",
            filetypes=[("Experiment JSON", "*.json")],
        )
        if path:
            try:
                exported_world = live.export_world_snapshot(self.world.snapshot())
                exported_world["imperial"].update(
                    strategy="local_" + self.empire_strategy,
                    local_imperial_enabled=True,
                    legacy_missions_enabled=False,
                    communication_enabled="visited_base_handoff_only",
                )
                payload = {
                    "format": "chitin.integrated-local-session.v1",
                    "scope": "experimental; no demonstrated strategic advantage; goals transferred via visited base only",
                    "strategy": self.empire_strategy,
                    "instinct_faction": self.instinct_faction,
                    "ooda_faction": self.focal_faction,
                    "world": exported_world,
                    "base_goals": {
                        str(k): asdict(v) for k, v in self.world.base_goals.items()
                    },
                    "local_events": list(self.world.local_events),
                    "ooda_session": self.journal.snapshot(),
                }
                with open(path, "w", encoding="utf8") as output:
                    json.dump(
                        payload, output, ensure_ascii=False, allow_nan=False, indent=2
                    )
                self._notice = "Experiment exported"
            except (OSError, ValueError, TypeError) as error:
                self._notice = f"Export failed: {error}"
            self._notice_until = time.perf_counter() + 6
        self._last = time.perf_counter()
        self.credit = 0.0
        self._activity_revision += 1


def main(argv=None):
    import argparse
    from functools import partial

    parser = argparse.ArgumentParser(description="CHITIN local imperial experiment")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--mode", choices=("integrated", "imperial"), default="integrated"
    )
    parser.add_argument(
        "--strategy", choices=("imperial", "optionality", "mixed"), default="mixed"
    )
    parser.add_argument("--ooda-faction", type=int, choices=range(6), default=1)
    parser.add_argument("--instinct-faction", type=int, choices=range(6), default=0)
    parser.add_argument(
        "--steps",
        type=int,
        default=0,
        help="headless ticks; 0 opens the native display",
    )
    args = parser.parse_args(argv)
    if args.mode == "integrated" and args.ooda_faction == args.instinct_faction:
        parser.error("OODA and instinct factions must be distinct")
    if args.mode == "imperial" and args.strategy == "mixed":
        parser.error("imperial-only mode requires imperial or optionality")
    if args.steps:
        if args.mode == "integrated":
            journal = ImperialJournal()
            policy = CombinedPolicy(
                args.ooda_faction, args.instinct_faction, args.strategy
            )
            world = IntegratedWorld(
                seed=args.seed,
                auto=False,
                learning=False,
                policy=policy,
                journal=journal,
            )
        else:
            world = LocalImperialWorld(
                seed=args.seed, strategy=args.strategy, auto=False, learning=False
            )
        for _ in range(args.steps):
            world.step()
            if world._imperial_done:
                break
        print(
            "tick",
            world.tick,
            "bases",
            world.stats["imperial_bases_founded"],
            "births",
            world.stats["births"],
            "winner",
            world.terminal_winner,
        )
        if args.mode == "integrated":
            print(
                "ooda_evaluations",
                journal.evaluations,
                "changed_vs_reserve_76",
                journal.changed,
                "changed_imperial_action",
                journal.imperial_changed_action,
                "changed_imperial_target",
                journal.imperial_changed_target,
                "imperial_changes_with_observed_effect",
                journal.imperial_changed_with_effect,
            )
        return 0
    if args.mode == "integrated":
        app = IntegratedApp(
            seed=args.seed,
            max_agents=60,
            focal_faction=args.ooda_faction,
            instinct_faction=args.instinct_faction,
            strategy=args.strategy,
        )
    else:
        engine.BattleWorld = partial(
            LocalImperialWorld, auto=False, learning=False, strategy=args.strategy
        )
        app = EmpireApp(seed=args.seed, max_agents=60)
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
