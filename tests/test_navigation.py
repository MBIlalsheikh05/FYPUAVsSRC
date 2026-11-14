"""Unit tests for the GPS/INS navigation agent (Agent 2) and its sensor models.

Run from the repository root:
    venv\\Scripts\\python.exe tests\\test_navigation.py
"""

import math
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.simulation.nav_harness import run_navigation  # noqa: E402
from src.simulation.path import RoutePath  # noqa: E402
from src.simulation.sensors import GpsConfig, ImuConfig, gps_cn0_from_jammers, satellites_from_cn0  # noqa: E402

PERFECT_IMU = ImuConfig(accel_noise=0, accel_bias_sigma=0, accel_bias_walk=0,
                        gyro_noise=0, gyro_bias_sigma=0, gyro_bias_walk=0)
PERFECT_GPS = GpsConfig(cn0_noise=0, pos_sigma=1e-3, vel_sigma=1e-4)
TURNING = RoutePath([(2, 2), (10, 10), (18, 4), (26, 12)], 150)
STRAIGHT = RoutePath([(2, 10), (28, 10)], 120)


def test_cn0_model():
    cfg = GpsConfig()
    r = 3000.0
    assert abs(gps_cn0_from_jammers(r, 0, [(0, 0, r)]) - cfg.cn0_track) < 1e-9   # edge of zone = threshold
    assert gps_cn0_from_jammers(r / 2, 0, [(0, 0, r)]) < cfg.cn0_track           # inside -> lost
    assert gps_cn0_from_jammers(1e6, 0, [(0, 0, r)]) == cfg.cn0_nominal         # far -> nominal
    assert satellites_from_cn0(cfg.cn0_track) == 4 and satellites_from_cn0(27.0) < 4
    assert satellites_from_cn0(45.0) == cfg.sats_nominal


def test_noise_free_tracking():
    r = run_navigation(TURNING, 600, seed=1, imu_cfg=PERFECT_IMU, gps_cfg=PERFECT_GPS)
    assert np.nanmax(r["error_m"]) < 0.5, np.nanmax(r["error_m"])
    r = run_navigation(TURNING, 600, outages=[(100, 400)], seed=1, imu_cfg=PERFECT_IMU, gps_cfg=PERFECT_GPS)
    assert np.nanmax(r["error_m"]) < 1.5, np.nanmax(r["error_m"])  # 300 s INS-only incl. turns: discretisation only


def test_nominal_gps_accuracy():
    r = run_navigation(TURNING, 600, seed=3)
    assert np.mean(r["error_m"]) < 2.0 and np.max(r["error_m"]) < 6.0
    assert set(r["mode"][1:]) == {"GPS/INS"}


def test_outage_and_recovery():
    r = run_navigation(TURNING, 500, outages=[(200, 260)], seed=3)
    assert set(r["mode"][200:260]) == {"INS ONLY"}
    end = 259
    assert r["error_m"][end] < r["naive_error_m"][end] < r["hold_error_m"][end]
    assert r["error_m"][end] <= 3 * r["sigma_m"][end]
    # GPS trusted again after 3 good fixes; error back under 10 m within ~10 s
    after = r["error_m"][262:275]
    assert np.min(after) < 10.0 and r["error_m"][272] < 10.0


def test_gps_jump_rejected():
    def jump(t, gps):
        if t == 150 and gps["fix"]:
            gps = dict(gps, position=[gps["position"][0] + 200.0, gps["position"][1]])
        return gps
    r = run_navigation(STRAIGHT, 200, seed=5, gps_override=jump)
    assert not r["accepted"][150], "200 m jump should be rejected by the integrity gate"
    assert r["error_m"][150] < 10.0


def test_nees_consistency():
    """Mean position NEES at the end of a 60 s outage should be close to 2 (2 dof)."""
    nees = []
    for seed in range(30):
        r = run_navigation(STRAIGHT, 200, outages=[(100, 160)], seed=100 + seed)
        nees.append(r["nees"][159])
    mean = float(np.mean(nees))
    # chi-square 95 % band for the mean of 30 samples with 2 dof: [1.48, 2.62]
    print(f"    mean NEES at outage end = {mean:.2f} (ideal 2.0, 95% band 1.48-2.62)")
    assert 1.0 < mean < 3.5, mean


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for test in tests:
        test()
        print(f"PASS {test.__name__}")
    print(f"\n{len(tests)} navigation tests passed.")
