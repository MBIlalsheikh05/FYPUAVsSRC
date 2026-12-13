"""Agent 4 — Decision & Coordination.

Combines the outputs of Agents 1-3 into one mission response, once per tick.

Design (FYP-I Progress Report p.9: rule-based + weighted agent inputs,
severity Low/Medium/High, response < 1 s, actions Continue / Hover / RTB,
plus INS-only navigation from the workflow figure):

  1. Hazard scores in [0, 1] per input:
       comm   from Agent 3's link state, never below the packet loss (1 - PDR)
       nav    from Agent 2's navigation mode and 95 % error bound
       threat Agent 1's attack probability, averaged over a short window
  2. Weighted score  S = w_comm*comm + w_nav*nav + w_threat*threat
     -> severity LOW / MEDIUM / HIGH. Agent 1 has the lowest weight: it is a
     proxy detector with a known false-alarm rate, so on its own it can
     never trigger a hold or a return to base.
  3. Hard safety rules, in priority order, choose the action. The first rule
     that matches decides; every decision lists the rule and the reasons.
  4. Hysteresis: escalation is immediate; a hold ends only after the link has
     been nominal for `resume_good_s`; return to base is latching.

The agent sees agent outputs only. Its position is Agent 2's estimate,
never the simulated truth.
"""

import math
import time
from collections import deque
from dataclasses import dataclass

# actions (stable identifiers) and their display labels
CONTINUE, MONITOR, CONTINUE_COMM, CONTINUE_INS, HOLD, RTB = (
    "CONTINUE", "MONITOR", "CONTINUE_COMM", "CONTINUE_INS", "HOLD", "RTB")
LABELS = {
    CONTINUE: "CONTINUE MISSION",
    MONITOR: "CONTINUE · HEIGHTENED MONITORING",
    CONTINUE_COMM: "CONTINUE · COMM RECOVERY",
    CONTINUE_INS: "CONTINUE · INS-ONLY NAVIGATION",
    HOLD: "SAFE HOLD",
    RTB: "RETURN TO BASE",
}
RANK = {CONTINUE: 0, MONITOR: 1, CONTINUE_COMM: 2, CONTINUE_INS: 2, HOLD: 3, RTB: 4}
FLIGHT = {HOLD: "HOLD", RTB: "RTB"}  # every other action flies the mission
LOW, MEDIUM, HIGH = "LOW", "MEDIUM", "HIGH"

COMM_SCORE = {"NOMINAL": 0.0, "DEGRADED": 0.4, "RECOVERING": 0.6, "LOST": 1.0}


@dataclass(frozen=True)
class DecisionConfig:
    w_comm: float = 0.45
    w_nav: float = 0.35
    w_threat: float = 0.20
    medium_at: float = 0.30           # score >= this -> MEDIUM
    high_at: float = 0.60             # score >= this -> HIGH
    hold_timeout_s: float = 30.0      # link not restored within this -> RTB
    resume_good_s: float = 5.0        # link nominal this long -> resume from hold
    resume_min_pdr: float = 0.90
    drift_limit_m: float = 150.0      # Agent 2's 95 % bound beyond this -> RTB
    threat_window_s: float = 5.0      # averaging window of Agent 1's probability
    deescalate_s: float = 3.0         # a lower-ranked continue action must hold this long
    arrive_km: float = 0.05           # estimated distance that counts as overhead base


def severity_of(score, cfg):
    return HIGH if score >= cfg.high_at else MEDIUM if score >= cfg.medium_at else LOW


def nav_score(nav, cfg):
    if not nav:
        return 0.0
    mode = nav["nav_mode"]
    if mode == "NO SOLUTION":
        return 1.0
    if mode == "INS ONLY":
        return 0.5 + 0.5 * min(1.0, nav["ellipse"]["a95_m"] / cfg.drift_limit_m)
    if mode == "GPS DEGRADED":
        return 0.3
    return 0.0


def comm_score(comm):
    if not comm:
        return 0.0
    return max(COMM_SCORE.get(comm["link_state"], 0.0), 1.0 - comm["pdr"])


