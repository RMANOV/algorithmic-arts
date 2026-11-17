"""Experimental local empire with per-actor learned BUILD consequences.

The learner sees its own physically observed feedback and, after actual
parent-child contact, explicitly labelled observations from its parent. The
imperial controller still uses engineered physical constants; this is not a
claim of fully self-discovered knowledge or strategic advantage.
"""

from __future__ import annotations

import argparse
from collections import Counter, deque
import copy
from dataclasses import asdict
import json
import math
import os
import random
import sys
import time

import battle_evolution as engine
import epoch_log
import hunter_policy
import local_empire as empire
import local_ooda_gui as live
import local_world as local
import self_learned as learned

MAX_RECORDS = 256
HORIZON = 5


def parse_hunter_factions(text):
    """``""`` selects no faction, ``"all"`` every one, ``"0,3"`` those two."""
    text = (text or "").strip().lower()
    if not text:
        return ()
    if text == "all":
        return tuple(range(6))
    factions = tuple(sorted({int(part) for part in text.split(",")}))
    if not all(faction in range(6) for faction in factions):
        raise ValueError("hunter factions must be in 0..5")
    return factions


class LearnedCombinedPolicy:
    """A personal imperial strategy and a personal observed-feedback model."""

    def __init__(
        self, focal_faction=1, instinct_faction=0, strategy="mixed", hunter_factions=()
    ):
        self.hunter_factions = frozenset(hunter_factions)
        if not self.hunter_factions <= set(range(6)):
            raise ValueError("hunter factions must be in 0..5")
        if focal_faction not in range(6) or instinct_faction not in range(6):
            raise ValueError("factions must be in 0..5")
        if focal_faction == instinct_faction or strategy not in (
            "imperial",
            "optionality",
            "mixed",
        ):
            raise ValueError("choose distinct factions and a valid strategy")
        self.focal_faction, self.instinct_faction, self.strategy = (
            focal_faction,
            instinct_faction,
            strategy,
        )
        self.empire = None
        self.uses_empire = None
        self.reflex = local.LocalPolicy()
        self.learner = learned.LearnedPolicy()
        # Opt-in: hunters of the chosen factions follow the C1 hunting rule
        # instead of their faction's controller. Off unless factions are named.
        self.hunter = hunter_policy.HunterPolicy() if self.hunter_factions else None
        self.card_label = None

    def found_result(self, target, success, tick):
        if self.empire is not None:
            self.empire.found_result(target, success, tick)

    def observe(self, feedback):
        return self.learner.observe(feedback)

    def select(self, obs, memory, rng):
        if obs.trophic == "hunter" and obs.faction in self.hunter_factions:
            self.uses_empire = False
            self.card_label = "C1 HUNTER"
            return self.hunter.select(obs, memory, rng)
        if obs.faction == self.instinct_faction:
            self.uses_empire = False
            return self.reflex.select(obs, memory, rng)
        self.uses_empire = True
        if self.empire is None:
            strategy = (
                ("optionality" if obs.faction >= 4 else "imperial")
                if self.strategy == "mixed"
                else self.strategy
            )
            self.empire = empire.LocalImperialPolicy(strategy)
        proposed = self.empire.select(obs, memory, rng)
        if obs.faction != self.focal_faction:
            return proposed
        # A cold or observationally passive model must not perturb the actor's
        # future random stream. Its alternate target uses a copied RNG state.
        predictor_rng = random.Random()
        predictor_rng.setstate(rng.getstate())
        alternative = self.learner.select(obs, memory, predictor_rng)
        info = dict(alternative.forecast or {})
        info.update(
            imperial_action=proposed.action,
            imperial_target=proposed.target,
            imperial_reason=proposed.reason,
        )
        emergency = ("visible hazard", "visible enemy", "immediate visible enemy")
        protected = emergency + ("local reserve deposit", "claim local reserve")
        chosen = proposed
        replanned = None
        applied = bool(info.get("model_applied")) and proposed.reason not in protected
        if alternative.reason in emergency:
            chosen = alternative
            applied = False
        elif applied:
            if alternative.action == "BUILD":
                chosen = alternative
            elif proposed.action == "BUILD":
                # Re-propose a real local imperial plan with reproduction off.
                replanned = self.empire.select(
                    obs, memory, rng, allow_reproduction=False
                )
                chosen = (
                    replanned if replanned.action == alternative.action else alternative
                )
        info["integration_applied"] = applied
        info["changed_imperial_action"] = chosen.action != proposed.action
        info["changed_imperial_target"] = chosen.target != proposed.target
        # Physical intents belong only to the selected imperial decision. Never
        # keep a proposal's stale intent when the learned controller overrides it.
        selected_intent = (
            dict(chosen.forecast)
            if (chosen is proposed or chosen is replanned)
            and isinstance(chosen.forecast, dict)
            else {}
        )
        selected_intent["learned"] = info
        return local.Decision(
            chosen.action, chosen.target, chosen.reason, selected_intent
        )


