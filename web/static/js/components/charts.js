// Lightweight SVG/CSS charts with no external dependencies.
import { h } from "../dom.js?v=18";
import { ACTION_ORDER, actionLabel } from "../format.js?v=18";

const NS = "http://www.w3.org/2000/svg";

function safeNumber(value) {
  const number = Number(value);
  return Number.isFinite(number) && number > 0 ? number : 0;
}

export const ACTION_COLORS = {
  quick_win: "#7e83d8",
  bet: "#a9aceb",
  study: "#c58a55",
  watch: "#8e9399",
  discard: "#c26b5e",
};

export function actionDonut(counts = {}, { size = 176, thickness = 16 } = {}) {
  const total = ACTION_ORDER.reduce((sum, key) => sum + safeNumber(counts[key]), 0);
  const radius = (size - thickness) / 2;
  const center = size / 2;
  const circumference = 2 * Math.PI * radius;
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", `0 0 ${size} ${size}`);
  svg.setAttribute("width", String(size));
  svg.setAttribute("height", String(size));
  svg.setAttribute("class", "donut-svg");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", "Distribution of ideas by recommended action");

  const bg = document.createElementNS(NS, "circle");
  for (const [key, value] of Object.entries({ cx: center, cy: center, r: radius, fill: "none", stroke: "rgba(128,128,128,0.28)", "stroke-width": thickness })) {
    bg.setAttribute(key, String(value));
  }
  svg.append(bg);

  let offset = 0;
  for (const action of ACTION_ORDER) {
    const count = safeNumber(counts[action]);
    if (!count || !total) continue;
    const length = (count / total) * circumference;
    const circle = document.createElementNS(NS, "circle");
    const attrs = {
      cx: center,
      cy: center,
      r: radius,
      fill: "none",
      stroke: ACTION_COLORS[action],
      "stroke-width": thickness,
      "stroke-linecap": "butt",
      "stroke-dasharray": `${Math.max(0, length - 2)} ${circumference - Math.max(0, length - 2)}`,
      "stroke-dashoffset": -offset,
      transform: `rotate(-90 ${center} ${center})`,
    };
    for (const [key, value] of Object.entries(attrs)) circle.setAttribute(key, String(value));
    svg.append(circle);
    offset += length;
  }

  return h(
    "div",
    { class: "donut-wrap", style: { width: `${size}px`, height: `${size}px` } },
    svg,
    h("div", { class: "donut-center" }, h("strong", {}, String(total)), h("span", {}, "ideas")),
  );
}

export function actionLegend(counts = {}) {
  const total = ACTION_ORDER.reduce((sum, key) => sum + safeNumber(counts[key]), 0);
  return h(
    "div",
    { class: "legend-list" },
    ACTION_ORDER.map((action) => {
      const count = safeNumber(counts[action]);
      const pct = total ? Math.round((count / total) * 100) : 0;
      return h(
        "div",
        { class: `legend-row${count ? "" : " is-zero"}` },
        h("span", { class: "legend-dot", style: { background: ACTION_COLORS[action] } }),
        h("span", { class: "legend-name" }, actionLabel(action)),
        h(
          "span",
          { class: "legend-track" },
          h("span", { class: "legend-fill", style: { width: `${pct}%`, background: ACTION_COLORS[action] } }),
        ),
        h("span", { class: "legend-count num" }, `${count}`),
      );
    }),
  );
}

export function stackedActionBar(counts = {}, { height = 8 } = {}) {
  const total = ACTION_ORDER.reduce((sum, key) => sum + safeNumber(counts[key]), 0);
  return h(
    "div",
    { class: "stack-bar", style: { height: `${height}px` } },
    total
      ? ACTION_ORDER.filter((action) => safeNumber(counts[action]) > 0).map((action) =>
          h("span", {
            class: "stack-seg",
            title: `${actionLabel(action)}: ${safeNumber(counts[action])}`,
            style: { width: `${(safeNumber(counts[action]) / total) * 100}%`, background: ACTION_COLORS[action] },
          }),
        )
      : h("span", { class: "stack-empty" }),
  );
}

