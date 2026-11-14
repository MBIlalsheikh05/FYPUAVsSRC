// Lightweight canvas charts: rolling time series and the mission timeline strip.
import { COLORS, shortClock } from "./api.js";

function setupCanvas(canvas) {
  const dpr = window.devicePixelRatio || 1;
  const rect = canvas.getBoundingClientRect();
  const w = Math.max(10, rect.width);
  const h = Math.max(10, rect.height);
  if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
  }
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  return { ctx, w, h };
}

/** Rolling single-series time-series chart with reference line, bands and alarm ticks. */
export class TimeSeriesChart {
  constructor(canvas, options) {
    this.canvas = canvas;
    this.o = {
      window: 150, color: COLORS.accent, fill: false, refLine: null, yMin: null, yMax: null,
      minSpan: 1, unit: "", decimals: 1, tooltip: null, name: "", ...options,
    };
    this.reset();
    new ResizeObserver(() => this.request()).observe(canvas);
    canvas.addEventListener("mousemove", (e) => this.hover(e));
    canvas.addEventListener("mouseleave", () => { this.hoverX = null; this.o.tooltip?.classList.add("hidden"); this.request(); });
  }

  reset() {
    this.points = [];
    this.hoverX = null;
    this.request();
  }

  push(x, y, extra = {}) {
    this.points.push({ x, y, ...extra });
    if (this.points.length > this.o.window) this.points.shift();
    this.request();
  }

  request() {
    if (this.pending) return;
    this.pending = true;
    requestAnimationFrame(() => { this.pending = false; this.draw(); });
  }

  layout(w, h) {
    return { l: 46, r: 10, t: 8, b: 20, w, h, pw: w - 56, ph: h - 28 };
  }

  yRange() {
    let { yMin, yMax } = this.o;
    if (yMin !== null && yMax !== null) return [yMin, yMax];
    const ys = this.points.map((p) => p.y);
    if (this.o.series2) for (const p of this.points) if (Number.isFinite(p.y2)) ys.push(p.y2);
    if (this.o.refLine) ys.push(this.o.refLine.y);
    let lo = ys.length ? Math.min(...ys) : 0;
    let hi = ys.length ? Math.max(...ys) : 1;
    const span = Math.max(hi - lo, this.o.minSpan);
    const mid = (hi + lo) / 2;
    lo = mid - span / 2 - span * 0.12;
    hi = mid + span / 2 + span * 0.12;
    return [yMin ?? lo, yMax ?? hi];
  }

