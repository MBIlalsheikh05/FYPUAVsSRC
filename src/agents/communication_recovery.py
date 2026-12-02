"""Agent 3 - Secure Communication / Communication Recovery Agent (v1).

Keeps the 915 MHz UAV-GCS telemetry link alive under jamming. Parameters
follow the FYP-I Progress Report: RSSI >= -80 dBm, SNR threshold 10-15 dB
(12 dB used), 3-5 reconnection attempts (3 used), 1-3 s channel-switching
delay (2 s used).

Inputs: only what a real telemetry modem reports (RSSI, noise, SNR, packet
counts, a per-channel noise scan) plus Agent 1's jamming alarm as an early
cue. The agent never sees the jammer configuration or any ground truth.

Behaviour:
  * link state machine: NOMINAL -> DEGRADED -> RECOVERING -> RESTORED / LOST
  * diagnosis-driven recovery ladder, each step time-bounded and logged:
      1. re-synchronise (up to 3 attempts)
      2. adaptive frequency hopping: exclude channels whose scan is >10 dB
         above the learned baseline (takes effect after the switching delay)
      3. faster hopping when loss is high on clean-looking channels
         (signature of a reactive / follower jammer)
      4. raise transmit power (3 dB steps, max 30 dBm)
      5. robust mode: FEC on, then halve the air data rate down to 8 kbps
      6. exhausted -> recommend hold position / return to base (Agent 4)
  * step-down with hysteresis once the link has been nominal for a while
  * link encryption state (simulated AES-128-CCM) with re-keying after a
    lost link is re-established.
"""

from dataclasses import dataclass

import numpy as np

from src.simulation.link915 import DEFAULT_SETTINGS, RadioConfig, settings_with, thermal_noise_dbm

NOMINAL, DEGRADED, RECOVERING, LOST = "NOMINAL", "DEGRADED", "RECOVERING", "LOST"


@dataclass(frozen=True)
class CommConfig:
    radio: RadioConfig = RadioConfig()
    rssi_min_dbm: float = -80.0
    snr_min_db: float = 12.0
    per_max: float = 0.10
    confirm_s: int = 2                # breach must persist this long ...
    confirm_cued_s: int = 1           # ... or this long when Agent 1 is alarming
    lost_timeout_s: int = 3           # no packets for this long -> LOST (heartbeat timeout)
    retries: int = 3
    switch_delay_s: int = 2
    exclude_margin_db: float = 10.0
    readmit_margin_db: float = 3.0
    min_channels: int = 8
    step_eval_s: int = 3              # observe each mitigation this long before escalating
    restore_good_s: int = 3           # healthy for this long -> RESTORED
    restore_per_factor: float = 0.5   # restore needs PER < 5 % (degrade at >= 10 %)
    restore_snr_margin_db: float = 2.0
    stepdown_after_s: int = 10        # initial wait before probing a step-down
    stepdown_every_s: int = 5
    probe_window_s: int = 8           # a relapse within this window reverts the step-down
    stepdown_backoff_max_s: int = 120
    lost_reevaluate_s: int = 5
    power_step_db: float = 3.0
    power_down_margin_db: float = 4.0  # step power down only if RSSI stays this far above the limit
    baseline_alpha: float = 0.1        # noise-floor tracking speed downwards
    baseline_rise_alpha: float = 0.01  # ... and (much slower) upwards
    rssi_alpha: float = 0.3            # RSSI smoothing (EWMA)


