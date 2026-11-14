"""Agent 2 - Navigation Recovery Agent (v1): GPS/INS extended Kalman filter.

Keeps a navigation solution when GPS is jammed:
  * fuses IMU (10 Hz) and GPS (1 Hz) in an 8-state EKF while GPS is healthy;
  * monitors GPS quality itself (fix, satellites, C/N0, innovation gate) and
    switches to INS-only prediction when GPS is lost or untrustworthy;
  * uses Agent 1's jamming alarm only as an early-warning cue (stricter gate),
    because Agent 1 detects Wi-Fi link jamming, not GPS jamming;
  * reports its uncertainty and a recommendation (Agent 4 makes decisions).

Model (2-D, constant altitude; nav frame x = east, y = north, metres;
heading psi from east, counter-clockwise):
  state x = [px, py, vx, vy, psi, b_ax, b_ay, b_g]
  predict:  psi' = psi + (w - b_g) dt
            a_n  = R(psi) (f - b_a)
            v'   = v + a_n dt
            p'   = p + v dt + 0.5 a_n dt^2
            biases: random walk
  update:   z = [px, py, vx, vy] from GPS, Joseph-form covariance update.
The agent never sees the true position.
"""

import math
from dataclasses import dataclass

import numpy as np

from src.simulation.sensors import GpsConfig, ImuConfig

INS_ONLY = "INS ONLY"
GPS_INS = "GPS/INS"
GPS_DEGRADED = "GPS DEGRADED"
CHI2_95_2DOF = 5.991


@dataclass(frozen=True)
class NavConfig:
    imu: ImuConfig = ImuConfig()          # assumed sensor specification (filter tuning)
    gps: GpsConfig = GpsConfig()
    gate_normal: float = 18.47            # chi-square 4 dof, 99.9 %
    gate_cued: float = 13.28              # chi-square 4 dof, 99 %  (Agent 1 alarm active)
    reacquire_fixes: int = 3              # good epochs required before trusting GPS again
    reject_reset: int = 5                 # consecutive rejections of a healthy GPS -> re-initialise
    drift_limit_m: float = 150.0          # 95 % error bound that triggers a hold/RTB recommendation
    degraded_hysteresis_db: float = 3.0   # leave GPS DEGRADED only above cn0_degraded + this
    init_heading_sigma: float = math.radians(5.0)
    init_vel_sigma: float = 0.5


def _rot(psi):
    c, s = math.cos(psi), math.sin(psi)
    return np.array([[c, -s], [s, c]])


def _drot(psi):
    c, s = math.cos(psi), math.sin(psi)
    return np.array([[-s, -c], [c, -s]])


class GpsInsEkf:
    def __init__(self, cfg, position, velocity, heading, pos_sigma):
        self.cfg = cfg
        self.x = np.array([*position, *velocity, heading, 0.0, 0.0, 0.0], dtype=float)
        imu = cfg.imu
        self.P = np.diag([
            pos_sigma ** 2, pos_sigma ** 2,
            cfg.init_vel_sigma ** 2, cfg.init_vel_sigma ** 2,
            cfg.init_heading_sigma ** 2,
            imu.accel_bias_sigma ** 2, imu.accel_bias_sigma ** 2,
            imu.gyro_bias_sigma ** 2,
        ])

    def predict(self, dt, f_meas, w_meas):
        imu = self.cfg.imu
        px, py, vx, vy, psi, bax, bay, bg = self.x
        u = np.asarray(f_meas) - np.array([bax, bay])
        R, dR = _rot(psi), _drot(psi)
        a_n = R @ u

        x = self.x.copy()
        x[0:2] = [px + vx * dt + 0.5 * a_n[0] * dt * dt, py + vy * dt + 0.5 * a_n[1] * dt * dt]
        x[2:4] = [vx + a_n[0] * dt, vy + a_n[1] * dt]
        x[4] = (psi + (w_meas - bg) * dt + math.pi) % (2 * math.pi) - math.pi

        F = np.eye(8)
        F[0:2, 2:4] = np.eye(2) * dt
        F[0:2, 4] = 0.5 * dt * dt * (dR @ u)
        F[0:2, 5:7] = -0.5 * dt * dt * R
        F[2:4, 4] = dt * (dR @ u)
        F[2:4, 5:7] = -dt * R
        F[4, 7] = -dt

        # noise inputs: accel white (2), gyro white (1), bias random walks (3)
        G = np.zeros((8, 6))
        G[0:2, 0:2] = -0.5 * dt * dt * R
        G[2:4, 0:2] = -dt * R
        G[4, 2] = -dt
        G[5:8, 3:6] = np.eye(3)
        Qn = np.diag([
            imu.accel_noise ** 2, imu.accel_noise ** 2, imu.gyro_noise ** 2,
            imu.accel_bias_walk ** 2 * dt, imu.accel_bias_walk ** 2 * dt, imu.gyro_bias_walk ** 2 * dt,
        ])
        self.x = x
        self.P = F @ self.P @ F.T + G @ Qn @ G.T

    def innovation(self, z, pos_sigma, vel_sigma):
        H = np.zeros((4, 8))
        H[0:4, 0:4] = np.eye(4)
        Rm = np.diag([pos_sigma ** 2] * 2 + [vel_sigma ** 2] * 2)
        y = np.asarray(z, dtype=float) - H @ self.x
        S = H @ self.P @ H.T + Rm
        nis = float(y @ np.linalg.solve(S, y))
        return H, Rm, y, S, nis

    def update(self, H, Rm, y, S):
        K = self.P @ H.T @ np.linalg.inv(S)
        self.x = self.x + K @ y
        self.x[4] = (self.x[4] + math.pi) % (2 * math.pi) - math.pi
        I_KH = np.eye(8) - K @ H
        self.P = I_KH @ self.P @ I_KH.T + K @ Rm @ K.T

    def position_cov(self):
        return self.P[0:2, 0:2]


