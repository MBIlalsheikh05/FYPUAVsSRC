// SVG tactical map on a notional km grid (origin bottom-left, y up).
import { escapeHtml, FAMILY_COLORS } from "./api.js";

const NS = "http://www.w3.org/2000/svg";
const MARGIN = { l: 1.4, r: 0.6, t: 0.7, b: 1.2 };

function el(tag, attrs = {}, parent = null) {
  const node = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  if (parent) parent.appendChild(node);
  return node;
}

export class TacticalMap {
  constructor(svg, { area = [30, 20], recordings = {}, tooltip = null, editable = false } = {}) {
    this.svg = svg;
    this.W = area[0];
    this.H = area[1];
    this.recordings = recordings;
    this.tooltip = tooltip;
    this.editable = editable;
    this.trail = [];
    this.build();
    if (editable) this.enableEditing();
  }

  sy(y) { return this.H - y; }

  build() {
    const s = this.svg;
    s.innerHTML = "";
    s.setAttribute("viewBox", `${-MARGIN.l} ${-MARGIN.t} ${this.W + MARGIN.l + MARGIN.r} ${this.H + MARGIN.t + MARGIN.b}`);
    s.setAttribute("preserveAspectRatio", "xMidYMid meet");

    const defs = el("defs", {}, s);
    const glow = el("filter", { id: `${s.id}-glow`, x: "-50%", y: "-50%", width: "200%", height: "200%" }, defs);
    el("feGaussianBlur", { stdDeviation: "0.12", result: "b" }, glow);
    const merge = el("feMerge", {}, glow);
    el("feMergeNode", { in: "b" }, merge);
    el("feMergeNode", { in: "SourceGraphic" }, merge);

    this.layers = {};
    for (const name of ["grid", "rings", "zones", "route", "trail", "estTrail", "link", "gcs", "points", "est", "uav", "overlay"]) {
      this.layers[name] = el("g", { class: `layer-${name}` }, s);
    }
    this.drawGrid();
  }

  drawGrid() {
    const g = this.layers.grid;
    el("rect", { x: 0, y: 0, width: this.W, height: this.H, fill: "#0c131b" }, g);
    for (let x = 0; x <= this.W; x++) {
      el("line", { x1: x, y1: 0, x2: x, y2: this.H, stroke: x % 5 ? "#131c26" : "#1f2c3a",
        "stroke-width": x % 5 ? 1 : 1.2, "vector-effect": "non-scaling-stroke" }, g);
      if (x % 5 === 0) {
        const t = el("text", { x, y: this.H + 0.75, "text-anchor": "middle", class: "map-axis" }, g);
        t.textContent = x;
      }
    }
    for (let y = 0; y <= this.H; y++) {
      el("line", { x1: 0, y1: this.sy(y), x2: this.W, y2: this.sy(y), stroke: y % 5 ? "#131c26" : "#1f2c3a",
        "stroke-width": y % 5 ? 1 : 1.2, "vector-effect": "non-scaling-stroke" }, g);
      if (y % 5 === 0) {
        const t = el("text", { x: -0.45, y: this.sy(y) + 0.16, "text-anchor": "end", class: "map-axis" }, g);
        t.textContent = y;
      }
    }
    el("rect", { x: 0, y: 0, width: this.W, height: this.H, fill: "none", stroke: "#2c3a4a",
      "stroke-width": 1.5, "vector-effect": "non-scaling-stroke" }, g);

    // north arrow + scale bar
    const n = el("g", { transform: `translate(${this.W - 1.1}, 1.3)` }, g);
    el("path", { d: "M0 -0.85 L0.38 0.35 L0 0.12 L-0.38 0.35 Z", fill: "#a9b8c8" }, n);
    const nt = el("text", { x: 0, y: 0.95, "text-anchor": "middle", class: "map-label strong" }, n);
    nt.textContent = "N";
    const sb = el("g", { transform: `translate(${this.W - 5.6}, ${this.H - 0.6})` }, g);
    el("line", { x1: 0, y1: 0, x2: 5, y2: 0, stroke: "#a9b8c8", "stroke-width": 2, "vector-effect": "non-scaling-stroke" }, sb);
    for (const x of [0, 5]) el("line", { x1: x, y1: -0.18, x2: x, y2: 0.18, stroke: "#a9b8c8", "stroke-width": 2, "vector-effect": "non-scaling-stroke" }, sb);
    const st = el("text", { x: 2.5, y: -0.3, "text-anchor": "middle", class: "map-label" }, sb);
    st.textContent = "5 km";
  }