let ringSequence = 0;

function parseHex(value) {
  const match = /^#([0-9a-f]{6})$/i.exec(String(value || "").trim());
  if (!match) return null;
  const hex = match[1];
  return [parseInt(hex.slice(0, 2), 16), parseInt(hex.slice(2, 4), 16), parseInt(hex.slice(4, 6), 16)];
}

function mixHex(color, target, amount) {
  const source = parseHex(color);
  if (!source) return color;
  const targetRgb = target === "white" ? [255, 255, 255] : [0, 0, 0];
  const t = Math.max(0, Math.min(1, Number(amount) || 0));
  const mixed = source.map((channel, index) => Math.round(channel + (targetRgb[index] - channel) * t));
  return `#${mixed.map((channel) => channel.toString(16).padStart(2, "0")).join("")}`;
}

function hexToRgba(color, alpha) {
  const rgb = parseHex(color);
  if (!rgb) return color;
  return `rgba(${rgb[0]}, ${rgb[1]}, ${rgb[2]}, ${alpha})`;
}

export function progressRing(percent, { size = 138, thickness = 12, color = "#4e9f86", label = "", valueText = "" } = {}) {
  const radius = (size - thickness) / 2;
  const center = size / 2;
  const circumference = 2 * Math.PI * radius;
  const numeric = Number(percent);
  const clamped = Number.isFinite(numeric) ? Math.max(0, Math.min(100, numeric)) : 0;
  const gradientId = `ring-gradient-${++ringSequence}`;
  const lightColor = mixHex(color, "white", 0.2);
  const deepColor = mixHex(color, "black", 0.06);
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", `0 0 ${size} ${size}`);
  svg.setAttribute("width", String(size));
  svg.setAttribute("height", String(size));
  svg.setAttribute("class", "ring-svg");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("shape-rendering", "geometricPrecision");

  const defs = document.createElementNS(NS, "defs");
  const gradient = document.createElementNS(NS, "linearGradient");
  gradient.setAttribute("id", gradientId);
  gradient.setAttribute("x1", "0%");
  gradient.setAttribute("y1", "0%");
  gradient.setAttribute("x2", "100%");
  gradient.setAttribute("y2", "100%");
  for (const [offset, stopColor] of [["0%", lightColor], ["100%", deepColor]]) {
    const stop = document.createElementNS(NS, "stop");
    stop.setAttribute("offset", offset);
    stop.setAttribute("stop-color", stopColor);
    gradient.append(stop);
  }
  defs.append(gradient);
  svg.append(defs);

  const add = (parent, tag, attrs) => {
    const el = document.createElementNS(NS, tag);
    for (const [key, value] of Object.entries(attrs)) el.setAttribute(key, String(value));
    parent.append(el);
    return el;
  };
  add(svg, "circle", {
    cx: center,
    cy: center,
    r: radius,
    fill: "none",
    stroke: "rgba(128,128,128,0.22)",
    "stroke-width": thickness,
  });
  if (clamped > 0) {
    const arc = circumference * (clamped / 100);
    const attrs = {
      cx: center,
      cy: center,
      r: radius,
      fill: "none",
      stroke: `url(#${gradientId})`,
      "stroke-width": thickness,
      "stroke-linecap": "round",
      transform: `rotate(-90 ${center} ${center})`,
      style: `filter: drop-shadow(0 0 3px ${hexToRgba(color, 0.32)})`,
    };
    if (clamped < 99.5) {
      const visibleDash = Math.max(0.01, arc - thickness);
      attrs["stroke-dasharray"] = `${visibleDash} ${circumference}`;
    }
    add(svg, "circle", { class: "ring-progress", ...attrs });
  }
  return h(
    "div",
    { class: "ring-wrap", style: { width: `${size}px`, height: `${size}px` } },
    svg,
    h("div", { class: "ring-center" }, h("strong", {}, valueText || `${Math.round(clamped)}`), h("span", {}, label)),
  );
}
