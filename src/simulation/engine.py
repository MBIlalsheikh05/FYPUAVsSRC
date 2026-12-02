"""Mission simulator: moves the UAV, generates sensor data, runs the agents.

Each tick:
  1. advance the true UAV state (waypoint route with coordinated turns, or a
     loiter orbit in timeline mode), sampled at the IMU rate inside the tick;
  2. decide the comm-link condition (jammer zone / timeline phase, else
     benign) and take the next real row of that JamShield recording;
  3. simulate IMU samples and one GPS epoch (C/N0 reduced by GPS jammers);
  4. pass everything through the orchestrator (all agents, in order);
  5. emit a tick record for the console. True position is used only for
     evaluation metrics, never given to the agents.
"""

import math
import random

from src.simulation.link915 import (
    DEFAULT_SETTINGS, JammerRF, Link915, RadioSettings, default_coverage, default_rf_mode,
)
from src.simulation.metrics import ReportBuilder
from src.simulation.path import OrbitPath, RoutePath, compass_deg
from src.simulation.recordings import BENIGN, scenario_family, scenario_label
from src.simulation.sensors import GpsConfig, ImuConfig, SensorSuite, gps_cn0_from_jammers

GPS_DENIED_CN0 = 15.0  # dB-Hz during a timeline 'GPS jammed' phase (well below tracking)


