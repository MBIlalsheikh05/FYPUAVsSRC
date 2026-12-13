"""Tests for Agent 4 (Decision & Coordination) and the closed-loop flight.

Run from the repository root:
    venv\\Scripts\\python.exe tests\\test_decision.py
"""

import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.agents.decision_coordination import (  # noqa: E402
    DecisionConfig, DecisionCoordinationAgent,
)
from src.orchestration.orchestrator import Orchestrator  # noqa: E402
from src.simulation.engine import SimulationEngine  # noqa: E402
from src.simulation.flight import HOLD, MISSION, RTB, FlightController  # noqa: E402
from src.simulation.path import G, RoutePath  # noqa: E402
from src.simulation.recordings import get_store  # noqa: E402
from src.simulation.scenario import Scenario  # noqa: E402


# ------------------------------------------------------------ synthetic agent outputs
def det(alarm=False, p=None):
    p = (0.9 if alarm else 0.05) if p is None else p
    return {"attack_detected": alarm, "attack_probability": p}


def nav(mode="GPS/INS", a95=5.0, x=10.0, y=10.0):
    return {"nav_mode": mode, "ellipse": {"a95_m": a95}, "x_km": x, "y_km": y, "speed_mps": 33.0}


def comm(state="NOMINAL", pdr=1.0, action="Monitoring"):
    return {"link_state": state, "pdr": pdr, "recovery": {"action": action}}


def run_agent(sequence, cfg=DecisionConfig()):
    """sequence: list of (detection, nav, comm) per second. Returns the outputs."""
    agent = DecisionCoordinationAgent(cfg, gcs_km=(3.0, 10.0))
    return [agent.step(d, n, c, float(t)) for t, (d, n, c) in enumerate(sequence)]


# ------------------------------------------------------------ rule tests
def test_nominal_continues():
    out = run_agent([(det(), nav(), comm())] * 10)
    assert all(o["action"] == "CONTINUE" and o["severity"] == "LOW" for o in out)
    assert all(o["flight_command"] == "MISSION" for o in out)


def test_agent1_alarm_alone_never_aborts():
    out = run_agent([(det(alarm=True, p=1.0), nav(), comm())] * 120)
    assert {o["action"] for o in out} == {"MONITOR"}
    assert all(o["flight_command"] == "MISSION" for o in out)


def test_degraded_link_continues_with_comm_recovery():
    out = run_agent([(det(), nav(), comm("RECOVERING", 0.7, "Adaptive hopping"))] * 10)
    assert out[-1]["action"] == "CONTINUE_COMM" and out[-1]["flight_command"] == "MISSION"


def test_gps_loss_continues_on_ins():
    out = run_agent([(det(), nav("INS ONLY", 40.0), comm())] * 10)
    assert out[-1]["action"] == "CONTINUE_INS" and out[-1]["rule"] == "R5"


def test_link_lost_holds_then_rtb_after_timeout():
    cfg = DecisionConfig(hold_timeout_s=30)
    out = run_agent([(det(True), nav(), comm("LOST", 0.0))] * 45, cfg)
    assert out[0]["action"] == "HOLD" and out[0]["severity"] in ("MEDIUM", "HIGH")
    first_rtb = next(i for i, o in enumerate(out) if o["action"] == "RTB")
    assert first_rtb == 30, first_rtb
    assert all(o["action"] == "RTB" for o in out[first_rtb:])


def test_link_lost_and_ins_only_rtb_immediately():
    out = run_agent([(det(), nav("INS ONLY", 30.0), comm("LOST", 0.0))])
    assert out[0]["action"] == "RTB" and out[0]["rule"] == "R2" and out[0]["severity"] == "HIGH"


def test_nav_drift_beyond_limit_rtb():
    out = run_agent([(det(), nav("INS ONLY", 151.0), comm())])
    assert out[0]["action"] == "RTB" and out[0]["rule"] == "R3"


def test_rtb_latches():
    seq = [(det(), nav("INS ONLY", 200.0), comm())] + [(det(), nav(), comm())] * 30
    assert all(o["action"] == "RTB" for o in run_agent(seq))


def test_hold_resumes_only_after_stable_link():
    seq = [(det(), nav(), comm("LOST", 0.0))] * 5 + [(det(), nav(), comm())] * 10
    out = run_agent(seq)
    actions = [o["action"] for o in out]
    assert actions[:5] == ["HOLD"] * 5
    # nominal from t=5; must be stable for 5 s before resuming
    assert actions[5:10] == ["HOLD"] * 5 and actions[10] == "CONTINUE", actions


def test_exhausted_mitigations_count_as_lost():
    out = run_agent([(det(), nav(), comm("RECOVERING", 0.3, "Mitigation exhausted"))])
    assert out[0]["action"] == "HOLD"


def test_decision_is_explained_and_fast():
    out = run_agent([(det(True), nav("INS ONLY", 60.0), comm("DEGRADED", 0.6))] * 5)
    for o in out:
        assert o["rule"] and o["reasons"] and o["reason"]
        assert set(o["components"]) == {"comm", "nav", "threat"}
        assert o["latency_ms"] < 1000  # spec: response < 1 s


def test_agent4_inputs_have_no_truth():
    seen = {}

    class Spy:
        def __init__(self, inner):
            self.inner = inner

        def step(self, d, n, c, t, dt):
            seen.update({"det": d, "nav": n, "comm": c})
            return self.inner.step(d, n, c, t, dt)

    engine = SimulationEngine(load("short-link-loss-hold-resume"), STORE, ORCH, BENIGN_LEVEL)
    ticks = engine.ticks()
    next(ticks)
    adapter = engine.orchestrator.by_id["agent4"]
    adapter.agent = Spy(adapter.agent)
    for _ in range(100):  # into the barrage phase
        next(ticks)
    assert seen
    for value in seen.values():
        text = json.dumps(value)
        for word in ("truth", "error_m", "jammed_mask", "baseline_per", "zone_id"):
            assert word not in text, word