class NavigationRecoveryAgent:
    def __init__(self, cfg=NavConfig(), initial_position=None, initial_heading=None):
        self.cfg = cfg
        self.ekf = None
        self.initial_position = initial_position  # mission-plan fallback (metres)
        self.initial_heading = initial_heading
        self.mode = INS_ONLY
        self.last_accept_t = None
        self.good_streak = 0
        self.reject_streak = 0
        self.gps_trusted = False
        self.degraded = False
        self.t = 0.0
        self.events = []

    # -------------------------------------------------------------- helpers
    def _initialise(self, gps):
        cfg = self.cfg
        if gps and gps["fix"]:
            pos, vel, sigma = gps["position"], gps["velocity"], gps["pos_sigma"]
            speed = math.hypot(*vel)
            heading = math.atan2(vel[1], vel[0]) if speed > 2.0 else (self.initial_heading or 0.0)
            self.gps_trusted = True
        elif self.initial_position is not None:
            pos, vel, sigma = self.initial_position, (0.0, 0.0), 50.0
            heading = self.initial_heading or 0.0
        else:
            return False
        self.ekf = GpsInsEkf(cfg, pos, vel, heading, sigma)
        return True

    def _gps_usable(self, gps):
        cfg = self.cfg.gps
        return bool(gps and gps["fix"] and gps["satellites"] >= 4 and gps["cn0"] >= cfg.cn0_track)

    def _event(self, level, message):
        self.events.append({"level": level, "message": message})

    # -------------------------------------------------------------- step
    def step(self, imu_samples, gps, threat_cue=False, dt_tick=1.0):
        """Process one tick: IMU samples since the last tick, then this tick's GPS epoch."""
        self.events = []
        self.t += dt_tick if self.ekf is not None else 0.0

        if self.ekf is None:
            if not self._initialise(gps):
                return self._report(gps, threat_cue, accepted=False)
            self.last_accept_t = self.t if self.gps_trusted else None
            return self._report(gps, threat_cue, accepted=self.gps_trusted)

        for dt, f, w in imu_samples:
            self.ekf.predict(dt, f, w)

        accepted = False
        usable = self._gps_usable(gps)
        if not usable:
            if self.gps_trusted:
                self._event("warning", f"GPS lost (C/N0 {gps['cn0']:.0f} dB-Hz, {gps['satellites']} sats) — INS ONLY")
            self.gps_trusted = False
            self.good_streak = 0
        else:
            self.good_streak += 1
            if not self.gps_trusted and self.good_streak >= self.cfg.reacquire_fixes:
                self.gps_trusted = True
                self._event("good", f"GPS reacquired after {self.outage_s():.0f} s outage")
            if self.gps_trusted:
                accepted = self._try_update(gps, threat_cue)

        if accepted:
            self.last_accept_t = self.t
        return self._report(gps, threat_cue, accepted)

    def _try_update(self, gps, threat_cue):
        cfg = self.cfg
        z = [*gps["position"], *gps["velocity"]]
        H, Rm, y, S, nis = self.ekf.innovation(z, gps["pos_sigma"], gps["vel_sigma"])
        gate = cfg.gate_cued if threat_cue else cfg.gate_normal
        if nis > gate:
            self.reject_streak += 1
            self._event("warning", f"GPS fix rejected by integrity gate (NIS {nis:.1f} > {gate:.1f})")
            if self.reject_streak >= cfg.reject_reset and gps["cn0"] >= cfg.gps.cn0_degraded:
                keep = self.ekf.x[5:8].copy(), self.ekf.P[5:8, 5:8].copy()
                self._initialise(gps)
                self.ekf.x[5:8], self.ekf.P[5:8, 5:8] = keep
                self.reject_streak = 0
                self._event("warning", "Persistent disagreement with healthy GPS — navigation re-initialised on GPS")
                return True
            return False
        self.reject_streak = 0
        self.ekf.update(H, Rm, y, S)
        return True

    def outage_s(self):
        return 0.0 if self.last_accept_t is None and self.ekf is None else self.t - (self.last_accept_t or 0.0)

    # -------------------------------------------------------------- output
    def _report(self, gps, threat_cue, accepted):
        cfg = self.cfg
        gps_out = {
            "fix": bool(gps and gps["fix"]),
            "cn0": gps["cn0"] if gps else None,
            "satellites": gps["satellites"] if gps else 0,
            "accepted": bool(accepted),
        }
        if self.ekf is None:
            return {"nav_mode": "NO SOLUTION", "gps": gps_out, "threat_cue": bool(threat_cue),
                    "recommendation": {"level": "critical", "text": "No navigation solution — hold position"},
                    "events": self.events}

        # degraded flag with 2 dB hysteresis so C/N0 noise near the limit does not flicker
        if gps and gps["cn0"] is not None:
            if gps["cn0"] < cfg.gps.cn0_degraded:
                self.degraded = True
            elif gps["cn0"] > cfg.gps.cn0_degraded + cfg.degraded_hysteresis_db:
                self.degraded = False
        if not self.gps_trusted:
            mode = INS_ONLY
        elif self.degraded:
            mode = GPS_DEGRADED
        else:
            mode = GPS_INS
        if mode != self.mode and mode == INS_ONLY and not any("INS ONLY" in e["message"] for e in self.events):
            self._event("warning", "Navigation switched to INS ONLY")
        if mode == GPS_DEGRADED and self.mode == GPS_INS:
            self._event("warning", f"GPS degraded (C/N0 {gps['cn0']:.0f} dB-Hz) — measurements de-weighted")
        self.mode = mode

        P = self.ekf.position_cov()
        eigval, eigvec = np.linalg.eigh(P)
        a95 = math.sqrt(max(eigval[1], 0.0) * CHI2_95_2DOF)
        b95 = math.sqrt(max(eigval[0], 0.0) * CHI2_95_2DOF)
        angle = math.degrees(math.atan2(eigvec[1, 1], eigvec[0, 1]))
        sigma = math.sqrt(max(P[0, 0] + P[1, 1], 0.0))

        if mode == INS_ONLY:
            if a95 > cfg.drift_limit_m:
                rec = {"level": "critical",
                       "text": f"INS drift ±{a95:.0f} m (95%) exceeds {cfg.drift_limit_m:.0f} m — recommend hold position / return to base"}
            else:
                rec = {"level": "caution", "text": f"Continue on INS — est. error ±{a95:.0f} m (95%)"}
        elif mode == GPS_DEGRADED:
            rec = {"level": "caution", "text": "Continue — GPS degraded, monitoring integrity"}
        else:
            rec = {"level": "ok", "text": "Continue — GPS/INS nominal"}

        x = self.ekf.x
        return {
            "nav_mode": mode,
            "gps": gps_out,
            "x_km": round(x[0] / 1000.0, 5),
            "y_km": round(x[1] / 1000.0, 5),
            "speed_mps": round(math.hypot(x[2], x[3]), 2),
            "heading_deg": round((90.0 - math.degrees(x[4])) % 360.0, 1),
            "sigma_m": round(sigma, 2),
            "ellipse": {"a95_m": round(a95, 2), "b95_m": round(b95, 2), "angle_deg": round(angle, 1)},
            "outage_s": round(self.outage_s(), 1),
            "threat_cue": bool(threat_cue),
            "recommendation": rec,
            "events": self.events,
        }
