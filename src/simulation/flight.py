"""Closed-loop flight: the pre-planned mission plus Agent 4's HOLD and RTB.

The UAV flies at constant speed and altitude (as in `path.py`). Three modes:

MISSION  the planned path (`RoutePath` or `OrbitPath`), shifted in time by
         the total time spent holding — so if Agent 4 never intervenes the
         flight is exactly the pre-planned one.
HOLD     "safe hover", modelled as a holding orbit because the airframe flies
         at ~120 km/h with coordinated turns: a left orbit tangent to the
         current track, radius v^2 / (g tan 30 deg). Resuming waits until a
         lap ends back at the entry point, so position and heading join the
         route continuously. In timeline mode the UAV already loiters, so
         HOLD keeps the loiter.
RTB      bank-limited pursuit of the GCS. Guidance uses the *estimated*
         position (Agent 2): the true UAV steers to where its navigation
         believes base is, so navigation error becomes a real miss at base.
         Overhead base it enters a holding orbit.

All angles use the math convention of `path.py` (0 = east, CCW, radians).
"""

import math

from src.simulation.path import G, OrbitPath

MISSION, HOLD, RTB = "MISSION", "HOLD", "RTB"


def _wrap(a):
    return (a + math.pi) % (2 * math.pi) - math.pi


class Orbit:
    """Left (CCW) orbit entered tangentially at (x, y, heading) at time t0."""

    def __init__(self, x, y, h, t0, speed, radius):
        self.r, self.v, self.t0 = radius, speed, t0
        self.cx, self.cy = x - radius * math.sin(h), y + radius * math.cos(h)
        self.a0 = math.atan2(y - self.cy, x - self.cx)
        self.lap_s = 2 * math.pi * radius / speed

    def state(self, t):
        a = self.a0 + self.v * (t - self.t0) / self.r
        return (self.cx + self.r * math.cos(a), self.cy + self.r * math.sin(a),
                a + math.pi / 2, self.v, 1.0 / self.r)

    def next_lap_end(self, t):
        laps = max(1, math.ceil((t - self.t0) / self.lap_s - 1e-9))
        return self.t0 + laps * self.lap_s


