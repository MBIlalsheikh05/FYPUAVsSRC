"""System-level evaluation of Agent 4 (Decision & Coordination).

Every preset scenario is flown closed-loop with three decision policies; all
other agents (1-3), sensors, link and jammers are identical:

  always_continue  no coordination: fly the mission whatever the agents report
  abort_on_alarm   return to base on Agent 1's first jamming alarm
  agent4           Agent 4 (rules + weighted severity)

plus a sensitivity check of Agent 4 (hold timeout 15 / 60 s, weights +-0.1).

Metrics per run:
  mission_completed   map: route flown to the end; timeline: no RTB
  unsafe_exposure_s   s flying the mission while the link is LOST (Agent 3) or the
                      true navigation error > 150 m
  aborted             a HOLD or RTB was commanded
  unnecessary_abort   aborted although always_continue, same scenario and seed, had
                      zero unsafe exposure
  rtb_miss_m          true distance to the GCS at the closest approach of the estimate
  reaction_s          link effectively lost -> first HOLD / RTB decision

Run:  venv\\Scripts\\python.exe scripts\\evaluate_decision.py [--seeds N] [--workers W]
Out:  results/decision/{runs.csv, summary.csv, summary.md}
"""

import argparse
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

OUT = ROOT / "results" / "decision"

VARIANTS = {
    "always_continue": ("always_continue", {}, None),
    "abort_on_alarm": ("abort_on_alarm", {}, None),
    "agent4": ("agent4", {}, None),
    "agent4_hold15": ("agent4", {}, 15.0),
    "agent4_hold60": ("agent4", {}, 60.0),
    "agent4_comm+0.1": ("agent4", {"w_comm": 0.55, "w_nav": 0.30, "w_threat": 0.15}, None),
    "agent4_threat+0.1": ("agent4", {"w_comm": 0.40, "w_nav": 0.30, "w_threat": 0.30}, None),
}

_W = {}


def _init():
    from src.orchestration.agents import (
        CommunicationRecoveryAdapter, DecisionCoordinationAdapter, JammerDetectionAdapter,
        NavigationRecoveryAdapter,
    )
    from src.simulation.recordings import get_store

    detector = JammerDetectionAdapter()
    _W["store"] = get_store()
    _W["base"] = [detector, NavigationRecoveryAdapter(), CommunicationRecoveryAdapter()]
    _W["benign"] = detector.agent.metadata["training"]["filter_noise_threshold_dbm"]
    _W["Adapter"] = DecisionCoordinationAdapter


def run_one(job):
    from src.orchestration.orchestrator import Orchestrator
    from src.simulation.engine import SimulationEngine
    from src.simulation.scenario import Scenario

    preset, seed, variant = job
    policy, overrides, hold = VARIANTS[variant]
    data = json.loads((ROOT / "scenarios" / f"{preset}.json").read_text(encoding="utf-8"))
    scenario = Scenario(**data)
    scenario.seed = seed
    if hold is not None:
        scenario.decision.hold_timeout_s = hold
    orch = Orchestrator(_W["base"] + [_W["Adapter"](policy, overrides)])
    engine = SimulationEngine(scenario, _W["store"], orch, _W["benign"])
    for _ in engine.ticks():
        pass
    r = engine.final_report()
    d = r["decision"]
    f = d["flight"]
    times = d["time_by_action_s"]
    comm = r["communication"] or {}
    return {
        "preset": preset, "seed": seed, "variant": variant,
        "duration_s": r["duration_s"],
        "mission_completed": f["mission_completed"],
        "unsafe_exposure_s": d["unsafe_exposure_s"],
        "aborted": times.get("HOLD", 0) > 0 or times.get("RTB", 0) > 0,
        "rtb": f["final_mode"] == "RTB",
        "holds": f["holds"],
        "hold_time_s": f["hold_time_s"],
        "rtb_arrived": bool(f["rtb"] and f["rtb"]["arrived"]),
        "rtb_miss_m": f["rtb"]["miss_m"] if f["rtb"] else None,
        "reaction_s_max": max(d["reaction_s"]) if d["reaction_s"] else None,
        "decision_changes": d["changes"],
        "latency_ms_max": d["latency_ms_max"],
        "link_lost_s": comm.get("lost_s"),
        "pdr": comm.get("pdr"),
    }


