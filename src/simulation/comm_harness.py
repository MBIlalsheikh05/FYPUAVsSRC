"""Stand-alone 915 MHz link simulation for Agent 3 tests and evaluation.

Closed loop: each second the link is simulated with the radio settings the
agent chose on the previous second, the agent receives only the modem
measurements, and returns new settings. Strategies:
  * "agent"    - Agent 3 full recovery ladder
  * "afh_only" - ablation: only adaptive frequency hopping (channel exclusion)
  * "static"   - no mitigation (default radio settings throughout)
"""

import numpy as np

from src.agents.communication_recovery import CommConfig, CommunicationRecoveryAgent
from src.simulation.link915 import DEFAULT_SETTINGS, JammerRF, Link915, default_coverage

AFH_ONLY = CommConfig(retries=0)


def run_comm(uav_pos, duration_s, jammers=(), jam_on=lambda t: True, gcs=(0.0, 0.0),
             seed=0, strategy="agent", threat_cue=lambda t: False):
    """uav_pos(t) -> (x_km, y_km). jammers: JammerRF list. Returns per-second arrays."""
    link = Link915(list(jammers), seed)
    if strategy == "static":
        agent = None
    else:
        agent = CommunicationRecoveryAgent(AFH_ONLY if strategy == "afh_only" else CommConfig())
        if strategy == "afh_only":
            agent._build_ladder = lambda m, scan, per: ["afh"]  # ablation: AFH is the only mitigation
    settings = DEFAULT_SETTINGS
    rows = []
    for t in range(int(duration_s)):
        active = {j.id: bool(jam_on(t)) for j in jammers}
        meas, truth = link.step(uav_pos(t), gcs, active, settings)
        if agent is not None:
            out = agent.step(meas, threat_cue(t))
            settings = agent.settings
            state, action = out["link_state"], out["recovery"]["action"]
        else:
            state, action = "-", "-"
        rows.append({
            "t": t,
            "pdr": meas["packets_rx"] / meas["packets_tx"],
            "expected_pdr": 1.0 - truth["per"],
            "baseline_pdr": 1.0 - truth["baseline_per"],
            "throughput_kbps": meas["throughput_kbps"],
            "rssi": meas["rssi_dbm"], "snr": meas["snr_db"],
            "state": state, "action": action,
            "channels": len(settings.hop_set), "dwell": settings.dwell_ms,
            "tx": settings.tx_power_dbm, "rate": settings.air_rate_kbps, "fec": settings.fec,
            "key_epoch": agent.key_epoch if agent else 1,
        })
    return {k: np.array([r[k] for r in rows]) for k in rows[0]}


def jammer(mode, x_km=10.0, y_km=0.0, radius_km=3.0, coverage=None):
    return JammerRF("J1", x_km, y_km, radius_km, mode, coverage if coverage is not None else default_coverage(mode))
