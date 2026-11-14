import streamlit as st

from common import (
    SELECTED_EXPERIMENT,
    experiment_summary,
    kpi,
    note,
    page_header,
    pct,
    section,
    single_inference_ms,
)

AGENTS = [
    ("Agent 1", "Jammer Detection", "done", "v1 · tested",
     "Detects jamming from per-antenna noise-floor measurements with a Random Forest. "
     "Outputs attack yes/no, probabilities and confidence."),
    ("Agent 2", "Navigation Recovery", "plan", "Planned",
     "Maintains or recovers navigation during simulated GPS/GNSS disruption "
     "(e.g. INS/IMU dead reckoning)."),
    ("Agent 3", "Communication Recovery", "plan", "Planned",
     "Assesses link quality and recommends recovery actions to restore UAV–GCS communication."),
    ("Agent 4", "Decision & Coordination", "plan", "Planned",
     "Combines agent outputs and selects a response: continue, recover, safe hover or return to base."),
]


def render():
    page_header(
        "Final Year Project · System overview",
        "Multi-Agent Anti-Jamming System for UAV Communication",
        "Specialised software agents detect RF jamming on the UAV–ground-station link, assess "
        "navigation and communication impact, and coordinate a recovery response. "
        "Evaluation is simulation-based, using the JamShield dataset.",
    )

    summary = experiment_summary().set_index("experiment")
    base, v1 = summary.loc["baseline_37"], summary.loc[SELECTED_EXPERIMENT]

    section("Agent 1 headline results",
            "Scenario-aware evaluation: every test uses a benign recording and a jamming recording "
            "the model has never seen (64 held-out file pairs, mean).")
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        kpi("False alarm rate", pct(v1.mean_false_alarm_rate), "benign traffic flagged as attack",
            before=pct(base.mean_false_alarm_rate))
    with c2:
        kpi("Accuracy", pct(v1.mean_accuracy), "on unseen scenarios", before=pct(base.mean_accuracy))
    with c3:
        kpi("F1-score", f"{v1.mean_f1_score:.2f}", "balance of precision and recall",
            before=f"{base.mean_f1_score:.2f}")
    with c4:
        kpi("Inference time", f"{single_inference_ms():.0f} ms", "per observation, measured live")

    st.write("")
    note("Struck-through values are the original 37-feature baseline. "
         f"Recall is {pct(v1.mean_recall)} (baseline {pct(base.mean_recall)}): most missed rows come from "
         "intermittent jammers recorded while inactive — see <b>Why the baseline failed</b>.")

    section("Architecture", "How information flows between the agents. Highlighted: implemented.")
    st.markdown(
        """
        <div class="flow">
          <div class="flow-node">UAV simulation<span>communication metrics</span></div>
          <div class="flow-arrow">→</div>
          <div class="flow-node active">Agent 1<span>Jammer detection ✓</span></div>
          <div class="flow-arrow">→</div>
          <div class="flow-node planned">Agent 2 + Agent 3<span>navigation · communication recovery</span></div>
          <div class="flow-arrow">→</div>
          <div class="flow-node planned">Agent 4<span>decision &amp; coordination</span></div>
          <div class="flow-arrow">→</div>
          <div class="flow-node planned">Recovery action<span>continue · hover · return to base</span></div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    section("Agents")
    cols = st.columns(4)
    for col, (number, name, state, label, text) in zip(cols, AGENTS):
        badge = "badge-done" if state == "done" else "badge-plan"
        with col:
            st.markdown(
                f'<div class="agent-card"><span class="badge {badge}">{label}</span>'
                f"<h4>{number} · {name}</h4><p>{text}</p></div>",
                unsafe_allow_html=True,
            )

    section("How to use this dashboard")
    st.markdown(
        """
- **Live scenario replay** — pick any recorded scenario and watch Agent 1 classify it poll by poll.
- **Jamming onset demo** — normal traffic, then a jammer switches on: see how fast Agent 1 reacts.
- **Evaluation results** — before/after comparison of all experiments, per-scenario performance.
- **Why the baseline failed** — the diagnosis that took the false alarm rate from 96% to 3%.
- **Dataset explorer** — the 20 JamShield recordings and their features.
        """
    )