def summarise(runs):
    base = runs[runs.variant == "always_continue"].set_index(["preset", "seed"])["unsafe_exposure_s"]
    runs["baseline_safe"] = [base.get((p, s), float("nan")) == 0 for p, s in zip(runs.preset, runs.seed)]
    runs["unnecessary_abort"] = runs.aborted & runs.baseline_safe
    g = runs.groupby("variant")
    summary = pd.DataFrame({
        "runs": g.size(),
        "mission_completion": g.mission_completed.mean(),
        "unsafe_exposure_s_mean": g.unsafe_exposure_s.mean(),
        "runs_with_unsafe_exposure": g.unsafe_exposure_s.apply(lambda s: (s > 0).mean()),
        "abort_rate": g.aborted.mean(),
        "unnecessary_abort_rate": g.unnecessary_abort.mean(),
        "rtb_rate": g.rtb.mean(),
        "rtb_arrival_rate": g.apply(lambda x: x.rtb_arrived[x.rtb].mean() if x.rtb.any() else float("nan"),
                                    include_groups=False),
        "rtb_miss_m_mean": g.rtb_miss_m.mean(),
        "reaction_s_max": g.reaction_s_max.max(),
        "latency_ms_max": g.latency_ms_max.max(),
    }).reindex(list(VARIANTS))
    per_preset = runs.pivot_table(index="preset", columns="variant",
                                  values=["mission_completed", "unsafe_exposure_s"], aggfunc="mean")
    return runs, summary, per_preset


def to_markdown(df, digits=3):
    """Plain markdown table (no extra dependency)."""
    df = df.copy()
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = [" · ".join(map(str, c)) for c in df.columns]
    cells = lambda v: "-" if pd.isna(v) else f"{v:.{digits}f}" if isinstance(v, float) else str(v)  # noqa: E731
    head = [df.index.name or ""] + list(map(str, df.columns))
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for idx, row in df.iterrows():
        lines.append("| " + " | ".join([str(idx)] + [cells(v) for v in row]) + " |")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=10)
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()

    presets = sorted(p.stem for p in (ROOT / "scenarios").glob("*.json")
                     if json.loads(p.read_text(encoding="utf-8")).get("preset"))
    seeds = [42 + 101 * i for i in range(args.seeds)]
    jobs = [(p, s, v) for p in presets for s in seeds for v in VARIANTS]
    print(f"{len(presets)} presets x {len(seeds)} seeds x {len(VARIANTS)} variants = {len(jobs)} runs")

    started, rows = time.time(), []
    with ProcessPoolExecutor(args.workers, initializer=_init) as pool:
        for i, row in enumerate(pool.map(run_one, jobs, chunksize=2), 1):
            rows.append(row)
            if i % 25 == 0 or i == len(jobs):
                print(f"  {i}/{len(jobs)} runs ({time.time() - started:.0f} s)", flush=True)

    runs, summary, per_preset = summarise(pd.DataFrame(rows))
    OUT.mkdir(parents=True, exist_ok=True)
    runs.to_csv(OUT / "runs.csv", index=False)
    summary.to_csv(OUT / "summary.csv")
    per_preset.to_csv(OUT / "per_preset.csv")

    md = ["# Agent 4 evaluation", "",
          f"{len(presets)} presets x {len(seeds)} seeds (seeds {seeds[0]}..{seeds[-1]}), closed loop, "
          "identical agents 1-3 / sensors / link in every variant.", "",
          to_markdown(summary), "",
          "## Per preset (mean)", "", to_markdown(per_preset, 2), ""]
    (OUT / "summary.md").write_text("\n".join(md), encoding="utf-8")
    print(summary.to_string(float_format=lambda v: f"{v:.3f}"))
    print(f"\nSaved to {OUT}")


if __name__ == "__main__":
    main()