class CommunicationRecoveryAgent:
    def __init__(self, cfg=CommConfig()):
        self.cfg = cfg
        self.settings = DEFAULT_SETTINGS
        self.state = NOMINAL
        # the modem's own spec: thermal floor of the scan bandwidth (64 kbps reference)
        self.thermal_ref_dbm = thermal_noise_dbm(cfg.radio, 64)
        self.baseline = None
        self.bad = 0
        self.good = 0
        self.no_rx = 0
        self.rx_streak = 0
        self.rssi_avg = None
        self.diagnosis = None
        self.t = -1
        self.step_started = None
        self.retry_count = 0
        self.ladder = []
        self.last_action = "Monitoring"
        self.pending = None               # (apply_at_t, new_settings, description)
        self.outage_start = None
        self.was_lost = False
        self.nominal_since = 0
        self.last_stepdown = 0
        self.stepdown_wait = cfg.stepdown_after_s
        self.probe = None                 # (until_t, settings_before_step_down)
        self.key_epoch = 1
        self.crc_failures = 0
        self.restored = []                # time-to-restore values (s)
        self.events = []

    # ------------------------------------------------------------- helpers
    def _event(self, level, message):
        self.events.append({"level": level, "message": message})

    def _rssi_ok(self):
        """Low RSSI is a problem only while power can still be raised; at maximum
        power with good SNR and no loss it is a low-margin caution, not a fault."""
        return self.rssi_avg >= self.cfg.rssi_min_dbm or self.settings.tx_power_dbm >= self.cfg.radio.tx_max_dbm

    def _healthy(self, m, per):
        c = self.cfg
        # RSSI is smoothed (as modems do) so fading around the threshold does not flap the state.
        # Leaving a degraded state needs a stricter margin than entering it (hysteresis).
        if self.state == NOMINAL:
            return self._rssi_ok() and m["snr_db"] >= c.snr_min_db and per < c.per_max
        return (self._rssi_ok() and m["snr_db"] >= c.snr_min_db + c.restore_snr_margin_db
                and per < c.per_max * c.restore_per_factor)

    def _update_baseline(self, scan):
        """Noise-floor tracking by minimum statistics: follows drops quickly, rises very
        slowly, and ignores channels standing out from the band median (a jammer block),
        so a slowly approaching jammer is not learned as 'normal'."""
        median = float(np.median(scan))
        flat = scan < median + 6.0
        down = scan < self.baseline
        rate = np.where(down, self.cfg.baseline_alpha, self.cfg.baseline_rise_alpha)
        upd = flat | down
        self.baseline[upd] += rate[upd] * (scan[upd] - self.baseline[upd])

    def _elevated(self, scan):
        # reference = the lower of the learned baseline and the radio's known thermal floor,
        # so a slowly approaching barrage (uniform rise) cannot be absorbed into "normal"
        reference = np.minimum(self.baseline, self.thermal_ref_dbm + 3.0)
        return scan > reference + self.cfg.exclude_margin_db

    def _apply(self, settings, description, delay=0):
        if delay:
            self.pending = (self.t + delay, settings, description)
            self._event("info", f"{description} — takes effect in {delay} s (channel-switching delay)")
        else:
            self.settings = settings
            self._event("info", description)
        self.last_action = description

    # ------------------------------------------------------------- ladder
    def _build_ladder(self, m, scan, per):
        """Order mitigations from what the measurements indicate (diagnosis)."""
        hop = np.asarray(self.settings.hop_set)
        elevated = self._elevated(scan)
        wideband = elevated[hop].any()
        follower_signature = per >= self.cfg.per_max and not wideband and m["snr_db"] >= self.cfg.snr_min_db
        range_limited = m["rssi_dbm"] < self.cfg.rssi_min_dbm and not wideband

        # targeted fix for the diagnosed cause first; re-synchronisation for an
        # unexplained loss or a lost link; then the generic escalation
        steps = []
        if wideband:
            steps.append("afh")
        if follower_signature:
            steps.append("fast_hop")
        if range_limited:
            steps.append("power")
        self.diagnosis = ("wideband jamming" if wideband else "reactive (follower) jamming" if follower_signature
                          else "range / weak signal" if range_limited else "unexplained loss")
        if not steps or self.state == LOST or self.no_rx:
            steps.insert(0, "retry")
        steps += ["afh", "fast_hop", "power", "fec", "rate", "rate", "rate"]
        seen, ordered = set(), []
        for s in steps:  # keep first occurrence, but allow repeated 'rate' steps
            if s == "rate" or s not in seen:
                ordered.append(s)
                seen.add(s)
        return ordered

    def _try(self, step, scan):
        """Apply one mitigation. Returns False if it is not applicable (skip to next)."""
        c, s, radio = self.cfg, self.settings, self.cfg.radio
        if step == "retry":
            if self.retry_count >= c.retries:
                return False
            self.retry_count += 1
            self.last_action = f"Re-synchronising link (attempt {self.retry_count}/{c.retries})"
            self._event("info", self.last_action)
            return True
        if step == "afh":
            elevated = self._elevated(scan)
            hop = set(s.hop_set)
            clean = [ch for ch in range(radio.n_channels) if not elevated[ch]]
            if len(clean) < c.min_channels:
                clean = list(np.argsort(scan)[: c.min_channels])
            new = tuple(sorted(int(ch) for ch in clean))
            if set(new) == hop:
                return False
            excluded = radio.n_channels - len(new)
            self._apply(settings_with(s, hop_set=new),
                        f"Adaptive hopping: {excluded} jammed channel(s) excluded, {len(new)} in use",
                        delay=c.switch_delay_s)
            return True
        if step == "fast_hop":
            dwells = radio.dwells_ms
            i = dwells.index(s.dwell_ms)
            if i + 1 >= len(dwells):
                return False
            why = " (counter reactive jammer)" if self.diagnosis == "reactive (follower) jamming" else ""
            self._apply(settings_with(s, dwell_ms=dwells[i + 1]),
                        f"Faster hopping: dwell {s.dwell_ms} → {dwells[i + 1]} ms{why}")
            return True
        if step == "power":
            if s.tx_power_dbm >= radio.tx_max_dbm:
                return False
            p = min(radio.tx_max_dbm, s.tx_power_dbm + c.power_step_db)
            self._apply(settings_with(s, tx_power_dbm=p), f"Transmit power {s.tx_power_dbm:.0f} → {p:.0f} dBm")
            return True
        if step == "fec":
            if s.fec:
                return False
            self._apply(settings_with(s, fec=True), "Robust mode: forward error correction ON")
            return True
        if step == "rate":
            rates = radio.rates_kbps
            i = rates.index(s.air_rate_kbps)
            if i + 1 >= len(rates):
                return False
            self._apply(settings_with(s, air_rate_kbps=rates[i + 1]),
                        f"Robust mode: air data rate {s.air_rate_kbps} → {rates[i + 1]} kbps")
            return True
        return False

    def _advance_ladder(self, scan):
        while self.ladder:
            step = self.ladder.pop(0)
            if self._try(step, scan):
                self.step_started = self.t
                return True
        return False

    # ------------------------------------------------------------- step-down
    def _step_down(self, scan):
        before = self.settings
        if self._step_down_once(scan):
            self.probe = (self.t + self.cfg.probe_window_s, before)
            return True
        return False

    def _step_down_once(self, scan):
        s, radio, c = self.settings, self.cfg.radio, self.cfg
        if s.air_rate_kbps != DEFAULT_SETTINGS.air_rate_kbps:
            rates = radio.rates_kbps
            new = rates[rates.index(s.air_rate_kbps) - 1]
            self._apply(settings_with(s, air_rate_kbps=new), f"Threat cleared: air data rate restored to {new} kbps")
        elif s.fec:
            self._apply(settings_with(s, fec=False), "Threat cleared: forward error correction OFF")
        elif s.tx_power_dbm > DEFAULT_SETTINGS.tx_power_dbm and \
                self._last_rssi - c.power_step_db >= c.rssi_min_dbm + c.power_down_margin_db:
            p = max(DEFAULT_SETTINGS.tx_power_dbm, s.tx_power_dbm - c.power_step_db)
            self._apply(settings_with(s, tx_power_dbm=p), f"Threat cleared: transmit power reduced to {p:.0f} dBm")
        elif s.dwell_ms != DEFAULT_SETTINGS.dwell_ms:
            dwells = radio.dwells_ms
            new = dwells[dwells.index(s.dwell_ms) - 1]
            self._apply(settings_with(s, dwell_ms=new), f"Threat cleared: hop dwell restored to {new} ms")
        elif len(s.hop_set) < radio.n_channels:
            ok = scan <= np.minimum(self.baseline, self.thermal_ref_dbm + 3.0) + c.readmit_margin_db
            readmit = [ch for ch in range(radio.n_channels) if ch not in s.hop_set and ok[ch]]
            if not readmit:
                return False
            new = tuple(sorted(set(s.hop_set) | set(readmit)))
            self._apply(settings_with(s, hop_set=new), f"Threat cleared: {len(readmit)} channel(s) re-admitted ({len(new)} in use)")
        else:
            return False
        return True

    # ------------------------------------------------------------- main step
    def step(self, m, threat_cue=False):
        c = self.cfg
        self.events = []
        self.t += 1
        scan = np.asarray(m["scan_dbm"], dtype=float)
        if self.baseline is None:
            self.baseline = scan.copy()

        if self.pending and self.t >= self.pending[0]:
            self.settings = self.pending[1]
            self._event("info", "Channel switch complete — new hop set active")
            self.pending = None

        n_tx, n_rx = m["packets_tx"], m["packets_rx"]
        per = 1.0 - n_rx / n_tx if n_tx else 1.0
        self.crc_failures += n_tx - n_rx
        self.no_rx = self.no_rx + 1 if n_rx == 0 else 0
        self.rx_streak = self.rx_streak + 1 if n_rx > 0 else 0
        self.rssi_avg = m["rssi_dbm"] if self.rssi_avg is None else \
            self.rssi_avg + c.rssi_alpha * (m["rssi_dbm"] - self.rssi_avg)
        self._last_rssi = self.rssi_avg
        healthy = self._healthy(m, per)

        if healthy:
            self.good += 1
            self.bad = 0
            if self.state == NOMINAL:  # learn the clean-spectrum baseline
                self._update_baseline(scan)
        else:
            self.bad += 1
            self.good = 0

        # ---- LOST: heartbeat timeout
        if self.no_rx >= c.lost_timeout_s and self.state != LOST:
            self.state = LOST
            self.was_lost = True
            self.outage_start = self.outage_start if self.outage_start is not None else self.t - self.no_rx
            self._event("critical", f"LINK LOST — no telemetry for {self.no_rx} s")
            self.step_started = self.t
            if not self.ladder:
                self.ladder = self._build_ladder(m, scan, per)

        # ---- telemetry flowing again after a loss: link re-established but not yet healthy
        if self.state == LOST and self.rx_streak >= 2:
            self.state = RECOVERING
            self._event("warning", "Telemetry re-established (degraded) — continuing recovery")

        # ---- recovery complete
        if self.state in (DEGRADED, RECOVERING, LOST) and self.good >= c.restore_good_s:
            ttr = self.t - (self.outage_start if self.outage_start is not None else self.t)
            self.restored.append(ttr)
            self._event("good", f"LINK RESTORED after {ttr} s ({self._settings_summary()})")
            if self.was_lost:
                self.key_epoch += 1
                self._event("good", f"Session re-keyed after link re-establishment (key epoch {self.key_epoch})")
            self.state, self.ladder, self.retry_count = NOMINAL, [], 0
            self.outage_start, self.was_lost = None, False
            self.nominal_since = self.last_stepdown = self.t
            self.last_action = "Monitoring"

        # ---- degradation detected
        confirm = c.confirm_cued_s if threat_cue else c.confirm_s
        if self.probe and self.t > self.probe[0]:
            self.probe = None  # step-down held: probe succeeded
        if self.state == NOMINAL and self.bad >= 1 and self.probe and self.t <= self.probe[0]:
            # the last step-down caused a relapse: roll it back at once and back off
            self.settings = self.probe[1]
            self.probe = None
            self.stepdown_wait = min(c.stepdown_backoff_max_s, self.stepdown_wait * 2)
            self.last_action = "Step-down rolled back"
            self._event("warning", f"Step-down probe failed (threat still present) — settings rolled back; "
                                   f"next probe in {self.stepdown_wait} s")
            self.bad = 0
        if self.state == NOMINAL and self.bad >= confirm:
            self.state = DEGRADED
            self.outage_start = self.t - self.bad + 1
            reasons = []
            if not self._rssi_ok():
                reasons.append(f"RSSI {self.rssi_avg:.0f} dBm")
            if m["snr_db"] < c.snr_min_db:
                reasons.append(f"SNR {m['snr_db']:.0f} dB")
            if per >= c.per_max:
                reasons.append(f"packet loss {per:.0%}")
            if not reasons:
                reasons.append(f"intermittent loss (PER {per:.0%})")
            self.ladder = self._build_ladder(m, scan, per)
            self._event("warning", "Link DEGRADED — " + ", ".join(reasons) + f" · diagnosis: {self.diagnosis}"
                        + (" (Agent 1 alarm cue)" if threat_cue else ""))
            self.step_started = None

        # ---- execute / escalate the ladder
        if self.state in (DEGRADED, RECOVERING, LOST) and self.bad and not self.pending:
            due = self.step_started is None or self.t - self.step_started >= (
                1 if self.ladder and self.ladder[0] == "retry" else c.step_eval_s)
            if not self.ladder and self.t - (self.step_started or 0) >= c.lost_reevaluate_s:
                # feedback loop: conditions change (UAV moves, jammer changes) — re-diagnose
                self.ladder = self._build_ladder(m, scan, per)
                self.retry_count = 0
                self.step_started = None
                due = True
            if due:
                if self._advance_ladder(scan):
                    if self.state == DEGRADED:
                        self.state = RECOVERING
                elif self.state != LOST and self.last_action != "Mitigation exhausted":
                    self.last_action = "Mitigation exhausted"
                    self._event("critical", "All link mitigations exhausted — link remains degraded")

        # ---- step-down once the threat has passed (probe with rollback + exponential backoff)
        if self.state == NOMINAL and self.settings != DEFAULT_SETTINGS and self.good >= self.stepdown_wait \
                and self.t - self.last_stepdown >= c.stepdown_every_s and not self.probe:
            if self._step_down(scan):
                self.last_stepdown = self.t
        if self.settings == DEFAULT_SETTINGS and self.state == NOMINAL:
            self.stepdown_wait = c.stepdown_after_s

        return self._report(m, per)

    # ------------------------------------------------------------- output
    def _settings_summary(self):
        s = self.settings
        return (f"{len(s.hop_set)} ch, {s.tx_power_dbm:.0f} dBm, {s.air_rate_kbps} kbps"
                f"{', FEC' if s.fec else ''}, {s.dwell_ms} ms dwell")

    def _report(self, m, per):
        s = self.settings
        if self.state == LOST or self.last_action == "Mitigation exhausted":
            rec = {"level": "critical", "text": "Telemetry link lost / unrecoverable — recommend hover or return to base"}
        elif self.state in (DEGRADED, RECOVERING):
            rec = {"level": "caution", "text": f"Link degraded — mitigation in progress ({self.last_action})"}
        elif self.rssi_avg is not None and self.rssi_avg < self.cfg.rssi_min_dbm:
            rec = {"level": "caution",
                   "text": f"Low link margin (RSSI {self.rssi_avg:.0f} dBm at max power) — approaching range limit"}
        elif s != DEFAULT_SETTINGS:
            rec = {"level": "ok", "text": f"Link nominal on adapted settings ({self._settings_summary()})"}
        else:
            rec = {"level": "ok", "text": "Link nominal"}
        return {
            "link_state": self.state,
            "rssi_dbm": m["rssi_dbm"],
            "noise_dbm": m["noise_dbm"],
            "snr_db": m["snr_db"],
            "per": round(per, 4),
            "pdr": round(1.0 - per, 4),
            "throughput_kbps": m["throughput_kbps"],
            "channels": {"active": len(s.hop_set), "total": self.cfg.radio.n_channels,
                         "excluded": [ch for ch in range(self.cfg.radio.n_channels) if ch not in s.hop_set]},
            "spectrum_dbm": m["scan_dbm"],
            # the reference the agent actually judges channels against
            "baseline_dbm": np.round(np.minimum(self.baseline, self.thermal_ref_dbm + 3.0), 1).tolist(),
            "radio": {"tx_power_dbm": s.tx_power_dbm, "air_rate_kbps": s.air_rate_kbps, "fec": s.fec,
                      "dwell_ms": s.dwell_ms, "hop_set": list(s.hop_set),
                      "pending_switch": self.pending is not None},
            "recovery": {"action": self.last_action, "diagnosis": self.diagnosis, "steps_left": len(self.ladder),
                         "retry": self.retry_count, "outage_s": None if self.outage_start is None else self.t - self.outage_start},
            "encryption": {"cipher": "AES-128-CCM (simulated)", "key_epoch": self.key_epoch,
                           "crc_auth_failures": self.crc_failures},
            "recommendation": rec,
            "events": self.events,
        }
