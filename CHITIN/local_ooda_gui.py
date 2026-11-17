"""Interactive, explicitly experimental local-observation factorial policy."""

from __future__ import annotations

import argparse
from collections import Counter, deque
import copy
import json
from pathlib import Path
import sys
import time

import battle_evolution as engine
import local_world

LAB = Path(__file__).resolve().parent / "lab" / "causal_ooda"
sys.path.insert(0, str(LAB))
import experiment as lab

MAX_RETAINED = 256


def export_world_snapshot(snapshot):
    """Remove inactive inherited mission descriptors from a local-mode export."""
    result = copy.deepcopy(snapshot)
    imperial = result.get("imperial")
    if isinstance(imperial, dict):
        for name in (
            "strategy",
            "missions",
            "option_traces",
            "mission_events",
            "predictor_note",
        ):
            imperial.pop(name, None)
        imperial.update(
            strategy="local_ooda_experiment",
            imperial_missions_enabled=False,
            communication_enabled=False,
            inactive_legacy_mission_state_omitted=True,
        )
    return result


class LiveJournal(lab.Journal):
    """Bounded detail plus cumulative session counts, independent of world restarts."""

    def __init__(self):
        super().__init__()
        self.records = deque(maxlen=MAX_RETAINED)
        self.evaluations = 0
        self.changed = 0
        self.changed_with_effect = 0
        self.births = 0
        self.blocked_births = 0
        self.outcomes = Counter()
        self.context = {}

    def start(self, faction, uid, tick, action, predictions, energy, **metadata):
        metadata.update(self.context)
        row = super().start(faction, uid, tick, action, predictions, energy, **metadata)
        self.evaluations += 1
        self.changed += action != metadata.get("reactive_action")
        return row

    def execution(self, uid, tick, **execution):
        rows = [
            row
            for row in self.pending
            if row["uid"] == uid and row["tick"] == tick and row["execution"] is None
        ]
        super().execution(uid, tick, **execution)
        for row in rows:
            if execution.get("attempted"):
                if execution.get("successful"):
                    self.births += 1
                else:
                    self.blocked_births += 1
            effect = (
                execution.get("moved", 0) > 0
                or execution.get("mined", 0) > 0
                or execution.get("successful", False)
            )
            if row["action"] != row.get("reactive_action") and effect:
                self.changed_with_effect += 1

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

    def snapshot(self):
        completed = sum(self.outcomes.values())
        return {
            "scope": (
                "Session aggregates and bounded selected-action detail; not strategic advantage. "
                "Changed decisions compare against the separate reserve-76 control, not the other factions."
            ),
            "forecast_horizon_ticks": self.horizon,
            "evaluations": self.evaluations,
            "changed_vs_reserve_76": self.changed,
            "changed_with_observed_move_mine_or_birth": self.changed_with_effect,
            "births": self.births,
            "blocked_births": self.blocked_births,
            "outcomes": dict(self.outcomes),
            "completed": completed,
            "records_capacity": self.records.maxlen,
            "records_retained": len(self.records),
            "records_dropped": completed - len(self.records),
            "records": copy.deepcopy(list(self.records)),
            "pending_count": len(self.pending),
            "pending": copy.deepcopy(self.pending),
        }