class SimulationEngine:
    def __init__(self, scenario, store, orchestrator, benign_level_dbm,
                 imu_cfg=ImuConfig(), gps_cfg=GpsConfig()):
        self.scenario = scenario
        self.store = store
        self.orchestrator = orchestrator
        self.orchestrator.reset()
        self.report = ReportBuilder(scenario, benign_level_dbm)
        self.cursors = self._start_rows()
        self.completed = False
        self.imu_cfg, self.gps_cfg = imu_cfg, gps_cfg
        self.sensors = SensorSuite(scenario.seed * 7919 + 17, imu_cfg, gps_cfg)
        self.n_sub = max(1, int(round(scenario.tick_seconds * imu_cfg.rate_hz)))

        s = scenario
        if s.mode == "map":
            self.path = RoutePath([(p.x, p.y) for p in s.waypoints], s.uav_speed_kmh)
            flight_s = self.path.length / self.path.speed
            self.total_ticks = min(s.max_ticks, math.ceil(flight_s / s.tick_seconds) + 1)
        else:
            self.path = OrbitPath((s.loiter.x, s.loiter.y), s.loiter_radius_km, s.uav_speed_kmh)
            self.phase_ends = []
            total = 0
            for phase in s.phases:
                total += phase.duration_ticks
                self.phase_ends.append(total)
            self.total_ticks = min(s.max_ticks, total)

        self.gps_zones = [(j.x * 1000, j.y * 1000, j.gps_radius * 1000) for j in s.jammers if j.jams_gps]
        x0, y0, h0 = self.path.state(0.0)[:3]
        self.mission = {"start_m": (x0, y0), "heading_rad": h0}

        # 915 MHz telemetry link: comm jammers as RF emitters
        self.benign_level = benign_level_dbm
        self.rf_jammers = []
        for j in s.jammers:
            if not j.jams_comm:
                continue
            mode = j.rf_mode if j.rf_mode != "auto" else default_rf_mode(scenario_family(j.recording))
            self.rf_jammers.append(JammerRF(j.id, j.x, j.y, j.radius_km, mode,
                                            j.coverage or default_coverage(mode),
                                            duty=self._duty(j.recording)))
        self.link = Link915(self.rf_jammers, seed=s.seed * 104729 + 3)
        self.duty_rng = random.Random(f"{s.seed}:duty")
        self.radio = DEFAULT_SETTINGS
        if s.mode == "timeline":
            # timeline phases jam the link from a notional emitter 1.5 km from the loiter centre
            self.timeline_rf = {}
            for i, p in enumerate(s.phases):
                if p.condition != BENIGN:
                    mode = default_rf_mode(scenario_family(p.condition))
                    self.timeline_rf[i] = JammerRF(f"P{i + 1}", s.loiter.x + 1.5, s.loiter.y, 4.0, mode,
                                                   default_coverage(mode))
            self.link = Link915(list(self.timeline_rf.values()), seed=s.seed * 104729 + 3)

    def _duty(self, recording):
        """Fraction of polls in which this recording's jammer is active (raised noise floor)."""
        rows = self.store.rows(recording)
        return sum(r["noise_floor_mean"] > self.benign_level for r in rows) / len(rows)

    def _jammer_activity(self, tick, condition, row):
        """Which RF jammers transmit this second. Inside the zone the replayed JamShield
        row decides (same intermittency Agent 1 sees); elsewhere the recording's duty cycle."""
        active = {}
        row_on = row["noise_floor_mean"] > self.benign_level
        if self.scenario.mode == "timeline":
            idx = self._phase_index(tick)
            for i, jr in self.timeline_rf.items():
                active[jr.id] = (i == idx) and row_on
            return active
        for jr in self.rf_jammers:
            if condition.get("zone_id") == jr.id:
                active[jr.id] = row_on
            else:
                active[jr.id] = self.duty_rng.random() < jr.duty
        return active

    def _start_rows(self):
        """Replay start row per jamming recording (explicit, or seeded random).

        Recordings were captured starting before the jammer switched on, so
        always replaying from row 0 would meet every jammer in its idle
        period. A seeded random start models meeting the jammer at an
        arbitrary moment of its operation, reproducibly.
        """
        s = self.scenario
        sources = [(j.recording, j.start_row) for j in s.jammers if j.jams_comm]
        sources += [(p.condition, p.start_row) for p in s.phases if p.condition != BENIGN]

        starts = {s.benign_recording: 0}
        for recording, start_row in sources:
            if recording in starts:
                continue
            n = len(self.store.rows(recording))
            if start_row is None:
                start_row = random.Random(f"{s.seed}:{recording}").randrange(n)
            starts[recording] = start_row % n
        self.start_rows = dict(starts)
        return starts

    # --------------------------------------------------------- condition ---
    def _phase_index(self, tick):
        return next(i for i, end in enumerate(self.phase_ends) if tick < end)

    def _condition(self, tick, x_km, y_km):
        s = self.scenario
        if s.mode == "map":
            inside = [
                (math.hypot(x_km - j.x, y_km - j.y), j)
                for j in s.jammers
                if j.jams_comm and math.hypot(x_km - j.x, y_km - j.y) <= j.radius_km
            ]
            if inside:
                _, jammer = min(inside, key=lambda item: item[0])
                return self._jamming(jammer.recording, jammer.label or jammer.id,
                                     zone_id=jammer.id, episode_key=f"zone:{jammer.id}")
            return self._benign()

        index = self._phase_index(tick)
        condition = s.phases[index].condition
        if condition == BENIGN:
            return {**self._benign(), "phase": index + 1}
        return {**self._jamming(condition, f"Phase {index + 1}",
                                episode_key=f"phase:{index}"), "phase": index + 1}

    def _gps_cn0(self, tick, x_m, y_m):
        """Mean C/N0 at the true position, and the id of the GPS jammer responsible."""
        s = self.scenario
        if s.mode == "timeline":
            phase = s.phases[self._phase_index(tick)]
            return (GPS_DENIED_CN0, f"phase {self._phase_index(tick) + 1}") if phase.gps_jammed \
                else (self.gps_cfg.cn0_nominal, None)
        cn0 = gps_cn0_from_jammers(x_m, y_m, self.gps_zones, self.gps_cfg)
        source = None
        if cn0 < self.gps_cfg.cn0_nominal:
            source = min((j for j in s.jammers if j.jams_gps),
                         key=lambda j: math.hypot(x_m / 1000 - j.x, y_m / 1000 - j.y) / j.gps_radius).id
        return cn0, source

    def _benign(self):
        rec = self.scenario.benign_recording
        return {"kind": "benign", "recording": rec, "family": BENIGN,
                "label": "Nominal link", "zone_id": None}

    @staticmethod
    def _jamming(recording, label, zone_id=None, episode_key=None):
        return {"kind": "jamming", "recording": recording, "family": scenario_family(recording),
                "label": label, "zone_id": zone_id, "episode_key": episode_key,
                "source": scenario_label(recording)}

    def _next_row(self, recording):
        rows = self.store.rows(recording)
        cursor = self.cursors.get(recording, 0)
        self.cursors[recording] = cursor + 1
        return rows[cursor % len(rows)]

    # -------------------------------------------------------------- run ---
    def ticks(self):
        s = self.scenario
        gx, gy = s.gcs.x, s.gcs.y
        dt = s.tick_seconds
        prev_condition, prev_leg, prev_gps_jam = None, None, None
        hold_fix = None  # last GPS fix the navigation agent accepted (baseline)

        for tick in range(self.total_ticks):
            t = round(tick * dt, 3)
            x_m, y_m, h, speed, _, leg = self.path.state(t)
            x, y = x_m / 1000.0, y_m / 1000.0
            vx, vy = speed * math.cos(h), speed * math.sin(h)

            condition = self._condition(tick, x, y)
            row = self._next_row(condition["recording"])

            imu = []
            if tick:
                states = [self.path.state(t - dt + i * dt / self.n_sub)[:4] for i in range(self.n_sub + 1)]
                imu = self.sensors.imu_samples(states)
            cn0_mean, gps_jammer = self._gps_cn0(tick, x_m, y_m)
            gps = self.sensors.gps(x_m, y_m, vx, vy, cn0_mean)

            events = []
            if tick == 0:
                events.append({"level": "info", "source": "MISSION", "message": f"Mission start · {s.name}"})
            key = (condition["kind"], condition.get("zone_id"),
                   condition.get("phase") if condition["kind"] == "jamming" else None)
            if prev_condition is not None and key != prev_condition:
                if condition["kind"] == "jamming":
                    where = f"zone {condition['zone_id']}" if condition["zone_id"] else f"phase {condition['phase']}"
                    events.append({"level": "warning", "source": "SIM",
                                   "message": f"Comm jamming active · {where} · {condition['source']}"})
                else:
                    events.append({"level": "info", "source": "SIM", "message": "Left comm-jamming area · benign link"})
            prev_condition = key
            gps_jam = gps_jammer is not None and cn0_mean < self.gps_cfg.cn0_degraded
            if prev_gps_jam is not None and gps_jam != prev_gps_jam:
                events.append({"level": "warning" if gps_jam else "info", "source": "SIM",
                               "message": f"GPS jamming active · {gps_jammer}" if gps_jam else "Left GPS-jamming area"})
            prev_gps_jam = gps_jam
            if leg is not None and prev_leg is not None and leg != prev_leg:
                events.append({"level": "info", "source": "UAV", "message": f"Waypoint {leg} reached"})
            prev_leg = leg

            jam_active = self._jammer_activity(tick, condition, row)
            link_meas, link_truth = self.link.step((x, y), (gx, gy), jam_active, self.radio)

            result = self.orchestrator.step({
                "tick": tick, "t": t, "dt": dt, "link_row": row, "imu": imu, "gps": gps,
                "link915": link_meas, "mission": self.mission, "condition": condition,
            })
            events.extend(result["events"])

            comm = result["agents"].get("agent3", {}).get("output")
            if comm:  # Agent 3 actuates the radio for the next second
                r = comm["radio"]
                self.radio = RadioSettings(tuple(r["hop_set"]), r["tx_power_dbm"], r["air_rate_kbps"],
                                           r["fec"], r["dwell_ms"])
            pdr = link_meas["packets_rx"] / link_meas["packets_tx"]
            jammed = link_truth["jammed_channels"] + (1 if link_truth["follower_fraction"] > 0 else 0)
            self.report.add_comm(t, comm, pdr, 1.0 - link_truth["baseline_per"], jammed)

            detection = result["agents"]["agent1"]["output"]
            alarm = bool(detection and detection["attack_detected"])
            nav = result["agents"].get("agent2", {}).get("output")
            nav_truth = None
            if nav and "x_km" in nav:
                err = math.hypot(nav["x_km"] * 1000 - x_m, nav["y_km"] * 1000 - y_m)
                if nav["gps"]["accepted"] and gps["position"]:
                    hold_fix = gps["position"]
                hold_err = math.hypot(hold_fix[0] - x_m, hold_fix[1] - y_m) if hold_fix else None
                nav_truth = {"error_m": round(err, 2), "hold_error_m": None if hold_err is None else round(hold_err, 1)}
                self.report.add_nav(t, nav, err, hold_err, gps_jam)

            self.report.add(t, condition, alarm, row["noise_floor_mean"], 0 if tick == 0 else speed * dt / 1000)

            yield {
                "type": "tick",
                "tick": tick,
                "t": t,
                "progress": (tick + 1) / self.total_ticks,
                "uav": {"x": round(x, 4), "y": round(y, 4), "heading": round(compass_deg(h), 1),
                        "speed_mps": round(speed, 2),
                        "distance_to_gcs_km": round(math.hypot(x - gx, y - gy), 3), "segment": leg},
                "condition": {k: v for k, v in condition.items() if k != "episode_key"},
                "gps_env": {"jammed": gps_jam, "jammer": gps_jammer, "cn0_mean": round(cn0_mean, 1)},
                "link": {
                    "station": row["station"],
                    "noise_floor_mean": round(row["noise_floor_mean"], 2),
                    "noise_floor": [row[f"per_antenna_noise_floor_{i}"] for i in range(1, 5)],
                    "sinr_mean": round(row["sinr_mean"], 2),
                    "rssi_mean": round(row["rssi_mean"], 2),
                },
                "agents": result["agents"],
                "nav_truth": nav_truth,
                "link_truth": {
                    "pdr": round(pdr, 3),
                    "baseline_pdr": round(1.0 - link_truth["baseline_per"], 3),
                    "jammed_mask": link_truth["jammed_mask"],
                    "jammers_active": [k for k, v in jam_active.items() if v],
                },
                "threat_level": result["threat_level"],
                "decision": result["decision"],
                "events": [{**e, "t": t} for e in events],
            }

        self.completed = True

    def final_report(self):
        return self.report.build(self.orchestrator.board(), self.completed)
