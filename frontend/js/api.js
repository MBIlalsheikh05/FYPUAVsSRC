// Shared helpers: REST calls, formatting, colours, toast.

export const FAMILY_COLORS = {
  constant: "#d95926",
  random: "#199e70",
  reactive: "#9085e9",
  benign: "#24364a",
};

export const COLORS = {
  accent: "#3987e5",
  good: "#0ca30c",
  goodText: "#3ccf5a",
  warn: "#fab219",
  crit: "#d03b3b",
  critText: "#ff6b6b",
  text: "#e6edf3",
  text2: "#a9b8c8",
  text3: "#71839a",
  panel: "#111821",
  grid: "#1f2a36",
};

export async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(errorText(body));
  return body;
}

function errorText(body) {
  if (typeof body.detail === "string") return body.detail;
  if (Array.isArray(body.detail)) {
    return body.detail
      .map((d) => `${d.loc.slice(1).join(".") || "scenario"}: ${d.msg.replace(/^Value error, /, "")}`)
      .join(" · ");
  }
  return "Request failed";
}

export function missionClock(seconds) {
  const s = Math.max(0, Math.floor(seconds));
  const h = String(Math.floor(s / 3600)).padStart(2, "0");
  const m = String(Math.floor((s % 3600) / 60)).padStart(2, "0");
  const sec = String(s % 60).padStart(2, "0");
  return `T+${h}:${m}:${sec}`;
}

export function shortClock(seconds) {
  const s = Math.max(0, Math.round(seconds));
  return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
}

export function pct(v, digits = 1) {
  return v === null || v === undefined ? "—" : `${(100 * v).toFixed(digits)}%`;
}

export function escapeHtml(text) {
  return String(text).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

let toastTimer;
export function toast(message, isError = false) {
  const el = document.getElementById("toast");
  el.textContent = message;
  el.className = `toast${isError ? " err" : ""}`;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add("hidden"), isError ? 6000 : 3000);
}
