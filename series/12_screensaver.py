"""Spectral Geometry 12: retain v11 and append One Trace, Two Worlds."""

from importlib import import_module
import sys

from lorenz_observability import OneTraceTwoWorlds

v11 = import_module("11_screensaver")
VISUALIZATIONS = (*v11.VISUALIZATIONS, OneTraceTwoWorlds)


class ScreensaverApp(v11.ScreensaverApp):
    scenes = VISUALIZATIONS

    def __init__(self):
        super().__init__()
        self.root.bind("<KeyPress-r>", self._toggle_observation)
        self.root.bind("<KeyPress-R>", self._toggle_observation)

    def _toggle_observation(self, event=None):
        if isinstance(self.viz, OneTraceTwoWorlds):
            self.viz.toggle_reveal()
            return "break"
        return None


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(v11.v10.selftest(VISUALIZATIONS))
    ScreensaverApp().run()
