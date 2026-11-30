"""Spectral Geometry 11. Run with --selftest for a headless render check."""

from importlib import import_module
import sys

from compact_overlay import CompactOverlay
from screensaver_figures import ConcentricRings, LEGACY_FIGURES, RandomThreeBodyMixin
from screensaver_health import ScreenHealthClient

v10 = import_module("10_screensaver")


class ThreeBodyBallet(RandomThreeBodyMixin, v10.ThreeBodyBallet):
    """The v10 Verlet integrator and trails, with a new orbit on each reset."""


VISUALIZATIONS = (
    v10.HopfFibration,
    ConcentricRings,
    ThreeBodyBallet,
    *LEGACY_FIGURES[:4],
    *v10.VISUALIZATIONS[2:],
    *LEGACY_FIGURES[4:],
)


class CapacityOverlay(CompactOverlay):
    show_capacity = True


class ScreensaverApp(v10.ScreensaverApp):
    scenes = VISUALIZATIONS
    health_client = ScreenHealthClient
    overlay_type = CapacityOverlay

    def __init__(self):
        super().__init__()
        self.canvas.bind("<Motion>", self._on_motion)

    def _resize_scene(self):
        if hasattr(self.viz, "resize"):
            self.viz.resize(self.width, self.height)

    def _switch(self, step=1):
        super()._switch(step)
        self._resize_scene()

    def _on_resize(self, event):
        super()._on_resize(event)
        self._resize_scene()

    def _on_motion(self, event):
        if hasattr(self.viz, "on_motion"):
            self.viz.on_motion(event)


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(v10.selftest(VISUALIZATIONS))
    ScreensaverApp().run()
