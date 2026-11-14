import pandas as pd
import streamlit as st

from common import (
    SOURCE_COLUMN,
    banner,
    decision_threshold,
    kpi,
    model_metadata,
    note,
    page_header,
    pct,
    predictions,
    scenario_family,
    scenario_label,
)
from views._timeline import noise_chart, probability_chart


def render():
    page_header(
        "Agent 1 · Jamming onset demo",
        "Normal operation, then a jammer switches on",
        "This constructed scenario joins a segment of benign traffic to a segment of a jamming "
        "recording. It shows whether Agent 1 stays quiet during normal operation and how quickly "
        "it raises the alarm once jamming begins.",
    )

    data = predictions()
    files = sorted(data[SOURCE_COLUMN].unique())
    benign_files = [f for f in files if scenario_family(f) == "Benign"]
    attack_files = [f for f in files if scenario_family(f) != "Benign"]

    c1, c2, c3, c4 = st.columns([1.3, 2.4, 1, 1])
    with c1:
        benign = st.selectbox("Normal traffic", benign_files,
                              index=benign_files.index("data_benign_1.csv"), format_func=scenario_label)
    with c2:
        attack = st.selectbox("Jamming scenario", attack_files,
                              index=attack_files.index("constant_jammer_gaussian_20db.csv"),
                              format_func=lambda f: f"{scenario_family(f)} — {scenario_label(f)}")
    with c3:
        n_benign = st.number_input("Normal polls", 50, 2000, 300, step=50)
    with c4:
        n_attack = st.number_input("Jamming polls", 50, 2000, 300, step=50)

    first = data[data[SOURCE_COLUMN] == benign].head(int(n_benign))
    second = data[data[SOURCE_COLUMN] == attack].head(int(n_attack))
    timeline = pd.concat([first, second], ignore_index=True)
    timeline["poll"] = range(1, len(timeline) + 1)
    onset_poll = len(first) + 0.5

    before = timeline.iloc[: len(first)]
    after = timeline.iloc[len(first):]
    false_alarms = int(before["attack_detected"].sum())
    hits = after["attack_detected"].to_numpy()
    delay = int(hits.argmax()) + 1 if hits.any() else None

    if delay is not None:
        banner("critical", f"Jamming detected {delay} poll{'s' if delay != 1 else ''} after onset",
               f"{pct(after['attack_detected'].mean())} of jamming polls raised an alarm")
    else:
        banner("idle", "No alarm raised after onset",
               "This jamming recording does not raise the noise floor in the selected segment")

    st.write("")
    k1, k2, k3, k4 = st.columns(4)
    with k1:
        kpi("False alarms before onset", f"{false_alarms}",
            f"{pct(before['attack_detected'].mean())} of {len(before)} normal polls")
    with k2:
        kpi("Detection delay", f"{delay} polls" if delay is not None else "—",
            "from jammer on to first alarm")
    with k3:
        kpi("Detection after onset", pct(after["attack_detected"].mean()),
            f"{int(after['attack_detected'].sum())} of {len(after)} jamming polls")
    with k4:
        kpi("Noise floor rise", f"{after['noise_floor_mean'].median() - before['noise_floor_mean'].median():+.1f} dB",
            "median, jamming vs normal")

    threshold = model_metadata()["training"]["filter_noise_threshold_dbm"]
    st.write("")
    noise_chart(timeline, threshold, onset_poll=onset_poll, key="onset_noise", height=320)
    probability_chart(timeline, decision_threshold(), onset_poll=onset_poll, key="onset_prob", height=320)

    note("Delay is measured in polls because the dataset has no timestamps. "
         "<b>Benign 2</b> is the hardest normal recording (its noise floor sits 1–2 dB higher), so "
         "it produces the most false alarms before onset. "
         "Try <b>Random · Triangle · dynamic gain</b> or <b>Reactive · Triangle · NLOS</b> to see "
         "intermittent jammers: the detector alarms only while the noise floor is actually raised.")
