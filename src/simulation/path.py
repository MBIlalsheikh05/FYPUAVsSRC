"""True UAV flight paths (2-D, constant altitude, constant speed).

Angles here use the math convention: heading 0 = east, counter-clockwise
positive, radians. The console shows compass headings (0 = north, clockwise);
use `compass_deg()` to convert.

Route paths fly straight legs joined by coordinated-turn arcs. The arc radius
comes from the speed and a bank angle: r = v^2 / (g * tan(bank)). Without
arcs the heading would change instantly at each waypoint, which a simulated
IMU would see as an impossible acceleration.
"""

import math

G = 9.81


def compass_deg(heading_rad):
    return (90.0 - math.degrees(heading_rad)) % 360.0


def turn_radius_m(speed_mps, bank_deg=30.0):
    return speed_mps ** 2 / (G * math.tan(math.radians(bank_deg)))


class RoutePath:
    """Polyline route (km) flown at constant speed with filleted corners."""

    def __init__(self, points_km, speed_kmh, bank_deg=30.0):
        self.speed = speed_kmh / 3.6  # m/s
        pts = [(x * 1000.0, y * 1000.0) for x, y in points_km]
        pts = [p for i, p in enumerate(pts) if i == 0 or p != pts[i - 1]]
        self.elements = []  # ("line", start, end, length) | ("arc", center, r, a0, sweep, length)
        self.legs = []      # waypoint index most recently reached, per element
        self._leg = 0
        r_nominal = turn_radius_m(self.speed, bank_deg)

        if len(pts) < 2:
            self.elements.append(("line", pts[0], pts[0], 0.0))
            self.legs.append(0)
        else:
            current = pts[0]
            for i in range(1, len(pts) - 1):
                self._leg = i - 1
                a, b, c = pts[i - 1], pts[i], pts[i + 1]
                d1 = _unit(b[0] - a[0], b[1] - a[1])
                d2 = _unit(c[0] - b[0], c[1] - b[1])
                turn = _wrap(math.atan2(d2[1], d2[0]) - math.atan2(d1[1], d1[0]))
                if abs(turn) < 1e-6:
                    self._line(current, b)
                    current = b
                    continue
                # tangent distance limited to half of each adjacent leg
                leg1 = math.dist(a, b) / 2 if i - 1 > 0 else math.dist(a, b)
                leg2 = math.dist(b, c) / 2 if i + 1 < len(pts) - 1 else math.dist(b, c)
                r = min(r_nominal, min(leg1, leg2) / max(math.tan(abs(turn) / 2), 1e-9))
                t = r * math.tan(abs(turn) / 2)
                p_in = (b[0] - d1[0] * t, b[1] - d1[1] * t)
                p_out = (b[0] + d2[0] * t, b[1] + d2[1] * t)
                self._line(current, p_in)
                side = 1.0 if turn > 0 else -1.0  # left turn: centre on the left
                normal = (-d1[1] * side, d1[0] * side)
                center = (p_in[0] + normal[0] * r, p_in[1] + normal[1] * r)
                a0 = math.atan2(p_in[1] - center[1], p_in[0] - center[0])
                self.elements.append(("arc", center, r, a0, turn, r * abs(turn)))
                self.legs.append(i)
                current = p_out
            self._leg = len(pts) - 2
            self._line(current, pts[-1])
            if not self.elements:
                self.elements.append(("line", pts[0], pts[0], 0.0))
                self.legs.append(0)

        self.length = sum(e[-1] for e in self.elements)
        last = next((e for e in reversed(self.elements) if e[-1] > 0), self.elements[-1])
        self._final_heading = self._element_state(last, last[-1])[2]

    def _line(self, p, q):
        length = math.dist(p, q)
        if length > 1e-9:
            self.elements.append(("line", p, q, length))
            self.legs.append(self._leg)

    @staticmethod
    def _element_state(e, s):
        if e[0] == "line":
            _, p, q, length = e
            f = s / length if length else 0.0
            heading = math.atan2(q[1] - p[1], q[0] - p[0])
            return p[0] + f * (q[0] - p[0]), p[1] + f * (q[1] - p[1]), heading, 0.0
        _, center, r, a0, sweep, length = e
        direction = 1.0 if sweep > 0 else -1.0
        angle = a0 + direction * s / r
        x, y = center[0] + r * math.cos(angle), center[1] + r * math.sin(angle)
        heading = angle + direction * math.pi / 2
        return x, y, heading, direction / r

    def state(self, t):
        """(x_m, y_m, heading_rad, speed_mps, curvature, last_waypoint_reached) at time t seconds."""
        s = min(self.speed * t, self.length)
        moving = self.speed * t < self.length
        for index, e in enumerate(self.elements):
            if s <= e[-1] or index == len(self.elements) - 1:
                x, y, h, k = self._element_state(e, min(s, e[-1]))
                leg = self.legs[index]
                if not moving:
                    h, k, leg = self._final_heading, 0.0, len(self.legs) and max(self.legs) + 1
                return x, y, h, (self.speed if moving else 0.0), k, leg
            s -= e[-1]


class OrbitPath:
    """Counter-clockwise loiter orbit around a centre (km)."""

    def __init__(self, center_km, radius_km, speed_kmh):
        self.cx, self.cy = center_km[0] * 1000.0, center_km[1] * 1000.0
        self.r = radius_km * 1000.0
        self.speed = speed_kmh / 3.6

    def state(self, t):
        angle = self.speed * t / self.r
        x = self.cx + self.r * math.cos(angle)
        y = self.cy + self.r * math.sin(angle)
        return x, y, angle + math.pi / 2, self.speed, 1.0 / self.r, None


def _unit(dx, dy):
    n = math.hypot(dx, dy)
    return (dx / n, dy / n) if n else (1.0, 0.0)


def _wrap(angle):
    return (angle + math.pi) % (2 * math.pi) - math.pi