  /** Draw the static mission picture for a scenario (also used while editing). */
  setScenario(scn, { selectedJammer = null } = {}) {
    this.scn = scn;
    for (const name of ["rings", "zones", "route", "gcs", "points"]) this.layers[name].innerHTML = "";
    if (!scn) return;
    const { rings, zones, route, gcs, points } = this.layers;

    // range rings around the GCS
    for (const r of [5, 10, 15, 20, 25]) {
      el("circle", { cx: scn.gcs.x, cy: this.sy(scn.gcs.y), r, fill: "none", stroke: "#1b2a3a",
        "stroke-dasharray": "3 5", "stroke-width": 1, "vector-effect": "non-scaling-stroke" }, rings);
      const lx = scn.gcs.x + r * 0.7071, ly = this.sy(scn.gcs.y + r * 0.7071);
      if (lx < this.W - 0.5 && ly > 0.5) {
        const t = el("text", { x: lx, y: ly, class: "map-ring-label" }, rings);
        t.textContent = `${r} km`;
      }
    }

    // jammer zones
    for (const [i, j] of (scn.jammers || []).entries()) {
      const fam = this.family(j.recording);
      const color = FAMILY_COLORS[fam] || "#888";
      const comm = j.jams_comm !== false;
      const gpsR = j.jams_gps ? (j.gps_radius_km || j.radius_km) : 0;
      const g = el("g", { class: "zone", "data-kind": "jammer", "data-index": i, "data-id": j.id }, zones);
      if (gpsR) {
        el("circle", { cx: j.x, cy: this.sy(j.y), r: gpsR, fill: "#fab219", "fill-opacity": comm ? 0.03 : 0.07,
          stroke: "#fab219", "stroke-opacity": 0.85, "stroke-dasharray": "6 5",
          "stroke-width": selectedJammer === i && !comm ? 3 : 1.6, "vector-effect": "non-scaling-stroke", class: comm ? "" : "zone-disc" }, g);
        const gl = el("text", { x: j.x + gpsR * 0.7071 + 0.15, y: this.sy(j.y) + gpsR * 0.7071 + 0.45, class: "map-zone-label", fill: "#fab219" }, g);
        gl.textContent = "GPS";
      }
      if (comm) {
        el("circle", { cx: j.x, cy: this.sy(j.y), r: j.radius_km, fill: color, "fill-opacity": 0.13, stroke: color,
          "stroke-width": selectedJammer === i ? 3 : 1.6, "vector-effect": "non-scaling-stroke", class: "zone-disc" }, g);
        el("circle", { cx: j.x, cy: this.sy(j.y), r: j.radius_km * 0.55, fill: "none", stroke: color, "stroke-opacity": 0.45,
          "stroke-dasharray": "2 4", "stroke-width": 1, "vector-effect": "non-scaling-stroke" }, g);
      }
      const mark = comm ? color : "#fab219";
      el("path", { d: `M${j.x - 0.35} ${this.sy(j.y)} h0.7 M${j.x} ${this.sy(j.y) - 0.35} v0.7`, stroke: mark,
        "stroke-width": 2, "vector-effect": "non-scaling-stroke" }, g);
      const top = Math.max(comm ? j.radius_km : 0, gpsR);
      const label = el("text", { x: j.x, y: this.sy(j.y) - top - 0.3, "text-anchor": "middle", class: "map-zone-label", fill: mark }, g);
      label.textContent = comm ? `${j.id} · ${fam.toUpperCase()}${gpsR ? " + GPS" : ""}` : `${j.id} · GPS ONLY`;
      const effects = [comm ? `${fam.toUpperCase()} comm jammer · r = ${j.radius_km} km` : null,
        gpsR ? `GPS jamming · r = ${gpsR} km` : null].filter(Boolean).join("<br>");
      g.addEventListener("mousemove", (e) => this.showTip(e,
        `<b>${escapeHtml(j.id)}</b> ${escapeHtml(j.label || "")}<br>${effects}`
        + (comm ? `<br><span style="color:#a9b8c8">${escapeHtml(this.recordings[j.recording]?.label || j.recording)}</span>` : "")));
      g.addEventListener("mouseleave", () => this.hideTip());
    }

    // route / loiter orbit
    if (scn.mode === "map" && scn.waypoints?.length) {
      el("polyline", { points: scn.waypoints.map((p) => `${p.x},${this.sy(p.y)}`).join(" "), fill: "none",
        stroke: "#3987e5", "stroke-opacity": 0.65, "stroke-width": 1.8, "stroke-dasharray": "7 5",
        "vector-effect": "non-scaling-stroke" }, route);
      scn.waypoints.forEach((p, i) => {
        const g = el("g", { class: "wp", "data-kind": "waypoint", "data-index": i }, points);
        el("rect", { x: p.x - 0.22, y: this.sy(p.y) - 0.22, width: 0.44, height: 0.44, transform: `rotate(45 ${p.x} ${this.sy(p.y)})`,
          fill: "#0b1016", stroke: "#3987e5", "stroke-width": 1.8, "vector-effect": "non-scaling-stroke" }, g);
        const t = el("text", { x: p.x + 0.42, y: this.sy(p.y) - 0.32, class: "map-label" }, g);
        t.textContent = i === 0 ? "START" : i === scn.waypoints.length - 1 ? `WP${i} · END` : `WP${i}`;
      });
    }
    if (scn.mode === "timeline" && scn.loiter) {
      el("circle", { cx: scn.loiter.x, cy: this.sy(scn.loiter.y), r: scn.loiter_radius_km, fill: "none", stroke: "#3987e5",
        "stroke-opacity": 0.65, "stroke-dasharray": "7 5", "stroke-width": 1.8, "vector-effect": "non-scaling-stroke" }, route);
      const g = el("g", { class: "wp", "data-kind": "loiter" }, points);
      el("path", { d: `M${scn.loiter.x - 0.3} ${this.sy(scn.loiter.y)} h0.6 M${scn.loiter.x} ${this.sy(scn.loiter.y) - 0.3} v0.6`,
        stroke: "#3987e5", "stroke-width": 2, "vector-effect": "non-scaling-stroke" }, g);
      const t = el("text", { x: scn.loiter.x + 0.4, y: this.sy(scn.loiter.y) - 0.35, class: "map-label" }, g);
      t.textContent = "LOITER";
    }

    // ground control station
    const gg = el("g", { class: "gcs", "data-kind": "gcs", transform: `translate(${scn.gcs.x} ${this.sy(scn.gcs.y)})` }, gcs);
    el("rect", { x: -0.38, y: -0.38, width: 0.76, height: 0.76, fill: "#0b1016", stroke: "#3987e5", "stroke-width": 2, "vector-effect": "non-scaling-stroke" }, gg);
    el("path", { d: "M0 0.2 L0 -0.2 M-0.2 -0.05 L0 -0.25 L0.2 -0.05", stroke: "#3987e5", "stroke-width": 2, fill: "none", "vector-effect": "non-scaling-stroke" }, gg);
    const gt = el("text", { x: 0, y: 0.95, "text-anchor": "middle", class: "map-label strong" }, gg);
    gt.textContent = "GCS";
  }

