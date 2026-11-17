"""Opt-in record of a live CHITIN window: one JSON line per finished epoch.

The window keeps no history of its own. The faction panels reset every epoch
and a new world restarts the tick counter, so a long run used to leave nothing
but what was on screen when it stopped. Nothing is written unless a directory
is given (``learned_empire.py --epoch-log-dir``).
"""

from __future__ import annotations

from datetime import datetime
import json
import os

FORMAT = "chitin.epoch.v1"
# Cumulative engine counters, reported as the increase since the previous
# record of the same world.
STATS = (
    "kills",
    "kills_hunter",
    "kills_forager",
    "deaths",
    "starvation_deaths",
    "births",
    "births_hunter",
    "births_forager",
    "blocked_births",
    "combats",
    "predation_hits",
    "predation_energy",
    "mined_metal",
    "imperial_bases_founded",
    "malthusian_crises",
    "crisis_ticks",
)


def epoch_record(world, outcome, baseline=None):
    """Describe the epoch that is ending, from the world's current state only."""
    baseline = baseline or {}
    alive = [0] * len(world.factions)
    hunters = [0] * len(world.factions)
    for agent in world.agents:
        alive[agent.faction] += 1
        hunters[agent.faction] += agent.trophic == "hunter"
    bases = getattr(world, "bases", ())
    winner = getattr(world, "terminal_winner", None)
    policy = getattr(world, "policy", None)
    return {
        "format": FORMAT,
        "seed": world.seed,
        "episode": world.episode,
        "mode": world.mode,
        "level": world.level,
        "outcome": outcome,
        "winner": winner,
        "winner_name": world.factions[winner].name if winner is not None else None,
        "tick": world.tick,
        "epoch_ticks": world.episode_tick,
        "hunter_factions": sorted(getattr(policy, "hunter_factions", ())),
        "factions": [
            {
                "id": f.id,
                "name": f.name,
                "alive": alive[f.id],
                "hunters": hunters[f.id],
                "kills": f.kills,
                "births": f.births,
                "losses": f.losses,
                "reward": round(f.reward, 3),
                "bases": sum(b.owner == f.id for b in bases),
            }
            for f in world.factions
        ],
        "stats": {
            key: round(world.stats.get(key, 0) - baseline.get(key, 0), 3)
            for key in STATS
        },
    }


class EpochLog:
    """Appends one line per epoch to ``chitin-epochs-<start time>.jsonl``.

    The file is created by the first record and reopened for every line, so a
    killed window loses at most the epoch that was still running.
    """

    def __init__(self, directory):
        started = datetime.now().astimezone()
        self.run = started.isoformat(timespec="seconds")
        self.path = os.path.join(
            os.fspath(directory), f"chitin-epochs-{started:%Y%m%d-%H%M%S}.jsonl"
        )
        self._stats = None  # the stats counter the baseline was taken from
        self._baseline = {}

    def write(self, world, outcome, world_run=None, counters=None):
        # ``stats`` is cumulative per world; another world starts from zero.
        baseline = self._baseline if self._stats is world.stats else {}
        record = epoch_record(world, outcome, baseline)
        record.update(
            run=self.run,
            written=datetime.now().astimezone().isoformat(timespec="seconds"),
            world_run=world_run,
            counters=counters or {},
        )
        line = json.dumps(record, ensure_ascii=False, allow_nan=False)
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "a", encoding="utf-8", newline="\n") as output:
            output.write(line + "\n")
        self._stats = world.stats
        self._baseline = {key: world.stats.get(key, 0) for key in STATS}
        return record
