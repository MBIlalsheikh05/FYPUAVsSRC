"""915 MHz telemetry link model (UAV <-> ground control station).

Models a long-range FHSS telemetry modem of the SiK / RFD900 class operating
in the 902-928 MHz ISM band. Every number here is a documented simulation
assumption, not a measurement.

Physics per tick (1 s) and per channel c:
  FSPL(d, f) = 20 log10(d_km) + 20 log10(f_MHz) + 32.44                 [dB]
  S_c   = P_tx + G_tx + G_rx - FSPL(d_gcs, f_c) - shadowing - fading_c  [dBm]
  N     = -174 + 10 log10(BW) + NF                                      [dBm]
  J_c   = sum over active jammers covering c of EIRP_j - FSPL(d_j, f_c)
          (wideband jammer power scales with the receiver bandwidth)
  SINR_c = S_c - 10 log10(10^(N/10) + 10^(J_c/10))
  PER_c  = 1 / (1 + exp((SINR_c + G_fec - S50) / slope))
Link PER is the mean over the hop set (uniform FHSS), mixed with the
reactive 'follower' jammer term. Delivered packets are drawn binomially.

The agent only ever receives `Link915.measure()` output: what a real modem
reports (RSSI, noise, SNR, packet counts, per-channel noise scan).
"""

import math
from dataclasses import dataclass, field, replace

import numpy as np

J_EDGE_DBM = -80.0          # jammer power at the zone edge = the -80 dBm RSSI threshold of the spec
FOLLOWER_REACTION_S = 0.008  # reactive jammer: time to detect a hop and retune


@dataclass(frozen=True)
class RadioConfig:
    n_channels: int = 50
    f_low_mhz: float = 902.4
    f_high_mhz: float = 927.6
    antenna_gain_dbi: float = 3.0       # each end
    noise_figure_db: float = 6.0
    bw_hz_per_kbps: float = 2000.0      # GFSK occupied bandwidth ~ 2 x bit rate
    shadow_sigma_db: float = 3.0        # slow fading, common to all channels
    fading_sigma_db: float = 1.0        # frequency-selective, per channel
    per_s50_db: float = 9.0             # SINR for 50 % packet error (no FEC)
    per_slope_db: float = 1.2
    fec_gain_db: float = 3.0
    packets_per_s_at_64k: float = 20.0  # telemetry stream at 64 kbps
    rssi_meas_sigma_db: float = 1.0
    scan_sigma_db: float = 2.0          # per-channel noise scan measurement noise
    tx_min_dbm: float = 20.0
    tx_max_dbm: float = 30.0
    rates_kbps: tuple = (64, 32, 16, 8)
    dwells_ms: tuple = (50, 20, 10, 5)
    hop_overhead_ms: float = 1.0        # retune / sync time lost per hop

    def frequencies(self):
        return np.linspace(self.f_low_mhz, self.f_high_mhz, self.n_channels)


@dataclass(frozen=True)
class RadioSettings:
    hop_set: tuple = tuple(range(50))
    tx_power_dbm: float = 27.0
    air_rate_kbps: int = 64
    fec: bool = False
    dwell_ms: int = 50


DEFAULT_SETTINGS = RadioSettings()


def fspl_db(d_km, f_mhz):
    return 20.0 * np.log10(np.maximum(d_km, 0.01)) + 20.0 * np.log10(f_mhz) + 32.44


def thermal_noise_dbm(cfg, rate_kbps):
    return -174.0 + 10.0 * math.log10(cfg.bw_hz_per_kbps * rate_kbps) + cfg.noise_figure_db


def packet_error_rate(cfg, sinr_db, fec):
    gain = cfg.fec_gain_db if fec else 0.0
    x = (np.asarray(sinr_db) + gain - cfg.per_s50_db) / cfg.per_slope_db
    return 1.0 / (1.0 + np.exp(np.clip(x, -50, 50)))


