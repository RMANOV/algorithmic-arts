"""One Trace, Two Worlds: a Lorenz observation and its missing coordinate."""

from functools import lru_cache
import math


class OneTraceTwoWorlds:
    """One shared z(t); a signed x distinguishes the two mirror states."""

    name = "One Trace, Two Worlds"
    step = 0.005
    _period = 16.0
    _reveal_at = 7.0

    def __init__(self):
        self.elapsed = 0.0
        self.manual_reveal = None
        self.samples = self._samples()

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
    def _samples(cls):
        a, b = (1.0, 1.0, 1.0), (-1.0, -1.0, 1.0)
        rows = [(0.0, a, b)]
        for i in range(1, 4801):
            a, b = cls._rk4(a), cls._rk4(b)
            if i % 6 == 0:
                rows.append((i * cls.step, a, b))
        return tuple(rows)

    def update(self, dt):
        self.elapsed += max(0.0, dt)

    @property
    def revealed(self):
        if self.manual_reveal is not None:
            return self.manual_reveal
        return self.elapsed % self._period >= self._reveal_at

    def toggle_reveal(self):
        self.manual_reveal = not self.revealed

    def get_lines(self, cx, cy, size):
        # The existing renderer supplies window-relative size and its line pool.
        # Design coordinates are relative to its canvas center, not to the screen.
        def pos(x, y):
            return cx + x * size, cy + y * size

        def segment(a, b, color, width=1):
            return (*pos(*a), *pos(*b), color, width)

        def strip(points, color, width=1):
            return [segment(a, b, color, width) for a, b in zip(points, points[1:])]

        def trace(t, z):
            return -1.24 + 1.13 * t / 24, 0.63 - 1.11 * z / 52

        def phase(x, z):
            return 0.66 + 0.49 * x / 22, 0.63 - 1.11 * z / 52

        def marker(point, color):
            x, y = point
            r = 0.017
            return strip(
                [(x - r, y), (x, y - r), (x + r, y), (x, y + r), (x - r, y)], color, 2
            )

        grid, muted = "#323441", "#554b5a"
        ivory, copper = "#f0ddba", "#df956d"
        lines = [
            segment((-1.24, -0.51), (-1.24, 0.63), grid),
            segment((0, -0.55), (0, 0.68), grid),
        ]
        for y in (0.63, 0.41, 0.19, -0.03, -0.25, -0.47):
            lines.append(segment((-1.24, y), (-0.11, y), grid))
        lines.extend(strip([trace(t, a[2]) for t, a, _ in self.samples], ivory, 2))

        t, a, b = self.samples[100]  # t=3: same z, opposite and nonzero x
        tx, ty = trace(t, a[2])
        for i in range(19):
            y = -0.51 + 0.06 * i
            lines.append(segment((tx, y), (tx, y + 0.025), muted))
        lines.extend(marker((tx, ty), ivory))
        if self.revealed:
            for i in range(19):
                y = -0.51 + 0.06 * i
                lines.append(segment((0.66, y), (0.66, y + 0.025), muted))
            lines.extend(
                strip([phase(a[0], a[2]) for _, a, _ in self.samples], "#ad9d83")
            )
            lines.extend(
                strip([phase(b[0], b[2]) for _, _, b in self.samples], "#a96f58")
            )
            pa, pb = phase(a[0], a[2]), phase(b[0], b[2])
            lines.append(segment(pa, pb, muted))
            lines.extend(marker(pa, ivory))
            lines.extend(marker(pb, copper))
        else:
            # Empty observation, not an invented third trajectory.
            circle = [
                (
                    0.66 + 0.35 * math.cos(i * math.tau / 64),
                    0.07 + 0.35 * math.sin(i * math.tau / 64),
                )
                for i in range(65)
            ]
            lines.extend(
                segment(circle[i], circle[i + 1], muted) for i in range(0, 64, 2)
            )
            lines.extend(
                strip(
                    [
                        (0.62, -0.01),
                        (0.64, -0.04),
                        (0.69, -0.04),
                        (0.71, -0.01),
                        (0.70, 0.03),
                        (0.66, 0.06),
                        (0.66, 0.11),
                    ],
                    ivory,
                    2,
                )
            )
            lines.extend(marker((0.66, 0.17), copper))
        return lines