class LearnedSession:
    """Bounded observations plus cumulative counts; not available to policy."""

    def __init__(self):
        self.context = {}
        self.records = deque(maxlen=MAX_RECORDS)
        self.pending = []
        self.outcomes = Counter()
        self.counts = Counter()
        self.feedback = deque(maxlen=MAX_RECORDS)
        self.feedback_total = 0
        self.contacts = deque(maxlen=MAX_RECORDS)

    def start(self, uid, tick, serial, action, target, energy, details):
        row = dict(
            self.context,
            actor_uid=uid,
            tick=tick,
            serial=serial,
            action=action,
            target=list(target),
            energy=energy,
            deadline=tick + HORIZON,
            details=dict(details),
            execution=None,
        )
        self.pending.append(row)
        self.counts["evaluations"] += 1
        status = details.get("model_status", "unknown")
        self.counts["status_" + str(status)] += 1
        self.counts["model_applied"] += bool(details.get("integration_applied"))
        self.counts["changed_action"] += bool(
            details.get("integration_applied")
            and details.get("changed_imperial_action")
        )
        self.counts["changed_target"] += bool(
            details.get("integration_applied")
            and details.get("changed_imperial_target")
        )
        return row

    def effect(self, uid, serial, kind):
        for row in self.pending:
            if row["actor_uid"] == uid and row["serial"] == serial:
                if row["execution"] is None:
                    row["execution"] = []
                if kind not in row["execution"]:
                    row["execution"].append(kind)
                if (
                    row["details"].get("integration_applied")
                    and (
                        row["details"].get("changed_imperial_action")
                        or row["details"].get("changed_imperial_target")
                    )
                ) and not row.get("effect_counted"):
                    row["effect_counted"] = True
                    self.counts["changed_with_effect"] += 1

    def attempt(self, uid, serial, kind):
        for row in self.pending:
            if row["actor_uid"] == uid and row["serial"] == serial:
                row.setdefault("physical_attempts", [])
                if kind not in row["physical_attempts"]:
                    row["physical_attempts"].append(kind)
                if (
                    row["details"].get("integration_applied")
                    and (
                        row["details"].get("changed_imperial_action")
                        or row["details"].get("changed_imperial_target")
                    )
                    and not row.get("attempt_counted")
                ):
                    row["attempt_counted"] = True
                    self.counts["changed_with_attempt"] += 1

    def record_feedback(self, feedback, accepted):
        self.feedback_total += 1
        self.counts[
            "successful_births" if feedback.success else "blocked_birth_attempts"
        ] += 1
        self.counts["accepted_own_samples"] += bool(accepted)
        self.feedback.append(
            dict(self.context, **asdict(feedback), accepted=bool(accepted))
        )

    def record_contact(self, delivery):
        self.counts["contact_deliveries"] += 1
        self.contacts.append(
            dict(
                self.context,
                recipient_uid=delivery.recipient_uid,
                sender_uid=delivery.sender_uid,
                tick=delivery.delivered_tick,
                distance=delivery.distance,
                source_private_serial=delivery.feedback.decision_id,
                source_observation_tick=delivery.feedback.tick,
                provenance="contact",
            )
        )

    def _close(self, predicate, outcome):
        remaining = []
        for row in self.pending:
            if predicate(row):
                row.update(outcome(row))
                self.outcomes[row["outcome"]] += 1
                self.records.append(row)
            else:
                remaining.append(row)
        self.pending = remaining

    def death(self, uid, tick):
        self._close(
            lambda row: row["actor_uid"] == uid and row["deadline"] < tick,
            lambda row: {"outcome": "missed_censored", "end_tick": tick},
        )
        self._close(
            lambda row: row["actor_uid"] == uid,
            lambda row: {"outcome": "death", "end_tick": tick},
        )

    def finish_tick(self, tick, alive):
        self._close(
            lambda row: row["deadline"] < tick,
            lambda row: {"outcome": "missed_censored", "end_tick": tick},
        )

        def outcome(row):
            actor = alive.get(row["actor_uid"])
            if actor is None:
                return {"outcome": "missing_censored", "end_tick": tick}
            return {
                "outcome": "observed_alive",
                "end_tick": tick,
                "energy_after": actor.energy,
            }

        self._close(lambda row: row["deadline"] == tick, outcome)

    def cutoff(self, tick, reason="cutoff_censored"):
        self._close(lambda row: True, lambda row: {"outcome": reason, "end_tick": tick})

    def snapshot(self):
        completed = sum(self.outcomes.values())
        return {
            "scope": "experimental session; local personal BUILD model; imperial physics constants are engineered",
            "horizon_ticks": HORIZON,
            "counts": dict(self.counts),
            "outcomes": dict(self.outcomes),
            "completed": completed,
            "pending_count": len(self.pending),
            "pending": list(self.pending),
            "records": list(self.records),
            "records_capacity": MAX_RECORDS,
            "records_dropped": completed - len(self.records),
            "feedback_total": self.feedback_total,
            "feedback": list(self.feedback),
            "feedback_dropped": self.feedback_total - len(self.feedback),
            "contacts": list(self.contacts),
            "contacts_dropped": self.counts["contact_deliveries"] - len(self.contacts),
        }


