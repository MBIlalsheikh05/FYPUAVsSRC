// Operations view: live mission run over the websocket.
import { api, COLORS, escapeHtml, FAMILY_COLORS, missionClock, pct, shortClock, toast } from "./api.js";
import { SpectrumChart, TimelineStrip, TimeSeriesChart } from "./charts.js";
import { TacticalMap } from "./map.js";

const $ = (id) => document.getElementById(id);
const LOG_LIMIT = 400;
const ICONS = { info: "ℹ", warning: "⚠", critical: "⛔", good: "✔" };

export class OperationsView {
  constructor(ctx) {
    this.ctx = ctx; // { config, recordings, agents }
    this.state = "STANDBY";
    this.speed = 5;
    this.map = new TacticalMap($("ops-map"), {
      area: ctx.config.area_km, recordings: ctx.recordings, tooltip: $("map-tooltip"),
    });
    const tip = $("chart-tooltip");
    this.spectrum = new SpectrumChart($("chart-spectrum"), { tooltip: tip });
    this.charts = {
      snr: new TimeSeriesChart($("chart-snr"), { color: COLORS.accent, refLine: { y: 12 }, minSpan: 20, unit: "dB", name: "915 link SNR", tooltip: tip }),
      prob: new TimeSeriesChart($("chart-prob"), { color: "#d95926", fill: true, yMin: 0, yMax: 1, refLine: { y: ctx.config.decision_threshold }, unit: "", decimals: 2, name: "Attack probability", tooltip: tip }),
      nav: new TimeSeriesChart($("chart-nav"), { color: "#199e70", series2: { color: "#fab219", name: "95% bound" },
        yMin: 0, minSpan: 10, unit: "m", name: "Position error (truth)", tooltip: tip }),
    };
    this.timeline = new TimelineStrip($("timeline"), ["COMM TRUTH", "AGENT-1", "AGENT-3 LINK", "GPS SIGNAL", "AGENT-2 NAV", "AGENT-4 DECISION"]);
    this.renderAgents(ctx.agents);
    this.renderSpeed();
    this.bind();
    this.connect();
  }

  // ------------------------------------------------------------ setup
  bind() {
    $("scenario-select").addEventListener("change", (e) => this.selectScenario(e.target.value));
    $("btn-start").addEventListener("click", () => this.start());
    $("btn-pause").addEventListener("click", () => this.togglePause());
    $("btn-stop").addEventListener("click", () => this.send({ action: "stop" }));
    $("report-close").addEventListener("click", () => $("report-modal").classList.add("hidden"));
    $("report-export").addEventListener("click", () => this.exportReport());
  }

  renderSpeed() {
    const group = $("speed-group");
    group.innerHTML = "";
    for (const s of this.ctx.config.speeds) {
      const b = document.createElement("button");
      b.textContent = `${s}×`;
      b.className = s === this.speed ? "on" : "";
      b.addEventListener("click", () => {
        this.speed = s;
        this.renderSpeed();
        this.send({ action: "speed", speed: s });
      });
      group.appendChild(b);
    }
  }

  async loadScenarioList(selectId) {
    const list = await api("/api/scenarios");
    const select = $("scenario-select");
    select.innerHTML = "";
    const groups = { true: "BUILT-IN PRESETS", false: "OPERATOR SCENARIOS" };
    for (const preset of [true, false]) {
      const items = list.filter((s) => s.preset === preset);
      if (!items.length) continue;
      const og = document.createElement("optgroup");
      og.label = groups[preset];
      for (const s of items) {
        const o = document.createElement("option");
        o.value = s.id;
        o.textContent = `${s.name}  ·  ${s.mode.toUpperCase()}`;
        og.appendChild(o);
      }
      select.appendChild(og);
    }
    const target = selectId && list.some((s) => s.id === selectId) ? selectId : list[0]?.id;
    if (target) {
      select.value = target;
      await this.selectScenario(target);
    }
  }

  async selectScenario(id) {
    if (this.state === "RUNNING" || this.state === "PAUSED") this.send({ action: "stop" });
    this.scenario = await api(`/api/scenarios/${id}`);
    this.map.setScenario(this.scenario);
    this.map.resetDynamic();
    const s = this.scenario;
    const detail = s.mode === "map"
      ? `${s.waypoints.length} waypoints · ${s.jammers.length} jammer zone${s.jammers.length === 1 ? "" : "s"} · ${s.uav_speed_kmh} km/h`
      : `${s.phases.length} phases · loiter r=${s.loiter_radius_km} km`;
    $("scenario-brief").innerHTML = `<b>${escapeHtml(s.name)}</b> — ${escapeHtml(s.description || "")}<br><span class="dim">${detail} · seed ${s.seed}</span>`;
    this.setHud(null);
  }

  // ------------------------------------------------------------ websocket
  connect() {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    this.ws = new WebSocket(`${proto}://${location.host}/ws/run`);
    this.ws.onopen = () => this.setConn(true);
    this.ws.onclose = () => {
      this.setConn(false);
      if (this.state === "RUNNING" || this.state === "PAUSED") this.setState("STANDBY");
      setTimeout(() => this.connect(), 2000);
    };
    this.ws.onmessage = (e) => this.handle(JSON.parse(e.data));
  }