class FlightController:
    def __init__(self, mission_path, speed_mps, gcs_m, bank_deg=30.0, timeline=False):
        self.path = mission_path
        self.v = speed_mps
        self.gcs = gcs_m
        self.timeline = timeline
        self.r = speed_mps ** 2 / (G * math.tan(math.radians(bank_deg)))
        self.omega_max = speed_mps / self.r
        self.mode = MISSION
        self.offset = 0.0            # time spent off the mission path (holds)
        self.orbit = None            # active HOLD orbit (map mode) or base orbit after RTB
        self.release_t = None        # when the hold orbit hands back to the route
        self.arrived = False
        self.arrived_t = None
        self.miss_m = None
        self.holds = 0
        self._rtb = None             # (x, y, h) integrated state during RTB
        self._prev_est_dist = None
        self.t = 0.0
        self.leg = None
        self.mission_done_t = None

    # ------------------------------------------------------------ state
    def _mission_state(self, t):
        x, y, h, v, k, leg = self.path.state(t - self.offset)
        self.leg = leg
        return x, y, h, v, k

    def state(self, t):
        """True (x_m, y_m, heading, speed, curvature, leg) at time t in the current mode."""
        if self.mode == MISSION:
            s = self._mission_state(t)
        elif self.mode == HOLD:
            if self.orbit is None:  # timeline: keep the loiter
                s = self._mission_state(t)
            elif self.release_t is not None and t >= self.release_t:
                self.offset += self.release_t - self.orbit.t0
                self.orbit, self.release_t, self.mode = None, None, MISSION
                s = self._mission_state(t)
            else:
                s = self.orbit.state(t)
        else:  # RTB
            s = self.orbit.state(t) if self.orbit else (*self._rtb, self.v, self._rtb_k)
        return (*s, self.leg)

    def mission_finished(self, t):
        """Map mode: the planned route has been flown to the end."""
        if self.mode != MISSION or isinstance(self.path, OrbitPath):
            return False
        return (t - self.offset) * self.path.speed >= self.path.length

    def remaining_s(self, t, est_dist_m=None):
        if self.mode == RTB:
            if self.arrived:
                return 0.0
            return (est_dist_m or 0.0) / self.v
        if isinstance(self.path, OrbitPath):
            return 0.0
        extra = 0.0
        if self.mode == HOLD and self.orbit is not None:
            extra = (self.release_t or self.orbit.next_lap_end(t)) - t
        return max(0.0, self.path.length / self.path.speed - (t - self.offset)) + extra

    # ------------------------------------------------------------ commands
    def command(self, flight_command, t):
        """Apply Agent 4's flight command at time t (start of the next tick)."""
        if self.mode == RTB:
            return  # latching
        if flight_command == RTB:
            x, y, h = self.state(t)[:3]
            self.mode, self.orbit, self.release_t = RTB, None, None
            self._rtb, self._rtb_k = (x, y, h), 0.0
        elif flight_command == HOLD:
            if self.mode == HOLD:
                self.release_t = None  # hold re-requested before release
                return
            x, y, h = self.state(t)[:3]
            self.mode = HOLD
            self.holds += 1
            if not self.timeline:
                self.orbit = Orbit(x, y, h, t, self.v, self.r)
        elif self.mode == HOLD:  # resume requested
            if self.orbit is None:
                self.mode = MISSION
            elif self.release_t is None:
                self.release_t = self.orbit.next_lap_end(t)

    # ------------------------------------------------------------ RTB guidance
    def advance_rtb(self, t0, dt, est_offset_m):
        """Integrate the RTB pursuit from t0 to t0 + dt.

        est_offset_m = (estimated - true) position at t0. The UAV steers so its
        *estimated* position heads to the GCS: target in the true frame is
        gcs - est_offset.
        """
        if self.mode != RTB or self.orbit is not None:
            return
        tx, ty = self.gcs[0] - est_offset_m[0], self.gcs[1] - est_offset_m[1]
        x, y, h = self._rtb
        desired = math.atan2(ty - y, tx - x)
        turn = max(-self.omega_max * dt, min(self.omega_max * dt, _wrap(desired - h)))
        h_mid = h + turn / 2
        x += self.v * dt * math.cos(h_mid)
        y += self.v * dt * math.sin(h_mid)
        h += turn
        self._rtb, self._rtb_k = (x, y, h), turn / dt / self.v

        est_dist = math.hypot(tx - x, ty - y)
        closing = self._prev_est_dist is None or est_dist < self._prev_est_dist
        # overhead base = closest approach of the *estimated* position to the GCS
        if est_dist <= 5.0 or (est_dist < 500.0 and not closing):
            self.arrived, self.arrived_t = True, t0 + dt
            self.miss_m = math.hypot(x - self.gcs[0], y - self.gcs[1])
            self.orbit = Orbit(x, y, h, t0 + dt, self.v, self.r)
        self._prev_est_dist = est_dist

    def info(self, t):
        hold = None
        if self.mode == HOLD and self.orbit is not None:
            hold = {"x": round(self.orbit.cx / 1000, 4), "y": round(self.orbit.cy / 1000, 4),
                    "r_km": round(self.r / 1000, 4),
                    "resume_at_s": None if self.release_t is None else round(self.release_t - t, 1)}
        elif self.mode == HOLD and isinstance(self.path, OrbitPath):  # timeline: holding on the loiter
            hold = {"x": round(self.path.cx / 1000, 4), "y": round(self.path.cy / 1000, 4),
                    "r_km": round(self.path.r / 1000, 4), "resume_at_s": None}
        return {
            "mode": self.mode,
            "hold": hold,
            "rtb": None if self.mode != RTB else {
                "arrived": self.arrived,
                "miss_m": None if self.miss_m is None else round(self.miss_m, 1),
                "orbit": None if self.orbit is None else {
                    "x": round(self.orbit.cx / 1000, 4), "y": round(self.orbit.cy / 1000, 4),
                    "r_km": round(self.r / 1000, 4)}},
        }
