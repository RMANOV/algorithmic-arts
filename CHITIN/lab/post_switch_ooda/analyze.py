"""Descriptive preregistered development analysis; never score unchosen paths."""

from __future__ import annotations
from collections import Counter
import hashlib
import json
from pathlib import Path
import statistics
import sys


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def analyze(path):
    path = Path(path)
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if (
        manifest["status"] != "complete"
        or manifest["sha256_before"] != manifest["sha256_after"]
    ):
        raise ValueError("incomplete or drifting source")
    if sha(Path(__file__)) != manifest["sha256_before"]["analysis"]:
        raise ValueError("analysis source does not match frozen run")
    raw_name = manifest["trials_file"]
    if Path(raw_name).name != raw_name:
        raise ValueError("invalid evidence path")
    raw = path.parent / raw_name
    if sha(raw) != manifest["trials_sha256"]:
        raise ValueError("raw evidence hash mismatch")
    with raw.open(encoding="utf-8") as stream:
        rows = [json.loads(line) for line in stream]
    if len(rows) != manifest["trial_count"]:
        raise ValueError("wrong world count")
    arms = (
        (False, False, False),
        (True, False, False),
        (False, True, False),
        (True, True, False),
        (False, False, True),
    )
    expected = {
        (seed, role, regime, arm)
        for seed in manifest["seeds"]
        for role in manifest["roles"]
        for regime in manifest["regimes"]
        for arm in arms
    }
    keyed = {}
    for row in rows:
        key = (row["seed"], row["role"], row["regime"], tuple(row["arm"]))
        if key in keyed:
            raise ValueError("duplicate world")
        keyed[key] = row
        if row["focal_decision_calls"] != len(row["records"]):
            raise ValueError("unaccounted decision")
        if any(r["tick"] <= 500 or len(r["trajectory"]) > 10 for r in row["records"]):
            raise ValueError("invalid observation window")
        if Counter(r["outcome"] for r in row["records"]) != Counter(row["outcomes"]):
            raise ValueError("unaccounted outcome")
    if set(keyed) != expected:
        raise ValueError("incomplete factorial matrix")
    result = {
        "scope": "development, descriptive; no claim of strategic advantage",
        "worlds": len(rows),
        "source_sha256": manifest["sha256_before"],
        "registered_development_grid": (
            set(manifest["seeds"]) == {25011, 25012, 25013, 25014}
            and set(manifest["roles"]) == {0, 1}
            and set(manifest["regimes"]) == {"stable", "tempest"}
            and manifest["ticks"] == 750
            and len(rows) == 80
        ),
        "warning": "overlapping decision windows are not independent; "
        "unique world-level physical totals are reported separately",
        "arms_by_regime": {},
        "paired_against_true_reflex": {},
    }
    for regime in manifest["regimes"]:
        for arm in arms:
            worlds = [
                keyed[(seed, role, regime, arm)]
                for seed in manifest["seeds"]
                for role in manifest["roles"]
            ]
            records = [r for w in worlds for r in w["records"]]
            changed = [
                r
                for r in records
                if r["action"] != r["reflex_action"]
                or r["target"] != r["reflex_target"]
            ]
            evaluated = [r for r in records if r.get("forecast_evaluable")]
            calls = sum(w["focal_decision_calls"] for w in worlds)
            key = regime + ":" + "".join(str(int(x)) for x in arm)
            result["arms_by_regime"][key] = {
                "worlds": len(worlds),
                "post_switch_decisions": len(records),
                "worlds_with_decisions": sum(bool(w["records"]) for w in worlds),
                "warning_decisions": sum(r["warning_count"] > 0 for r in records),
                "warning_observed_history": sum(
                    r["warning_count"] > 0 and r["history_status"] == "observed"
                    for r in records
                ),
                "changed_decisions": len(changed),
                "changed_worlds": sum(
                    any(
                        r["action"] != r["reflex_action"]
                        or r["target"] != r["reflex_target"]
                        for r in w["records"]
                    )
                    for w in worlds
                ),
                "changed_with_movement": sum(
                    r["execution"]["move_distance"] > 0 for r in changed
                ),
                "forecast_evaluable_selected_unreplanned": len(evaluated),
                "forecast_correct": sum(
                    r["predicted_entered_warning_radius"]
                    == r["observed_entered_warning_radius"]
                    for r in evaluated
                ),
                "forecast_incorrect": sum(
                    r["predicted_entered_warning_radius"]
                    != r["observed_entered_warning_radius"]
                    for r in evaluated
                ),
                "outcomes": dict(Counter(r["outcome"] for r in records)),
                "unique_flash_contacts": sum(
                    w["focal_post_switch_flash_contacts_unique"] for w in worlds
                ),
                "unique_net_health_loss": sum(
                    w["focal_post_switch_hazard_net_health_loss_unique"] for w in worlds
                ),
                "unique_focal_deaths": sum(
                    w["focal_post_switch_deaths_unique"] for w in worlds
                ),
                "unique_metal_mined": sum(
                    w["focal_post_switch_mined_unique"] for w in worlds
                ),
                "focal_decision_calls": calls,
                "focal_decision_cpu_ns_per_call": sum(
                    w["focal_decision_cpu_ns"] for w in worlds
                )
                / calls
                if calls
                else None,
                "mean_world_cpu_seconds": statistics.mean(
                    w["cpu_seconds"] for w in worlds
                ),
                "mean_world_wall_seconds": statistics.mean(
                    w["wall_seconds"] for w in worlds
                ),
                "early_winners": sum(w["winner"] is not None for w in worlds),
                "early_extinctions": sum(
                    w["termination"] == "extinction" for w in worlds
                ),
                "incomplete_worlds": sum(
                    w["ticks_completed"] < manifest["ticks"] for w in worlds
                ),
                "tempest_applied": sum(w["regime_switch_applied"] for w in worlds),
            }
        pairs = []
        for seed in manifest["seeds"]:
            for role in manifest["roles"]:
                candidate = keyed[(seed, role, regime, (True, True, False))]
                pure = keyed[(seed, role, regime, (False, False, True))]
                full = (
                    candidate["ticks_completed"]
                    == pure["ticks_completed"]
                    == manifest["ticks"]
                )
                paired = {
                    "seed": seed,
                    "role": role,
                    "candidate_end_tick": candidate["ticks_completed"],
                    "reflex_end_tick": pure["ticks_completed"],
                    "candidate_winner": candidate["winner"],
                    "reflex_winner": pure["winner"],
                    "candidate_termination": candidate["termination"],
                    "reflex_termination": pure["termination"],
                    "full_equal_window": full,
                    "window_note": "complete requested window"
                    if full
                    else "early/unequal window; no outcome difference reported",
                }
                for key, field in (
                    ("flash_contact", "focal_post_switch_flash_contacts_unique"),
                    (
                        "net_health_loss",
                        "focal_post_switch_hazard_net_health_loss_unique",
                    ),
                    ("metal_mined", "focal_post_switch_mined_unique"),
                    ("focal_deaths", "focal_post_switch_deaths_unique"),
                    ("world_cpu_seconds", "cpu_seconds"),
                ):
                    paired[key + "_candidate"] = candidate[field]
                    paired[key + "_reflex"] = pure[field]
                    paired[key + "_difference"] = (
                        candidate[field] - pure[field] if full else None
                    )
                pairs.append(paired)
        result["paired_against_true_reflex"][regime] = pairs
    return result


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: analyze.py manifest.json")
    print(json.dumps(analyze(sys.argv[1]), indent=2, allow_nan=False))
