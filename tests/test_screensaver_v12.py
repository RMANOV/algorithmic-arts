"""Regression coverage for the append-only v12 scene and its observation."""

from importlib import import_module
import math
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "series"))

v11 = import_module("11_screensaver")
v12 = import_module("12_screensaver")
OneTrace = v12.OneTraceTwoWorlds


class ScreensaverV12Tests(unittest.TestCase):
    def test_only_appends_one_scene_and_inherits_old_behaviour(self):
        self.assertEqual(len(v11.VISUALIZATIONS), 61)
        self.assertEqual(v12.VISUALIZATIONS, (*v11.VISUALIZATIONS, OneTrace))
        self.assertEqual(v11.v10.CONFIG["switch_interval"], 420_000)
        for name in (
            "_on_motion",
            "_switch",
            "_auto_switch",
            "_on_resize",
            "_frame",
            "_show_details",
            "_close",
            "overlay_type",
            "health_client",
        ):
            self.assertIs(
                getattr(v12.ScreensaverApp, name), getattr(v11.ScreensaverApp, name)
            )

    def test_mirror_is_exact_and_witness_is_distinguishing(self):
        scene = OneTrace()
        self.assertEqual(len(scene.samples), 801)
        self.assertTrue(all(a == (-b[0], -b[1], b[2]) for _, a, b in scene.samples))
        t, a, b = scene.samples[100]
        self.assertEqual(t, 3.0)
        self.assertGreater(abs(a[0]), 7.0)
        self.assertEqual(a[0], -b[0])

    def test_reveal_cycle_and_window_geometry_stay_in_pool(self):
        scene = OneTrace()
        self.assertFalse(scene.revealed)
        scene.update(6.99)
        self.assertFalse(scene.revealed)
        scene.update(0.02)
        self.assertTrue(scene.revealed)
        for width, height in ((480, 320), (1280, 800), (2560, 1440)):
            size = min(width, height) * 0.36
            lines = scene.get_lines(width / 2, height / 2 + 20, size)
            self.assertGreater(len(lines), 2000)
            self.assertLessEqual(len(lines), v11.v10.CONFIG["max_lines"])
            for x1, y1, x2, y2, _, weight in lines:
                self.assertTrue(all(map(math.isfinite, (x1, y1, x2, y2))))
                self.assertTrue(0 <= min(x1, x2) <= max(x1, x2) <= width)
                self.assertTrue(0 <= min(y1, y2) <= max(y1, y2) <= height)
                self.assertGreater(weight, 0)
        scene.update(9.0)
        self.assertFalse(scene.revealed)

    def test_r_is_scoped_to_the_new_scene(self):
        app = v12.ScreensaverApp.__new__(v12.ScreensaverApp)
        app.root = Mock()
        with patch.object(v11.ScreensaverApp, "__init__", return_value=None):
            app.__init__()
        self.assertEqual(
            [x.args[0] for x in app.root.bind.call_args_list],
            ["<KeyPress-r>", "<KeyPress-R>"],
        )
        app.viz = Mock()
        self.assertIsNone(app._toggle_observation())
        app.viz.toggle_reveal.assert_not_called()
        app.viz = OneTrace()
        self.assertEqual(app._toggle_observation(), "break")
        self.assertTrue(app.viz.revealed)
        self.assertEqual(app._toggle_observation(), "break")
        self.assertFalse(app.viz.revealed)


if __name__ == "__main__":
    unittest.main()
