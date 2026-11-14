"""Simulated navigation sensors: IMU (10 Hz) and GPS receiver (1 Hz).

All values are documented assumptions for a typical consumer-grade MEMS IMU
and a civil GPS receiver. They are simulation parameters, not measurements.
Frames: navigation frame x = east, y = north (metres); body frame x = forward,
y = left; heading psi measured from east, counter-clockwise (radians).
"""

import math
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class ImuConfig:
    rate_hz: float = 10.0
    accel_noise: float = 0.02            # m/s^2, 1-sigma per sample
    accel_bias_sigma: float = 0.03       # m/s^2 (~3 mg), per-run turn-on bias
    accel_bias_walk: float = 0.0005      # m/s^2/sqrt(s)
    gyro_noise: float = math.radians(0.05)        # rad/s per sample
    gyro_bias_sigma: float = math.radians(0.01)   # rad/s (36 deg/h)
    gyro_bias_walk: float = math.radians(0.0005)  # rad/s/sqrt(s)


@dataclass(frozen=True)
class GpsConfig:
    rate_hz: float = 1.0
    cn0_nominal: float = 45.0      # dB-Hz, open sky
    cn0_noise: float = 0.8         # dB-Hz, 1-sigma
    cn0_track: float = 28.0        # dB-Hz, below this tracking / fix is lost
    cn0_degraded: float = 35.0     # dB-Hz, below this the fix is flagged degraded
    pos_sigma: float = 2.5         # m, horizontal 1-sigma per axis at nominal C/N0
    vel_sigma: float = 0.1         # m/s, 1-sigma per axis at nominal C/N0
    sats_nominal: int = 10


def gps_cn0_from_jammers(x_m, y_m, gps_zones, cfg=GpsConfig()):
    """Mean C/N0 at a position given GPS-jamming zones [(cx_m, cy_m, r_m), ...].

    Jamming power falls off with distance as in free space (20 log10 d), and
    each zone radius is defined as the distance where C/N0 drops to the
    tracking threshold: C/N0 = track + 20 log10(d / r), capped at nominal.
    """
    cn0 = cfg.cn0_nominal
    for cx, cy, r in gps_zones:
        d = max(math.hypot(x_m - cx, y_m - cy), 1.0)
        cn0 = min(cn0, cfg.cn0_track + 20.0 * math.log10(d / r))
    return cn0


def satellites_from_cn0(cn0, cfg=GpsConfig()):
    """Tracked satellites: 4 at the tracking threshold, nominal at >= 40 dB-Hz."""
    if cn0 >= cfg.cn0_track:
        n = 4 + (cfg.sats_nominal - 4) * (cn0 - cfg.cn0_track) / (40.0 - cfg.cn0_track)
        return int(min(cfg.sats_nominal, round(n)))
    return int(max(0, min(3, round(4 * (cn0 - 20.0) / (cfg.cn0_track - 20.0)))))


class SensorSuite:
    """Generates IMU samples and GPS measurements from the true motion."""

    def __init__(self, seed, imu=ImuConfig(), gps=GpsConfig()):
        self.imu_cfg, self.gps_cfg = imu, gps
        self.rng = np.random.default_rng(seed)
        self.accel_bias = self.rng.normal(0.0, imu.accel_bias_sigma, 2)
        self.gyro_bias = float(self.rng.normal(0.0, imu.gyro_bias_sigma))

    def imu_samples(self, states):
        """IMU samples between consecutive true states.

        states: list of (x, y, heading, speed) at the IMU rate, first = previous
        tick. Returns [(dt, f_body[2], omega)] whose noise-free values make the
        navigation equations reproduce the true motion.
        """
        cfg = self.imu_cfg
        dt = 1.0 / cfg.rate_hz
        out = []
        for (x0, y0, h0, s0), (_, _, h1, s1) in zip(states, states[1:]):
            v0 = np.array([s0 * math.cos(h0), s0 * math.sin(h0)])
            v1 = np.array([s1 * math.cos(h1), s1 * math.sin(h1)])
            a_nav = (v1 - v0) / dt
            c, s = math.cos(h0), math.sin(h0)
            f_body = np.array([c * a_nav[0] + s * a_nav[1], -s * a_nav[0] + c * a_nav[1]])
            omega = ((h1 - h0 + math.pi) % (2 * math.pi) - math.pi) / dt

            self.accel_bias += self.rng.normal(0.0, cfg.accel_bias_walk * math.sqrt(dt), 2)
            self.gyro_bias += float(self.rng.normal(0.0, cfg.gyro_bias_walk * math.sqrt(dt)))
            f_meas = f_body + self.accel_bias + self.rng.normal(0.0, cfg.accel_noise, 2)
            w_meas = omega + self.gyro_bias + float(self.rng.normal(0.0, cfg.gyro_noise))
            out.append((dt, f_meas, w_meas))
        return out

    def gps(self, x_m, y_m, vx, vy, cn0_mean):
        """One GPS epoch. Position/velocity are None when there is no fix."""
        cfg = self.gps_cfg
        cn0 = float(cn0_mean + self.rng.normal(0.0, cfg.cn0_noise))
        sats = satellites_from_cn0(cn0, cfg)
        fix = cn0 >= cfg.cn0_track and sats >= 4
        result = {"fix": bool(fix), "cn0": round(cn0, 1), "satellites": sats,
                  "position": None, "velocity": None, "pos_sigma": None, "vel_sigma": None}
        if fix:
            scale = 10 ** (max(0.0, cfg.cn0_nominal - cn0) / 20.0)
            ps, vs = cfg.pos_sigma * scale, cfg.vel_sigma * scale
            result.update(
                position=[x_m + float(self.rng.normal(0, ps)), y_m + float(self.rng.normal(0, ps))],
                velocity=[vx + float(self.rng.normal(0, vs)), vy + float(self.rng.normal(0, vs))],
                pos_sigma=ps, vel_sigma=vs,
            )
        return result
