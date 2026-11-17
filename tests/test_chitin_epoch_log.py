import contextlib
import importlib
import io
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "CHITIN"))

epoch_log = importlib.import_module("epoch_log")
learned_empire = importlib.import_module("learned_empire")
local_ooda_gui = importlib.import_module("local_ooda_gui")


def new_world(seed=4821):
    return learned_empire.LearnedImperialWorld(seed=seed, auto=False, learning=False)


def read_lines(directory):
    files = sorted(Path(directory).glob("chitin-epochs-*.jsonl"))
    return [
        json.loads(line)
        for path in files
        for line in path.read_text(encoding="utf-8").splitlines()
    ]


class EpochRecordTests(unittest.TestCase):
    def test_record_describes_the_ending_epoch(self):
        world = new_world()
        for _ in range(120):
            world.step()
        record = epoch_log.epoch_record(world, "manual_epoch")
        self.assertEqual(record["format"], "chitin.epoch.v1")
        self.assertEqual(record["seed"], 4821)
        self.assertEqual(record["episode"], 1)
        self.assertEqual(record["outcome"], "manual_epoch")
        self.assertIsNone(record["winner"])
        self.assertEqual(record["tick"], world.tick)
        self.assertEqual(record["epoch_ticks"], 120)
        self.assertEqual(len(record["factions"]), 6)
        self.assertEqual(sum(f["alive"] for f in record["factions"]), len(world.agents))
        self.assertEqual(
            sum(f["hunters"] for f in record["factions"]),
            sum(a.trophic == "hunter" for a in world.agents),
        )
        self.assertEqual(record["stats"]["deaths"], world.stats["deaths"])
        json.dumps(record, allow_nan=False)

    def test_winner_is_named(self):
        world = new_world()
        world.terminal_winner = 3
        record = epoch_log.epoch_record(world, "winner")
        self.assertEqual(record["winner"], 3)
        self.assertEqual(record["winner_name"], world.factions[3].name)


class EpochLogTests(unittest.TestCase):
    def test_nothing_is_written_before_the_first_record(self):
        with tempfile.TemporaryDirectory() as directory:
            epoch_log.EpochLog(Path(directory) / "not-yet-created")
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_one_line_per_epoch_with_per_epoch_statistics(self):
        with tempfile.TemporaryDirectory() as directory:
            log = epoch_log.EpochLog(Path(directory) / "epochs")
            world = new_world()
            for _ in range(200):
                world.step()
            first_births = world.stats["births"]
            log.write(world, "manual_epoch", 1, {"counts": {"evaluations": 7}})
            world.advance_episode()
            for _ in range(200):
                world.step()
            log.write(world, "manual_epoch", 1)
            first, second = read_lines(Path(directory) / "epochs")
        self.assertEqual(first["stats"]["births"], first_births)
        self.assertEqual(
            second["stats"]["births"], world.stats["births"] - first_births
        )
        self.assertEqual((first["episode"], second["episode"]), (1, 2))
        self.assertEqual(second["epoch_ticks"], 200)
        self.assertEqual(first["counters"], {"counts": {"evaluations": 7}})
        self.assertEqual(first["run"], second["run"])
        self.assertEqual(first["world_run"], 1)

    def test_a_new_world_starts_from_its_own_zero(self):
        with tempfile.TemporaryDirectory() as directory:
            log = epoch_log.EpochLog(directory)
            first = new_world(seed=4821)
            for _ in range(150):
                first.step()
            log.write(first, "extinct", 1)
            second = new_world(seed=4822)
            for _ in range(150):
                second.step()
            log.write(second, "manual_epoch", 2)
            records = read_lines(directory)
        self.assertEqual(records[1]["seed"], 4822)
        self.assertEqual(
            records[1]["stats"]["mined_metal"],
            round(second.stats["mined_metal"], 3),
        )


class WindowHookTests(unittest.TestCase):
    """The hook is exercised without a Tk window."""

    def bare_app(self, log):
        app = local_ooda_gui.OodaApp.__new__(local_ooda_gui.OodaApp)
        app.epoch_log = log
        app._world_run = 3
        app.journal = SimpleNamespace(evaluations=11, outcomes={"observed": 9})
        return app

    def test_the_window_writes_no_file_by_default(self):
        self.assertIsNone(local_ooda_gui.OodaApp.epoch_log)
        self.assertIsNone(learned_empire.LearnedEmpireApp.epoch_log)
        app = self.bare_app(None)
        self.assertEqual(app._record_epoch(new_world(), "winner"), "")

    def test_the_window_records_its_counters(self):
        with tempfile.TemporaryDirectory() as directory:
            app = self.bare_app(epoch_log.EpochLog(directory))
            self.assertEqual(app._record_epoch(new_world(), "winner"), "")
            (record,) = read_lines(directory)
        self.assertEqual(record["world_run"], 3)
        self.assertEqual(
            record["counters"], {"evaluations": 11, "outcomes": {"observed": 9}}
        )

    def test_a_failing_log_is_dropped_and_never_raised(self):
        with tempfile.TemporaryDirectory() as directory:
            app = self.bare_app(epoch_log.EpochLog(blocked_directory(directory)))
            note = app._record_epoch(new_world(), "winner")
        self.assertIn("EPOCH LOG STOPPED", note)
        self.assertIsNone(app.epoch_log)
        self.assertTrue(app.epoch_log_error)
        self.assertEqual(app._record_epoch(new_world(), "winner"), "")


def blocked_directory(directory):
    """A path no directory can be created at: a file is already there."""
    blocker = Path(directory) / "occupied"
    blocker.write_text("a file where the directory should be")
    return blocker


