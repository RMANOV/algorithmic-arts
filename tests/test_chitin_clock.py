"""Native Tk clock layout and day rollover without changing model time."""

import importlib.util
from datetime import datetime
from pathlib import Path
import sys
import tkinter as tk
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / "CHITIN" / "battle_evolution.py"
SPEC = importlib.util.spec_from_file_location("chitin_clock_test", SOURCE)
chitin = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = chitin
SPEC.loader.exec_module(chitin)


class FakeDateTime(datetime):
    current = datetime(2026, 10, 28, 23, 59, 59)

    @classmethod
    def now(cls, tz=None):
        return cls.current


class ClockTests(unittest.TestCase):
    def setUp(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tk display unavailable: {error}")
        root.withdraw()
        self.app = chitin.BattleApp(root=root, max_agents=6)
        self.addCleanup(self.app.close)
        self.app.running = False
        root.after_cancel(self.app._after)
        self.app._after = None
        root.geometry("800x560+10000+10000")
        root.deiconify()
        FakeDateTime.current = datetime(2026, 10, 28, 23, 59, 59)

    def test_clock_layout_and_paused_rollover(self):
        app, root = self.app, self.app.root
        with patch("datetime.datetime", FakeDateTime):
            for width, height in ((800, 560), (1280, 800), (1920, 1080)):
                with self.subTest(width=width, height=height):
                    root.geometry(f"{width}x{height}+10000+10000")
                    root.update()
                    app.draw()
                    app.view.draw(
                        app.world,
                        app.canvas.winfo_width(),
                        app.canvas.winfo_height(),
                        focus_uid=app.world.agents[0].uid,
                        overlay=True,
                    )
                    root.update()
                    for label in (app.clock_label, app.date_label):
                        self.assertLessEqual(
                            label.winfo_reqwidth(), app.clock_frame.winfo_width()
                        )
                        self.assertLessEqual(
                            label.winfo_y() + label.winfo_height(),
                            app.clock_frame.winfo_height(),
                        )
                    self.assertLessEqual(
                        app.clock_label.winfo_y() + app.clock_label.winfo_height(),
                        app.date_label.winfo_y(),
                    )
                    self.assertEqual(root.winfo_height(), max(644, height))
                    self.assertEqual(
                        app.canvas.winfo_height(),
                        root.winfo_height() - app.clock_frame.winfo_height(),
                    )
                    cards = []
                    for item in app.canvas.find_all():
                        if app.canvas.itemcget(item, "state") == "hidden":
                            continue
                        kind = app.canvas.type(item)
                        box = app.canvas.bbox(item)
                        if kind == "text" and box:
                            self.assertGreaterEqual(box[0], 0)
                            self.assertGreaterEqual(box[1], 0)
                            self.assertLessEqual(box[2], app.canvas.winfo_width())
                            self.assertLessEqual(box[3], app.canvas.winfo_height())
                        elif (
                            kind == "rectangle"
                            and app.canvas.itemcget(item, "fill") == "#08111b"
                        ):
                            cards.append(box)
                    self.assertTrue(cards)
                    self.assertLess(cards[0][3], app.canvas.winfo_height() - 76)
            self.assertEqual(app.clock_label.cget("text"), "23:59:59")
            self.assertEqual(app.date_label.cget("text"), "Wednesday, 28 October 2026")
            FakeDateTime.current = datetime(2026, 10, 29, 0, 0, 0)
            app.draw()
            self.assertEqual(app.clock_label.cget("text"), "00:00:00")
            self.assertEqual(app.date_label.cget("text"), "Thursday, 29 October 2026")


if __name__ == "__main__":
    unittest.main()
