import streamlit as st

from common import (
    SOURCE_COLUMN,
    banner,
    decision_threshold,
    kpi,
    model_metadata,
    page_header,
    pct,
    predictions,
    scenario_family,
    scenario_label,
    section,
)
from views._timeline import noise_chart, probability_chart

WINDOW = 300            # polls shown in the charts
TICK_SECONDS = 0.6      # refresh interval while playing


def _reset(position=1):
    st.session_state.replay_pos = position
    st.session_state.replay_playing = False


def render():
    page_header(
        "Agent 1 · Live scenario replay",
        "Watch Agent 1 classify a recorded scenario, poll by poll",
        "Select a JamShield recording and press <b>Play</b>. Each poll is passed to the Jammer "
        "Detection Agent exactly as it would be in operation, and its decision is shown live.",
    )

    data = predictions()
    files = sorted(data[SOURCE_COLUMN].unique(), key=lambda f: (scenario_family(f) != "Benign", f))
    threshold = model_metadata()["training"]["filter_noise_threshold_dbm"]

    st.session_state.setdefault("replay_file", "constant_jammer_gaussian_20db.csv")
    st.session_state.setdefault("replay_pos", 1)
    st.session_state.setdefault("replay_playing", False)

    c1, c2, c3, c4, c5 = st.columns([3.2, 1.6, 0.9, 0.9, 0.9], vertical_alignment="bottom")
    with c1:
        chosen = st.selectbox(
            "Scenario", files, index=files.index(st.session_state.replay_file),
            format_func=lambda f: f"{scenario_family(f)} — {scenario_label(f)}",
        )
        if chosen != st.session_state.replay_file:
            st.session_state.replay_file = chosen
            _reset()
    with c2:
        speed = st.select_slider("Speed (polls per tick)", [1, 3, 10, 30, 100], value=10)
    with c3:
        if st.button("▶ Play", width="stretch", type="primary"):
            st.session_state.replay_playing = True
    with c4:
        if st.button("⏸ Pause", width="stretch"):
            st.session_state.replay_playing = False
    with c5:
        if st.button("↺ Reset", width="stretch"):
            _reset()

    frame = data[data[SOURCE_COLUMN] == st.session_state.replay_file]
    label = int(frame["attack"].iloc[0])

    @st.fragment(run_every=TICK_SECONDS if st.session_state.replay_playing else None)
    def live_panel():
        total = len(frame)
        if st.session_state.replay_playing:
            st.session_state.replay_pos = min(st.session_state.replay_pos + speed, total)
            if st.session_state.replay_pos >= total:
                st.session_state.replay_playing = False
                st.rerun()

        pos = st.session_state.replay_pos
        seen = frame.iloc[:pos]
        current = seen.iloc[-1]
        shown = seen.iloc[-WINDOW:]

        st.progress(pos / total, text=f"Poll {pos:,} of {total:,}"
                    + ("  ·  playing" if st.session_state.replay_playing else "  ·  paused"))

        if current["attack_detected"]:
            banner("critical", "JAMMING DETECTED",
                   f"Attack probability {current['attack_probability']:.2f} · confidence "
                   f"{pct(current['confidence'])} · station {current['station']}")
        else:
            banner("good", "Link normal — no jamming detected",
                   f"Attack probability {current['attack_probability']:.2f} · confidence "
                   f"{pct(current['confidence'])} · station {current['station']}")

        st.write("")
        k1, k2, k3, k4 = st.columns(4)
        with k1:
            kpi("Mean noise floor", f"{current['noise_floor_mean']:.1f} dBm",
                f"benign level ≤ {threshold:.1f} dBm")
        with k2:
            kpi("Mean SINR", f"{current['sinr_mean']:.1f} dB", "signal-to-interference+noise")
        with k3:
            kpi("Alarms so far", pct(seen["attack_detected"].mean()),
                f"{int(seen['attack_detected'].sum()):,} of {pos:,} polls")
        with k4:
            kpi("Recording label", "Jamming" if label else "Benign",
                "ground truth for the whole file")

        st.write("")
        left, right = st.columns(2)
        with left:
            noise_chart(shown, threshold, key="replay_noise", window=WINDOW)
        with right:
            probability_chart(shown, decision_threshold(), key="replay_prob", window=WINDOW)

    live_panel()

    section("Multi-agent response", "Downstream agents will react to Agent 1's output here once implemented.")
    a2, a3, a4 = st.columns(3)
    for col, (name, text) in zip(
        (a2, a3, a4),
        [("Agent 2 · Navigation Recovery", "Planned — will report navigation status and estimated position."),
         ("Agent 3 · Communication Recovery", "Planned — will report link quality and recovery action."),
         ("Agent 4 · Decision & Coordination", "Planned — will select continue / recover / hover / return.")],
    ):
        with col:
            st.markdown(f'<div class="agent-slot"><b>{name}</b><div>{text}</div></div>',
                        unsafe_allow_html=True)

    with st.expander("Agent 1 output for the current poll (interface used by the other agents)"):
        row = frame.iloc[st.session_state.replay_pos - 1]
        st.json({
            "attack_detected": bool(row["attack_detected"]),
            "predicted_class": row["predicted_class"],
            "attack_probability": round(float(row["attack_probability"]), 4),
            "benign_probability": round(float(row["benign_probability"]), 4),
            "confidence": round(float(row["confidence"]), 4),
        })

    st.caption("Replay of recorded JamShield data (simulation). Charts show the latest "
               f"{WINDOW} polls. Random and reactive jammers switch on and off, so some polls in "
               "jamming recordings are genuinely quiet.")