class OodaApp(engine.BattleApp):
    """One forecast-selected faction; other factions use local reactive rules."""

    # An ``epoch_log.EpochLog``; the window writes no file unless one is set.
    epoch_log = None
    # Why the log stopped, if it did; kept for the rest of the run.
    epoch_log_error = ""

    def _epoch_counters(self):
        j = self.journal
        return {"evaluations": j.evaluations, "outcomes": dict(j.outcomes)}

    def _record_epoch(self, world, outcome):
        """Record the ending epoch; a failing log is dropped, never raised."""
        if self.epoch_log is None:
            return ""
        try:
            self.epoch_log.write(
                world, outcome, self._world_run, self._epoch_counters()
            )
        except Exception as error:
            self.epoch_log = None
            self.epoch_log_error = f"{type(error).__name__}: {error}"
            return "  ·  EPOCH LOG STOPPED"
        return ""

    def __init__(self, *args, focal_faction=0, **kwargs):
        if focal_faction not in range(6):
            raise ValueError("focal faction must be between 0 and 5")
        self.focal_faction = focal_faction
        self.journal = LiveJournal()
        self._world_run = 0
        previous = engine.BattleWorld
        engine.BattleWorld = self._new_world
        try:
            super().__init__(*args, **kwargs)
        finally:
            engine.BattleWorld = previous
        self.view = local_world.LocalView(self.ink)
        self.root.title(
            "CHITIN — LOCAL OODA EXPERIMENT | NOT VALIDATED | IMPERIAL MISSIONS OFF"
        )
        self.clock_frame.configure(height=118)
        self.metrics_label = self.tk.Label(
            self.clock_frame,
            bg=engine.VBG,
            fg="#e5edf4",
            font=(engine.VFONT, -11, "bold"),
            justify="center",
        )
        self.metrics_label.pack()

    def _new_world(self, seed, max_agents, episode_ticks):
        policy = lab.FactorialPolicy(self.focal_faction, True, True, opponent="reflex")
        world = lab.MeasuredWorld(
            seed=seed,
            max_agents=max_agents,
            episode_ticks=episode_ticks,
            auto=False,
            learning=False,
            policy=policy,
            journal=self.journal,
        )
        self._world_run += 1
        self._set_context(world)
        return world

    def _set_context(self, world):
        self.journal.context = {
            "world_run": self._world_run,
            "world_seed": world.seed,
            "world_episode": world.episode,
        }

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
            if name != "observed" and name != "death"
        )
        self.metrics_label.configure(
            text=(
                f"EXPERIMENT · FACTION {self.focal_faction} OODA / OTHER FACTIONS REACTIVE · NOT VALIDATED\n"
                f"EVALUATIONS {j.evaluations}  ·  CHANGED VS RESERVE-76 CONTROL {j.changed}  ·  CHANGED WITH MOVE/MINE/BIRTH {j.changed_with_effect}\n"
                f"BIRTHS {j.births} / BLOCKED {j.blocked_births}  ·  5-TICK OUTCOMES ALIVE {alive} / DEATH {dead} / CENSORED {censored}  ·  PENDING {len(j.pending)}"
            )
        )

    def export_json(self):
        from tkinter import filedialog

        self._activity_revision += 1
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Export this observed experiment",
            defaultextension=".json",
            initialfile=f"chitin-local-seed-{self.world.seed}-tick-{self.world.tick}.json",
            filetypes=[("Experiment JSON", "*.json")],
        )
        if path:
            try:
                payload = {
                    "format": "chitin.local-ooda-session.v1",
                    "world": {
                        "imperial_missions_enabled": False,
                        "communication_enabled": False,
                        "snapshot": export_world_snapshot(self.world.snapshot()),
                        "history": list(self.world.history),
                        "timeline": list(self.world.timeline),
                        "episodes": [
                            export_world_snapshot(item) for item in self.world.episodes
                        ],
                    },
                    "ooda_session": self.journal.snapshot(),
                }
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

    def _key(self, event):
        key = event.keysym.lower()
        if key not in ("n", "r"):
            return super()._key(event)
        self._motion()
        self._activity_revision += 1
        if key == "n":
            if self.world._in_native_step:
                return
            self.journal.cutoff(self.world.tick, "manual_epoch_censored")
            logged = self._record_epoch(self.world, "manual_epoch")
            self.world.advance_episode()
            self._set_context(self.world)
        else:
            self.journal.cutoff(self.world.tick, "manual_reset_censored")
            logged = self._record_epoch(self.world, "manual_reset")
            old = self.world
            self.world = self._new_world(
                seed=(old.seed + 1) % (2**32),
                max_agents=old.max_agents,
                episode_ticks=old.episode_ticks,
            )
        if logged:
            self._notice = "EPOCH LOG STOPPED"
            self._notice_until = time.perf_counter() + 15.0
        self.focus_uid = None
        self.credit = 0.0
        self._last = time.perf_counter()
        self.draw()

    def frame(self):
        if (
            not self.closed
            and self.running
            and self._visible
            and not self.error
            and self.root.state() != "iconic"
            and self.world._imperial_done
        ):
            old = self.world
            if old.terminal_winner is not None:
                self.journal.cutoff(old.tick, "winner_censored")
                name = old.factions[old.terminal_winner].name
                logged = self._record_epoch(old, "winner")
                old.advance_episode()
                self._set_context(old)
                self._notice = f"{name} WINS  ·  NEW EPOCH {old.episode}{logged}"
            else:
                self.journal.cutoff(old.tick, "extinction_censored")
                logged = self._record_epoch(old, "extinct")
                self.world = self._new_world(
                    seed=(old.seed + 1) % (2**32),
                    max_agents=old.max_agents,
                    episode_ticks=old.episode_ticks,
                )
                self._notice = (
                    f"WORLD {old.seed} EXTINCT  ·  NEW WORLD {self.world.seed}{logged}"
                )
            self.focus_uid = None
            self.credit = 0.0
            self._last = time.perf_counter()
            self._notice_until = time.perf_counter() + 15.0
        return super().frame()


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="CHITIN local OODA experiment; not validated"
    )
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--faction", type=int, choices=range(6), default=0)
    args = parser.parse_args(argv)
    app = OodaApp(seed=args.seed, max_agents=60, focal_faction=args.faction)
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
