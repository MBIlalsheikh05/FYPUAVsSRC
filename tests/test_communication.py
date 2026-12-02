"""Unit tests for the 915 MHz link model and Agent 3 (communication recovery).

Run from the repository root:
    venv\\Scripts\\python.exe tests\\test_communication.py
"""

import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.agents.communication_recovery import CommunicationRecoveryAgent  # noqa: E402
from src.simulation.comm_harness import jammer, run_comm  # noqa: E402
from src.simulation.link915 import (  # noqa: E402
    DEFAULT_SETTINGS, Link915, RadioConfig, fspl_db, packet_error_rate, thermal_noise_dbm,
)

HOVER_1_5KM = lambda t: (8.5, 0.0)   # 1.5 km from a jammer at (10, 0); 8.5 km from the GCS
JAM = lambda t: 20 <= t < 200


def test_link_physics():
    assert abs(float(fspl_db(1.0, 915.0)) - 91.67) < 0.05
    cfg = RadioConfig()
    assert abs(thermal_noise_dbm(cfg, 64) - thermal_noise_dbm(cfg, 32) - 3.01) < 0.01  # halving rate = +3 dB
    per = packet_error_rate(cfg, np.array([20, 12, 9, 6, 0]), False)
    assert np.all(np.diff(per) > 0) and abs(per[2] - 0.5) < 1e-9          # monotonic, 50 % at S50
    assert packet_error_rate(cfg, 9.0, True) < 0.5                          # FEC adds margin


def test_clean_link_within_10km():
    r = run_comm(lambda t: (10.0, 0.0), 120, seed=1)
    assert r["pdr"].mean() >= 0.99


def test_range_limited_raises_power():
    r = run_comm(lambda t: (25.0, 0.0), 60, seed=2)
    assert r["tx"][-1] > DEFAULT_SETTINGS.tx_power_dbm
    assert r["pdr"].mean() >= 0.99


def test_partial_band_afh():
    static = run_comm(HOVER_1_5KM, 260, [jammer("partial")], JAM, seed=4, strategy="static")
    agent = run_comm(HOVER_1_5KM, 260, [jammer("partial")], JAM, seed=4)
    assert static["pdr"][20:200].mean() < 0.6
    assert agent["pdr"][40:200].mean() >= 0.95                       # restored after AFH
    assert agent["channels"][60] < 50                                # jammed block excluded
    assert agent["channels"][-1] == 50 and agent["pdr"][215:].mean() > 0.99  # re-admitted afterwards


def test_follower_needs_faster_hopping():
    afh = run_comm(HOVER_1_5KM, 220, [jammer("follower")], JAM, seed=4, strategy="afh_only")
    agent = run_comm(HOVER_1_5KM, 220, [jammer("follower")], JAM, seed=4)
    assert afh["pdr"][20:200].mean() < 0.3                           # channel exclusion cannot help
    assert agent["dwell"][100] < 50                                  # dwell shortened
    assert agent["pdr"][100:200].mean() > 0.9


def test_barrage_close_in_is_lost_and_recommends_rtb():
    agent = CommunicationRecoveryAgent()
    link = Link915([jammer("barrage")], seed=6)
    settings, states, recs = DEFAULT_SETTINGS, [], []
    for t in range(90):
        meas, _ = link.step((9.8, 0.0), (0.0, 0.0), {"J1": t >= 10}, settings)
        out = agent.step(meas)
        settings = agent.settings
        states.append(out["link_state"])
        recs.append(out["recommendation"])
    assert "LOST" in states
    assert recs[-1]["level"] == "critical" and "return to base" in recs[-1]["text"]


def test_rekey_after_lost_link_recovers():
    r = run_comm(lambda t: (9.8, 0.0), 160, [jammer("barrage")], lambda t: 10 <= t < 60, seed=6)
    assert "LOST" in set(r["state"])
    assert r["key_epoch"][-1] == 2 and r["state"][-1] == "NOMINAL"


def test_reproducible_and_no_truth_in_agent_input():
    a = run_comm(HOVER_1_5KM, 120, [jammer("random_hop")], JAM, seed=9)
    b = run_comm(HOVER_1_5KM, 120, [jammer("random_hop")], JAM, seed=9)
    assert np.array_equal(a["pdr"], b["pdr"]) and list(a["action"]) == list(b["action"])
    meas, truth = Link915([jammer("partial")], seed=1).step((9, 0), (0, 0), {"J1": True}, DEFAULT_SETTINGS)
    allowed = {"rssi_dbm", "noise_dbm", "snr_db", "packets_tx", "packets_rx", "throughput_kbps", "scan_dbm", "settings"}
    assert set(meas) == allowed, set(meas) - allowed
    assert not set(meas) & set(truth)


def test_agent_beats_static_everywhere():
    for mode in ("partial", "random_hop", "follower", "barrage"):
        s = run_comm(HOVER_1_5KM, 200, [jammer(mode)], JAM, seed=11, strategy="static")["pdr"][20:200].mean()
        a = run_comm(HOVER_1_5KM, 200, [jammer(mode)], JAM, seed=11)["pdr"][20:200].mean()
        print(f"    {mode:10s} PDR under jamming: static {s:.3f} -> Agent 3 {a:.3f}")
        assert a >= s


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for test in tests:
        test()
        print(f"PASS {test.__name__}")
    print(f"\n{len(tests)} communication tests passed.")
