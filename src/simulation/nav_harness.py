"""Stand-alone navigation simulation: true path -> sensors -> Agent 2.

Used by the unit tests and by scripts/evaluate_navigation.py. It also runs two
baselines over the same sensor data during GPS outages:
  * last-fix hold: position frozen at the last accepted GPS fix;
  * naive dead reckoning: INS integration from the outage start, with no bias
    estimation (biases taken as zero).
"""

import math

import numpy as np

from src.agents.navigation_recovery import GpsInsEkf, NavConfig, NavigationRecoveryAgent
from src.simulation.sensors import GpsConfig, ImuConfig, SensorSuite


def run_navigation(path, duration_s, outages=(), seed=0, imu_cfg=ImuConfig(), gps_cfg=GpsConfig(),
                   nav_cfg=NavConfig(), gps_override=None):
    """Simulate `duration_s` seconds; GPS is denied during each (t0, t1) outage.

    gps_override(t, gps_dict) may modify a GPS epoch (e.g. inject a jump).
    Returns a dict of per-second arrays.
    """
    sensors = SensorSuite(seed, imu_cfg, gps_cfg)
    agent = NavigationRecoveryAgent(nav_cfg)
    n_sub = int(round(imu_cfg.rate_hz))
    rows = []
    hold = None
    naive = None

    for k in range(int(duration_s) + 1):
        t = float(k)
        states = [path.state(t - 1 + i / n_sub)[:4] for i in range(n_sub + 1)] if k else None
        x, y, h, s = path.state(t)[:4]
        vx, vy = s * math.cos(h), s * math.sin(h)
        denied = any(t0 <= t < t1 for t0, t1 in outages)
        cn0 = 15.0 if denied else gps_cfg.cn0_nominal
        gps = sensors.gps(x, y, vx, vy, cn0)
        if gps_override:
            gps = gps_override(t, gps)

        imu = sensors.imu_samples(states) if states else []
        report = agent.step(imu, gps)
        ekf = agent.ekf

        # baselines
        if report["gps"]["accepted"]:
            hold = ekf.x[0:2].copy()
            naive = None
        elif ekf is not None:
            if naive is None:
                # start from the filter state at outage onset (this tick's IMU already applied)
                naive = GpsInsEkf(nav_cfg, ekf.x[0:2], ekf.x[2:4], ekf.x[4], 1.0)
            else:
                for dt, f, w in imu:
                    _naive_predict(naive, dt, f, w)

        est = ekf.x[0:2] if ekf is not None else np.array([np.nan, np.nan])
        err = math.hypot(est[0] - x, est[1] - y)
        P = ekf.position_cov() if ekf is not None else np.full((2, 2), np.nan)
        e = np.array([est[0] - x, est[1] - y])
        rows.append({
            "t": t, "denied": denied, "mode": report["nav_mode"], "accepted": report["gps"]["accepted"],
            "error_m": err, "sigma_m": report.get("sigma_m", np.nan),
            "a95_m": report.get("ellipse", {}).get("a95_m", np.nan),
            "nees": float(e @ np.linalg.solve(P, e)) if ekf is not None else np.nan,
            "hold_error_m": math.hypot(hold[0] - x, hold[1] - y) if hold is not None else np.nan,
            "naive_error_m": (math.hypot(naive.x[0] - x, naive.x[1] - y) if naive is not None else err),
        })
    return {key: np.array([r[key] for r in rows]) for key in rows[0]}


def _naive_predict(filt, dt, f, w):
    """INS propagation with biases fixed at zero (no estimation, no covariance)."""
    px, py, vx, vy, psi = filt.x[0:5]
    c, s = math.cos(psi), math.sin(psi)
    a = (c * f[0] - s * f[1], s * f[0] + c * f[1])
    filt.x[0] = px + vx * dt + 0.5 * a[0] * dt * dt
    filt.x[1] = py + vy * dt + 0.5 * a[1] * dt * dt
    filt.x[2] = vx + a[0] * dt
    filt.x[3] = vy + a[1] * dt
    filt.x[4] = psi + w * dt
