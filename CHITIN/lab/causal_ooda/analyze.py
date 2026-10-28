"""Descriptive paired summaries; never treat unchosen actions as observed."""

from __future__ import annotations

from collections import Counter, defaultdict
import json
import hashlib
from pathlib import Path
import random
import statistics
import sys


def analysis(data, include_strata=True):
    if data["status"] != "complete" or data["sha256_before"] != data["sha256_after"]:
        raise ValueError("incomplete or changed sources")
    groups = defaultdict(list)
    by_key = {}
    for trial in data["trials"]:
        key = (
            trial["seed"],
            trial["role"],
            trial["regime"],
            trial["opponent"],
            trial["predictor_on"],
            trial["selector_on"],
        )
        if key in by_key:
            raise ValueError("duplicate trial")
        by_key[key] = trial
        if len(trial["records"]) != trial["opportunities"]:
            raise ValueError("unaccounted opportunities")
        groups[(trial["predictor_on"], trial["selector_on"])].append(trial)
    expected = {
        (seed, role, regime, opponent, p, s)
        for seed in data["seeds"]
        for role in data["roles"]
        for regime in data["regimes"]
        for opponent in data["opponents"]
        for p in (False, True)
        for s in (False, True)
    }
    if set(by_key) != expected:
        raise ValueError("missing or unexpected trials")
    result = {
        "arms": {},
        "paired": {},
        "notes": [
            "Prediction errors use only observed selected actions with verified execution.",
            "Unchosen predictions are never observed outcomes.",
            "BUILD blocked in physics is retained in accounting but excluded from forecast MAE.",
            "Offspring survival is the model-specific 45-tick endpoint, not reproductive maturity.",
            "Matched seeds synchronize the initial world, not counterfactual outcomes.",
            "Bootstrap resamples seed clusters; interpret few clusters cautiously.",
        ],
    }
    predictor_pairs = defaultdict(lambda: defaultdict(list))
    for arm, trials in groups.items():
        counts = Counter()
        links = Counter()
        measured_errors = []
        reference_errors = []
        for trial in trials:
            matured = {e["uid"] for e in trial.get("maturity_events", [])}
            death_times = {e["uid"]: e["tick"] for e in trial.get("death_events", [])}
            for row in trial["records"]:
                counts[row["outcome"]] += 1
                execution = row["execution"]
                if arm == (True, True):
                    if "reference_action" not in row:
                        links["reference_action_missing"] += 1
                    elif (
                        row["action"] != row["reference_action"]
                        and not row["policy_override"]
                    ):
                        links["prediction_changes"] += 1
                        if (
                            row["action"] == "BUILD"
                            and execution
                            and execution.get("successful")
                        ):
                            links["executed_births"] += 1
                            child = execution.get("child_uid")
                            if child is None:
                                links["birth_child_missing"] += 1
                            elif child in matured:
                                links["child_reached_age_110"] += 1
                            elif (
                                child in death_times
                                and death_times[child] <= row["tick"] + 110
                            ):
                                links["child_died_before_observed_110"] += 1
                            else:
                                links["child_outcome_censored_or_missing"] += 1
                if (
                    execution is None
                    or execution["action"] != row["action"]
                    or row["policy_override"]
                ):
                    counts["execution_unverified_or_overridden"] += 1
                    continue
                if row["action"] == "BUILD" and not execution["successful"]:
                    counts["build_execution_failed"] += 1
                    continue
                if row["outcome"] == "observed":
                    if not row["trend_available"]:
                        counts["observed_executed_without_history"] += 1
                        continue
                    action = row["action"]
                    measured = abs(
                        row["measured_predictions"][action] - row["observed_energy"]
                    )
                    reference = abs(
                        row["reference_predictions"][action] - row["observed_energy"]
                    )
                    measured_errors.append(measured)
                    reference_errors.append(reference)
                    predictor_pairs[(arm, "all")][trial["seed"]].append(
                        reference - measured
                    )
                    predictor_pairs[(arm, action)][trial["seed"]].append(
                        reference - measured
                    )
                    counts["observed_and_executed_for_mae"] += 1
        label = f"P{int(arm[0])}S{int(arm[1])}"

        def average(name):
            return statistics.mean(t[name] for t in trials)

        result["arms"][label] = {
            "worlds": len(trials),
            "outcomes_and_execution": dict(counts),
            "prediction_change_birth_links": dict(links),
            "opportunities": sum(t["opportunities"] for t in trials),
            "changed_vs_reactive": sum(t["changed_from_reactive"] for t in trials),
            "changed_vs_reference_forecast": sum(
                t["changed_from_reference_prediction"] for t in trials
            ),
            "measured_forecast_mae": statistics.mean(measured_errors)
            if measured_errors
            else None,
            "zero_trend_forecast_mae": statistics.mean(reference_errors)
            if reference_errors
            else None,
            "fully_observed_1000_tick_worlds": sum(
                t["ticks_requested"] == 1000
                and t["ticks_completed"] == 1000
                and t["matured_per_founder"] is not None
                for t in trials
            ),
            "winner_early_censored": sum(
                t["termination"] == "winner" and t["matured_per_founder"] is None
                for t in trials
            ),
            "extinction_early_censored": sum(
                t["termination"] == "extinction" and t["matured_per_founder"] is None
                for t in trials
            ),
            "mean_matured_per_founder_complete_only": statistics.mean(
                [
                    t["matured_per_founder"]
                    for t in trials
                    if t["matured_per_founder"] is not None
                ]
            )
            if any(t["matured_per_founder"] is not None for t in trials)
            else None,
            "focal_extinction_fraction": sum(t["focal_extinct"] for t in trials)
            / len(trials),
            "mean_population": average("population"),
            "mean_deaths": average("deaths"),
            "mean_births": average("births"),
            "mean_offspring_survived_45_ticks": average("offspring_survived_45_ticks"),
            "mean_cpu_seconds": average("cpu_seconds"),
            "mean_cpu_per_executed_tick": average("cpu_per_executed_tick"),
            "mean_ticks_completed": average("ticks_completed"),
            "mean_wall_seconds": average("wall_seconds"),
        }
    result["paired_predictor_mae_by_arm_action"] = {}
    for (arm, action), seeds in sorted(predictor_pairs.items()):
        values = [statistics.mean(seeds[seed]) for seed in sorted(seeds)]
        interval = None
        if len(values) > 1:
            rng = random.Random(20261028)
            sample = sorted(
                statistics.mean(rng.choice(values) for _ in values) for _ in range(2000)
            )
            interval = [sample[49], sample[1949]]
        label = f"P{int(arm[0])}S{int(arm[1])}:{action}"
        result["paired_predictor_mae_by_arm_action"][label] = {
            "mean_reference_minus_measured_mae": statistics.mean(values),
            "seed_bootstrap_95_percentile": interval,
            "seed_clusters": len(values),
            "observed_executed_records": sum(len(x) for x in seeds.values()),
        }
    contrasts = {
        "combined_minus_control": {(True, True): 1, (False, False): -1},
        "predictor_main": {
            (True, False): 0.5,
            (True, True): 0.5,
            (False, False): -0.5,
            (False, True): -0.5,
        },
        "selector_main": {
            (False, True): 0.5,
            (True, True): 0.5,
            (False, False): -0.5,
            (True, False): -0.5,
        },
        "interaction": {
            (True, True): 1,
            (True, False): -1,
            (False, True): -1,
            (False, False): 1,
        },
    }
    units = sorted({(s, r, g, o) for s, r, g, o, _, _ in expected})
    metrics = (
        "population",
        "deaths",
        "births",
        "offspring_survived_45_ticks",
        "matured_per_founder",
        "focal_extinct",
        "cpu_seconds",
        "cpu_per_executed_tick",
    )
    for name, weights in contrasts.items():
        fields = {}
        for metric in metrics:
            per_seed = defaultdict(list)
            omitted = 0
            for seed, role, regime, opponent in units:
                rows = {
                    arm: by_key[(seed, role, regime, opponent, *arm)] for arm in weights
                }
                if any(row[metric] is None for row in rows.values()):
                    omitted += 1
                    continue
                per_seed[seed].append(
                    sum(weight * rows[arm][metric] for arm, weight in weights.items())
                )
            values = [statistics.mean(per_seed[seed]) for seed in sorted(per_seed)]
            if len(values) < 2:
                interval = None
            else:
                rng = random.Random(20261028)
                sample = sorted(
                    statistics.mean(rng.choice(values) for _ in values)
                    for _ in range(2000)
                )
                interval = [sample[49], sample[1949]]
            fields[metric] = {
                "mean": statistics.mean(values) if values else None,
                "seed_bootstrap_95_percentile": interval,
                "seed_clusters": len(values),
                "paired_units_censored": omitted,
            }
        result["paired"][name] = fields
    cpu_by_seed = []
    for seed in sorted(data["seeds"]):
        base = [
            by_key[(s, r, g, o, False, False)]["cpu_per_executed_tick"]
            for s, r, g, o in units
            if s == seed
        ]
        combined = [
            by_key[(s, r, g, o, True, True)]["cpu_per_executed_tick"]
            for s, r, g, o in units
            if s == seed
        ]
        cpu_by_seed.append((statistics.mean(combined), statistics.mean(base)))
    cpu_ratio = statistics.mean(x[0] for x in cpu_by_seed) / statistics.mean(
        x[1] for x in cpu_by_seed
    )
    cpu_interval = None
    if len(cpu_by_seed) > 1:
        rng = random.Random(20261028)
        ratios = []
        for _ in range(2000):
            resampled = [rng.choice(cpu_by_seed) for _ in cpu_by_seed]
            ratios.append(
                statistics.mean(x[0] for x in resampled)
                / statistics.mean(x[1] for x in resampled)
            )
        ratios.sort()
        cpu_interval = [ratios[49], ratios[1949]]
    result["combined_cpu_per_executed_tick_ratio"] = {
        "mean": cpu_ratio,
        "seed_bootstrap_95_percentile": cpu_interval,
    }
    primary = result["paired"]["combined_minus_control"]["matured_per_founder"]
    extinction = result["paired"]["combined_minus_control"]["focal_extinct"]
    protocol = (
        set(data["seeds"]) == set(range(16001, 16013))
        and set(data["roles"]) == set(range(6))
        and set(data["regimes"]) == {"stable", "scarcity_switch", "tempest_switch"}
        and set(data["opponents"]) == {"reflex", "cautious"}
        and data["ticks"] == 1000
    )
    result["registered_decision"] = {
        "holdout_protocol": protocol,
        "primary_coverage_complete": primary["paired_units_censored"] == 0,
        "primary_target": bool(
            primary["mean"] is not None
            and primary["mean"] >= 0.25
            and primary["seed_bootstrap_95_percentile"] is not None
            and primary["seed_bootstrap_95_percentile"][0] >= 0.25
        ),
        "no_higher_observed_extinction": bool(
            extinction["mean"] is not None and extinction["mean"] <= 0
        ),
        "cpu_target_supported": bool(
            cpu_interval is not None and cpu_interval[1] <= 1.10
        ),
    }
    result["registered_decision"]["passed_registered_observed_gates"] = all(
        result["registered_decision"].values()
    )
    result["registered_decision"]["extinction_uncertainty_note"] = (
        "Observed non-increase and bootstrap interval do not establish equivalence; "
        "a zero-event sample produces a degenerate interval and cannot exclude harm."
    )
    if include_strata:
        result["regime_strata"] = {}
        for regime in data["regimes"]:
            subset = dict(
                data,
                regimes=[regime],
                trials=[t for t in data["trials"] if t["regime"] == regime],
            )
            sub = analysis(subset, include_strata=False)
            result["regime_strata"][regime] = {
                "arms": sub["arms"],
                "paired": sub["paired"],
                "predictor_mae": sub["paired_predictor_mae_by_arm_action"],
                "cpu_ratio": sub["combined_cpu_per_executed_tick_ratio"],
            }
    return result


def load_evidence(path):
    path = Path(path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("status") != "complete":
        raise ValueError("incomplete experiment")
    current_hash = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    if current_hash != payload["sha256_before"]["analysis"]:
        raise ValueError("analyzer hash does not match frozen evidence")
    trial_name = payload["trials_file"]
    if Path(trial_name).name != trial_name:
        raise ValueError("invalid trial file name")
    trial_path = path.parent / trial_name
    if hashlib.sha256(trial_path.read_bytes()).hexdigest() != payload["trials_sha256"]:
        raise ValueError("trial evidence hash mismatch")
    with trial_path.open(encoding="utf-8") as stream:
        payload["trials"] = [json.loads(line) for line in stream]
    if len(payload["trials"]) != payload["trial_count"]:
        raise ValueError("trial count mismatch")
    return payload


def main():
    payload = load_evidence(sys.argv[1])
    print(json.dumps(analysis(payload), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
