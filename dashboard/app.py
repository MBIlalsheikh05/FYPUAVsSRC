"""FYP dashboard - Multi-Agent Anti-Jamming System for UAV Communication.

Run from the repository root:
    venv\\Scripts\\streamlit.exe run dashboard/app.py
"""

import streamlit as st

st.set_page_config(
    page_title="UAV Anti-Jamming System",
    page_icon="🛰️",
    layout="wide",
    initial_sidebar_state="expanded",
)

from common import apply_style  # noqa: E402
from views import dataset, diagnosis, live_monitor, onset, overview, results  # noqa: E402

apply_style()

pages = {
    "System": [
        st.Page(overview.render, title="Overview", icon="🏠", default=True),
    ],
    "Agent 1 · Jammer Detection": [
        st.Page(live_monitor.render, title="Live scenario replay", icon="📡", url_path="replay"),
        st.Page(onset.render, title="Jamming onset demo", icon="⚡", url_path="onset"),
        st.Page(results.render, title="Evaluation results", icon="📊", url_path="results"),
        st.Page(diagnosis.render, title="Why the baseline failed", icon="🔍", url_path="diagnosis"),
    ],
    "Data": [
        st.Page(dataset.render, title="Dataset explorer", icon="🗂️", url_path="dataset"),
    ],
}

with st.sidebar:
    st.markdown("### 🛰️ UAV Anti-Jamming")
    st.caption("Multi-Agent Anti-Jamming System for UAV Communication — Final Year Project")

navigation = st.navigation(pages, position="sidebar", expanded=True)

with st.sidebar:
    st.divider()
    st.caption(
        "Simulation-based research. All scenarios replay **recorded JamShield data**; "
        "no live RF hardware is used."
    )

navigation.run()