  family(recording) {
    return this.recordings[recording]?.family || recording.split("_")[0];
  }

  // ------------------------------------------------------------ live layer
  resetDynamic() {
    this.trail = [];
    this.estTrail = [];
    for (const name of ["trail", "estTrail", "est", "link", "uav", "overlay"]) this.layers[name].innerHTML = "";
    this.svg.querySelectorAll(".zone.active").forEach((z) => z.classList.remove("active"));
  }

  /** Agent-2 estimate: hollow marker + 95 % ellipse (km units; angle from east, CCW). */
  updateEstimate(nav) {
    const { est, estTrail } = this.layers;
    est.innerHTML = "";
    if (!nav || nav.x_km === undefined) return;
    const ins = nav.nav_mode === "INS ONLY";
    const color = ins ? "#fab219" : "#3987e5";
    this.estTrail = this.estTrail || [];
    this.estTrail.push(`${nav.x_km.toFixed(3)},${this.sy(nav.y_km).toFixed(3)}`);
    if (this.estTrail.length > 4000) this.estTrail.shift();
    estTrail.innerHTML = "";
    el("polyline", { points: this.estTrail.join(" "), fill: "none", stroke: "#3987e5", "stroke-opacity": 0.7,
      "stroke-dasharray": "3 3", "stroke-width": 1.4, "vector-effect": "non-scaling-stroke" }, estTrail);

    const a = nav.ellipse.a95_m / 1000, b = nav.ellipse.b95_m / 1000;
    const cx = nav.x_km, cy = this.sy(nav.y_km);
    if (a > 0.004) {
      el("ellipse", { cx, cy, rx: a, ry: b, transform: `rotate(${-nav.ellipse.angle_deg} ${cx} ${cy})`,
        fill: color, "fill-opacity": 0.14, stroke: color, "stroke-width": 1.6, "vector-effect": "non-scaling-stroke" }, est);
    }
    el("rect", { x: cx - 0.2, y: cy - 0.2, width: 0.4, height: 0.4, transform: `rotate(45 ${cx} ${cy})`,
      fill: "none", stroke: color, "stroke-width": 2, "vector-effect": "non-scaling-stroke" }, est);
    if (ins) {
      const t = el("text", { x: cx + 0.45, y: cy + 0.75, class: "map-label strong", fill: "#fab219" }, est);
      t.textContent = `EST ±${Math.round(nav.ellipse.a95_m)} m`;
      t.setAttribute("style", "fill:#fab219");
    }
  }