def _db_sum(*powers_dbm):
    total = sum(np.power(10.0, np.asarray(p) / 10.0) for p in powers_dbm)
    return 10.0 * np.log10(np.maximum(total, 1e-30))


@dataclass
class JammerRF:
    """RF behaviour of one jammer zone on the 915 MHz link."""
    id: str
    x_km: float
    y_km: float
    radius_km: float
    mode: str                   # partial | random_hop | follower | barrage
    coverage: float             # fraction of channels (partial / random_hop)
    duty: float = 1.0           # on-fraction when the UAV is outside the zone
    eirp_dbm: float = field(init=False)
    block_start: int = 0

    def __post_init__(self):
        # calibrate power so that at the zone edge the jammer arrives at J_EDGE_DBM
        # (mid-band): the zone radius is where jamming equals the link's minimum RSSI
        self.eirp_dbm = J_EDGE_DBM + float(fspl_db(self.radius_km, 915.0))


def default_rf_mode(family):
    return {"constant": "partial", "random": "random_hop", "reactive": "follower"}.get(family, "partial")


def default_coverage(mode):
    return {"partial": 0.5, "random_hop": 0.4, "follower": 1.0, "barrage": 1.0}[mode]


class Link915:
    def __init__(self, jammers, seed, cfg=RadioConfig()):
        self.cfg = cfg
        self.jammers = jammers
        self.freqs = cfg.frequencies()
        self.rng = np.random.default_rng(seed)
        n = cfg.n_channels
        for j in jammers:
            width = max(1, int(round(j.coverage * n)))
            j.block_start = int(self.rng.integers(0, n - width + 1)) if j.mode == "partial" else 0

    # ------------------------------------------------------------- jamming
    def _jammer_masks(self, active):
        """Per-jammer channel masks for this tick (wideband jammers only)."""
        n = self.cfg.n_channels
        masks = {}
        for j in self.jammers:
            if not active.get(j.id):
                continue
            if j.mode == "barrage":
                mask = np.ones(n, bool)
            elif j.mode == "partial":
                width = max(1, int(round(j.coverage * n)))
                mask = np.zeros(n, bool)
                mask[j.block_start:j.block_start + width] = True
            elif j.mode == "random_hop":
                mask = np.zeros(n, bool)
                mask[self.rng.choice(n, max(1, int(round(j.coverage * n))), replace=False)] = True
            else:  # follower: no persistent spectral footprint
                continue
            masks[j.id] = mask
        return masks

    def _jam_power(self, uav_km, masks, rate_kbps):
        """Wideband jamming power per channel (dBm), scaled to receiver bandwidth."""
        n = self.cfg.n_channels
        total_mw = np.zeros(n)
        bw_scale = rate_kbps / 64.0
        for j in self.jammers:
            if j.id not in masks:
                continue
            d = math.hypot(uav_km[0] - j.x_km, uav_km[1] - j.y_km)
            p = j.eirp_dbm - fspl_db(d, self.freqs) + 10.0 * math.log10(bw_scale)
            total_mw += np.where(masks[j.id], np.power(10.0, p / 10.0), 0.0)
        return np.where(total_mw > 0, 10.0 * np.log10(np.maximum(total_mw, 1e-30)), -np.inf)

    def _follower(self, uav_km, active, settings):
        """(fraction of packets hit, jammer power dBm) for reactive followers."""
        best = (0.0, -np.inf)
        dwell_s = settings.dwell_ms / 1000.0
        for j in self.jammers:
            if j.mode != "follower" or not active.get(j.id):
                continue
            d = math.hypot(uav_km[0] - j.x_km, uav_km[1] - j.y_km)
            power = j.eirp_dbm - float(fspl_db(d, 915.0)) + 10.0 * math.log10(settings.air_rate_kbps / 64.0)
            frac = max(0.0, 1.0 - FOLLOWER_REACTION_S / dwell_s)
            if power > best[1]:
                best = (frac, power)
        return best

    # ------------------------------------------------------------- link
    def _link_per(self, signal, noise, jam, follower, settings):
        cfg = self.cfg
        hop = np.asarray(settings.hop_set)
        sinr = signal - _db_sum(noise, jam)
        per_c = packet_error_rate(cfg, sinr, settings.fec)
        per_clean = float(per_c[hop].mean())
        frac, fpow = follower
        if frac > 0:
            sinr_f = signal[hop] - _db_sum(noise, np.maximum(jam[hop], fpow))
            per_f = float(packet_error_rate(cfg, sinr_f, settings.fec).mean())
            per = (1 - frac) * per_clean + frac * per_f
        else:
            per = per_clean
        return per, sinr

    def step(self, uav_km, gcs_km, jammer_active, settings):
        """Simulate one second. Returns (measurement for the agent, truth for evaluation)."""
        cfg = self.cfg
        d_gcs = math.hypot(uav_km[0] - gcs_km[0], uav_km[1] - gcs_km[1])
        shadow = float(self.rng.normal(0.0, cfg.shadow_sigma_db))
        fading = self.rng.normal(0.0, cfg.fading_sigma_db, cfg.n_channels)
        masks = self._jammer_masks(jammer_active)

        def evaluate(s):
            signal = (s.tx_power_dbm + 2 * cfg.antenna_gain_dbi
                      - fspl_db(d_gcs, self.freqs) - shadow - fading)
            noise = thermal_noise_dbm(cfg, s.air_rate_kbps)
            jam = self._jam_power(uav_km, masks, s.air_rate_kbps)
            follower = self._follower(uav_km, jammer_active, s)
            per, sinr = self._link_per(signal, noise, jam, follower, s)
            return signal, noise, jam, follower, per, sinr

        signal, noise, jam, follower, per, sinr = evaluate(settings)
        hop = np.asarray(settings.hop_set)

        n_tx = max(1, int(round(cfg.packets_per_s_at_64k * settings.air_rate_kbps / 64.0)))
        n_rx = int(self.rng.binomial(n_tx, 1.0 - per))
        hop_eff = max(0.0, 1.0 - cfg.hop_overhead_ms / settings.dwell_ms)
        throughput = settings.air_rate_kbps * (n_rx / n_tx) * (0.5 if settings.fec else 1.0) * hop_eff

        interference = _db_sum(noise, jam)                  # per channel, what a scan sees
        rssi = float(10 * np.log10(np.mean(np.power(10.0, signal[hop] / 10.0))))
        noise_meas = float(10 * np.log10(np.mean(np.power(10.0, interference[hop] / 10.0))))
        scan_noise_ref = _db_sum(thermal_noise_dbm(cfg, 64), self._jam_power(uav_km, masks, 64))
        scan = scan_noise_ref + self.rng.normal(0.0, cfg.scan_sigma_db, cfg.n_channels)

        measurement = {
            "rssi_dbm": round(rssi + float(self.rng.normal(0.0, cfg.rssi_meas_sigma_db)), 2),
            "noise_dbm": round(noise_meas, 2),
            "snr_db": round(rssi - noise_meas, 2),
            "packets_tx": n_tx,
            "packets_rx": n_rx,
            "throughput_kbps": round(throughput, 2),
            "scan_dbm": np.round(scan, 1).tolist(),
            "settings": settings,
        }

        # counterfactual: the same conditions with the static default radio
        _, _, _, _, base_per, _ = evaluate(DEFAULT_SETTINGS)
        jammed_mask = (jam > noise + 3.0)
        truth = {
            "distance_km": d_gcs,
            "per": per,
            "baseline_per": base_per,
            "jammed_channels": int(jammed_mask.sum()),
            "jammed_mask": jammed_mask.tolist(),
            "follower_fraction": follower[0],
            "mean_sinr_db": float(np.mean(sinr[hop])),
        }
        return measurement, truth


def settings_with(settings, **changes):
    return replace(settings, **changes)
