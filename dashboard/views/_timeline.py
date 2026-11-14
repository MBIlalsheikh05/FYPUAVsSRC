"""Timeline charts shared by the replay and onset pages (one y-axis each)."""

import plotly.graph_objects as go

from common import BLUE, CRITICAL, INK_3, ORANGE, show_chart


def _x_range(frame, window):
    if window is None:
        return None
    last = int(frame["poll"].iloc[-1])
    return [max(1, last - window + 1) - 0.5, max(window, last) + 0.5]


def noise_chart(frame, benign_level, onset_poll=None, key=None, height=300, window=None):
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=frame["poll"], y=frame["noise_floor_mean"], mode="lines+markers" if len(frame) < 30 else "lines",
        marker=dict(size=8, color=BLUE),
        line=dict(color=BLUE, width=2), name="Mean noise floor",
        hovertemplate="Poll %{x}<br>Noise floor %{y:.1f} dBm<extra></extra>",
    ))
    fig.add_hline(
        y=benign_level, line=dict(color=INK_3, width=1.5, dash="dash"),
        annotation_text=f"benign level ({benign_level:.1f} dBm)",
        annotation_position="top left", annotation_font=dict(size=13, color=INK_3),
    )
    _onset(fig, onset_poll)
    low = min(frame["noise_floor_mean"].min(), benign_level) - 2
    high = max(frame["noise_floor_mean"].max(), benign_level) + 2
    fig.update_layout(
        title="Mean noise floor (dBm) · higher = more RF interference",
        xaxis_title="Poll", yaxis_title="dBm", yaxis_range=[low, high], showlegend=False,
        hovermode="x unified", xaxis_range=_x_range(frame, window),
    )
    show_chart(fig, height=height, key=key)


def probability_chart(frame, threshold, onset_poll=None, key=None, height=300, window=None):
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=frame["poll"], y=frame["attack_probability"],
        mode="lines+markers" if len(frame) < 30 else "lines", marker=dict(size=8, color=ORANGE),
        line=dict(color=ORANGE, width=2), fill="tozeroy", fillcolor="rgba(235,104,52,0.12)",
        name="Attack probability",
        hovertemplate="Poll %{x}<br>Attack probability %{y:.2f}<extra></extra>",
    ))
    alarms = frame[frame["attack_detected"]]
    fig.add_trace(go.Scatter(
        x=alarms["poll"], y=[1.04] * len(alarms), mode="markers",
        marker=dict(symbol="line-ns", size=10, line=dict(width=2, color=CRITICAL)),
        name="Alarm raised", hovertemplate="Poll %{x}: alarm<extra></extra>",
    ))
    fig.add_hline(
        y=threshold, line=dict(color=INK_3, width=1.5, dash="dash"),
        annotation_text=f"decision threshold {threshold:.1f}", annotation_position="top left",
        annotation_font=dict(size=13, color=INK_3),
    )
    _onset(fig, onset_poll)
    fig.update_layout(
        title="Agent 1 attack probability · red ticks = alarm",
        xaxis_title="Poll", yaxis_title="Probability", yaxis_range=[0, 1.1],
        hovermode="x unified", xaxis_range=_x_range(frame, window),
    )
    show_chart(fig, height=height, key=key)


def _onset(fig, onset_poll):
    if onset_poll is not None:
        fig.add_vline(x=onset_poll, line=dict(color=CRITICAL, width=2))
        fig.add_annotation(
            x=onset_poll, y=1, yref="paper", text="Jammer switched on", showarrow=False,
            xanchor="left", yanchor="bottom", xshift=6, font=dict(size=13, color=CRITICAL),
        )