class DecisionCoordinationAgent:
    def __init__(self, cfg=DecisionConfig(), gcs_km=None):
        self.cfg = cfg
        self.gcs_km = gcs_km
        self.flight = "MISSION"          # MISSION | HOLD | RTB (what the UAV is commanded to do)
        self.action = None
        self.candidate = None            # (action, since_t) awaiting de-escalation
        self.hold_start = None
        self.holds = 0
        self.rtb_start = None
        self.rtb_reason = None
        self.arrived = False
        self.prev_dist = None
        self.good_since = None
        self.lost_since = None
        self.threat = deque()
        self.t = 0.0
        self.events = []

    # ------------------------------------------------------------ helpers
    def _event(self, level, message):
        self.events.append({"level": level, "message": message})

    def _threat_score(self, detection, dt):
        p = detection["attack_probability"] if detection else 0.0
        self.threat.append(p)
        while len(self.threat) > max(1, round(self.cfg.threat_window_s / dt)):
            self.threat.popleft()
        return sum(self.threat) / len(self.threat)

    def _distance_km(self, nav):
        if not nav or "x_km" not in nav or self.gcs_km is None:
            return None
        return math.hypot(nav["x_km"] - self.gcs_km[0], nav["y_km"] - self.gcs_km[1])

    # ------------------------------------------------------------ rules
    def _rules(self, comm, nav, alarm):
        """Return (action, rule id, reasons) — first matching rule wins."""
        c = self.cfg
        state = comm["link_state"] if comm else None
        exhausted = bool(comm and comm["recovery"]["action"] == "Mitigation exhausted" and state != "NOMINAL")
        lost = state == "LOST" or exhausted
        mode = nav["nav_mode"] if nav else None
        nav_blind = mode in ("INS ONLY", "NO SOLUTION")
        a95 = nav["ellipse"]["a95_m"] if nav and "ellipse" in nav else None
        lost_s = 0.0 if self.lost_since is None else self.t - self.lost_since
        link_txt = f"link {state}" + (" · Agent 3 mitigations exhausted" if exhausted else "") + \
            (f" for {lost_s:.0f} s" if lost and lost_s >= 1 else "")

        if self.flight == "RTB":
            return RTB, "R1", [f"Return to base in progress · {self.rtb_reason}"]
        if lost and nav_blind:
            return RTB, "R2", [link_txt, f"navigation {mode}" + (f" ±{a95:.0f} m" if a95 else ""),
                               "holding blind on INS is unsafe — return now"]
        if nav_blind and (mode == "NO SOLUTION" or (a95 is not None and a95 > c.drift_limit_m)):
            return RTB, "R3", [f"navigation {mode}" + (f" ±{a95:.0f} m (95 %) > {c.drift_limit_m:.0f} m" if a95 else "")]
        if lost:
            if self.flight == "HOLD" and self.t - self.hold_start >= c.hold_timeout_s:
                return RTB, "R4", [link_txt, f"hold timeout {c.hold_timeout_s:.0f} s reached — link not restored"]
            return HOLD, "R4", [link_txt, "holding for Agent 3 to restore the link"
                                + (f" ({self._hold_left():.0f} s left)" if self.flight == "HOLD" else "")]
        if self.flight == "HOLD":
            good_for = 0.0 if self.good_since is None else self.t - self.good_since
            if good_for < c.resume_good_s:
                if self.t - self.hold_start >= c.hold_timeout_s:
                    return RTB, "R4", [link_txt, f"hold timeout {c.hold_timeout_s:.0f} s reached — link not stable"]
                return HOLD, "R4", [link_txt, f"link must be stable {c.resume_good_s:.0f} s to resume "
                                              f"({good_for:.0f} s so far, {self._hold_left():.0f} s left)"]
        if mode == "INS ONLY":
            return CONTINUE_INS, "R5", [f"GPS lost — navigating on INS ±{a95:.0f} m (95 %)",
                                        f"within {c.drift_limit_m:.0f} m drift limit — continue"]
        if mode == "GPS DEGRADED":
            return CONTINUE_INS, "R5", ["GPS degraded — fixes de-weighted, INS-aided navigation",
                                        f"error ±{a95:.0f} m (95 %) — continue"]
        if state in ("DEGRADED", "RECOVERING"):
            return CONTINUE_COMM, "R6", [link_txt, f"Agent 3: {comm['recovery']['action']}"]
        if alarm:
            return MONITOR, "R7", ["Agent 1 jamming alarm only — link and navigation nominal",
                                   "no abort on a single-detector alarm"]
        return CONTINUE, "R8", ["all agents nominal"]

    def _hold_left(self):
        return max(0.0, self.cfg.hold_timeout_s - (self.t - self.hold_start))

    # ------------------------------------------------------------ step
    def step(self, detection, nav, comm, t, dt=1.0):
        start = time.perf_counter()
        self.events = []
        self.t = t
        c = self.cfg

        # link timers (from Agent 3's measured state only)
        state = comm["link_state"] if comm else None
        exhausted = bool(comm and comm["recovery"]["action"] == "Mitigation exhausted" and state != "NOMINAL")
        if state == "LOST" or exhausted:
            self.lost_since = t if self.lost_since is None else self.lost_since
        else:
            self.lost_since = None
        if state == "NOMINAL" and comm["pdr"] >= c.resume_min_pdr:
            self.good_since = t if self.good_since is None else self.good_since
        else:
            self.good_since = None

        threat = self._threat_score(detection, dt)
        alarm = bool(detection and detection["attack_detected"])
        components = {"comm": round(comm_score(comm), 3), "nav": round(nav_score(nav, c), 3),
                      "threat": round(threat, 3)}
        score = c.w_comm * components["comm"] + c.w_nav * components["nav"] + c.w_threat * components["threat"]

        proposed, rule, reasons = self._rules(comm, nav, alarm)

        # de-escalation between continue variants must persist (no flicker)
        action = proposed
        if self.action is not None and RANK[proposed] < RANK[self.action] and self.action not in (HOLD, RTB):
            if self.candidate is None or self.candidate[0] != proposed:
                self.candidate = (proposed, t)
            if t - self.candidate[1] < c.deescalate_s:
                action = self.action
                rule, reasons = self._last_rule, self._last_reasons
        if action == proposed:
            self.candidate = None

        # actuate the flight mode
        if action == HOLD and self.flight != "HOLD":
            self.flight, self.hold_start = "HOLD", t
            self.holds += 1
        elif action == RTB and self.flight != "RTB":
            self.flight, self.rtb_start = "RTB", t
            self.rtb_reason = "; ".join(reasons[:2])
        elif action not in (HOLD, RTB) and self.flight == "HOLD":
            self._event("good", f"Link stable — resuming mission after {t - self.hold_start:.0f} s hold")
            self.flight, self.hold_start = "MISSION", None

        # arrival overhead base (estimated position only)
        dist = self._distance_km(nav)
        if self.flight == "RTB" and not self.arrived and dist is not None:
            if dist <= c.arrive_km or (dist < 0.5 and self.prev_dist is not None and dist > self.prev_dist):
                self.arrived = True
                self._event("good", "Overhead base (estimated position) — RTB complete, holding over GCS")
        self.prev_dist = dist

        floor = {HOLD: MEDIUM, RTB: HIGH}.get(action, LOW)
        sev = max(severity_of(score, c), floor, key=[LOW, MEDIUM, HIGH].index)

        if action != self.action:
            level = {CONTINUE: "good", MONITOR: "info", CONTINUE_COMM: "warning", CONTINUE_INS: "warning",
                     HOLD: "critical", RTB: "critical"}[action]
            self._event(level, f"DECISION: {LABELS[action]} · severity {sev} · [{rule}] {reasons[0]}")
        self.action, self._last_rule, self._last_reasons = action, rule, reasons

        speed = nav.get("speed_mps") if nav else None
        return {
            "action": action,
            "label": LABELS[action],
            "status": "DECIDED",
            "severity": sev,
            "score": round(score, 3),
            "components": components,
            "weights": {"comm": c.w_comm, "nav": c.w_nav, "threat": c.w_threat},
            "rule": rule,
            "reasons": reasons,
            "reason": " · ".join(reasons),
            "flight_command": FLIGHT.get(action, "MISSION"),
            "hold": None if self.flight != "HOLD" else {
                "elapsed_s": round(t - self.hold_start, 1), "timeout_s": c.hold_timeout_s},
            "rtb": None if self.flight != "RTB" else {
                "distance_km": None if dist is None else round(dist, 3),
                "eta_s": None if dist is None or not speed else round(dist * 1000 / speed),
                "arrived": self.arrived, "since_s": round(t - self.rtb_start, 1)},
            "inputs": {
                "link_state": state,
                "link_lost": self.lost_since is not None,
                "pdr": comm["pdr"] if comm else None,
                "nav_mode": nav["nav_mode"] if nav else None,
                "a95_m": nav["ellipse"]["a95_m"] if nav and "ellipse" in nav else None,
                "attack_probability": detection["attack_probability"] if detection else None,
                "alarm": alarm,
            },
            "holds": self.holds,
            "events": self.events,
            "latency_ms": round(1000 * (time.perf_counter() - start), 3),
        }


# ------------------------------------------------------------------ baselines
class AlwaysContinuePolicy(DecisionCoordinationAgent):
    """Baseline: no coordination — fly the mission whatever the agents report."""

    def _rules(self, comm, nav, alarm):
        return CONTINUE, "B0", ["baseline policy: always continue"]


class AbortOnAlarmPolicy(DecisionCoordinationAgent):
    """Baseline: return to base on the first Agent 1 alarm."""

    def _rules(self, comm, nav, alarm):
        if self.flight == "RTB":
            return RTB, "B1", [f"Return to base in progress · {self.rtb_reason}"]
        if alarm:
            return RTB, "B1", ["baseline policy: abort on any jamming alarm"]
        return CONTINUE, "B1", ["baseline policy: no alarm"]


POLICIES = {"agent4": DecisionCoordinationAgent, "always_continue": AlwaysContinuePolicy,
            "abort_on_alarm": AbortOnAlarmPolicy}
