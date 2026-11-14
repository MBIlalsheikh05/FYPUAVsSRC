"""After-action report: how the agents performed over one simulated mission."""

import math


class ReportBuilder:
    def __init__(self, scenario, benign_level_dbm):
        self.scenario = scenario
        self.benign_level = benign_level_dbm
        self.ticks = 0
        self.distance_km = 0.0
        self.benign = {"ticks": 0, "false_alarm_ticks": 0, "false_alarm_events": 0}
        self.jamming = {"ticks": 0, "detected_ticks": 0, "quiet_ticks": 0}
        self.episodes = []
        self._episode = None
        self._prev_alarm = False
        self._prev_truth = False
        # navigation (Agent 2)
        self.nav_errors = []
        self.nav_within = 0
        self.nav_modes = {}
        self.outages = []
        self._outage = None
        self._recovering = None

    def add_nav(self, t, nav, error_m, hold_error_m, gps_jammed_truth):
        """Record Agent 2's estimate against the true position (evaluation only)."""
        self.nav_errors.append(error_m)
        self.nav_within += error_m <= nav["ellipse"]["a95_m"]
        mode = nav["nav_mode"]
        self.nav_modes[mode] = self.nav_modes.get(mode, 0) + 1

        if mode == "INS ONLY":
            if self._outage is None:
                self._outage = {"start_t": t, "max_error_m": 0.0, "ticks": 0}
                self._recovering = None
            o = self._outage
            o["ticks"] += 1
            o["max_error_m"] = max(o["max_error_m"], error_m)
            o["end_error_m"], o["end_a95_m"], o["end_hold_error_m"] = error_m, nav["ellipse"]["a95_m"], hold_error_m
            o["last_t"] = t
        elif self._outage is not None:
            o = self._outage
            self.outages.append({
                "start_t": o["start_t"], "duration_s": t - o["start_t"],
                "max_error_m": o["max_error_m"], "end_error_m": o["end_error_m"],
                "end_a95_m": o["end_a95_m"], "end_hold_error_m": o["end_hold_error_m"],
                "recovery_s": None,
            })
            self._outage = None
            self._recovering = {"index": len(self.outages) - 1, "start_t": t}
        if self._recovering and error_m < 10.0:
            self.outages[self._recovering["index"]]["recovery_s"] = t - self._recovering["start_t"]
            self._recovering = None

    def add(self, t, condition, alarm, noise_floor_mean, step_km):
        self.ticks += 1
        self.distance_km += step_km
        jamming = condition["kind"] == "jamming"
        quiet = noise_floor_mean <= self.benign_level

        if jamming:
            self.jamming["ticks"] += 1
            self.jamming["detected_ticks"] += alarm
            self.jamming["quiet_ticks"] += quiet
        else:
            self.benign["ticks"] += 1
            self.benign["false_alarm_ticks"] += alarm
            if alarm and not self._prev_alarm:
                self.benign["false_alarm_events"] += 1

        key = condition.get("episode_key") if jamming else None
        if self._episode and self._episode["key"] != key:
            self._close(t)
        if jamming and self._episode is None:
            self._episode = {
                "key": key,
                "label": condition["label"],
                "family": condition["family"],
                "recording": condition["recording"],
                "start_t": t,
                "ticks": 0,
                "detected": 0,
                "quiet": 0,
                "first_alarm_t": None,
            }
        if self._episode:
            ep = self._episode
            ep["ticks"] += 1
            ep["detected"] += alarm
            ep["quiet"] += quiet
            if alarm and ep["first_alarm_t"] is None:
                ep["first_alarm_t"] = t

        self._prev_alarm = alarm
        self._last_t = t

    def _close(self, end_t):
        ep = self._episode
        self.episodes.append({
            "label": ep["label"],
            "family": ep["family"],
            "recording": ep["recording"],
            "start_t": ep["start_t"],
            "end_t": end_t,
            "duration_s": end_t - ep["start_t"],
            "first_alarm_delay_s": (
                None if ep["first_alarm_t"] is None else ep["first_alarm_t"] - ep["start_t"]
            ),
            "detection_rate": ep["detected"] / ep["ticks"],
            "quiet_share": ep["quiet"] / ep["ticks"],
        })
        self._episode = None

    def _navigation(self):
        if not self.nav_errors:
            return None
        outages = list(self.outages)
        if self._outage is not None:  # mission ended during an outage
            o = self._outage
            outages.append({"start_t": o["start_t"], "duration_s": o["last_t"] - o["start_t"] + self.scenario.tick_seconds,
                            "max_error_m": o["max_error_m"], "end_error_m": o["end_error_m"],
                            "end_a95_m": o["end_a95_m"], "end_hold_error_m": o["end_hold_error_m"],
                            "recovery_s": None})
        errors = sorted(self.nav_errors)
        p95 = errors[min(len(errors) - 1, math.ceil(0.95 * len(errors)) - 1)]
        n = len(self.nav_errors)
        return {
            "mean_error_m": sum(errors) / n,
            "p95_error_m": p95,
            "max_error_m": errors[-1],
            "within_95_ellipse": self.nav_within / n,
            "mode_share": {m: c / n for m, c in self.nav_modes.items()},
            "outages": outages,
        }

    def build(self, agent_board, completed):
        if self._episode:
            self._close(self._last_t + self.scenario.tick_seconds)

        b, j = self.benign, self.jamming
        delays = [e["first_alarm_delay_s"] for e in self.episodes if e["first_alarm_delay_s"] is not None]
        return {
            "scenario": self.scenario.name,
            "mode": self.scenario.mode,
            "completed": completed,
            "duration_s": self.ticks * self.scenario.tick_seconds,
            "ticks": self.ticks,
            "distance_km": round(self.distance_km, 2),
            "benign": {
                **b,
                "false_alarm_rate": b["false_alarm_ticks"] / b["ticks"] if b["ticks"] else None,
            },
            "jamming": {
                **j,
                "detection_rate": j["detected_ticks"] / j["ticks"] if j["ticks"] else None,
                "quiet_share": j["quiet_ticks"] / j["ticks"] if j["ticks"] else None,
            },
            "episodes": self.episodes,
            "episodes_detected": sum(e["first_alarm_delay_s"] is not None for e in self.episodes),
            "mean_detection_delay_s": sum(delays) / len(delays) if delays else None,
            "navigation": self._navigation(),
            "agents": agent_board,
            "notes": [
                "Link data is replayed from real JamShield recordings selected by scenario geometry; "
                "it is not an RF propagation model.",
                f"Each jamming recording starts at a seeded random point (seed {self.scenario.seed}) "
                "unless a start row is set, so outcomes vary with the seed.",
                "Random and reactive jammers are intermittent: 'quiet share' is the fraction of jamming "
                f"polls whose noise floor is at benign level (<= {self.benign_level:.1f} dBm).",
                "Navigation: 2-D, constant altitude; IMU and GPS are simulated with assumed consumer-grade "
                "MEMS / civil-GPS error parameters. Navigation errors are measured against the simulated "
                "true position, which the agents never see. 'Last-fix hold' is the error if the UAV had "
                "simply kept its last accepted GPS position.",
            ],
        }
