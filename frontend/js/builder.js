// Scenario builder: map mission mode and timeline mode, saved through the REST API.
import { api, escapeHtml, FAMILY_COLORS, shortClock, toast } from "./api.js";
import { TacticalMap } from "./map.js";

const $ = (id) => document.getElementById(id);
const FAMILY_ORDER = ["constant", "random", "reactive"];

function blankScenario(mode = "map") {
  return {
    id: "", name: "New scenario", description: "", mode, preset: false,
    tick_seconds: 1, seed: 42, benign_recording: "data_benign_1.csv", max_ticks: 6000,
    gcs: { x: 3, y: 10 }, uav_speed_kmh: 120, waypoints: [], jammers: [],
    phases: mode === "timeline" ? [{ duration_ticks: 120, condition: "benign", start_row: null, gps_jammed: false }] : [],
    loiter: { x: 15, y: 10 }, loiter_radius_km: 3,
    decision: { hold_timeout_s: 30, control: "active" },
  };
}

const RF_MODES = [["auto", "Auto (by jammer type)"], ["partial", "Partial-band"], ["random_hop", "Random-hop"],
  ["follower", "Reactive follower"], ["barrage", "Barrage (all channels)"]];

export class ScenarioBuilder {
  constructor(ctx, { onRun, onSaved }) {
    this.ctx = ctx;
    this.onRun = onRun;
    this.onSaved = onSaved;
    this.recs = ctx.recordingList;
    this.map = new TacticalMap($("builder-map"), { area: ctx.config.area_km, recordings: ctx.recordings, editable: true });
    this.selected = null;
    this.bindForm();
    this.bindMap();
    this.load(blankScenario());
  }

  // ------------------------------------------------------------ option helpers
  jammingOptions(selected) {
    return FAMILY_ORDER.map((fam) => `<optgroup label="${fam.toUpperCase()} JAMMER">` +
      this.recs.filter((r) => r.family === fam)
        .map((r) => `<option value="${r.id}" ${r.id === selected ? "selected" : ""}>${escapeHtml(r.label)} (${r.rows} rows)</option>`).join("") +
      "</optgroup>").join("");
  }

  benignOptions(selected) {
    return this.recs.filter((r) => r.family === "benign")
      .map((r) => `<option value="${r.id}" ${r.id === selected ? "selected" : ""}>${escapeHtml(r.label)}</option>`).join("");
  }

  async refreshList(selectId = "") {
    const list = await api("/api/scenarios");
    const sel = $("b-load");
    sel.innerHTML = `<option value="">— Load scenario —</option>` + list.map((s) =>
      `<option value="${s.id}">${s.preset ? "◆ " : ""}${escapeHtml(s.name)} · ${s.mode}</option>`).join("");
    sel.value = selectId;
  }

