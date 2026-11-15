"""Opt-in, local observed-feedback experiment; no access to a world oracle.

The BUILD prediction is a hypothesis fitted from successful actions observed
by this actor or reported through contact. Contact transferability is an
assumption. The physical engine keeps its own rules; they are never copied
into the policy. This is not a security sandbox for arbitrary Python.
"""

from __future__ import annotations

from collections import Counter, deque
import copy
from dataclasses import dataclass, replace
import math
import statistics

import local_world as local

MODEL_NAME = "local-observed-build-retention-v2"
MAX_SAMPLES = 8
DEFAULT_TTL = 600
MIN_SAMPLES = 2
SINGLE_SAMPLE_TOLERANCE = 1.0
REACTIVE_RESERVE = 76.0
POST_BUILD_GOAL = 40.0
CONTACT_RADIUS = 2.0


@dataclass(frozen=True)
class BuildFeedback:
    actor_uid: int
    tick: int
    decision_id: int
    action: str
    success: bool
    energy_before: float
    energy_after: float
    origin: str = "own"


@dataclass(frozen=True)
class ContactDelivery:
    recipient_uid: int
    sender_uid: int
    delivered_tick: int
    distance: float
    feedback: BuildFeedback


class LearnedPolicy:
    """A private, bounded model; each instance belongs to exactly one actor.

    The median ratio is a simple, explicitly uncalibrated hypothesis. It is
    not claimed to be the true physical equation or a child-energy forecast.
    Contact-reported observations assume transferability to this actor.
    76 and 40 are configured decision preferences, not learned world facts.
    """

    def __init__(
        self,
        sample_ttl=DEFAULT_TTL,
        reserve=REACTIVE_RESERVE,
        post_build_goal=POST_BUILD_GOAL,
    ):
        if (
            not isinstance(sample_ttl, int)
            or isinstance(sample_ttl, bool)
            or sample_ttl < 1
        ):
            raise ValueError("sample TTL must be a positive integer")
        if not all(
            isinstance(x, (int, float)) and math.isfinite(x)
            for x in (reserve, post_build_goal)
        ):
            raise ValueError("decision preferences must be finite")
        self.sample_ttl = sample_ttl
        self.reserve = float(reserve)
        self.post_build_goal = float(post_build_goal)
        self.owner_uid = None
        self.samples = deque(maxlen=MAX_SAMPLES)
        self._seen_decisions = deque(maxlen=MAX_SAMPLES * 2)
        self.model_version = 0
        self.reactive = local.LocalPolicy()

    def _expire(self, tick):
        kept = [s for s in self.samples if 0 <= tick - s.tick <= self.sample_ttl]
        if len(kept) != len(self.samples):
            self.samples = deque(kept, maxlen=MAX_SAMPLES)
            self.model_version += 1

    def samples_count(self, tick):
        self._expire(tick)
        return len(self.samples)

    def bind(self, uid):
        if self.owner_uid is None:
            self.owner_uid = uid
        elif self.owner_uid != uid:
            raise ValueError("policy state belongs to a different actor")

    def _store(self, feedback):
        key = (feedback.actor_uid, feedback.decision_id)
        if (
            not isinstance(feedback, BuildFeedback)
            or self.owner_uid is None
            or feedback.action != "BUILD"
            or feedback.success is not True
            or key in self._seen_decisions
            or not isinstance(feedback.tick, int)
            or isinstance(feedback.tick, bool)
            or not all(
                isinstance(x, (int, float))
                and not isinstance(x, bool)
                and math.isfinite(x)
                for x in (feedback.energy_before, feedback.energy_after)
            )
            or feedback.energy_before <= 0
            or feedback.energy_after < 0
            or not math.isfinite(feedback.energy_after / feedback.energy_before)
            or (self.samples and feedback.tick < self.samples[-1].tick)
        ):
            return False
        self.samples.append(feedback)
        self._seen_decisions.append(key)
        self.model_version += 1
        return True

    def observe(self, feedback):
        if (
            not isinstance(feedback, BuildFeedback)
            or feedback.origin != "own"
            or feedback.actor_uid != self.owner_uid
        ):
            return False
        return self._store(feedback)

    def receive_contact(self, delivery):
        if (
            not isinstance(delivery, ContactDelivery)
            or self.owner_uid is None
            or delivery.recipient_uid != self.owner_uid
            or delivery.sender_uid == self.owner_uid
            or not isinstance(delivery.feedback, BuildFeedback)
            or delivery.feedback.actor_uid != delivery.sender_uid
            or delivery.feedback.origin != "own"
            or delivery.feedback.tick != delivery.delivered_tick
            or not isinstance(delivery.distance, (int, float))
            or isinstance(delivery.distance, bool)
            or not math.isfinite(delivery.distance)
            or not 0 <= delivery.distance <= CONTACT_RADIUS
        ):
            return False
        return self._store(replace(delivery.feedback, origin="contact"))

    def _control(self, obs, memory, rng):
        result = self.reactive.select(obs, memory, rng)
        if result.reason == "visible hazard":
            return result
        immediate = [e for e in obs.enemies if math.hypot(obs.x - e.x, obs.y - e.y) < 3]
        if immediate:
            enemy = min(
                immediate, key=lambda e: (math.hypot(obs.x - e.x, obs.y - e.y), e.uid)
            )
            dx, dy = obs.x - enemy.x, obs.y - enemy.y
            length = math.hypot(dx, dy)
            if length < 1e-9:
                dx, dy, length = math.cos(obs.heading), math.sin(obs.heading), 1.0
            target = (
                max(1.0, min(99.0, obs.x + 10 * dx / length)),
                max(1.0, min(61.0, obs.y + 10 * dy / length)),
            )
            return local.Decision("RETREAT", target, "immediate visible enemy")
        if result.action == "BUILD" and obs.energy < self.reserve:
            without_build = replace(
                obs, legal_actions=tuple(x for x in obs.legal_actions if x != "BUILD")
            )
            return self.reactive.select(without_build, memory, rng)
        return result

    def select(self, obs, memory, rng):
        self.bind(obs.uid)
        self._expire(obs.tick)
        control = self._control(obs, memory, rng)
        prediction = None
        ratios = [s.energy_after / s.energy_before for s in self.samples]
        single = len(ratios) == 1
        within_single_context = bool(
            single
            and abs(obs.energy - self.samples[0].energy_before)
            <= SINGLE_SAMPLE_TOLERANCE
        )
        enough = len(ratios) >= MIN_SAMPLES or within_single_context
        if enough:
            prediction = max(0.0, obs.energy * statistics.median(ratios))
        details = {
            "model_name": MODEL_NAME,
            "model_version": self.model_version,
            "model_status": (
                "observed"
                if len(ratios) >= MIN_SAMPLES
                else "single_sample"
                if single
                else "unknown"
            ),
            "calibrated": False,
            "single_sample_context_match": within_single_context if single else None,
            "predicted_build_energy": prediction,
            "prediction_scope": "uncalibrated own immediate post-BUILD energy",
            "child_prediction": None,
            "assumes_contact_transferability": any(
                s.origin == "contact" for s in self.samples
            ),
            "control_action": control.action,
            "control_target": control.target,
            "control_reason": control.reason,
            "build_eligible": "BUILD" in obs.legal_actions,
            "reflex_safe": control.reason
            not in ("visible hazard", "visible enemy", "immediate visible enemy"),
            "single_sample_age": obs.tick - self.samples[0].tick if single else None,
            "model_applied": False,
            "action_predictions": {"BUILD": prediction, "MINE": None, "RETREAT": None},
            "sample_provenance": tuple(
                (s.origin, s.actor_uid, s.tick, s.decision_id) for s in self.samples
            ),
            "sample_energy_range": (
                (
                    min(s.energy_before for s in self.samples),
                    max(s.energy_before for s in self.samples),
                )
                if self.samples
                else None
            ),
            "extrapolated": bool(
                enough
                and (
                    obs.energy < min(s.energy_before for s in self.samples)
                    or obs.energy > max(s.energy_before for s in self.samples)
                )
            ),
        }
        # Safety reaction precedes the prediction; no override without a model.
        if (
            not enough
            or "BUILD" not in obs.legal_actions
            or control.reason
            in ("visible hazard", "visible enemy", "immediate visible enemy")
        ):
            return local.Decision(
                control.action, control.target, control.reason, details
            )
        details["model_applied"] = True
        if prediction >= self.post_build_goal:
            return local.Decision(
                "BUILD", (obs.x, obs.y), "observed BUILD estimate", details
            )
        if control.action != "BUILD":
            return local.Decision(
                control.action, control.target, control.reason, details
            )
        without_build = replace(
            obs, legal_actions=tuple(x for x in obs.legal_actions if x != "BUILD")
        )
        alternative = self.reactive.select(without_build, memory, rng)
        return local.Decision(
            alternative.action,
            alternative.target,
            "observed BUILD estimate: defer",
            details,
        )


