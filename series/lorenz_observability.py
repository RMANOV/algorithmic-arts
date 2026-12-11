"""One Trace, Two Worlds: a live Lorenz observation and its missing coordinate."""

from collections import deque
from functools import lru_cache
from importlib import import_module
import math

v10 = import_module("10_screensaver")


class OneTraceTwoWorlds:
    """One shared z(t) flows as a trace, then unfolds into its two mirror states."""

    name = "One Trace, Two Worlds"
    step = 0.005
    _period = 16.0
    _reveal_at = 7.0
    _unfold = 2.4  # seconds to open the trace into the two worlds, or to fold it back
    _substeps = 2  # integration steps per frame
    _trail = 480  # samples kept, one per frame
    _prelude = 18.5  # time skipped: from (1, 1, 1) one lobe holds the orbit until 13.5
    _centre = 25.0  # height drawn at the canvas centre
    _scale = 30.0  # Lorenz units per size
    _half_width = 1.2  # sizes from the centre to each end of the trace

    def __init__(self):
        self.elapsed = 0.0
        self.rot = 0.0
        self.unfolded = 0.0  # 0 is the one trace, 1 the two worlds
        self.manual_reveal = None
        self.trail = deque(self._opening(), maxlen=self._trail)
        self.a, self.b = self.trail[-1]

    @staticmethod
    def _flow(q):
        x, y, z = q
        return 10 * (y - x), x * (28 - z) - y, x * y - (8 / 3) * z

    @classmethod
    def _rk4(cls, q):
        h = cls.step

        def shift(k, scale):
            return tuple(value + scale * h * rate for value, rate in zip(q, k))

        a = cls._flow(q)
        b = cls._flow(shift(a, 0.5))
        c = cls._flow(shift(b, 0.5))
        d = cls._flow(shift(c, 1))
        return tuple(
            v + h * (i + 2 * j + 2 * k + l) / 6 for v, i, j, k, l in zip(q, a, b, c, d)
        )

    @classmethod
    @lru_cache(maxsize=1)
    def _opening(cls):
        """The trail at the end of the prelude; each world is integrated on its own."""
        a, b = (1.0, 1.0, 1.0), (-1.0, -1.0, 1.0)
        rows = []
        for i in range(1, round(cls._prelude / cls.step) + 1):
            a, b = cls._rk4(a), cls._rk4(b)
            if i % cls._substeps == 0:
                rows.append((a, b))
        return tuple(rows[-cls._trail :])

    def update(self, dt):
        dt = max(0.0, dt)
        self.elapsed += dt
        self.rot += dt * 0.25
        change = dt / self._unfold
        if self.revealed:
            self.unfolded = min(1.0, self.unfolded + change)
        else:
            self.unfolded = max(0.0, self.unfolded - change)
        # Like the other integrated scenes, the system advances a fixed step per frame.
        for _ in range(self._substeps):
            self.a, self.b = self._rk4(self.a), self._rk4(self.b)
        self.trail.append((self.a, self.b))

    @property
    def revealed(self):
        if self.manual_reveal is not None:
            return self.manual_reveal
        return self.elapsed % self._period >= self._reveal_at

    def toggle_reveal(self):
        self.manual_reveal = not self.revealed

    def get_lines(self, cx, cy, size):
        ease = self.unfolded * self.unfolded * (3.0 - 2.0 * self.unfolded)  # smoothstep
        nod = 0.2 * math.sin(self.rot * 0.6)
        pace = 2.0 * self._half_width / (self._trail - 1)

        def place(q, age=0):
            # Folded, a sample lies on the scrolling trace: age across, height up.
            # Unfolded, it stands at its own (x, y, z); the worlds turn about z.
            x, y, z = q
            level = (z - self._centre) / self._scale
            flat_x = cx + size * (self._half_width - age * pace)
            flat_y = cy - size * level
            px, py, depth = v10.project_3d(
                *v10.rotate_3d(
                    x / self._scale, level, y / self._scale, ax=nod, ay=self.rot
                ),
                cx,
                cy,
                size,
            )
            return flat_x + (px - flat_x) * ease, flat_y + (py - flat_y) * ease, depth

        hue = 0.08 + 0.01 * self.elapsed
        saturation = 0.15 + 0.63 * ease
        width = v10.CONFIG["line_width"]
        count = len(self.trail)
        # The rail the observed height moves along: pen of the trace, mirror axis.
        (x1, y1, _), (x2, y2, _) = place((0.0, 0.0, 0.0)), place((0.0, 0.0, 50.0))
        lines = [(x1, y1, x2, y2, v10.hsv_to_hex(hue, 0.15, 0.3), 1)]
        heads = []
        for world in range(2 if ease else 1):  # folded, the two traces coincide
            colour = hue + 0.5 * ease * world
            prev = None
            for index, pair in enumerate(self.trail):
                px, py, depth = place(pair[world], count - 1 - index)
                if prev is not None:
                    fade = (index + 1) / count
                    value = (0.2 + 0.8 * fade) * (
                        1.0 - ease * (1.0 - v10.depth_v(depth))
                    )
                    lines.append(
                        (
                            prev[0],
                            prev[1],
                            px,
                            py,
                            v10.hsv_to_hex(colour, saturation, value),
                            1 if fade < 0.7 else width,
                        )
                    )
                prev = (px, py)
            heads.append((prev, v10.hsv_to_hex(colour, 0.3, 1.0)))
        if ease:
            # Equal heights: the chord between the two states always crosses the axis.
            (x1, y1), (x2, y2) = heads[0][0], heads[1][0]
            lines.append((x1, y1, x2, y2, v10.hsv_to_hex(hue, 0.15, 0.6 * ease), 1))
        # The observation itself: one height, whatever the hidden coordinates are.
        ox, oy, _ = place((0.0, 0.0, self.a[2]))
        r = 0.02 * size
        white = v10.hsv_to_hex(hue, 0.1, 1.0)
        diamond = ((ox - r, oy), (ox, oy - r), (ox + r, oy), (ox, oy + r), (ox - r, oy))
        lines.extend((*p, *q, white, width) for p, q in zip(diamond, diamond[1:]))
        # The two states: small crosses, as the bodies of the three-body scenes.
        for (px, py), colour in heads:
            for dx, dy in ((-4, 0), (0, -4)):
                lines.append((px + dx, py + dy, px - dx, py - dy, colour, 3))
        return lines