  // ------------------------------------------------------------ form
  bindForm() {
    $("b-load").addEventListener("change", async (e) => {
      if (!e.target.value) return;
      try { this.load(await api(`/api/scenarios/${e.target.value}`)); } catch (err) { toast(err.message, true); }
    });
    $("b-new").addEventListener("click", () => this.load(blankScenario(this.s.mode)));
    $("b-name").addEventListener("input", (e) => { this.s.name = e.target.value; });
    $("b-desc").addEventListener("input", (e) => { this.s.description = e.target.value; });
    $("b-benign").addEventListener("change", (e) => { this.s.benign_recording = e.target.value; });
    const num = (id, key, parse = Number) => $(id).addEventListener("change", (e) => {
      this.s[key] = parse(e.target.value);
      this.redraw();
    });
    num("b-seed", "seed", (v) => parseInt(v || "0", 10));
    num("b-speed", "uav_speed_kmh");
    num("b-tick", "tick_seconds");
    num("b-loiter-r", "loiter_radius_km");
    $("b-hold").addEventListener("change", (e) => {
      this.s.decision.hold_timeout_s = Math.min(600, Math.max(5, Number(e.target.value) || 30));
      e.target.value = this.s.decision.hold_timeout_s;
    });
    for (const b of $("b-control").querySelectorAll("button")) {
      b.addEventListener("click", () => { this.s.decision.control = b.dataset.control; this.renderAll(); });
    }

    for (const b of $("b-mode").querySelectorAll("button")) {
      b.addEventListener("click", () => {
        this.s.mode = b.dataset.mode;
        if (this.s.mode === "timeline" && !this.s.phases.length) this.s.phases = blankScenario("timeline").phases;
        this.renderAll();
      });
    }
    for (const group of ["b-tool", "b-tool-tl"]) {
      for (const b of $(group).querySelectorAll("button")) {
        b.addEventListener("click", () => this.setTool(b.dataset.tool));
      }
    }
    $("b-wp-clear").addEventListener("click", () => { this.s.waypoints = []; this.renderAll(); });
    $("b-phase-add").addEventListener("click", () => {
      this.s.phases.push({ duration_ticks: 60, condition: "benign", start_row: null, gps_jammed: false, rf_mode: "auto" });
      this.renderPhases();
    });

    $("b-validate").addEventListener("click", () => this.validate());
    $("b-save").addEventListener("click", () => this.save(false));
    $("b-saveas").addEventListener("click", () => this.save(true));
    $("b-delete").addEventListener("click", () => this.remove());
    $("b-run").addEventListener("click", async () => {
      const saved = await this.save(false);
      if (saved) this.onRun(saved.id);
    });
  }

  bindMap() {
    const m = this.map;
    m.on("cursor", (p) => { $("b-cursor").textContent = `CURSOR ${p.x.toFixed(1)}, ${p.y.toFixed(1)} km`; });
    m.on("place", (tool, p) => {
      if (tool === "waypoint") this.s.waypoints.push(p);
      if (tool === "gcs") this.s.gcs = p;
      if (tool === "loiter") this.s.loiter = p;
      if (tool === "jammer") {
        const n = this.nextJammerId();
        this.s.jammers.push({ id: n, label: "", x: p.x, y: p.y, radius_km: 3, recording: "constant_jammer_gaussian_20db.csv",
          start_row: null, jams_comm: true, jams_gps: false, gps_radius_km: null, rf_mode: "auto", coverage: null });
        this.selected = this.s.jammers.length - 1;
        this.setTool("select");
      }
      this.renderAll();
    });
    m.on("select", (kind, index) => {
      if (kind === "jammer") { this.selected = index; this.renderJammers(); this.redraw(); }
    });
    m.on("move", (kind, index, p) => {
      if (kind === "waypoint") this.s.waypoints[index] = p;
      else if (kind === "jammer") Object.assign(this.s.jammers[index], p);
      else if (kind === "gcs") this.s.gcs = p;
      else if (kind === "loiter") this.s.loiter = p;
      this.redraw();
      if (kind === "waypoint") this.renderWaypoints();
    });
    m.on("remove", (kind, index) => {
      if (kind === "waypoint") this.s.waypoints.splice(index, 1);
      if (kind === "jammer") { this.s.jammers.splice(index, 1); this.selected = null; }
      this.renderAll();
    });
  }

  nextJammerId() {
    const used = new Set(this.s.jammers.map((j) => j.id));
    for (let i = 1; ; i++) if (!used.has(`J${i}`)) return `J${i}`;
  }

  setTool(tool) {
    this.tool = tool;
    this.map.setTool(tool);
    for (const group of ["b-tool", "b-tool-tl"]) {
      for (const b of $(group).querySelectorAll("button")) b.classList.toggle("on", b.dataset.tool === tool);
    }
  }

  load(scenario) {
    this.s = structuredClone(scenario);
    this.s.phases = this.s.phases || [];
    this.s.decision = { hold_timeout_s: 30, control: "active", ...(this.s.decision || {}) };
    this.selected = null;
    this.status("");
    this.renderAll();
    this.setTool(this.s.mode === "map" ? (this.s.waypoints.length ? "select" : "waypoint") : "loiter");
  }