  send(message) {
    if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify(message));
  }

  setConn(up) {
    const c = $("conn");
    c.className = `conn ${up ? "conn-up" : "conn-down"}`;
    c.lastElementChild.textContent = up ? "LINKED" : "OFFLINE";
  }

  // ------------------------------------------------------------ run control
  start() {
    if (!this.scenario) return;
    if (this.ws?.readyState !== WebSocket.OPEN) return toast("Backend not connected", true);
    this.send({ action: "start", scenario_id: this.scenario.id, speed: this.speed });
  }

  togglePause() {
    if (this.state === "RUNNING") this.send({ action: "pause" });
    else if (this.state === "PAUSED") this.send({ action: "resume" });
  }

  setState(state) {
    this.state = state;
    const pill = $("run-state");
    pill.textContent = state;
    pill.className = `pill ${{ RUNNING: "pill-running", PAUSED: "pill-paused", COMPLETE: "pill-complete" }[state] || "pill-idle"}`;
    const active = state === "RUNNING" || state === "PAUSED";
    $("btn-start").disabled = active;
    $("btn-pause").disabled = !active;
    $("btn-stop").disabled = !active;
    $("btn-pause").textContent = state === "PAUSED" ? "▶ RESUME" : "❚❚ PAUSE";
    $("scenario-select").disabled = active;
  }

  resetRun(init) {
    this.map.setScenario(init.scenario);
    this.map.resetDynamic();
    Object.values(this.charts).forEach((c) => c.reset());
    this.spectrum.reset();
    this.timeline.reset(init.total_ticks, init.scenario.tick_seconds);
    $("event-log").innerHTML = "";
    this.logCount = 0;
    this.falseAlarms = 0;
    this.prevAlarm = false;
    this.episodeStart = null;
    this.episodeKey = null;
    this.lastDelay = null;
    this.report = null;
    this.renderAgents(init.agents);
    this.setFlight(null);
    $("decision-sev").textContent = "";
    const starts = Object.entries(init.start_rows)
      .filter(([rec]) => !rec.startsWith("data_benign"))
      .map(([rec, row]) => `${this.ctx.recordings[rec]?.label || rec} @ row ${row}`).join(" · ");
    this.log({ t: 0, level: "info", source: "SYSTEM", message: `Scenario loaded · ${init.total_ticks} ticks${starts ? ` · replay ${starts}` : ""}` });
    for (const a of init.agents.filter((x) => x.status === "OFFLINE")) {
      this.log({ t: 0, level: "warning", source: a.role, message: `${a.name} OFFLINE — not yet implemented` });
    }
  }

  // ------------------------------------------------------------ messages
  handle(msg) {
    if (msg.type === "init") {
      this.resetRun(msg);
      this.setState("RUNNING");
    } else if (msg.type === "tick") {
      this.onTick(msg);
    } else if (msg.type === "state") {
      this.setState(msg.state);
    } else if (msg.type === "report") {
      this.report = msg;
      this.setState(msg.completed ? "COMPLETE" : "STANDBY");
      this.log({ t: msg.duration_s, level: "info", source: "MISSION", message: msg.completed ? "Mission complete · after-action report ready" : "Mission stopped by operator" });
      this.showReport(msg);
    } else if (msg.type === "error") {
      toast(msg.message, true);
    }
  }

  onTick(tick) {
    const { uav, condition, link } = tick;
    const det = tick.agents.agent1.output;
    const alarm = !!det?.attack_detected;
    const jamming = condition.kind === "jamming";
    const famColor = jamming ? FAMILY_COLORS[condition.family] : null;

    // clocks / progress
    $("mission-clock").textContent = missionClock(tick.t);
    $("progress-bar").style.width = `${(100 * tick.progress).toFixed(1)}%`;

    // map
    const nav = tick.agents.agent2?.output;
    const comm = tick.agents.agent3?.output;
    const gpsEnv = tick.gps_env || {};
    const flight = tick.flight || { mode: "MISSION" };
    this.map.update({ x: uav.x, y: uav.y, heading: uav.heading, alarm, zoneId: condition.zone_id,
      gpsZoneId: gpsEnv.jammed ? gpsEnv.jammer : null, linkState: comm?.link_state, flightMode: flight.mode });
    this.map.updateEstimate(nav);
    this.map.updateFlight(flight, tick.decision);
    this.setFlight(flight.mode);
    this.setHud(tick);

    // threat badge
    const badge = $("threat-badge");
    badge.className = `threat ${alarm ? "threat-jamming" : "threat-nominal"}`;
    badge.innerHTML = alarm
      ? `<span class="threat-icon">⛔</span><span class="threat-text">JAMMING DETECTED</span>`
      : `<span class="threat-icon">✔</span><span class="threat-text">THREAT: NOMINAL</span>`;

    // detection bookkeeping (client-side live KPIs; the server report is authoritative)
    const key = jamming ? `${condition.zone_id ?? ""}|${condition.phase ?? ""}` : null;
    if (key !== this.episodeKey) {
      this.episodeKey = key;
      this.episodeStart = jamming ? tick.t : null;
      this.episodeDetected = false;
    }
    if (jamming && alarm && !this.episodeDetected) {
      this.episodeDetected = true;
      this.lastDelay = tick.t - this.episodeStart;
    }
    if (!jamming && alarm && !this.prevAlarm) this.falseAlarms += 1;
    this.prevAlarm = alarm;

    // KPIs
    if (comm) {
      $("k-rssi").textContent = comm.rssi_dbm.toFixed(0);
      $("k-rssi").parentElement.className = `kpi-v mono ${comm.rssi_dbm < -80 ? "warn" : ""}`;
      $("k-snr").textContent = comm.snr_db.toFixed(0);
      $("k-snr").parentElement.className = `kpi-v mono ${comm.snr_db < 0 ? "alarm" : comm.snr_db < 12 ? "warn" : ""}`;
      $("k-pdr").textContent = (100 * comm.pdr).toFixed(0);
      $("k-pdr").parentElement.className = `kpi-v mono ${comm.pdr < 0.5 ? "alarm" : comm.pdr < 0.9 ? "warn" : ""}`;
    }
    $("k-prob").textContent = det ? det.attack_probability.toFixed(2) : "—";
    $("k-prob").parentElement.classList.toggle("alarm", alarm);
    this.lastNoise = link.noise_floor_mean.toFixed(1);  // JamShield proxy feature shown on Agent 1's card
    $("k-fa").textContent = this.falseAlarms;
    $("k-delay").textContent = this.lastDelay === null ? "—" : this.lastDelay.toFixed(0);
    $("station").textContent = `STA ${link.station}`;
    const cn0 = nav?.gps?.cn0;
    $("k-cn0").textContent = cn0 === null || cn0 === undefined ? "—" : cn0.toFixed(0);
    $("k-cn0").parentElement.className = `kpi-v mono ${cn0 < 28 ? "alarm" : cn0 < 35 ? "warn" : ""}`;
    const ins = nav?.nav_mode === "INS ONLY";
    $("k-naverr").textContent = tick.nav_truth ? tick.nav_truth.error_m.toFixed(1) : "—";
    $("k-nav95").textContent = nav?.ellipse ? nav.ellipse.a95_m.toFixed(0) : "—";
    $("k-nav95").parentElement.className = `kpi-v mono ${ins ? "warn" : ""}`;

    // charts + timeline
    const label = jamming ? condition.source : "Benign link";
    const linkBad = comm && comm.link_state !== "NOMINAL";
    if (comm) {
      this.charts.snr.push(tick.t, comm.snr_db, { band: linkBad ? (comm.link_state === "LOST" ? COLORS.crit : COLORS.warn) : null,
        label: `${comm.link_state} · PDR ${(100 * comm.pdr).toFixed(0)}%` });
      this.spectrum.set(comm.spectrum_dbm, comm.baseline_dbm, new Set(comm.radio.hop_set));
    }
    this.charts.prob.push(tick.t, det ? det.attack_probability : 0, { band: famColor, alarm, label });
    if (tick.nav_truth) {
      this.charts.nav.push(tick.t, tick.nav_truth.error_m, {
        y2: nav.ellipse.a95_m, band: ins ? "#fab219" : null, label: nav.nav_mode });
    }
    const gpsColor = cn0 === undefined || cn0 === null ? null : cn0 < 28 ? COLORS.crit : cn0 < 35 ? "#8a6410" : "#1a2a1d";
    const navColor = !nav ? null : ins ? COLORS.warn : nav.nav_mode === "GPS DEGRADED" ? "#8a6410" : "#1a2a1d";
    const linkColor = !comm ? null : comm.link_state === "LOST" ? COLORS.crit : linkBad ? COLORS.warn : "#1a2a1d";
    const act = tick.decision?.action;
    const decColor = !act ? null : { CONTINUE: "#1a2a1d", MONITOR: "#2a4f7a", CONTINUE_COMM: "#8a6410",
      CONTINUE_INS: "#8a6410", HOLD: COLORS.warn, RTB: "#ff6b6b" }[act];
    if (tick.total_ticks_est) this.timeline.setTotal(tick.total_ticks_est);
    this.timeline.set(tick.tick, [jamming ? famColor : FAMILY_COLORS.benign, alarm ? COLORS.crit : "#1a2a1d",
      linkColor, gpsColor, navColor, decColor]);

    // agents + decision
    this.updateAgents(tick.agents);
    this.updateDecision(tick.decision);

    for (const e of tick.events) this.log(e);
  }

  // ------------------------------------------------------------ panels
  renderAgents(agents) {
    const board = $("agent-board");
    board.innerHTML = "";
    const dec = agents.find((a) => a.id === "agent4");
    $("decision-head").innerHTML = dec?.status === "ONLINE"
      ? `${dec.role} DECISION <span class="agent-status on" style="display:inline-flex;margin-left:6px">ONLINE</span>`
      : "RECOVERY ACTION";
    for (const a of agents) {
      const online = a.status === "ONLINE";
      if (a.id === "agent4" && online) continue; // its live output is the decision panel below
      const card = document.createElement("div");
      card.className = `agent${online ? "" : " offline"}`;
      card.id = `card-${a.id}`;
      if (!online) {
        card.title = `${a.name} — not yet implemented, no output`;
        card.innerHTML = `<div class="agent-top"><span class="agent-role">${a.role}</span>
          <span class="agent-offline-name">${escapeHtml(a.name)}</span>
          <span class="agent-status off">OFFLINE</span></div>`;
        board.appendChild(card);
        continue;
      }
      card.innerHTML = `
        <div class="agent-top"><span class="agent-role">${a.role}</span>
          <span class="agent-status ${online ? "on" : "off"}">${a.status}</span></div>
        <div><span class="agent-name">${escapeHtml(a.name)}</span><span class="agent-ver">${escapeHtml(a.version)}</span></div>
        ${online ? `<div class="agent-out">${a.id === "agent2" ? this.navIdle() : a.id === "agent3" ? this.commIdle()
          : a.id === "agent4" ? this.decisionIdle() : this.agentIdle()}</div>` : ""}`;
      board.appendChild(card);
    }
    $("agents-online").textContent = `${agents.filter((a) => a.status === "ONLINE").length}/${agents.length} ONLINE`;
  }

  agentIdle() {
    return `<div class="meter"><div class="meter-fill"></div><div class="meter-mark"></div></div>
      <div class="agent-row"><span>P(attack) —</span><span class="verdict">STANDBY</span></div>
      <div class="agent-row dim"><span>confidence —</span><span>latency —</span></div>`;
  }

  commIdle() {
    return `<div class="agent-row"><span class="link-badge NOMINAL">STANDBY</span><span>915 MHz · 50 ch</span></div>
      <div class="agent-row dim"><span>RSSI — · SNR —</span><span>latency —</span></div>`;
  }

  updateCommCard(comm) {
    const card = $("card-agent3");
    if (!card || !comm) return;
    const r = comm.radio;
    card.classList.toggle("link-bad", comm.link_state === "DEGRADED" || comm.link_state === "RECOVERING");
    card.classList.toggle("link-lost", comm.link_state === "LOST");
    const rec = comm.recommendation;
    card.querySelector(".agent-out").innerHTML = `
      <div class="agent-row"><span class="link-badge ${comm.link_state}">${comm.link_state}</span>
        <span>PDR ${(100 * comm.pdr).toFixed(0)}% · ${comm.channels.active}/${comm.channels.total} ch</span></div>
      <div class="agent-row dim"><span>${r.tx_power_dbm.toFixed(0)}dBm · ${r.air_rate_kbps}k${r.fec ? " · FEC" : ""} · ${r.dwell_ms}ms dwell</span>
        <span title="AES-128-CCM (simulated) key epoch">🔒 key #${comm.encryption.key_epoch}</span></div>
      <div class="agent-action" title="${escapeHtml(comm.recovery.action)}">▸ ${escapeHtml(comm.recovery.action)}</div>
      ${rec.level !== "ok" ? `<div class="rec ${rec.level}">${rec.level === "caution" ? "⚠" : "⛔"} ${escapeHtml(rec.text)}</div>` : ""}`;
  }

  navIdle() {
    return `<div class="agent-row"><span class="nav-badge ok">STANDBY</span><span>GPS —</span></div>
      <div class="agent-row dim"><span>±95% —</span><span>latency —</span></div>`;
  }

  updateNavCard(nav) {
    const card = $("card-agent2");
    if (!card || !nav) return;
    const ins = nav.nav_mode === "INS ONLY";
    const badge = ins ? "ins" : nav.nav_mode === "GPS DEGRADED" ? "degraded" : "ok";
    card.classList.toggle("ins", ins);
    const g = nav.gps || {};
    const rec = nav.recommendation || { level: "ok", text: "" };
    card.querySelector(".agent-out").innerHTML = `
      <div class="agent-row"><span class="nav-badge ${badge}">${escapeHtml(nav.nav_mode)}</span>
        <span>GPS ${g.cn0 === null || g.cn0 === undefined ? "—" : `${g.cn0.toFixed(0)} dB-Hz · ${g.satellites} sat`}</span></div>
      <div class="agent-row dim"><span>±${nav.ellipse ? nav.ellipse.a95_m.toFixed(0) : "—"} m (95%)${ins ? ` · outage ${nav.outage_s.toFixed(0)} s` : ""}</span>
        <span>${nav.latency_ms?.toFixed(1) ?? "—"} ms</span></div>
      <div class="rec ${rec.level}">${rec.level === "ok" ? "✔" : rec.level === "caution" ? "⚠" : "⛔"} ${escapeHtml(rec.text)}</div>`;
  }

  decisionIdle() {
    return `<div class="agent-row"><span class="sev LOW">STANDBY</span><span>rules + weighted severity</span></div>
      <div class="agent-row dim"><span>score —</span><span>latency —</span></div>`;
  }

  updateDecisionCard(d) {
    const card = $("card-agent4");
    if (!card || !d) return;
    card.classList.toggle("dec-HOLD", d.action === "HOLD");
    card.classList.toggle("dec-RTB", d.action === "RTB");
    card.querySelector(".agent-out").innerHTML = `
      <div class="agent-row"><span class="sev ${d.severity}">${d.severity}</span>
        <span title="${escapeHtml(d.label)}">${escapeHtml(d.label)}</span></div>
      <div class="agent-row dim"><span>score ${d.score.toFixed(2)} · rule ${d.rule}</span><span>${d.latency_ms.toFixed(2)} ms</span></div>`;
  }

  updateAgents(agents) {
    this.updateNavCard(agents.agent2?.output);
    this.updateCommCard(agents.agent3?.output);
    this.updateDecisionCard(agents.agent4?.output);
    const out = agents.agent1.output;
    const card = $("card-agent1");
    if (!card || !out) return;
    const alarm = out.attack_detected;
    card.classList.toggle("alarm", alarm);
    card.querySelector(".agent-out").innerHTML = `
      <div class="meter"><div class="meter-fill" style="width:${(100 * out.attack_probability).toFixed(0)}%;background:${alarm ? COLORS.crit : COLORS.accent}"></div><div class="meter-mark"></div></div>
      <div class="agent-row"><span>P(attack) ${out.attack_probability.toFixed(2)}</span>
        <span class="verdict ${alarm ? "alarm" : "ok"}">${alarm ? "⛔ JAMMING" : "✔ BENIGN"}</span></div>
      <div class="agent-row dim"><span>conf ${pct(out.confidence, 0)} · noise ${this.lastNoise ?? "—"} dBm</span><span>${out.latency_ms.toFixed(1)} ms</span></div>`;
  }

  updateDecision(d) {
    const box = $("decision");
    if (d.status === "NO DECISION") {
      box.className = "decision decision-offline";
      box.innerHTML = `<div class="decision-main">⚠ NO DECISION</div><div class="decision-sub">${escapeHtml(d.reason)} — no automated recovery action is taken.</div>`;
      $("decision-sev").textContent = "";
      return;
    }
    const icon = { CONTINUE: "✔", MONITOR: "◉", CONTINUE_COMM: "⚠", CONTINUE_INS: "⚠", HOLD: "⏸", RTB: "⮌" }[d.action] || "";
    const cell = (name, v, color, title) => `<div class="score-cell" title="${title}"><span>${name}<b>${v.toFixed(2)}</b></span>
      <div class="score-bar"><div style="width:${(100 * v).toFixed(0)}%;background:${color}"></div></div></div>`;
    const w = d.weights;
    const sevColor = { LOW: COLORS.good, MEDIUM: COLORS.warn, HIGH: COLORS.crit }[d.severity];
    let extra = "";
    if (d.hold) {
      const f = Math.min(1, d.hold.elapsed_s / d.hold.timeout_s);
      extra = `<div class="hold-meter"><div style="width:${(100 * f).toFixed(0)}%"></div></div>
        <div class="decision-foot"><span>HOLD ${Math.round(d.hold.elapsed_s)} s</span><span>RTB at ${Math.round(d.hold.timeout_s)} s if not restored</span></div>`;
    } else if (d.rtb) {
      extra = `<div class="decision-foot"><span>${d.rtb.arrived ? "✔ OVERHEAD BASE" : `TO BASE ${d.rtb.distance_km?.toFixed(2) ?? "—"} km`}</span>
        <span>${d.rtb.arrived ? `since T+${shortClock(d.rtb.since_s)}` : `ETA ${d.rtb.eta_s ?? "—"} s`}</span></div>`;
    }
    box.className = `decision live act-${d.action}`;
    box.innerHTML = `
      <div class="decision-top"><span class="decision-main">${icon} ${escapeHtml(d.label)}</span><span class="sev ${d.severity}">${d.severity}</span></div>
      <ul class="decision-reasons">${d.reasons.slice(0, 2).map((r) => `<li>${escapeHtml(r)}</li>`).join("")}</ul>
      ${extra}
      <div class="score-bars">
        ${cell("LINK", d.components.comm, COLORS.accent, `Agent 3 link hazard · weight ${w.comm}`)}
        ${cell("NAV", d.components.nav, "#199e70", `Agent 2 navigation hazard · weight ${w.nav}`)}
        ${cell("JAM", d.components.threat, "#d95926", `Agent 1 attack probability (5 s mean) · weight ${w.threat}`)}
        ${cell("SCORE", d.score, sevColor, `weighted score: ${w.comm}·comm + ${w.nav}·nav + ${w.threat}·threat`)}
      </div>
      <div class="decision-foot"><span class="decision-rule">RULE ${d.rule} · CMD ${d.flight_command}</span><span>${d.latency_ms.toFixed(2)} ms</span></div>`;
    $("decision-sev").textContent = `${d.holds} hold${d.holds === 1 ? "" : "s"}`;
  }

  setFlight(mode) {
    const chip = $("flight-chip");
    chip.className = `flight-chip ${mode || "idle"}`;
    chip.textContent = mode ? `FLIGHT · ${mode === "HOLD" ? "SAFE HOLD" : mode === "RTB" ? "RETURN TO BASE" : "MISSION"}` : "FLIGHT —";
  }

  setHud(tick) {
    const hud = $("map-hud");
    if (!tick) {
      hud.innerHTML = `<b>${escapeHtml(this.scenario?.name || "")}</b><br>STANDBY · press START`;
      return;
    }
    const c = tick.condition;
    const nav = tick.agents.agent2?.output;
    const gpsEnv = tick.gps_env || {};
    const gpsState = !nav ? "—" : nav.gps.fix ? (gpsEnv.jammed ? "DEGRADED" : "OK") : "LOST";
    const gpsColor = gpsState === "LOST" ? COLORS.critText : gpsState === "DEGRADED" ? COLORS.warn : COLORS.goodText;
    const comm = tick.agents.agent3?.output;
    const lc = !comm ? COLORS.text2 : comm.link_state === "LOST" ? COLORS.critText : comm.link_state === "NOMINAL" ? COLORS.goodText : COLORS.warn;
    hud.innerHTML = `UAV <b>${tick.uav.x.toFixed(1)}, ${tick.uav.y.toFixed(1)} km</b> · HDG <b>${String(Math.round(tick.uav.heading)).padStart(3, "0")}°</b>`
      + ` · <b>${Math.round(tick.uav.speed_mps * 3.6)}</b> km/h · GCS <b>${tick.uav.distance_to_gcs_km.toFixed(1)}</b> km<br>`
      + `JAM ENV <b style="color:${c.kind === "jamming" ? FAMILY_COLORS[c.family] : COLORS.goodText}">${c.kind === "jamming" ? escapeHtml(c.source) : "NONE"}</b>`
      + (c.zone_id ? ` · ZONE ${escapeHtml(c.zone_id)}` : "") + (c.phase ? ` · PHASE ${c.phase}` : "")
      + (comm ? `<br>915 LINK <b style="color:${lc}">${comm.link_state}</b> · PDR <b>${(100 * comm.pdr).toFixed(0)}%</b> · ${comm.channels.active}/50 ch` : "")
      + (nav ? `<br>GPS <b style="color:${gpsColor}">${gpsState}</b> · NAV <b style="color:${nav.nav_mode === "INS ONLY" ? COLORS.warn : COLORS.goodText}">${escapeHtml(nav.nav_mode)}</b>`
        + (tick.nav_truth ? ` · err <b>${tick.nav_truth.error_m.toFixed(1)} m</b>` : "") : "")
      + (tick.flight ? `<br>FLIGHT <b style="color:${{ HOLD: COLORS.warn, RTB: COLORS.critText }[tick.flight.mode] || COLORS.goodText}">${tick.flight.mode}</b>`
        + (tick.flight.hold?.resume_at_s != null ? ` · rejoin route in ${Math.ceil(tick.flight.hold.resume_at_s)} s` : "")
        + (this.scenario?.decision?.control === "advisory" ? ` · <span style="color:${COLORS.warn}">AGENT-4 ADVISORY</span>` : "") : "");
  }

  log(e) {
    const list = $("event-log");
    const li = document.createElement("li");
    li.className = `ev-${e.level}`;
    li.innerHTML = `<span class="ev-t">T+${shortClock(e.t)}</span><span class="ev-icon">${ICONS[e.level] || "·"}</span>`
      + `<span class="ev-src">${escapeHtml(e.source)}</span><span class="ev-msg">${escapeHtml(e.message)}</span>`;
    list.prepend(li);
    while (list.children.length > LOG_LIMIT) list.lastChild.remove();
    this.logCount = (this.logCount || 0) + 1;
    $("log-count").textContent = this.logCount;
  }

  // ------------------------------------------------------------ report
  showReport(r) {
    const b = r.benign, j = r.jamming;
    const tile = (label, value, cls = "") => `<div class="r-tile"><div class="kpi-l">${label}</div><div class="kpi-v mono ${cls}">${value}</div></div>`;
    const rows = r.episodes.map((e, i) => `
      <tr><td>${i + 1}</td>
        <td><span class="fam-dot" style="background:${FAMILY_COLORS[e.family]}"></span>${escapeHtml(e.label)}</td>
        <td>${escapeHtml(this.ctx.recordings[e.recording]?.label || e.recording)}</td>
        <td class="num">T+${shortClock(e.start_t)}</td><td class="num">${e.duration_s.toFixed(0)} s</td>
        <td class="num">${e.first_alarm_delay_s === null ? '<span class="bad-text">MISSED</span>' : `<span class="ok-text">${e.first_alarm_delay_s.toFixed(0)} s</span>`}</td>
        <td class="num">${pct(e.detection_rate)}</td><td class="num">${pct(e.quiet_share)}</td></tr>`).join("");
    $("report-body").innerHTML = `
      <div class="r-title">${escapeHtml(r.scenario)}</div>
      <div class="r-sub">${r.completed ? "Mission complete" : "Mission stopped early"} · ${r.mode.toUpperCase()} · duration ${shortClock(r.duration_s)} · ${r.ticks} polls · ${r.distance_km} km flown</div>
      <div class="r-tiles">
        ${tile("FALSE ALARM RATE", pct(b.false_alarm_rate), b.false_alarm_rate > 0.05 ? "alarm" : "")}
        ${tile("FALSE ALARM EVENTS", b.false_alarm_events)}
        ${tile("DETECTION RATE", pct(j.detection_rate))}
        ${tile("EPISODES DETECTED", `${r.episodes_detected}/${r.episodes.length}`)}
        ${tile("MEAN DETECT DELAY", r.mean_detection_delay_s === null ? "—" : `${r.mean_detection_delay_s.toFixed(0)} s`)}
      </div>
      ${r.episodes.length ? `<table class="r-table"><thead><tr><th>#</th><th>COMM JAMMING EPISODE</th><th>LINK DATA</th><th class="num">START</th><th class="num">DURATION</th><th class="num">FIRST ALARM</th><th class="num">ALARM COVERAGE</th><th class="num">JAMMER-IDLE POLLS</th></tr></thead><tbody>${rows}</tbody></table>` : '<p class="r-sub">No comm-jamming episodes in this scenario.</p>'}
      ${this.decisionReport(r.decision)}
      ${this.commReport(r.communication)}
      ${this.navReport(r.navigation)}
      <table class="r-table"><thead><tr><th>AGENT</th><th>STATUS</th><th>VERSION</th></tr></thead><tbody>
        ${r.agents.map((a) => `<tr><td>${a.role} · ${escapeHtml(a.name)}</td><td class="${a.status === "ONLINE" ? "ok-text" : "dim"}">${a.status}</td><td>${escapeHtml(a.version)}</td></tr>`).join("")}
      </tbody></table>
      <ul class="r-notes">${r.notes.map((n) => `<li>${escapeHtml(n)}</li>`).join("")}</ul>`;
    $("report-modal").classList.remove("hidden");
  }

  decisionReport(d) {
    if (!d) return "";
    const tile = (label, value, cls = "") => `<div class="r-tile"><div class="kpi-l">${label}</div><div class="kpi-v mono ${cls}">${value}</div></div>`;
    const f = d.flight || {};
    const outcome = !f.final_mode ? "—" : f.rtb ? (f.rtb.arrived ? "RTB · ARRIVED" : "RTB · EN ROUTE") : f.mission_completed ? "COMPLETED" : "INCOMPLETE";
    const t = d.time_by_action_s;
    const share = ["CONTINUE", "MONITOR", "CONTINUE_COMM", "CONTINUE_INS", "HOLD", "RTB"]
      .filter((k) => t[k]).map((k) => `${k.replace("CONTINUE_", "CONT·")} ${Math.round(t[k])} s`).join(" · ");
    const reaction = d.reaction_s.length ? `${Math.max(...d.reaction_s).toFixed(0)} s` : "—";
    const rows = d.decisions.map((x) => `
      <tr><td class="num">T+${shortClock(x.t)}</td><td><span class="sev ${x.severity}">${x.severity}</span></td>
        <td>${escapeHtml(x.label)}</td><td class="mono">${x.rule}</td>
        <td style="font-size:12px;color:var(--text-2)">${escapeHtml(x.reason)}</td></tr>`).join("");
    return `
      <div class="sub-head" style="margin-top:4px">AGENT-4 · DECISION &amp; MISSION OUTCOME
        <span class="dim">(${d.control === "advisory" ? "ADVISORY — UAV flew the plan" : "ACTIVE control"} · hold timeout ${d.hold_timeout_s} s)</span></div>
      <div class="r-tiles" style="margin-top:10px">
        ${tile("MISSION OUTCOME", outcome, f.rtb ? "warn" : f.mission_completed ? "" : "alarm")}
        ${tile("UNSAFE EXPOSURE", `${d.unsafe_exposure_s.toFixed(0)} s`, d.unsafe_exposure_s > 0 ? "alarm" : "")}
        ${tile("HOLDS · HOLD TIME", `${f.holds ?? 0} · ${Math.round(f.hold_time_s ?? 0)} s`)}
        ${tile("RTB MISS AT BASE", f.rtb?.miss_m != null ? `${f.rtb.miss_m.toFixed(0)} m` : "—")}
        ${tile("REACTION · MAX COMPUTE", `${reaction} · ${d.latency_ms_max.toFixed(1)} ms`)}
      </div>
      <p class="r-sub">Time by action: ${share}</p>
      <table class="r-table"><thead><tr><th class="num">TIME</th><th>SEVERITY</th><th>DECISION</th><th>RULE</th><th>REASON</th></tr></thead><tbody>${rows}</tbody></table>`;
  }

  commReport(c) {
    if (!c) return "";
    const tile = (label, value, cls = "") => `<div class="r-tile"><div class="kpi-l">${label}</div><div class="kpi-v mono ${cls}">${value}</div></div>`;
    const jam = c.pdr_under_jamming;
    const rows = c.outages.map((o, i) => `
      <tr><td>${i + 1}</td><td class="num">T+${shortClock(o.start_t)}</td><td class="num">${o.duration_s.toFixed(0)} s</td>
        <td>${escapeHtml(o.diagnosis || "—")}</td>
        <td class="num">${pct(o.pdr, 0)}</td><td class="num">${pct(o.baseline_pdr, 0)}</td>
        <td class="${o.lost ? "bad-text" : ""}">${o.lost ? "LOST · " : ""}${o.restored ? '<span class="ok-text">restored</span>' : '<span class="bad-text">not restored</span>'}</td>
        <td style="font-size:12px;color:var(--text-2)">${o.actions.map(escapeHtml).join("<br>") || "—"}</td></tr>`).join("");
    return `
      <div class="sub-head" style="margin-top:4px">AGENT-3 · 915 MHz TELEMETRY LINK</div>
      <div class="r-tiles" style="margin-top:10px">
        ${tile("PDR UNDER JAMMING", jam === null ? "—" : pct(jam))}
        ${tile("STATIC RADIO (NO AGENT)", c.baseline_pdr_under_jamming === null ? "—" : pct(c.baseline_pdr_under_jamming), "warn")}
        ${tile("LINK AVAILABILITY", pct(c.availability, 0))}
        ${tile("TIME LINK LOST", `${c.lost_s.toFixed(0)} s`, c.lost_s > 0 ? "alarm" : "")}
        ${tile("RE-KEYS · MAX EXCLUDED", `${c.rekeys} · ${c.max_channels_excluded} ch`)}
      </div>
      ${c.outages.length ? `<table class="r-table"><thead><tr><th>#</th><th class="num">START</th><th class="num">DURATION</th><th>DIAGNOSIS</th><th class="num">PDR (AGENT 3)</th><th class="num">PDR (STATIC)</th><th>OUTCOME</th><th>MITIGATIONS</th></tr></thead><tbody>${rows}</tbody></table>`
        : '<p class="r-sub">No link degradations in this scenario.</p>'}`;
  }

  navReport(n) {
    if (!n) return "";
    const share = (m) => pct(n.mode_share[m] || 0, 0);
    const rows = n.outages.map((o, i) => `
      <tr><td>${i + 1}</td><td class="num">T+${shortClock(o.start_t)}</td><td class="num">${o.duration_s.toFixed(0)} s</td>
        <td class="num">${o.max_error_m.toFixed(1)} m</td><td class="num">${o.end_error_m.toFixed(1)} m</td>
        <td class="num">±${o.end_a95_m.toFixed(0)} m</td>
        <td class="num">${o.end_hold_error_m === null ? "—" : `${o.end_hold_error_m.toFixed(0)} m`}</td>
        <td class="num">${o.recovery_s === null ? "—" : `${o.recovery_s.toFixed(0)} s`}</td></tr>`).join("");
    const tile = (label, value) => `<div class="r-tile"><div class="kpi-l">${label}</div><div class="kpi-v mono">${value}</div></div>`;
    return `
      <div class="sub-head" style="margin-top:4px">AGENT-2 NAVIGATION</div>
      <div class="r-tiles" style="margin-top:10px">
        ${tile("MEAN POSITION ERROR", `${n.mean_error_m.toFixed(1)} m`)}
        ${tile("95th PERCENTILE", `${n.p95_error_m.toFixed(1)} m`)}
        ${tile("MAX ERROR", `${n.max_error_m.toFixed(1)} m`)}
        ${tile("INSIDE 95% ELLIPSE", pct(n.within_95_ellipse, 0))}
        ${tile("TIME ON INS ONLY", share("INS ONLY"))}
      </div>
      ${n.outages.length ? `<table class="r-table"><thead><tr><th>#</th><th class="num">GPS OUTAGE START</th><th class="num">DURATION</th><th class="num">MAX ERROR</th><th class="num">ERROR AT END</th><th class="num">95% BOUND AT END</th><th class="num">LAST-FIX HOLD</th><th class="num">BACK &lt;10 m</th></tr></thead><tbody>${rows}</tbody></table>`
        : '<p class="r-sub">No GPS outages in this scenario.</p>'}`;
  }

  exportReport() {
    if (!this.report) return;
    const blob = new Blob([JSON.stringify(this.report, null, 2)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `aar-${this.scenario?.id || "mission"}-${new Date().toISOString().slice(0, 19).replace(/[:T]/g, "")}.json`;
    a.click();
    URL.revokeObjectURL(a.href);
  }
}