  draw() {
    const { ctx, w, h } = setupCanvas(this.canvas);
    const L = this.layout(w, h);
    ctx.clearRect(0, 0, w, h);
    const pts = this.points;
    const [y0, y1] = this.yRange();
    const xs = pts.length ? [pts[0].x, Math.max(pts[pts.length - 1].x, pts[0].x + 1)] : [0, 1];
    const span = Math.max(xs[1] - xs[0], 1);
    const minX = pts.length < this.o.window ? xs[0] : xs[0];
    const sx = (x) => L.l + ((x - minX) / span) * L.pw;
    const sy = (y) => L.t + (1 - (y - y0) / (y1 - y0)) * L.ph;
    this.scale = { sx, sy, minX, span, L };

    // grid + y labels
    ctx.font = "11px 'JetBrains Mono', Consolas, monospace";
    ctx.textBaseline = "middle";
    for (let i = 0; i <= 4; i++) {
      const v = y0 + ((y1 - y0) * i) / 4;
      const y = Math.round(sy(v)) + 0.5;
      ctx.strokeStyle = COLORS.grid;
      ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(L.l, y); ctx.lineTo(L.l + L.pw, y); ctx.stroke();
      ctx.fillStyle = COLORS.text3;
      ctx.textAlign = "right";
      ctx.fillText(v.toFixed(Math.abs(y1 - y0) < 3 ? 1 : 0), L.l - 6, y);
    }

    if (!pts.length) {
      ctx.fillStyle = COLORS.text3;
      ctx.textAlign = "center";
      ctx.font = "12px Inter, sans-serif";
      ctx.fillText("Awaiting telemetry", L.l + L.pw / 2, L.t + L.ph / 2);
      return;
    }

    // ground-truth bands
    const step = pts.length > 1 ? (pts[pts.length - 1].x - pts[0].x) / (pts.length - 1) : 1;
    for (const p of pts) {
      if (!p.band) continue;
      ctx.fillStyle = p.band;
      ctx.globalAlpha = 0.16;
      ctx.fillRect(sx(p.x), L.t, Math.max(1, sx(p.x + step) - sx(p.x)), L.ph);
      ctx.globalAlpha = 1;
    }

    // reference line
    if (this.o.refLine) {
      const y = Math.round(sy(this.o.refLine.y)) + 0.5;
      ctx.setLineDash([5, 4]);
      ctx.strokeStyle = COLORS.text2;
      ctx.globalAlpha = 0.7;
      ctx.beginPath(); ctx.moveTo(L.l, y); ctx.lineTo(L.l + L.pw, y); ctx.stroke();
      ctx.setLineDash([]);
      ctx.globalAlpha = 1;
    }

    // series
    ctx.lineWidth = 2;
    ctx.strokeStyle = this.o.color;
    ctx.lineJoin = "round";
    ctx.beginPath();
    pts.forEach((p, i) => (i ? ctx.lineTo(sx(p.x), sy(p.y)) : ctx.moveTo(sx(p.x), sy(p.y))));
    ctx.stroke();
    if (this.o.fill) {
      ctx.lineTo(sx(pts[pts.length - 1].x), sy(y0));
      ctx.lineTo(sx(pts[0].x), sy(y0));
      ctx.closePath();
      ctx.globalAlpha = 0.14;
      ctx.fillStyle = this.o.color;
      ctx.fill();
      ctx.globalAlpha = 1;
    }

    // optional second series (dashed, same unit)
    if (this.o.series2) {
      ctx.lineWidth = 2;
      ctx.strokeStyle = this.o.series2.color;
      ctx.setLineDash([6, 4]);
      ctx.beginPath();
      let started = false;
      for (const p of pts) {
        if (!Number.isFinite(p.y2)) continue;
        if (started) ctx.lineTo(sx(p.x), sy(p.y2)); else { ctx.moveTo(sx(p.x), sy(p.y2)); started = true; }
      }
      ctx.stroke();
      ctx.setLineDash([]);
    }

    // alarm ticks
    ctx.fillStyle = COLORS.crit;
    for (const p of pts) if (p.alarm) ctx.fillRect(sx(p.x) - 0.5, L.t, Math.max(2, sx(p.x + step) - sx(p.x)), 4);

    // last value marker
    const last = pts[pts.length - 1];
    ctx.fillStyle = this.o.color;
    ctx.beginPath(); ctx.arc(sx(last.x), sy(last.y), 4, 0, Math.PI * 2); ctx.fill();

    // x labels
    ctx.fillStyle = COLORS.text3;
    ctx.textBaseline = "alphabetic";
    ctx.textAlign = "left";
    ctx.fillText(shortClock(pts[0].x), L.l, h - 4);
    ctx.textAlign = "right";
    ctx.fillText(shortClock(last.x), L.l + L.pw, h - 4);

    // crosshair
    if (this.hoverPoint) {
      const x = Math.round(sx(this.hoverPoint.x)) + 0.5;
      ctx.strokeStyle = COLORS.text2;
      ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(x, L.t); ctx.lineTo(x, L.t + L.ph); ctx.stroke();
      ctx.fillStyle = "#fff";
      ctx.beginPath(); ctx.arc(x, sy(this.hoverPoint.y), 4, 0, Math.PI * 2); ctx.fill();
    }
  }