  renderAll() {
    const s = this.s;
    $("b-id").textContent = s.preset ? `${s.id} · PRESET (read-only)` : s.id || "unsaved";
    $("b-name").value = s.name;
    $("b-desc").value = s.description;
    $("b-benign").innerHTML = this.benignOptions(s.benign_recording);
    $("b-seed").value = s.seed;
    $("b-speed").value = s.uav_speed_kmh;
    $("b-tick").value = s.tick_seconds;
    $("b-loiter-r").value = s.loiter_radius_km;
    $("b-hold").value = s.decision.hold_timeout_s;
    for (const b of $("b-control").querySelectorAll("button")) b.classList.toggle("on", b.dataset.control === s.decision.control);
    for (const b of $("b-mode").querySelectorAll("button")) b.classList.toggle("on", b.dataset.mode === s.mode);
    $("b-map-section").classList.toggle("hidden", s.mode !== "map");
    $("b-timeline-section").classList.toggle("hidden", s.mode !== "timeline");
    $("b-map-title").textContent = s.mode === "map" ? "MISSION PLAN · NOTIONAL GRID (km)" : "LOITER ORBIT · NOTIONAL GRID (km)";
    $("b-save").disabled = !!s.preset;
    $("b-delete").disabled = !!s.preset || !s.id;
    if (s.mode === "timeline" && !["loiter", "gcs"].includes(this.tool)) this.setTool("loiter");
    if (s.mode === "map" && ["loiter"].includes(this.tool)) this.setTool("select");
    this.renderWaypoints();
    this.renderJammers();
    this.renderPhases();
    this.redraw();
  }

  redraw() {
    this.map.setScenario(this.s, { selectedJammer: this.selected });
  }

  renderWaypoints() {
    const wp = this.s.waypoints;
    $("b-wp-count").textContent = `${wp.length}`;
    $("b-waypoints").innerHTML = wp.length
      ? wp.map((p, i) => `<li>${i === 0 ? "START" : `WP${i}`} ${p.x.toFixed(1)},${p.y.toFixed(1)}</li>`).join("")
      : `<li class="dim">No waypoints — select ◆ WAYPOINT and click the map</li>`;
  }