  /** Agent 4 / flight overlays: holding orbit, RTB track, arrival marker. */
  updateFlight(flight, decision) {
    const o = this.layers.overlay;
    o.innerHTML = "";
    if (!flight || !this.scn) return;
    const gx = this.scn.gcs.x, gy = this.sy(this.scn.gcs.y);
    const holdC = flight.hold;
    if (flight.mode === "HOLD" && holdC) {
      el("circle", { cx: holdC.x, cy: this.sy(holdC.y), r: holdC.r_km, fill: "#fab219", "fill-opacity": 0.08,
        stroke: "#fab219", "stroke-width": 2, "stroke-dasharray": "4 3", "vector-effect": "non-scaling-stroke",
        class: "hold-orbit" }, o);
      const t = el("text", { x: holdC.x, y: this.sy(holdC.y) - holdC.r_km - 0.35, "text-anchor": "middle",
        class: "map-label strong", style: "fill:#fab219" }, o);
      const h = decision?.hold;
      t.textContent = `SAFE HOLD${h ? ` ${Math.round(h.elapsed_s)}/${Math.round(h.timeout_s)} s` : ""}`;
    }
    if (flight.mode === "RTB") {
      const r = flight.rtb || {};
      if (!r.arrived && this.trail.length) {
        const [ux, uy] = this.trail[this.trail.length - 1].split(",").map(Number);
        el("line", { x1: ux, y1: uy, x2: gx, y2: gy, stroke: "#ff6b6b", "stroke-width": 2.2,
          "stroke-dasharray": "8 5", "stroke-opacity": 0.9, "vector-effect": "non-scaling-stroke", class: "rtb-line" }, o);
        const eta = decision?.rtb?.eta_s;
        const t = el("text", { x: ux, y: uy - 1.05, "text-anchor": "middle",
          class: "map-label strong", style: "fill:#ff6b6b" }, o);
        t.textContent = `RTB${decision?.rtb?.distance_km != null ? ` · ${decision.rtb.distance_km.toFixed(1)} km` : ""}${eta != null ? ` · ETA ${Math.round(eta)} s` : ""}`;
      }
      if (r.arrived) {
        el("circle", { cx: gx, cy: gy, r: 1.0, fill: "none", stroke: "#3ccf5a", "stroke-width": 2,
          "vector-effect": "non-scaling-stroke" }, o);
        const t = el("text", { x: gx + 1.2, y: gy - 0.9, class: "map-label strong", style: "fill:#3ccf5a" }, o);
        t.textContent = `RTB COMPLETE · miss ${r.miss_m != null ? Math.round(r.miss_m) : "—"} m`;
      }
    }
  }

