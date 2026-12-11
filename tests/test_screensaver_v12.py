"""Regression coverage for the append-only v12 scene and its live observation."""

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
FRAME = 1 / v11.v10.CONFIG["fps"]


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

    def test_mirror_is_exact_and_the_missing_coordinate_distinguishes(self):
        scene = OneTrace()
        for _ in range(900):  # 30 s of frames: the live integration, not the opening
            scene.update(FRAME)
        self.assertEqual(len(scene.trail), scene._trail)
        self.assertTrue(all(a == (-b[0], -b[1], b[2]) for a, b in scene.trail))
        xs = [a[0] for a, _ in scene.trail]
        self.assertGreater(max(xs), 7.0)
        self.assertLess(min(xs), -7.0)

    def test_every_frame_advances_the_trace_and_redraws_it(self):
        scene = OneTrace()
        opening = tuple(scene.trail)
        drawn = scene.get_lines(640, 420, 288)
        scene.update(FRAME)
        a, b = opening[-1]
        for _ in range(scene._substeps):
            a, b = OneTrace._rk4(a), OneTrace._rk4(b)
        self.assertEqual(tuple(scene.trail), (*opening[1:], (a, b)))
        self.assertNotEqual(scene.get_lines(640, 420, 288), drawn)

    def test_reveal_cycle_and_window_geometry_stay_in_pool(self):
        scene = OneTrace()
        self.assertFalse(scene.revealed)
        scene.update(6.99)
        self.assertFalse(scene.revealed)
        self.assertEqual(scene.unfolded, 0.0)
        scene.update(0.02)
        self.assertTrue(scene.revealed)
        self.assertTrue(0.0 < scene.unfolded < 1.0)
        scene.update(scene._unfold)
        self.assertEqual(scene.unfolded, 1.0)
        scene.update(9.0 - scene._unfold)
        self.assertFalse(scene.revealed)

        scene = OneTrace()
        opened, counts = [], set()
        for frame in range(1, 571):  # 19 s: one trace, unfolding, two worlds, folding
            scene.update(FRAME)
            opened.append(scene.unfolded)
            if frame % 4:
                continue
            for width, height in ((480, 320), (1280, 800), (2560, 1440)):
                size = min(width, height) * 0.36
                lines = scene.get_lines(width / 2, height / 2 + 20, size)
                counts.add(len(lines))
                xs = [x for line in lines for x in (line[0], line[2])]
                ys = [y for line in lines for y in (line[1], line[3])]
                self.assertTrue(all(map(math.isfinite, xs + ys)))
                self.assertTrue(0 <= min(xs) <= max(xs) <= width)
                self.assertTrue(0 <= min(ys) <= max(ys) <= height)
                self.assertTrue(all(line[5] > 0 for line in lines))
        # One trace; then two worlds and the chord between their states.
        self.assertEqual(counts, {scene._trail + 6, 2 * scene._trail + 8})
        self.assertLessEqual(max(counts), v11.v10.CONFIG["max_lines"])
        self.assertEqual((opened[0], max(opened), opened[-1]), (0.0, 1.0, 0.0))
        steps = [abs(after - before) for before, after in zip(opened, opened[1:])]
        self.assertLessEqual(max(steps), FRAME / scene._unfold + 1e-12)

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