class EpochEndTests(unittest.TestCase):
    """The N and R keys and the extinction branch, driven without a Tk window."""

    def app(self, log):
        app = local_ooda_gui.OodaApp.__new__(local_ooda_gui.OodaApp)
        app.epoch_log = log
        app._world_run = 1
        app.journal = SimpleNamespace(
            evaluations=0, outcomes={}, cutoff=lambda tick, label: None
        )
        app.world = new_world()
        app._new_world = lambda seed, max_agents, episode_ticks: new_world(seed)
        app._set_context = lambda world: None
        app._motion = lambda: None
        app.draw = lambda: None
        app._activity_revision = 0
        app._notice, app._notice_until = "", 0.0
        # what frame() looks at before it ends an epoch
        app.closed, app.running, app._visible, app.error = False, True, True, None
        app.root = SimpleNamespace(state=lambda: "normal")
        return app

    def end_by_extinction(self, app):
        app.world._imperial_done = True
        with mock.patch.object(
            local_ooda_gui.engine.BattleApp, "frame", return_value=None
        ):
            app.frame()

    def test_the_n_and_r_keys_record_the_epoch_they_end(self):
        for key, outcome in (("n", "manual_epoch"), ("r", "manual_reset")):
            with self.subTest(key=key), tempfile.TemporaryDirectory() as directory:
                app = self.app(epoch_log.EpochLog(directory))
                app._key(SimpleNamespace(keysym=key))
                (record,) = read_lines(directory)
                self.assertEqual((record["outcome"], record["seed"]), (outcome, 4821))
                self.assertEqual((app._notice, app.epoch_log_error), ("", ""))
                self.assertEqual(app.world.seed, 4821 + (key == "r"))

    def test_a_log_that_fails_on_the_n_or_r_key_is_named(self):
        for key in ("n", "r"):
            with self.subTest(key=key), tempfile.TemporaryDirectory() as directory:
                app = self.app(epoch_log.EpochLog(blocked_directory(directory)))
                app._key(SimpleNamespace(keysym=key))
                self.assertIsNone(app.epoch_log)
                self.assertEqual(app._notice, "EPOCH LOG STOPPED")
                self.assertGreater(app._notice_until, time.perf_counter())
                self.assertTrue(app.epoch_log_error)

    def test_without_a_log_the_keys_leave_the_notice_alone(self):
        for key in ("n", "r"):
            with self.subTest(key=key):
                app = self.app(None)
                app._key(SimpleNamespace(keysym=key))
                self.assertEqual((app._notice, app._notice_until), ("", 0.0))

    def test_an_extinct_world_is_recorded_before_it_is_replaced(self):
        with tempfile.TemporaryDirectory() as directory:
            app = self.app(epoch_log.EpochLog(directory))
            self.end_by_extinction(app)
            (record,) = read_lines(directory)
        self.assertEqual(
            (record["outcome"], record["winner"], record["seed"]),
            ("extinct", None, 4821),
        )
        self.assertEqual(app.world.seed, 4822)
        self.assertEqual(app._notice, "WORLD 4821 EXTINCT  ·  NEW WORLD 4822")

    def test_a_log_that_fails_at_extinction_is_named_in_the_notice(self):
        with tempfile.TemporaryDirectory() as directory:
            app = self.app(epoch_log.EpochLog(blocked_directory(directory)))
            self.end_by_extinction(app)
        self.assertIsNone(app.epoch_log)
        self.assertEqual(
            app._notice,
            "WORLD 4821 EXTINCT  ·  NEW WORLD 4822  ·  EPOCH LOG STOPPED",
        )


class HeadlessFlagTests(unittest.TestCase):
    def run_main(self, *arguments):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = learned_empire.main(list(arguments))
        return code, output.getvalue()

    def test_an_unfinished_headless_epoch_writes_nothing(self):
        with tempfile.TemporaryDirectory() as directory:
            code, printed = self.run_main("--steps", "20", "--epoch-log-dir", directory)
            self.assertEqual(code, 0)
            self.assertIn("tick 20", printed)
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_a_finished_headless_epoch_is_recorded_once(self):
        with tempfile.TemporaryDirectory() as directory:
            code, _ = self.run_main("--steps", "60000", "--epoch-log-dir", directory)
            records = read_lines(directory)
        self.assertEqual(code, 0)
        self.assertEqual(len(records), 1)
        record = records[0]
        self.assertIn(record["outcome"], ("winner", "extinct"))
        self.assertEqual(record["outcome"] == "winner", record["winner"] is not None)
        self.assertEqual(record["epoch_ticks"], record["tick"])
        self.assertIn("evaluations", record["counters"]["counts"])

    def test_a_directory_that_cannot_be_used_is_refused_at_the_start(self):
        errors = io.StringIO()
        with tempfile.TemporaryDirectory() as directory:
            blocker = blocked_directory(directory)
            with (
                contextlib.redirect_stderr(errors),
                self.assertRaises(SystemExit) as stop,
            ):
                learned_empire.main(["--steps", "5", "--epoch-log-dir", str(blocker)])
        self.assertEqual(stop.exception.code, 2)
        self.assertIn("--epoch-log-dir cannot be used", errors.getvalue())

    def test_a_finished_headless_epoch_is_reported_even_if_the_log_fails(self):
        errors = io.StringIO()
        with (
            tempfile.TemporaryDirectory() as directory,
            mock.patch.object(
                epoch_log.EpochLog, "write", side_effect=OSError("disk full")
            ),
            contextlib.redirect_stderr(errors),
        ):
            code, printed = self.run_main(
                "--steps", "60000", "--epoch-log-dir", directory
            )
        self.assertEqual(code, 0)
        self.assertIn("tick ", printed)
        self.assertIn("epoch log not written: disk full", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