  hover(event) {
    if (!this.points.length || !this.scale) return;
    const rect = this.canvas.getBoundingClientRect();
    const { minX, span, L } = this.scale;
    const x = minX + ((event.clientX - rect.left - L.l) / L.pw) * span;
    let best = this.points[0];
    for (const p of this.points) if (Math.abs(p.x - x) < Math.abs(best.x - x)) best = p;
    this.hoverPoint = best;
    const tip = this.o.tooltip;
    if (tip) {
      tip.innerHTML = `${this.o.name}<br><b>${best.y.toFixed(this.o.decimals)} ${this.o.unit}</b> · T+${shortClock(best.x)}`
        + (this.o.series2 && Number.isFinite(best.y2) ? `<br>${this.o.series2.name}: <b>${best.y2.toFixed(this.o.decimals)} ${this.o.unit}</b>` : "")
        + (best.alarm ? "<br><span style='color:#ff6b6b'>ALARM</span>" : "")
        + (best.label ? `<br><span style='color:#a9b8c8'>${best.label}</span>` : "");
      tip.style.left = `${event.clientX + 14}px`;
      tip.style.top = `${event.clientY - 10}px`;
      tip.classList.remove("hidden");
    }
    this.request();
  }
}

/** Whole-mission strip: one lane per signal (ground truth and agent states), with playhead. */
export class TimelineStrip {
  constructor(canvas, laneNames = ["COMM TRUTH", "AGENT-1"]) {
    this.canvas = canvas;
    this.laneNames = laneNames;
    this.reset(1);
    new ResizeObserver(() => this.request()).observe(canvas);
  }

  reset(total, tickSeconds = 1) {
    this.total = Math.max(1, total);
    this.tickSeconds = tickSeconds;
    this.lanes = this.laneNames.map(() => new Array(this.total).fill(null));
    this.head = -1;
    this.request();
  }

  /** colors: one CSS colour (or null) per lane for this tick. */
  set(tick, colors) {
    if (tick >= this.total) return;
    colors.forEach((c, i) => { this.lanes[i][tick] = c; });
    this.head = tick;
    this.request();
  }

  request() {
    if (this.pending) return;
    this.pending = true;
    requestAnimationFrame(() => { this.pending = false; this.draw(); });
  }

  draw() {
    const { ctx, w, h } = setupCanvas(this.canvas);
    ctx.clearRect(0, 0, w, h);
    const l = 120, r = 16, pw = w - l - r;
    const n = this.laneNames.length;
    const gap = 6;
    const laneH = Math.min(30, (h - 34 - gap * (n - 1)) / n);
    const lanes = this.laneNames.map((name, i) => ({ y: 10 + i * (laneH + gap), name }));
    const cw = pw / this.total;

    ctx.font = "600 11px Inter, sans-serif";
    ctx.textBaseline = "middle";
    ctx.textAlign = "right";
    for (const lane of lanes) {
      ctx.fillStyle = COLORS.text3;
      ctx.fillText(lane.name, l - 10, lane.y + laneH / 2);
      ctx.fillStyle = "#0b1016";
      ctx.fillRect(l, lane.y, pw, laneH);
    }

    lanes.forEach((lane, li) => {
      const data = this.lanes[li];
      for (let i = 0; i <= this.head; i++) {
        if (!data[i]) continue;
        ctx.fillStyle = data[i];
        ctx.fillRect(l + i * cw, lane.y, Math.max(cw, 1), laneH);
      }
    });

    // playhead + time axis
    const last = lanes[lanes.length - 1];
    const axisY = last.y + laneH + 14;
    ctx.fillStyle = COLORS.text3;
    ctx.font = "11px 'JetBrains Mono', Consolas, monospace";
    ctx.textAlign = "left";
    ctx.fillText("T+00:00", l, axisY);
    const headX = l + (this.head + 1) * cw;
    ctx.textAlign = "right";
    if (this.head < 0 || headX < l + pw - 110) ctx.fillText(`T+${shortClock(this.total * this.tickSeconds)}`, l + pw, axisY);
    if (this.head >= 0) {
      const x = headX;
      ctx.strokeStyle = "#fff";
      ctx.lineWidth = 2;
      ctx.beginPath(); ctx.moveTo(x, lanes[0].y - 4); ctx.lineTo(x, last.y + laneH + 3); ctx.stroke();
      ctx.textAlign = "center";
      ctx.fillStyle = COLORS.text;
      ctx.fillText(`T+${shortClock((this.head + 1) * this.tickSeconds)}`, Math.min(Math.max(x, l + 40), l + pw - 40), axisY);
    }
  }
}