class LearnedImperialWorld(empire.LocalImperialWorld):
    """Physical engine sends only the actor's own BUILD feedback to its model."""

    def __init__(self, *args, session=None, policy=None, **kwargs):
        self.session = session if session is not None else LearnedSession()
        self._actor_serials = {}
        self._contracts = {}
        super().__init__(*args, policy=policy or LearnedCombinedPolicy(), **kwargs)

    def _choose(self, actor, observation):
        super()._choose(actor, observation)
        serial = self._actor_serials.get(actor.uid, 0) + 1
        self._actor_serials[actor.uid] = serial
        data = actor.forecast.get("local")
        details = data.get("learned") if isinstance(data, dict) else None
        if isinstance(details, dict):
            self._contracts[actor.uid] = (actor.decision_id, actor.action, serial)
            self.session.start(
                actor.uid,
                self.tick,
                serial,
                actor.action,
                actor.target,
                actor.energy,
                details,
            )
        else:
            self._contracts.pop(actor.uid, None)

    def _mark(self, actor, kind):
        contract = self._contracts.get(actor.uid)
        if contract and contract[0] == actor.decision_id:
            self.session.effect(actor.uid, contract[2], kind)

    def _mark_attempt(self, actor, kind):
        contract = self._contracts.get(actor.uid)
        if contract and contract[0] == actor.decision_id:
            self.session.attempt(actor.uid, contract[2], kind)

    def _move(self, actor):
        position = (actor.x, actor.y)
        super()._move(actor)
        if (actor.x, actor.y) != position:
            self._mark(actor, "move")

    def _mine(self, actor):
        metal = actor.metal
        if actor.action == "MINE":
            self._mark_attempt(actor, "mine")
        super()._mine(actor)
        if actor.metal > metal:
            self._mark(actor, "mine")

    def _build(self, actor):
        contract = self._contracts.get(actor.uid)
        chosen = bool(
            contract
            and contract[:2] == (actor.decision_id, "BUILD")
            and actor.action == "BUILD"
            and self._living(actor)
        )
        before, births = actor.energy, actor.births
        if chosen:
            self._mark_attempt(actor, "build")
        super()._build(actor)
        if not chosen:
            return
        feedback = learned.BuildFeedback(
            actor.uid,
            self.tick,
            contract[2],
            "BUILD",
            actor.births > births,
            before,
            actor.energy,
        )
        policy = self._local_policies.get(actor.uid)
        accepted = bool(
            isinstance(policy, LearnedCombinedPolicy) and policy.observe(feedback)
        )
        self.session.record_feedback(feedback, accepted)
        if feedback.success:
            self._mark(actor, "birth")
            # The only initial transfer is the parent's actual observation,
            # delivered at this successful birth while parent and child touch.
            child = self._alive.get(actor.pending_birth)
            if accepted and child is not None and child.parent == actor.uid:
                distance = math.hypot(child.x - actor.x, child.y - actor.y)
                if distance <= learned.CONTACT_RADIUS:
                    child_policy = copy.deepcopy(self.policy)
                    if isinstance(child_policy, LearnedCombinedPolicy):
                        child_policy.learner.bind(child.uid)
                        delivery = learned.ContactDelivery(
                            child.uid, actor.uid, self.tick, distance, feedback
                        )
                        if child_policy.learner.receive_contact(delivery):
                            self._local_policies[child.uid] = child_policy
                            self.session.record_contact(delivery)

    def _die(self, actor):
        if self._alive.get(actor.uid) is actor:
            self.session.death(actor.uid, self.tick)
        self._actor_serials.pop(actor.uid, None)
        self._contracts.pop(actor.uid, None)
        super()._die(actor)

    def step(self):
        super().step()
        self.session.finish_tick(self.tick, self._alive)
        if self._imperial_done:
            self.session.cutoff(
                self.tick,
                "winner_censored"
                if self.terminal_winner is not None
                else "extinction_censored",
            )

    def advance_episode(self):
        if self._in_native_step:
            return
        self.session.cutoff(self.tick, "epoch_censored")
        self._actor_serials.clear()
        self._contracts.clear()
        super().advance_episode()