  renderJammers() {
    const box = $("b-jammers");
    if (!this.s.jammers.length) {
      box.innerHTML = `<div class="hint">No jammer zones — select ◎ JAMMER and click the map.</div>`;
      return;
    }
    box.innerHTML = "";
    this.s.jammers.forEach((j, i) => {
      const fam = this.ctx.recordings[j.recording]?.family || "constant";
      const card = document.createElement("div");
      card.className = `jam-card${this.selected === i ? " selected" : ""}`;
      card.style.borderLeftColor = j.jams_comm === false ? "#fab219" : FAMILY_COLORS[fam];
      card.innerHTML = `
        <div class="jam-card-top"><span class="mono">${escapeHtml(j.id)}</span>
          <input class="input" data-k="label" placeholder="label (optional)" value="${escapeHtml(j.label || "")}" maxlength="60">
          <button class="btn btn-xs btn-danger" data-del>✕</button></div>
        <div class="check-row">
          <label><input type="checkbox" data-k="jams_comm" ${j.jams_comm !== false ? "checked" : ""}> Jams comm link</label>
          <label><input type="checkbox" data-k="jams_gps" ${j.jams_gps ? "checked" : ""}> Jams GPS</label>
        </div>
        <select class="input" data-k="recording" ${j.jams_comm === false ? "disabled" : ""}>${this.jammingOptions(j.recording)}</select>
        <div class="grid-2">
          <div><label class="field-label">915 MHz RF MODE</label>
            <select class="input" data-k="rf_mode" ${j.jams_comm === false ? "disabled" : ""}>
              ${RF_MODES.map(([v, t]) => `<option value="${v}" ${(j.rf_mode || "auto") === v ? "selected" : ""}>${t}</option>`).join("")}
            </select></div>
          <div><label class="field-label">COVERAGE %</label><input class="input mono" data-k="coverage" type="number" min="5" max="100" step="5"
            placeholder="default" value="${j.coverage ? Math.round(j.coverage * 100) : ""}"
            ${j.jams_comm === false || !["partial", "random_hop"].includes(j.rf_mode) ? "disabled" : ""}></div>
        </div>
        <div class="grid-2">
          <div><label class="field-label">COMM RADIUS km</label><input class="input mono" data-k="radius_km" type="number" min="0.5" max="15" step="0.1" value="${j.radius_km}"></div>
          <div><label class="field-label">GPS RADIUS km</label><input class="input mono" data-k="gps_radius_km" type="number" min="0.5" max="25" step="0.1" placeholder="= comm radius" value="${j.gps_radius_km ?? ""}" ${j.jams_gps ? "" : "disabled"}></div>
          <div><label class="field-label">START ROW</label><input class="input mono" data-k="start_row" type="number" min="0" placeholder="random (seed)" value="${j.start_row ?? ""}" ${j.jams_comm === false ? "disabled" : ""}></div>
        </div>
        <div class="hint">Position ${j.x.toFixed(1)}, ${j.y.toFixed(1)} km · drag on map to move</div>`;
      card.addEventListener("click", () => { if (this.selected !== i) { this.selected = i; this.renderJammers(); this.redraw(); } });
      card.querySelector("[data-del]").addEventListener("click", (e) => {
        e.stopPropagation();
        this.s.jammers.splice(i, 1);
        this.selected = null;
        this.renderAll();
      });
      for (const input of card.querySelectorAll("[data-k]")) {
        input.addEventListener("change", (e) => {
          const k = e.target.dataset.k;
          let v = e.target.type === "checkbox" ? e.target.checked : e.target.value;
          if (k === "radius_km") v = Number(v);
          if (k === "gps_radius_km") v = v === "" ? null : Number(v);
          if (k === "coverage") v = v === "" ? null : Math.min(1, Math.max(0.05, Number(v) / 100));
          if (k === "rf_mode" && !["partial", "random_hop"].includes(v)) j.coverage = null;
          if (k === "start_row") v = v === "" ? null : parseInt(v, 10);
          j[k] = v;
          if (!j.jams_comm && !j.jams_gps) { j[k === "jams_comm" ? "jams_gps" : "jams_comm"] = true; }
          this.renderJammers();
          this.redraw();
        });
      }
      box.appendChild(card);
    });
  }

  renderPhases() {
    const box = $("b-phases");
    box.innerHTML = "";
    const phases = this.s.phases;
    phases.forEach((p, i) => {
      const fam = p.condition === "benign" ? "benign" : this.ctx.recordings[p.condition]?.family;
      const card = document.createElement("div");
      card.className = "phase-card";
      card.style.borderLeftColor = fam === "benign" ? "#3a5370" : FAMILY_COLORS[fam];
      card.innerHTML = `
        <div class="phase-top"><span class="mono">PHASE ${i + 1}</span><span class="spacer"></span>
          <button class="btn btn-xs" data-act="up" ${i === 0 ? "disabled" : ""}>▲</button>
          <button class="btn btn-xs" data-act="down" ${i === phases.length - 1 ? "disabled" : ""}>▼</button>
          <button class="btn btn-xs btn-danger" data-act="del" ${phases.length === 1 ? "disabled" : ""}>✕</button></div>
        <select class="input" data-k="condition"><option value="benign" ${p.condition === "benign" ? "selected" : ""}>BENIGN — nominal link</option>${this.jammingOptions(p.condition)}</select>
        <div class="check-row"><label><input type="checkbox" data-k="gps_jammed" ${p.gps_jammed ? "checked" : ""}> GPS jammed during this phase</label></div>
        <div class="grid-2">
          <div><label class="field-label">DURATION (ticks)</label><input class="input mono" data-k="duration_ticks" type="number" min="1" value="${p.duration_ticks}"></div>
          <div><label class="field-label">START ROW</label><input class="input mono" data-k="start_row" type="number" min="0" placeholder="${p.condition === "benign" ? "—" : "random (seed)"}" value="${p.start_row ?? ""}" ${p.condition === "benign" ? "disabled" : ""}></div>
          <div><label class="field-label">915 MHz RF MODE</label>
            <select class="input" data-k="rf_mode" ${p.condition === "benign" ? "disabled" : ""}>
              ${RF_MODES.map(([v, t]) => `<option value="${v}" ${(p.rf_mode || "auto") === v ? "selected" : ""}>${t}</option>`).join("")}
            </select></div>
        </div>`;
      card.querySelectorAll("[data-act]").forEach((b) => b.addEventListener("click", () => {
        const act = b.dataset.act;
        if (act === "del") phases.splice(i, 1);
        if (act === "up") [phases[i - 1], phases[i]] = [phases[i], phases[i - 1]];
        if (act === "down") [phases[i + 1], phases[i]] = [phases[i], phases[i + 1]];
        this.renderPhases();
      }));
      card.querySelectorAll("[data-k]").forEach((input) => input.addEventListener("change", (e) => {
        const k = e.target.dataset.k;
        let v = e.target.type === "checkbox" ? e.target.checked : e.target.value;
        if (k === "duration_ticks") v = Math.max(1, parseInt(v || "1", 10));
        if (k === "start_row") v = v === "" ? null : parseInt(v, 10);
        p[k] = v;
        if (k === "condition" && v === "benign") p.start_row = null;
        this.renderPhases();
      }));
      box.appendChild(card);
    });

    const total = phases.reduce((a, p) => a + p.duration_ticks, 0) || 1;
    $("b-phase-bar").innerHTML = phases.map((p, i) => {
      const fam = p.condition === "benign" ? "benign" : this.ctx.recordings[p.condition]?.family;
      const color = fam === "benign" ? "#2b4058" : FAMILY_COLORS[fam];
      const gps = p.gps_jammed ? "box-shadow: inset 0 -5px 0 #fab219;" : "";
      return `<div style="flex:${p.duration_ticks};background:${color};${gps}" title="Phase ${i + 1}${p.gps_jammed ? " · GPS jammed" : ""}">${i + 1}${p.gps_jammed ? " · GPS✕" : ""}</div>`;
    }).join("");
  }

