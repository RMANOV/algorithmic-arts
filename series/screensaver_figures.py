"""Historical geometry for the v11 line renderer and three-body initial states."""

from importlib import import_module
import math
import random

early = import_module("02_screensaver")
classic = import_module("09_screensaver")
hsv_to_hex = classic.hsv_to_hex


class ConcentricRings:
    """Wide, nested rings that unfold about different axes through one center."""

    name = "Concentric Rings"
    _hold = 0.85
    _unfold = 4.25
    _distance = 4.0
    _samples = tuple(
        (math.cos(i * math.tau / 72), math.sin(i * math.tau / 72)) for i in range(72)
    )
    # Radius, hue, initial tilt and angular speed, from outermost to innermost.
    _bands = (
        (1.00, 0.75, 0.15, 0.08),
        (0.87, 0.52, 0.36, 0.16),
        (0.74, 0.66, 0.67, 0.23),
        (0.61, 0.49, 0.85, 0.29),
        (0.48, 0.86, 0.71, 0.39),
        (0.35, 0.10, 0.94, 0.48),
    )

    def __init__(self):
        self.elapsed = 0.0
        sectors = list(range(len(self._bands)))
        directions = [1, -1] * (len(sectors) // 2)
        random.shuffle(sectors)
        random.shuffle(directions)
        offset = random.uniform(0.0, math.tau)
        angles = [
            offset + (sector + random.uniform(-0.19, 0.19)) * math.pi / len(sectors)
            for sector in sectors
        ]
        self.axes = tuple((math.cos(angle), math.sin(angle)) for angle in angles)
        self.directions = tuple(directions)

    def update(self, dt):
        self.elapsed += max(0.0, dt)

    def _orientation(self):
        moving = max(0.0, self.elapsed - self._hold)
        ramp = min(1.0, moving / self._unfold)
        unfold = ramp * ramp * (3.0 - 2.0 * ramp)
        # Integral of the eased speed keeps acceleration smooth beyond the ramp.
        spin_time = self._unfold * ramp**3 * (1.0 - 0.5 * ramp) + max(
            0.0, moving - self._unfold
        )
        return tuple(
            direction * (tilt * unfold + speed * spin_time)
            for (_, _, tilt, speed), direction in zip(self._bands, self.directions)
        )

    def get_lines(self, cx, cy, size):
        strips = []
        distance = self._distance
        for (radius, hue, _, _), (ax, ay), tilt in zip(
            self._bands, self.axes, self._orientation()
        ):
            cosine, sine = math.cos(tilt), math.sin(tilt)
            inner, outer = radius - 0.052, radius + 0.052
            light = abs(0.24 * ay * sine + 0.30 * ax * sine + 0.92 * cosine)
            points = []
            for u, v in self._samples:
                # Rodrigues rotation of a unit circle about the band's planar axis.
                along = (ax * u + ay * v) * (1.0 - cosine)
                x = u * cosine + ax * along
                y = v * cosine + ay * along
                z = (ax * v - ay * u) * sine
                mid_scale = size * radius * distance / (distance - radius * z)
                inner_scale = size * inner * distance / (distance - inner * z)
                outer_scale = size * outer * distance / (distance - outer * z)
                span = outer_scale - inner_scale
                points.append(
                    (
                        cx + x * mid_scale,
                        cy - y * mid_scale,
                        z * radius,
                        x * span,
                        -y * span,
                    )
                )

            for index, first in enumerate(points):
                x1, y1, z1, rx1, ry1 = first
                x2, y2, z2, rx2, ry2 = points[(index + 1) % len(points)]
                dx, dy = x2 - x1, y2 - y1
                radial_width = abs(dx * (ry1 + ry2) - dy * (rx1 + rx2)) / max(
                    0.001, 2 * math.hypot(dx, dy)
                )
                width = max(1, round(radial_width + 0.008 * size))
                depth = (z1 + z2) / 2
                u, v = self._samples[index]
                glint = (1.0 + u * u - v * v) / 2
                shade = hue + 0.076 * v + 0.024 * depth
                face = hsv_to_hex(shade, 0.71, 0.43 + 0.23 * light + 0.22 * glint)
                strips.append((depth, (x1, y1, x2, y2, face, width)))

        strips.sort(key=lambda strip: strip[0])
        return [line for _, line in strips]


# These two v05 scenes were removed after the first release (83d27c6).
class MetatronsCube:
    """Metatron's Cube sacred geometry"""

    name = "Metatron's Cube"
    num_lines = 200

    def __init__(self):
        self.t = 0.0
        self.hue_offset = 0.0
        self.rot = 0.0

    def update(self):
        self.t += 0.006
        self.rot += 0.004
        self.hue_offset += 0.003

    def get_edges(self, width, height):
        try:
            cx, cy = width / 2, height / 2
            max_r = min(width, height) * 0.4
            edges = []

            # 13 circles of Fruit of Life positions
            positions = [(0, 0)]  # Center
            for ring in range(2):
                r = max_r * (0.33 + ring * 0.33)
                n = 6
                for i in range(n):
                    a = self.rot + i * 2 * math.pi / n + ring * math.pi / 6
                    positions.append((r * math.cos(a), r * math.sin(a)))

            # Draw circles
            circle_r = max_r * 0.12
            for pi, (px, py) in enumerate(positions):
                hue = (pi / len(positions) + self.hue_offset) % 1.0
                n_seg = 16
                for i in range(n_seg):
                    a1 = i * 2 * math.pi / n_seg
                    a2 = (i + 1) * 2 * math.pi / n_seg
                    x1 = cx + px + circle_r * math.cos(a1)
                    y1 = cy + py + circle_r * math.sin(a1)
                    x2 = cx + px + circle_r * math.cos(a2)
                    y2 = cy + py + circle_r * math.sin(a2)
                    edges.append((x1, y1, x2, y2, hsv_to_hex(hue, 0.6, 0.5), 1))

            # Connect all points (Metatron's lines)
            for i in range(len(positions)):
                for j in range(i + 1, len(positions)):
                    x1, y1 = cx + positions[i][0], cy + positions[i][1]
                    x2, y2 = cx + positions[j][0], cy + positions[j][1]
                    dist = math.hypot(
                        positions[j][0] - positions[i][0],
                        positions[j][1] - positions[i][1],
                    )
                    hue = ((i + j) / 26 + self.hue_offset) % 1.0
                    alpha = max(0.3, 1 - dist / (max_r * 1.5))
                    edges.append((x1, y1, x2, y2, hsv_to_hex(hue, 0.7, alpha * 0.7), 1))

            return edges
        except Exception:
            return []


class ToroidalKnot:
    """3D Torus knot visualization"""

    name = "Toroidal Knot"
    num_lines = 500

    def __init__(self):
        self.t = 0.0
        self.hue_offset = 0.0
        self.p = random.choice([2, 3, 5])  # Winds around torus
        self.q = random.choice([3, 5, 7])  # Winds through hole
        self.angle_x = self.angle_y = 0.0
        self.points = []

    def update(self):
        self.t += 0.02
        self.angle_x += 0.005
        self.angle_y += 0.007
        self.hue_offset += 0.004

        # Generate new point
        R, r = 1.0, 0.4
        phi = self.t
        x = (R + r * math.cos(self.q * phi)) * math.cos(self.p * phi)
        y = (R + r * math.cos(self.q * phi)) * math.sin(self.p * phi)
        z = r * math.sin(self.q * phi)
        self.points.append((x, y, z))
        if len(self.points) > 450:
            self.points = self.points[-450:]

    def get_edges(self, width, height):
        try:
            cx, cy = width / 2, height / 2
            size = min(width, height) * 0.22
            edges = []
            cosa, sina = math.cos(self.angle_x), math.sin(self.angle_x)
            cosb, sinb = math.cos(self.angle_y), math.sin(self.angle_y)

            for i in range(1, len(self.points)):
                x1, y1, z1 = self.points[i - 1]
                x2, y2, z2 = self.points[i]

                # Rotate
                y1, z1 = y1 * cosa - z1 * sina, y1 * sina + z1 * cosa
                y2, z2 = y2 * cosa - z2 * sina, y2 * sina + z2 * cosa
                x1, z1 = x1 * cosb - z1 * sinb, x1 * sinb + z1 * cosb
                x2, z2 = x2 * cosb - z2 * sinb, x2 * sinb + z2 * cosb

                # Project
                d = 4.0
                s1, s2 = d / (d - z1), d / (d - z2)
                px1, py1 = cx + x1 * s1 * size, cy - y1 * s1 * size
                px2, py2 = cx + x2 * s2 * size, cy - y2 * s2 * size

                t = i / len(self.points)
                hue = (t + self.hue_offset) % 1.0
                edges.append(
                    (px1, py1, px2, py2, hsv_to_hex(hue, 0.85, 0.4 + t * 0.55), 3)
                )

            return edges
        except Exception:
            return []


def _adapt(scene_type):
    """Use the original frame-based update and full-window projection."""

    class LegacyFigure:
        name = scene_type.name

        def __init__(self):
            self.scene = scene_type()
            self.resize(1280, 800)

        def resize(self, width, height):
            self.width, self.height = width, height
            if hasattr(self.scene, "resize"):
                self.scene.resize(width, height)

        def on_motion(self, event):
            if hasattr(self.scene, "on_motion"):
                self.scene.on_motion(event)

        def update(self, dt):
            self.scene.update()

        def get_lines(self, cx, cy, size):
            return self.scene.get_edges(self.width, self.height)

    LegacyFigure.__name__ = scene_type.__name__
    return LegacyFigure


# The later v09 class definitions include several figures omitted from its playlist.
# Put the requested polyhedra first, then use the latest edition of each other scene.
_pinned = (
    classic.GeodesicSphere,
    classic.Tesseract,
    classic.Cell24,
    classic.Hyperdodecahedron,
)
_other_figures = [
    scene
    for scene in vars(classic).values()
    if isinstance(scene, type)
    and hasattr(scene, "name")
    and hasattr(scene, "get_edges")
    and scene not in _pinned
]
LEGACY_FIGURES = tuple(
    _adapt(scene)
    for scene in (
        *_pinned,
        *_other_figures,
        early.Spirograph3D,
        early.LissajousKnot,
        early.ToroidalHelix,
        early.AlgorithmicMandala,
        ToroidalKnot,
        MetatronsCube,
    )
)


def _satellite_state(separation, speed):
    phase = random.uniform(0.0, math.tau)
    x, y = math.cos(phase), math.sin(phase)
    return [separation * x, separation * y], [-speed * y, speed * x]


class RandomThreeBodyMixin:
    """Choose bound starting states for the v10 equal-mass gravity integrator."""

    def _reset(self):
        self.orbit = random.choice(("figure-eight", "triangle", "binary"))
        self.orbit_duration = 150.0
        if self.orbit == "figure-eight":
            self.pos = [
                [-0.97000436, 0.24308753],
                [0.97000436, -0.24308753],
                [0.0, 0.0],
            ]
            self.vel = [
                [0.466203685, 0.43236573],
                [0.466203685, 0.43236573],
                [-0.93240737, -0.86473146],
            ]
        elif self.orbit == "triangle":
            # Lagrange's rotating triangle, started at an apsis of its elliptic orbit.
            radius = random.uniform(0.85, 1.3)
            speed = math.sqrt(1 / (math.sqrt(3) * radius)) * random.uniform(0.8, 1.05)
            speed *= random.choice((-1, 1))
            phase = random.uniform(0, math.tau)
            angles = [phase + i * math.tau / 3 for i in range(3)]
            self.pos = [[radius * math.cos(a), radius * math.sin(a)] for a in angles]
            self.vel = [[-speed * math.sin(a), speed * math.cos(a)] for a in angles]
            # Equal-mass Lagrange orbits amplify roundoff over long integrations.
            self.orbit_duration = 18.0
        else:
            # Jacobi coordinates: inner two-body relative orbit and a wider orbit
            # of the third body about their barycentre. Total momentum is zero.
            inner_sep = random.uniform(0.40, 0.66)
            outer_sep = random.uniform(2.25, 2.65)
            inner_speed = math.sqrt(2 / inner_sep) * random.uniform(0.86, 1.03)
            inner_speed *= random.choice((-1, 1))
            outer_speed = math.sqrt(3 / outer_sep) * random.uniform(0.98, 1.04)
            inner_pos, inner_vel = _satellite_state(inner_sep, inner_speed)
            outer_pos, outer_vel = _satellite_state(outer_sep, outer_speed)
            self.pos = self._barycentric(inner_pos, outer_pos)
            self.vel = self._barycentric(inner_vel, outer_vel)
        self.trails = [[], [], []]
        self.age = 0.0

    @staticmethod
    def _barycentric(inner, outer):
        return [
            [sign * i / 2 - o / 3 for i, o in zip(inner, outer)] for sign in (-1, 1)
        ] + [[2 * o / 3 for o in outer]]
