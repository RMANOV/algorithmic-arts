"""Verify and deterministically merge disjoint frozen holdout shards."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
CHITIN = HERE.parents[1]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source_paths():
    return {
        "experiment": HERE / "experiment.py",
        "registration": HERE / "PREREGISTRATION.md",
        "analysis": HERE / "analyze.py",
        "merge": HERE / "merge.py",
        "local_world": CHITIN / "local_world.py",
        "imperial": CHITIN / "imperial.py",
        "physics": CHITIN / "battle_evolution.py",
    }


def merge_manifests(inputs, output, require_registered=True):
    inputs = [Path(p).resolve() for p in inputs]
    output = Path(output).resolve()
    trials_output = output.with_suffix(output.suffix + ".trials.jsonl")
    if len(inputs) != 2 or len(set(inputs)) != 2:
        raise ValueError("exactly two distinct shards are required")
    if output.exists() or trials_output.exists():
        raise FileExistsError("refusing to overwrite previous evidence")
    common = None
    versions = None
    combined = {}
    seen_seeds = set()
    provenance = []
    for manifest_path in inputs:
        shard = json.loads(manifest_path.read_text(encoding="utf-8"))
        if (
            shard["status"] != "complete"
            or shard["sha256_before"] != shard["sha256_after"]
        ):
            raise ValueError("incomplete or changed shard")
        if versions is None:
            versions = shard["sha256_before"]
        if shard["sha256_before"] != versions:
            raise ValueError("shards do not share frozen sources")
        settings = {k: shard[k] for k in ("roles", "regimes", "opponents", "ticks")}
        if common is None:
            common = settings
        if settings != common:
            raise ValueError("shard protocols differ")
        seeds = shard["seeds"]
        if len(seeds) != len(set(seeds)) or seen_seeds.intersection(seeds):
            raise ValueError("shard seeds overlap or duplicate")
        seen_seeds.update(seeds)
        filename = shard["trials_file"]
        if Path(filename).name != filename:
            raise ValueError("invalid source trial path")
        raw = manifest_path.parent / filename
        if sha(raw) != shard["trials_sha256"]:
            raise ValueError("source trial hash mismatch")
        local = {}
        with raw.open(encoding="utf-8") as stream:
            for line in stream:
                row = json.loads(line)
                key = (
                    row["seed"],
                    row["role"],
                    row["regime"],
                    row["opponent"],
                    row["predictor_on"],
                    row["selector_on"],
                )
                if key in local or key in combined:
                    raise ValueError("duplicate world")
                local[key] = line.rstrip("\n")
        expected = {
            (s, r, g, o, p, q)
            for s in seeds
            for r in settings["roles"]
            for g in settings["regimes"]
            for o in settings["opponents"]
            for p in (False, True)
            for q in (False, True)
        }
        if set(local) != expected or len(local) != shard["trial_count"]:
            raise ValueError("incomplete shard factorial matrix")
        combined.update(local)
        provenance.append(
            {
                "manifest": str(manifest_path),
                "manifest_sha256": sha(manifest_path),
                "trials_sha256": sha(raw),
                "seeds": seeds,
                "trial_count": len(local),
            }
        )
    if require_registered:
        if (
            seen_seeds != set(range(16001, 16013))
            or set(common["roles"]) != set(range(6))
            or set(common["regimes"]) != {"stable", "scarcity_switch", "tempest_switch"}
            or set(common["opponents"]) != {"reflex", "cautious"}
            or common["ticks"] != 1000
        ):
            raise ValueError("not the registered holdout matrix")
    current = {k: sha(p) for k, p in source_paths().items()}
    if versions != current:
        raise ValueError("current source differs from frozen shard source")
    output.parent.mkdir(parents=True, exist_ok=True)
    with trials_output.open("x", encoding="utf-8", newline="\n") as stream:
        for key in sorted(combined):
            stream.write(combined[key] + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    if current != {k: sha(p) for k, p in source_paths().items()}:
        raise RuntimeError("source changed while merging")
    result = {
        "status": "complete",
        "sha256_before": versions,
        "sha256_after": versions,
        **common,
        "seeds": sorted(seen_seeds),
        "trial_count": len(combined),
        "trials_file": trials_output.name,
        "trials_sha256": sha(trials_output),
        "source_shards": sorted(provenance, key=lambda x: min(x["seeds"])),
    }
    temporary = output.with_name(output.name + ".merge.tmp")
    with temporary.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.flush()
        os.fsync(stream.fileno())
    os.link(temporary, output)
    temporary.unlink()
    return result


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit("usage: merge.py shard1.json shard2.json merged.json")
    print(json.dumps(merge_manifests(sys.argv[1:3], sys.argv[3]), indent=2))