  // ------------------------------------------------------------ actions
  status(text, ok = true) {
    const el = $("b-status");
    el.textContent = text;
    el.className = `b-status ${text ? (ok ? "ok" : "err") : ""}`;
  }

  payload() {
    const s = structuredClone(this.s);
    if (s.mode === "map") s.phases = [];
    return s;
  }

  async validate() {
    try {
      const r = await api("/api/scenarios/validate", { method: "POST", body: JSON.stringify(this.payload()) });
      if (r.valid) this.status(`✓ Valid · ${r.total_ticks} ticks · mission time ${shortClock(r.duration_s)}`);
      else this.status(`✕ ${r.error}`, false);
      return r.valid;
    } catch (err) {
      this.status(`✕ ${err.message}`, false);
      return false;
    }
  }

  async save(asNew) {
    if (!(await this.validate())) return null;
    try {
      const body = this.payload();
      let saved;
      if (asNew || !this.s.id || this.s.preset) {
        if (asNew || this.s.preset) body.name = this.s.preset && !asNew ? `${body.name} (copy)` : body.name;
        saved = await api("/api/scenarios", { method: "POST", body: JSON.stringify(body) });
      } else {
        saved = await api(`/api/scenarios/${this.s.id}`, { method: "PUT", body: JSON.stringify(body) });
      }
      this.load(saved);
      await this.refreshList(saved.id);
      this.status(`✓ Saved as "${saved.name}" (${saved.id})`);
      toast(`Scenario saved · ${saved.name}`);
      this.onSaved?.(saved.id);
      return saved;
    } catch (err) {
      this.status(`✕ ${err.message}`, false);
      return null;
    }
  }

  async remove() {
    if (!this.s.id || this.s.preset) return;
    if (!confirm(`Delete scenario "${this.s.name}"? This cannot be undone.`)) return;
    try {
      await api(`/api/scenarios/${this.s.id}`, { method: "DELETE" });
      toast(`Deleted · ${this.s.name}`);
      this.load(blankScenario(this.s.mode));
      await this.refreshList();
      this.onSaved?.();
    } catch (err) {
      this.status(`✕ ${err.message}`, false);
    }
  }
}