  update({ x, y, heading, alarm, zoneId, gpsZoneId = null, linkState = null, flightMode = "MISSION" }) {
    this.trail.push(`${x.toFixed(3)},${this.sy(y).toFixed(3)}`);
    if (this.trail.length > 4000) this.trail.shift();

    const { trail, link, uav } = this.layers;
    if (!this.trailLine) this.trailLine = null;
    trail.innerHTML = "";
    el("polyline", { points: this.trail.join(" "), fill: "none", stroke: "#e6edf3", "stroke-opacity": 0.55,
      "stroke-width": 1.6, "vector-effect": "non-scaling-stroke" }, trail);

    link.innerHTML = "";
    // GCS–UAV line shows the 915 MHz link state from Agent 3 (falls back to Agent 1 alarm)
    const lost = linkState ? linkState === "LOST" : alarm;
    const degraded = linkState === "DEGRADED" || linkState === "RECOVERING";
    const color = lost ? "#d03b3b" : degraded ? "#fab219" : "#0ca30c";
    el("line", { x1: this.scn.gcs.x, y1: this.sy(this.scn.gcs.y), x2: x, y2: this.sy(y),
      stroke: color, "stroke-width": lost || degraded ? 2.4 : 1.8, "stroke-opacity": 0.9,
      "stroke-dasharray": lost ? "6 5" : degraded ? "10 4" : "none", class: lost ? "link-alarm" : "",
      "vector-effect": "non-scaling-stroke" }, link);

    uav.innerHTML = "";
    const g = el("g", { transform: `translate(${x} ${this.sy(y)}) rotate(${heading})` }, uav);
    if (alarm) el("circle", { r: 0.95, fill: "#d03b3b", "fill-opacity": 0.18, stroke: "#d03b3b", "stroke-width": 1.5, "vector-effect": "non-scaling-stroke", class: "uav-alarm" }, g);
    el("circle", { r: 0.62, fill: "none", stroke: "#e6edf3", "stroke-opacity": 0.35, "stroke-width": 1, "vector-effect": "non-scaling-stroke" }, g);
    const body = { HOLD: "#fab219", RTB: "#ff6b6b" }[flightMode] || "#e6edf3";
    el("path", { d: "M0 -0.55 L0.42 0.42 L0 0.2 L-0.42 0.42 Z", fill: body, stroke: "#0b1016", "stroke-width": 1.2,
      "vector-effect": "non-scaling-stroke", filter: `url(#${this.svg.id}-glow)` }, g);

    this.svg.querySelectorAll(".zone").forEach((z) =>
      z.classList.toggle("active", z.dataset.id === zoneId || (gpsZoneId !== null && z.dataset.id === gpsZoneId)));
  }

  showTip(event, html) {
    if (!this.tooltip) return;
    const rect = this.svg.parentElement.getBoundingClientRect();
    this.tooltip.innerHTML = html;
    this.tooltip.style.left = `${event.clientX - rect.left + 14}px`;
    this.tooltip.style.top = `${event.clientY - rect.top + 10}px`;
    this.tooltip.classList.remove("hidden");
  }

  hideTip() { this.tooltip?.classList.add("hidden"); }

  // ------------------------------------------------------------ editing
  toKm(event) {
    const pt = this.svg.createSVGPoint();
    pt.x = event.clientX;
    pt.y = event.clientY;
    const p = pt.matrixTransform(this.svg.getScreenCTM().inverse());
    return {
      x: Math.round(Math.min(this.W, Math.max(0, p.x)) * 10) / 10,
      y: Math.round(Math.min(this.H, Math.max(0, this.H - p.y)) * 10) / 10,
    };
  }

  enableEditing() {
    this.handlers = {};
    this.tool = "select";
    let drag = null;

    const target = (e) => e.target.closest("[data-kind]");

    this.svg.addEventListener("mousedown", (e) => {
      if (e.button !== 0) return;
      const p = this.toKm(e);
      const hit = target(e);
      if (this.tool === "select") {
        if (hit) {
          drag = { kind: hit.dataset.kind, index: Number(hit.dataset.index) };
          this.handlers.select?.(drag.kind, drag.index);
        }
        return;
      }
      this.handlers.place?.(this.tool, p);
    });
    this.svg.addEventListener("mousemove", (e) => {
      const p = this.toKm(e);
      this.handlers.cursor?.(p);
      if (drag) this.handlers.move?.(drag.kind, drag.index, p);
    });
    window.addEventListener("mouseup", () => { drag = null; });
    this.svg.addEventListener("contextmenu", (e) => {
      const hit = target(e);
      e.preventDefault();
      if (hit && (hit.dataset.kind === "waypoint" || hit.dataset.kind === "jammer")) {
        this.handlers.remove?.(hit.dataset.kind, Number(hit.dataset.index));
      }
    });
  }

  on(name, fn) { this.handlers[name] = fn; }

  setTool(tool) {
    this.tool = tool;
    this.svg.style.cursor = tool === "select" ? "grab" : "crosshair";
  }
}