# ------------------------------------------------------------ flight controller
def _trace(fc, t0, t1, step=0.1, est_offset=(0.0, 0.0)):
    out = []
    n = int(round((t1 - t0) / step))
    for i in range(n + 1):
        t = t0 + i * step
        if i and fc.mode == RTB:
            fc.advance_rtb(t - step, step, est_offset)
        out.append(fc.state(t))
    return out


def _check_continuous(trace, speed, step):
    max_turn = speed / (speed ** 2 / (G * math.tan(math.radians(30)))) * step
    for a, b in zip(trace, trace[1:]):
        assert math.dist(a[:2], b[:2]) <= speed * step * 1.01 + 1e-6, (a, b)
        dh = (b[2] - a[2] + math.pi) % (2 * math.pi) - math.pi
        assert abs(dh) <= max_turn * 1.05 + 1e-9, (a, b, dh)


def test_hold_and_resume_are_continuous():
    path = RoutePath([(0, 0), (10, 0)], 120)
    fc = FlightController(path, path.speed, (0.0, 0.0))
    before = _trace(fc, 0, 30)
    fc.command(HOLD, 30.0)
    assert fc.mode == HOLD and fc.orbit is not None
    holding = _trace(fc, 30, 60)
    fc.command(MISSION, 60.0)  # resume requested: waits for the lap to end at the entry point
    after = _trace(fc, 60, 140)
    trace = before + holding[1:] + after[1:]
    _check_continuous(trace, path.speed, 0.1)
    assert fc.mode == MISSION
    # rejoined the route: at t=140 it has flown 140 - lap seconds of route
    lap = 2 * math.pi * fc.r / path.speed
    x = trace[-1][0]
    assert abs(x - path.speed * (140 - lap)) < 1.0, (x, path.speed * (140 - lap))
    assert abs(trace[-1][1]) < 1e-6


def test_rtb_reaches_base_with_nav_offset():
    path = RoutePath([(5, 5), (20, 5)], 120)
    gcs = (5000.0, 5000.0)
    fc = FlightController(path, path.speed, gcs)
    _trace(fc, 0, 120)
    fc.command(RTB, 120.0)
    offset = (40.0, -30.0)  # navigation believes it is 50 m from where it truly is
    trace = _trace(fc, 120, 900, est_offset=offset)
    _check_continuous(trace, path.speed, 0.1)
    assert fc.arrived
    # the UAV goes to where its estimate says base is: true miss ~ the navigation error
    assert abs(fc.miss_m - 50.0) < 8.0, fc.miss_m


# ------------------------------------------------------------ closed loop on presets
STORE = get_store()
ORCH = Orchestrator()
BENIGN_LEVEL = ORCH.by_id["agent1"].agent.metadata["training"]["filter_noise_threshold_dbm"]


def load(name):
    return Scenario(**json.loads((ROOT / "scenarios" / f"{name}.json").read_text(encoding="utf-8")))


def run(scenario):
    engine = SimulationEngine(scenario, STORE, ORCH, BENIGN_LEVEL)
    ticks = list(engine.ticks())
    return ticks, engine.final_report()


def test_clean_patrol_flies_the_plan():
    ticks, report = run(load("clean-patrol"))
    assert all(t["decision"]["flight_command"] == "MISSION" for t in ticks)
    assert all(t["flight"]["mode"] == "MISSION" for t in ticks)
    assert report["decision"]["flight"]["mission_completed"]
    assert report["decision"]["unsafe_exposure_s"] == 0


def test_hold_and_resume_preset():
    ticks, report = run(load("short-link-loss-hold-resume"))
    actions = [t["decision"]["action"] for t in ticks]
    assert "HOLD" in actions and "RTB" not in actions
    assert actions[-1] == "CONTINUE"
    flight = report["decision"]["flight"]
    assert flight["holds"] == 1 and flight["mission_completed"]
    assert all(r <= 1.0 for r in report["decision"]["reaction_s"])


def test_barrage_preset_returns_to_base():
    ticks, report = run(load("comm-gps-denial-rtb"))
    flight = report["decision"]["flight"]
    assert flight["final_mode"] == "RTB" and flight["rtb"]["arrived"]
    assert flight["rtb"]["miss_m"] < 100
    assert not flight["mission_completed"]
    d = ticks[-1]["uav"]["distance_to_gcs_km"]
    assert d < 1.0, d


def test_advisory_mode_does_not_fly():
    scenario = load("comm-gps-denial-rtb")
    scenario.decision.control = "advisory"
    ticks, report = run(scenario)
    assert any(t["decision"]["action"] == "RTB" for t in ticks)       # it still decides
    assert all(t["flight"]["mode"] == "MISSION" for t in ticks)       # but the plan is flown
    assert report["decision"]["flight"]["mission_completed"]
    assert report["decision"]["unsafe_exposure_s"] > 0


def test_closed_loop_runs_are_reproducible():
    def strip(report):  # compute time (ms) is measured wall-clock, not part of the outcome
        return {k: v for k, v in report["decision"].items() if not k.startswith("latency")}

    _, r1 = run(load("short-link-loss-hold-resume"))
    _, r2 = run(load("short-link-loss-hold-resume"))
    assert strip(r1) == strip(r2)


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for test in tests:
        test()
        print(f"PASS {test.__name__}")
    print(f"\n{len(tests)} tests passed.")
