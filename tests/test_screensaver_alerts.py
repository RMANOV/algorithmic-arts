"""Exercise the observer, SQLite snapshot and v11 indicator on controlled readings."""

import hashlib
import json
import os
import sys
import tempfile
import time
import tkinter as tk
import unittest
from contextlib import ExitStack
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace
from threading import Event
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "series"))
import compact_overlay
import health_client
import local_health
import screensaver_health

v11 = import_module("11_screensaver")
GIB = 2**30


class AlertPipelineTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(local_health, "ROOT", root))
        stack.enter_context(patch.object(local_health, "DB", root / "history.sqlite3"))
        # The workstation can optionally mirror incidents to an external context DB.
        stack.enter_context(
            patch.object(local_health, "CONTEXT_DB", root / "context.db")
        )
        stack.enter_context(
            patch.object(
                local_health, "volume_identity", side_effect=lambda path, size: path[0]
            )
        )
        self.wall = 1_800_000_000.0
        clock = Mock(wraps=time)
        clock.time.side_effect = lambda: self.wall
        clock.monotonic.side_effect = lambda: self.wall
        for module in (local_health, health_client, screensaver_health):
            stack.enter_context(patch.object(module, "time", clock))
        self.observer = local_health.Observer()
        self.db = self.observer.history.conn
        self.addCleanup(self.db.close)
        self.observer.ps = Mock()
        self.observer.process_sample = lambda: []
        self.bytes_written = self.operations = self.disk_ms = 0
        self.reader = health_client.HealthClient.__new__(health_client.HealthClient)
        self.client = v11.ScreensaverApp.health_client.__new__(
            v11.ScreensaverApp.health_client
        )
        self.client._history = self.reader

    def seed_storage_trend(self, hours=54):
        # Qualifying hourly buckets with 6 GiB/day of consumption.
        hour = int(self.wall // 3600) * 3600
        for hours_ago in range(1, hours + 1):
            payload = {"n": 360, "last_free": (18 + hours_ago / 4) * GIB}
            self.db.execute(
                "INSERT INTO buckets VALUES ('hour', 'C', ?, ?)",
                (
                    hour - hours_ago * 3600,
                    json.dumps(payload),
                ),
            )
        self.db.commit()

    def sample(self, cause=None):
        self.wall += local_health.CADENCE
        self.observer.ps.cpu_percent.return_value = 95 if cause == "cpu" else 25
        available = (1 if cause == "memory" else 16) * GIB
        ram = SimpleNamespace(
            total=32 * GIB,
            available=available,
            percent=100 * (1 - available / (32 * GIB)),
        )
        self.observer.ps.virtual_memory.return_value = ram
        self.observer.ps.disk_usage.return_value = SimpleNamespace(
            total=128 * GIB, free=18 * GIB
        )

        self.operations += 1
        self.bytes_written += 128_000 if cause == "storage" else 64
        self.disk_ms += 35 if cause == "thermal" else 1
        counter = SimpleNamespace(
            read_count=0,
            write_count=self.operations,
            read_time=0,
            write_time=self.disk_ms,
            write_bytes=self.bytes_written,
        )
        self.observer.ps.disk_io_counters.return_value = {"PhysicalDrive0": counter}
        sensor = {
            "source_id": "ssd0",
            "role": "SSD C:",
            "physical": "PhysicalDrive0",
            "celsius": 76 if cause == "thermal" else 33,
        }
        self.observer.temperatures = lambda now: (
            [dict(sensor)],
            {"C:\\": "PhysicalDrive0"},
        )
        self.observer.frames = lambda now: {
            "run": "test",
            "epoch": 1,
            "scene": "scene",
            "size": (1024, 768),
            "render_ms": 85 if cause in ("cpu", "memory") else 5,
            "excess_ms": 1,
        }
        self.observer.sample()
        stored = self.db.execute(
            "SELECT value FROM latest WHERE k='snapshot'"
        ).fetchone()
        self.reader.cached = json.loads(stored[0])
        self.client._live = {
            "observed": self.wall,
            "cpu": self.observer.ps.cpu_percent.return_value,
            "memory": vars(ram),
            "volumes": [
                {"label": key, "total": 128 * GIB, "free": 18 * GIB}
                for key in ("C:", "D:")
            ],
            "temperatures": [sensor],
        }
        return self.client.snapshot()

    def raise_and_clear(self, cause, key):
        if cause == "storage":
            self.seed_storage_trend()
        for _ in range(8):
            self.sample()

        def states(snapshot):
            return {
                r.key: r.state
                for r in compact_overlay.indicators(snapshot, show_capacity=True)
            }

        for _ in range(2):
            self.assertEqual(states(self.sample(cause))[key], "OBSERVATION")
        snapshot = self.sample(cause)
        self.assertEqual(
            [k for k, v in states(snapshot).items() if v == "DANGER"], [key]
        )
        self.sample(cause)
        self.assertEqual(
            self.db.execute("SELECT domain FROM incidents").fetchall(), [(cause,)]
        )
        for _ in range(5):
            self.assertEqual(states(self.sample())[key], "DANGER")
        self.assertNotEqual(states(self.sample())[key], "DANGER")
        self.assertEqual(
            self.db.execute("SELECT COUNT(*) FROM incident_state").fetchone()[0], 0
        )
        return snapshot

    def test_cpu(self):
        self.raise_and_clear("cpu", "cpu")

    def test_storage(self):
        self.raise_and_clear("storage", "volume:C:")

    def test_storage_forecast_restarts_after_collector_outage(self):
        volume = {"segment": "C", "free": 18 * GIB, "total": 128 * GIB}
        self.seed_storage_trend()
        before = self.observer.history.forecast(volume, self.wall)
        self.assertEqual(before["status"], "measured")
        self.assertEqual(before["covered_hours"], 54)
        self.wall += 25 * 86400
        after = self.observer.history.forecast(volume, self.wall)
        self.assertEqual(after["status"], "insufficient_measured_history")
        self.assertEqual(after["covered_hours"], 0)
        self.seed_storage_trend(hours=1)
        fresh = self.observer.history.forecast(volume, self.wall)
        self.assertEqual(fresh["status"], "insufficient_measured_history")
        self.assertEqual(fresh["covered_hours"], 1)
        self.assertEqual(fresh["span_hours"], 0)

    def test_temperature(self):
        self.raise_and_clear("thermal", "thermal:ssd0")

    def test_ram(self):
        self.raise_and_clear("memory", "memory")

    def test_live_gauges_show_when_alert_assessment_is_stale(self):
        self.sample()
        self.reader.cached["observed"] -= 25 * 86400
        rows = {
            row.key: row
            for row in compact_overlay.indicators(
                self.client.snapshot(), show_capacity=True
            )
        }
        self.assertIn("GiB", rows["memory"].value)
        self.assertEqual(rows["memory"].state, "UNKNOWN")
        self.assertEqual(rows["alerts"].value, "няма текуща оценка")
        self.assertEqual(rows["alerts"].state, "OBSERVATION")
        current = compact_overlay.indicators(self.sample(), show_capacity=True)
        self.assertNotIn("alerts", [row.key for row in current])
        self.assertEqual(
            next(row.state for row in current if row.key == "memory"), "NORMAL"
        )

    def test_only_alert_cell_pulses_on_native_canvas(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No Tk display: {error}")
        root.withdraw()
        self.addCleanup(root.destroy)
        canvas = tk.Canvas(root, width=1024, height=768)
        overlay = v11.ScreensaverApp.overlay_type(canvas, 1024, 768)
        overlay.set_snapshot(self.raise_and_clear("memory", "memory"))
        for phase, color in ((0, "#ff0000"), (0.125, "#000000")):
            overlay.paint(phase)
            for row, (background, _, _) in zip(overlay.rows, overlay.items):
                self.assertEqual(
                    canvas.itemcget(background, "fill"),
                    color if row.key == "memory" else "",
                )


class ObserverWiringTests(unittest.TestCase):
    def test_checked_sensor_matches_distributed_source(self):
        sensor = Path(local_health.__file__).with_name("noadmin_temperature_sources.py")
        self.assertEqual(local_health.SENSOR_FILE, sensor)
        normalized = sensor.read_bytes().replace(b"\r\n", b"\n")
        self.assertEqual(
            hashlib.sha256(normalized).hexdigest(), local_health.SENSOR_SHA256
        )

    @unittest.skipUnless(os.name == "nt", "Windows observer lifecycle")
    def test_screensaver_starts_and_stops_its_observer(self):
        stop = Event()
        with (
            patch.object(
                local_health, "start_observer", return_value=(stop, None)
            ) as start,
            patch.object(health_client, "HealthClient") as reader,
            patch.object(
                screensaver_health, "find_spec", return_value=object(), create=True
            ),
            patch.object(screensaver_health.ScreenHealthClient, "_sample_loop"),
        ):
            client = v11.ScreensaverApp.health_client()
            try:
                start.assert_called_once_with()
                self.assertFalse(stop.is_set())
            finally:
                client.close()
            self.assertTrue(stop.is_set())
            reader.return_value.close.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
