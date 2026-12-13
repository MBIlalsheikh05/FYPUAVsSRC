"""Smoke tests for the simulation engine and orchestrator.

Run from the repository root:
    venv\\Scripts\\python.exe tests\\test_simulation.py
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.orchestration.orchestrator import Orchestrator  # noqa: E402
from src.simulation.engine import SimulationEngine  # noqa: E402
from src.simulation.recordings import get_store  # noqa: E402
from src.simulation.scenario import Scenario, validate_recordings  # noqa: E402

STORE = get_store()
ORCH = Orchestrator()
BENIGN_LEVEL = ORCH.by_id["agent1"].agent.metadata["training"]["filter_noise_threshold_dbm"]


def load(name):
    return Scenario(**json.loads((ROOT / "scenarios" / f"{name}.json").read_text()))


def run(scenario):
    engine = SimulationEngine(scenario, STORE, ORCH, BENIGN_LEVEL)
    ticks = list(engine.ticks())
    return ticks, engine.final_report()


def test_presets_validate():
    for path in sorted((ROOT / "scenarios").glob("*.json")):
        scenario = Scenario(**json.loads(path.read_text()))
        validate_recordings(scenario, STORE)


def test_all_agents_online_and_decision_made():
    ticks, _ = run(load("constant-jammer-corridor"))
    for tick in ticks:
        for agent_id in ("agent1", "agent2", "agent3", "agent4"):
            assert tick["agents"][agent_id]["status"] == "ONLINE"
        assert tick["decision"]["status"] == "DECIDED"
        assert tick["decision"]["action"] and tick["decision"]["severity"] in ("LOW", "MEDIUM", "HIGH")


def test_offline_agent_reports_no_decision():
    from src.orchestration.agents import OfflineAgent, default_agents
    agents = default_agents()[:3] + [OfflineAgent("agent4", "AGENT-4", "Decision & Coordination", "offline test")]
    orch = Orchestrator(agents)
    engine = SimulationEngine(load("rapid-timeline-test"), STORE, orch, BENIGN_LEVEL)
    tick = next(engine.ticks())
    assert tick["agents"]["agent4"] == {"status": "OFFLINE", "output": None}
    assert tick["decision"]["status"] == "NO DECISION"


def test_gps_denied_corridor_navigation():
    ticks, report = run(load("gps-denied-corridor"))
    modes = [t["agents"]["agent2"]["output"]["nav_mode"] for t in ticks]
    assert "INS ONLY" in modes and modes[-1] != "INS ONLY"
    nav = report["navigation"]
    assert len(nav["outages"]) == 1
    o = nav["outages"][0]
    assert 60 <= o["duration_s"] <= 130, o
    assert o["end_error_m"] < o["end_hold_error_m"], o          # better than freezing at last fix
    assert o["recovery_s"] is not None and o["recovery_s"] <= 15
    assert all("x_km" in t["agents"]["agent2"]["output"] for t in ticks)
    print(f"    GPS-denied corridor: outage {o['duration_s']:.0f} s, end error {o['end_error_m']:.1f} m "
          f"(95% bound {o['end_a95_m']:.0f} m) vs last-fix hold {o['end_hold_error_m']:.0f} m, "
          f"recovery {o['recovery_s']:.0f} s")


def test_runs_are_independent():
    _, r1 = run(load("gps-denied-corridor"))
    _, r2 = run(load("gps-denied-corridor"))
    assert r1["navigation"] == r2["navigation"], "Agent 2 state must reset between runs"


def test_corridor_zone_and_detection():
    ticks, report = run(load("constant-jammer-corridor"))
    in_zone = [t for t in ticks if t["condition"]["kind"] == "jamming"]
    assert in_zone, "UAV never entered the jammer zone"
    assert all(t["condition"]["recording"] == "constant_jammer_gaussian_20db.csv" for t in in_zone)
    for t in in_zone:  # zone membership matches geometry
        assert ((t["uav"]["x"] - 15) ** 2 + (t["uav"]["y"] - 10) ** 2) ** 0.5 <= 3.5 + 1e-9
    assert len(report["episodes"]) == 1
    assert report["episodes"][0]["first_alarm_delay_s"] is not None
    assert report["completed"]


def test_timeline_phases():
    ticks, report = run(load("rapid-timeline-test"))
    assert len(ticks) == 120 + 90 + 60 + 90 + 60
    assert ticks[0]["condition"]["kind"] == "benign"
    assert ticks[120]["condition"]["recording"] == "constant_jammer_gaussian_20db.csv"
    assert ticks[300]["condition"]["recording"] == "random_jammer_saw_tooth_dynamic_gain.csv"
    assert len(report["episodes"]) == 2


def test_fast_agent1_path_matches_assess():
    adapter = ORCH.by_id["agent1"]
    cols = adapter.feature_columns
    keys = ["attack_detected", "predicted_class", "attack_probability", "benign_probability", "confidence"]
    for recording in ("data_benign_2.csv", "constant_jammer_gaussian_10db.csv", "reactive_jammer_cos_NLOS.csv"):
        for row in STORE.rows(recording)[::40]:
            fast = adapter.step({"link_row": row})
            ref = adapter.agent.assess({c: row[c] for c in cols})
            assert all(fast[k] == ref[k] for k in keys), (recording, fast, ref)


def test_invalid_scenario_rejected():
    try:
        Scenario(name="bad", mode="map", waypoints=[{"x": 1, "y": 1}])
    except ValueError:
        pass
    else:
        raise AssertionError("map scenario with one waypoint was accepted")

    scenario = Scenario(name="bad rec", mode="timeline",
                        phases=[{"duration_ticks": 5, "condition": "data_benign_2.csv"}])
    try:
        validate_recordings(scenario, STORE)
    except ValueError:
        pass
    else:
        raise AssertionError("benign file accepted as a jamming phase")


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for test in tests:
        test()
        print(f"PASS {test.__name__}")
    print(f"\n{len(tests)} tests passed.")

    print("\nPreset summaries:")
    for path in sorted((ROOT / "scenarios").glob("*.json")):
        _, r = run(Scenario(**json.loads(path.read_text())))
        far = r["benign"]["false_alarm_rate"]
        det = r["jamming"]["detection_rate"]
        delay = r["mean_detection_delay_s"]
        print(f"  {r['scenario']:30s} ticks={r['ticks']:5d} dist={r['distance_km']:5.1f} km  "
              f"FAR={'-' if far is None else f'{far:.3f}'}  detection={'-' if det is None else f'{det:.3f}'}  "
              f"episodes={len(r['episodes'])} detected={r['episodes_detected']}  "
              f"mean delay={'-' if delay is None else f'{delay:.0f}s'}")