class LearnedEmpireApp(live.OodaApp):
    def __init__(
        self,
        *args,
        focal_faction=1,
        instinct_faction=0,
        strategy="mixed",
        hunter_factions=(),
        **kwargs,
    ):
        self.session = LearnedSession()
        self.instinct_faction, self.empire_strategy = instinct_faction, strategy
        self.hunter_factions = tuple(sorted(hunter_factions))
        self._c1_note = ""
        if self.hunter_factions:
            named = (
                "ALL"
                if len(self.hunter_factions) == 6
                else ",".join(map(str, self.hunter_factions))
            )
            self._c1_note = f" · C1 HUNTERS {named}"
        super().__init__(*args, focal_faction=focal_faction, **kwargs)
        self.journal = self.session
        self.view = empire.EmpireView(self.ink)
        self.root.title("CHITIN — LEARNED OODA + LOCAL EMPIRE | EXPERIMENTAL")
        # Let the actual clock/date/metrics requests determine the bar height;
        # font metrics vary across Tk versions and platforms.
        self.clock_frame.pack_propagate(True)

    def _set_context(self, world):
        self.session.context = {
            "world_run": self._world_run,
            "world_seed": world.seed,
            "world_episode": world.episode,
        }

    def _epoch_counters(self):
        return {
            "counts": dict(self.session.counts),
            "outcomes": dict(self.session.outcomes),
        }

    def _new_world(self, seed, max_agents, episode_ticks):
        policy = LearnedCombinedPolicy(
            self.focal_faction,
            self.instinct_faction,
            self.empire_strategy,
            self.hunter_factions,
        )
        world = LearnedImperialWorld(
            seed=seed,
            max_agents=max_agents,
            episode_ticks=episode_ticks,
            auto=False,
            learning=False,
            policy=policy,
            session=self.session,
        )
        self._world_run += 1
        self._set_context(world)
        return world

    def draw(self):
        engine.BattleApp.draw(self)
        if self.closed:
            return
        counts, outcomes = self.session.counts, self.session.outcomes
        censored = sum(
            v for k, v in outcomes.items() if k not in ("observed_alive", "death")
        )
        # A stopped epoch log stays on screen, on a line of its own, until the
        # window closes: the notice alone is gone after fifteen seconds.
        stopped = (
            f"\nEPOCH LOG STOPPED · {self.epoch_log_error[:90]}"
            if self.epoch_log_error
            else ""
        )
        self.metrics_label.configure(
            text=(
                f"EXPERIMENT · LEARNED OODA {self.focal_faction} · INSTINCT {self.instinct_faction} · ENGINEERED EMPIRE / LEGAL ACTIONS{self._c1_note}\n"
                f"EVALUATIONS {counts['evaluations']} · UNKNOWN {counts['status_unknown']} · SINGLE {counts['status_single_sample']} · READY {counts['status_observed']} · APPLIED {counts['model_applied']}\n"
                f"CHANGED ACTION {counts['changed_action']} / TARGET {counts['changed_target']} · ATTEMPTS {counts['changed_with_attempt']} / EFFECTS {counts['changed_with_effect']}\n"
                f"OWN SAMPLES {counts['accepted_own_samples']} · CONTACT DELIVERIES {counts['contact_deliveries']} · 5-TICK ALIVE {outcomes['observed_alive']} / DEATH {outcomes['death']} / CENSORED {censored}"
                f" · PENDING {len(self.session.pending)}{stopped}"
            )
        )

    def export_json(self):
        from tkinter import filedialog

        self._activity_revision += 1
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Export learned empire experiment",
            defaultextension=".json",
            initialfile=f"chitin-learned-{self.world.seed}-{self.world.tick}.json",
            filetypes=[("Experiment JSON", "*.json")],
        )
        if path:
            try:
                snapshot = live.export_world_snapshot(self.world.snapshot())
                snapshot["imperial"].update(
                    strategy="local_" + self.empire_strategy,
                    local_imperial_enabled=True,
                    legacy_missions_enabled=False,
                    communication_enabled="visited_base_handoff_only",
                )
                payload = {
                    "format": "chitin.learned-local-empire.v1",
                    "scope": "experimental; personal BUILD model from actual feedback; imperial constants and legal-action affordances are engineered",
                    "world": snapshot,
                    "base_goals": {
                        str(k): asdict(v) for k, v in self.world.base_goals.items()
                    },
                    "local_events": list(self.world.local_events),
                    "learned_session": self.session.snapshot(),
                }
                if self.hunter_factions:
                    payload["c1_hunter_factions"] = list(self.hunter_factions)
                with open(path, "w", encoding="utf-8") as output:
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
    parser = argparse.ArgumentParser(
        description="Experimental learned local CHITIN empire"
    )
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--strategy", choices=("imperial", "optionality", "mixed"), default="mixed"
    )
    parser.add_argument("--faction", type=int, choices=range(6), default=1)
    parser.add_argument("--instinct-faction", type=int, choices=range(6), default=0)
    parser.add_argument("--steps", type=int, default=0)
    parser.add_argument(
        "--epoch-log-dir",
        default=None,
        help="append one JSON line per finished epoch to a file in this "
        "directory (default: no file is written)",
    )
    parser.add_argument(
        "--c1-hunters",
        default="",
        metavar="FACTIONS",
        help='hunters of these factions use the C1 hunting rule: "all" or a '
        "comma list such as 0,3 (default: none)",
    )
    args = parser.parse_args(argv)
    if args.faction == args.instinct_faction or args.steps < 0:
        parser.error("factions must differ and steps must be nonnegative")
    try:
        hunters = parse_hunter_factions(args.c1_hunters)
    except ValueError:
        parser.error('--c1-hunters takes "all" or a comma list of factions 0..5')
    log = None
    if args.epoch_log_dir:
        try:  # a directory that cannot be used is refused now, not hours later
            os.makedirs(args.epoch_log_dir, exist_ok=True)
        except OSError as error:
            parser.error(f"--epoch-log-dir cannot be used: {error}")
        log = epoch_log.EpochLog(args.epoch_log_dir)
    if args.steps:
        world = LearnedImperialWorld(
            seed=args.seed,
            auto=False,
            learning=False,
            policy=LearnedCombinedPolicy(
                args.faction, args.instinct_faction, args.strategy, hunters
            ),
        )
        for _ in range(args.steps):
            world.step()
            if world._imperial_done:
                break
        if log and world._imperial_done:
            try:
                log.write(
                    world,
                    "winner" if world.terminal_winner is not None else "extinct",
                    1,
                    {
                        "counts": dict(world.session.counts),
                        "outcomes": dict(world.session.outcomes),
                    },
                )
            except Exception as error:  # the finished run is still reported
                print(f"epoch log not written: {error}", file=sys.stderr)
        print(
            "tick",
            world.tick,
            "bases",
            world.stats["imperial_bases_founded"],
            "counts",
            dict(world.session.counts),
            "outcomes",
            dict(world.session.outcomes),
        )
        return 0
    app = LearnedEmpireApp(
        seed=args.seed,
        max_agents=60,
        focal_faction=args.faction,
        instinct_faction=args.instinct_faction,
        strategy=args.strategy,
        hunter_factions=hunters,
    )
    app.epoch_log = log
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