class SelfLearnedWorld(local.LocalWorld):
    """Deliver own BUILD feedback and contact-reported parent feedback."""

    def __init__(self, *args, policy=None, inherit_contact=True, **kwargs):
        self._chosen_contracts = {}
        self._actor_serials = {}
        self._changed_pending = {}
        self._trained_actors = set()
        self.decision_totals = Counter()
        self.feedback_events = deque(maxlen=256)
        self.feedback_total = 0
        self.feedback_dropped = 0
        self.inherit_contact = bool(inherit_contact)
        super().__init__(*args, policy=policy or LearnedPolicy(), **kwargs)

    def _choose(self, agent, observation):
        super()._choose(agent, observation)
        serial = self._actor_serials.get(agent.uid, 0) + 1
        self._actor_serials[agent.uid] = serial
        self._chosen_contracts[agent.uid] = (agent.decision_id, agent.action, serial)
        details = agent.forecast.get("local")
        if not isinstance(details, dict):
            self._changed_pending.pop(agent.uid, None)
            return
        self.decision_totals["evaluations"] += 1
        if details.get("model_status") == "observed":
            self.decision_totals["model_ready"] += 1
        if details.get("model_status") == "single_sample":
            self.decision_totals["single_sample_evaluations"] += 1
            build = bool(details["build_eligible"])
            safe = bool(details["reflex_safe"])
            context = bool(details["single_sample_context_match"])
            for key, passed in (
                ("single_build_eligible", build),
                ("single_safe", safe),
                ("single_context_match", context),
                ("single_build_safe", build and safe),
                ("single_build_context", build and context),
                ("single_safe_context", safe and context),
                ("single_build_safe_context", build and safe and context),
            ):
                if passed:
                    self.decision_totals[key] += 1
            age = details["single_sample_age"]
            bucket = (
                "0_110"
                if age <= 110
                else "111_220"
                if age <= 220
                else "221_440"
                if age <= 440
                else "441_600"
            )
            self.decision_totals["single_age_" + bucket] += 1
        if details.get("model_applied"):
            self.decision_totals["model_applied"] += 1
            if details.get("model_status") == "single_sample":
                self.decision_totals["single_sample_applied"] += 1
        changed = agent.action != details.get("control_action")
        if changed:
            self.decision_totals["changed_action"] += 1
            if details.get("model_status") == "single_sample":
                self.decision_totals["single_sample_changes"] += 1
            self._changed_pending[agent.uid] = (agent.decision_id, False)
        else:
            self._changed_pending.pop(agent.uid, None)

    def _mark_effect(self, agent):
        pending = self._changed_pending.get(agent.uid)
        if pending and pending == (agent.decision_id, False):
            self.decision_totals["changed_with_effect"] += 1
            self._changed_pending[agent.uid] = (agent.decision_id, True)

    def _move(self, agent):
        before = (agent.x, agent.y)
        super()._move(agent)
        if (agent.x, agent.y) != before:
            self._mark_effect(agent)

    def _mine(self, agent):
        before = agent.metal
        super()._mine(agent)
        if agent.metal > before:
            self._mark_effect(agent)

    def _build(self, agent):
        contract = self._chosen_contracts.get(agent.uid)
        chosen = (
            contract is not None
            and contract[:2] == (agent.decision_id, "BUILD")
            and agent.action == "BUILD"
            and self._living(agent)
        )
        before_energy = agent.energy
        before_births = agent.births
        super()._build(agent)
        if not chosen:
            return
        feedback = BuildFeedback(
            agent.uid,
            self.tick,
            contract[2],
            "BUILD",
            agent.births > before_births,
            before_energy,
            agent.energy,
        )
        if len(self.feedback_events) == self.feedback_events.maxlen:
            self.feedback_dropped += 1
        self.feedback_events.append(feedback)
        self.feedback_total += 1
        if feedback.success:
            self.decision_totals["successful_builds"] += 1
            self._mark_effect(agent)
        else:
            self.decision_totals["failed_build_attempts"] += 1
        policy = self._local_policies.get(agent.uid)
        if isinstance(policy, LearnedPolicy):
            learned = policy.observe(feedback)
            if (
                learned
                and policy.samples_count(self.tick) >= MIN_SAMPLES
                and agent.uid not in self._trained_actors
            ):
                self._trained_actors.add(agent.uid)
                self.decision_totals["actors_first_model_ready"] += 1
            if learned and feedback.success and self.inherit_contact:
                child = self._alive.get(agent.pending_birth)
                if child is not None and child.parent == agent.uid:
                    distance = math.hypot(child.x - agent.x, child.y - agent.y)
                    if distance <= CONTACT_RADIUS:
                        child_policy = copy.deepcopy(self.policy)
                        if isinstance(child_policy, LearnedPolicy):
                            child_policy.bind(child.uid)
                            delivery = ContactDelivery(
                                child.uid, agent.uid, self.tick, distance, feedback
                            )
                            if child_policy.receive_contact(delivery):
                                self._local_policies[child.uid] = child_policy
                                self.decision_totals["contact_deliveries"] += 1

    def _die(self, agent):
        self._chosen_contracts.pop(agent.uid, None)
        self._actor_serials.pop(agent.uid, None)
        self._changed_pending.pop(agent.uid, None)
        super()._die(agent)

    def advance_episode(self):
        if self._in_native_step:
            return
        self._chosen_contracts.clear()
        self._actor_serials.clear()
        self._changed_pending.clear()
        self._trained_actors.clear()
        super().advance_episode()


def main():
    import argparse

    parser = argparse.ArgumentParser(description="CHITIN observed-feedback experiment")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--steps", type=int, default=1000)
    args = parser.parse_args()
    if args.steps < 1:
        parser.error("steps must be positive")
    world = SelfLearnedWorld(seed=args.seed, auto=False, learning=False)
    for _ in range(args.steps):
        world.step()
        if world._imperial_done:
            break
    print(
        "tick",
        world.tick,
        "decisions",
        world.stats["decisions"],
        "feedback_attempts",
        world.feedback_total,
        "successful_samples_retained",
        sum(p.samples_count(world.tick) for p in world._local_policies.values()),
        "retained_actors_with_model",
        sum(
            p.samples_count(world.tick) >= MIN_SAMPLES
            for p in world._local_policies.values()
        ),
        "decision_totals",
        dict(world.decision_totals),
    )


if __name__ == "__main__":
    main()
