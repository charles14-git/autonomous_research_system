// Labels, tones, and formatting helpers shared by the views.
import { api } from "./api.js?v=18";

export const VERDICT_LABELS = {
  supported: "Supported",
  partial: "Partial",
  contradicted: "Contradicted",
  insufficient: "Insufficient",
};

export const VERDICT_TONES = {
  supported: "success",
  partial: "warn",
  contradicted: "danger",
  insufficient: "neutral",
};

export const ADOPTION_STATUS = {
  not_analyzed: { label: "Not analyzed", tone: "neutral", icon: "CircleAlert" },
  in_analysis: { label: "Under analysis", tone: "warn", icon: "Search" },
  viable: { label: "Viable", tone: "success", icon: "CircleCheck" },
  not_viable: { label: "Not viable", tone: "danger", icon: "Ban" },
  already_implemented: { label: "Already implemented", tone: "info", icon: "CheckCheck" },
  partially_implemented: { label: "Partially implemented", tone: "warn", icon: "Layers3" },
  in_progress: { label: "Being implemented", tone: "info", icon: "Loader" },
  implemented: { label: "Implemented", tone: "success", icon: "CircleCheck" },
  verified: { label: "Verified", tone: "success", icon: "ShieldCheck" },
};

export const INBOX_STATUS = {
  pending: { label: "Pending", tone: "neutral", icon: "Timer" },
  running: { label: "Running", tone: "info", icon: "Loader" },
  done: { label: "Done", tone: "success", icon: "CircleCheck" },
  error: { label: "Error", tone: "danger", icon: "CircleAlert" },
};

const TYPE_LABELS = {
  strategy: "Strategy",
  validation: "Validation",
  research: "Research",
  feature: "Feature / signal",
  model: "Model / ML",
  risk: "Risk",
  execution: "Execution",
  data: "Data",
  infrastructure: "Infrastructure",
  tool: "Tool",
  warning: "Warning",
  process: "Process",
  other: "Other",
};

export const ACTION_LABELS = {
  quick_win: "Quick win",
  bet: "Bet on it",
  study: "Study",
  watch: "Watch",
  discard: "Discard",
};

export const ACTION_ORDER = ["quick_win", "bet", "study", "watch", "discard"];

const LEVEL_LABELS = {
  high: "High",
  medium: "Medium",
  low: "Low",
  disputed: "Disputed",
  insufficient: "Insufficient",
  now: "Now",
  small_job: "Small job",
  considerable_job: "Considerable job",
  not_viable_today: "Not viable today",
  uncertain: "Uncertain",
  supported: "Supported",
  plausible_unverified: "Plausible, unverified",
  unsupported: "Unsupported",
  contradictory: "Contradictory",
};

export const LEVEL_TONES = {
  high: "success",
  medium: "warn",
  low: "neutral",
  disputed: "danger",
  insufficient: "neutral",
  now: "success",
  small_job: "info",
  considerable_job: "warn",
  not_viable_today: "danger",
  uncertain: "neutral",
  supported: "success",
  plausible_unverified: "info",
  unsupported: "danger",
  contradictory: "danger",
};

export const ACTION_TONES = {
  quick_win: "success",
  bet: "info",
  study: "warn",
  watch: "neutral",
  discard: "danger",
};

export const WEIGHT_LABELS = {
  very_high: "Very high",
  high: "High",
  medium: "Medium",
  low: "Low",
};

export const LEVEL_PERCENT = { high: 96, medium: 64, low: 30 };
const LEVEL_COLORS = { high: "#4e9f86", medium: "#c58a55", low: "#c26b5e" };

export function levelColor(level, fallback = "#8e9399") {
  return LEVEL_COLORS[level] || fallback;
}

export function valueTone(value) {
  if (value === "high") return "success";
  if (value === "medium") return "warn";
  return "neutral";
}

export function weightTone(weight) {
  return { very_high: "success", high: "info", medium: "warn", low: "neutral" }[weight] || "neutral";
}

export function typeLabel(value) {
  return TYPE_LABELS[value] || value || "—";
}

export function actionLabel(value) {
  return ACTION_LABELS[value] || value || "—";
}

export function levelLabel(value, fallback = "—") {
  if (!value) return fallback;
  return LEVEL_LABELS[value] || String(value).charAt(0).toUpperCase() + String(value).slice(1);
}

export function valueLabel(value) {
  return { high: "High", medium: "Medium", low: "Low" }[value] || "—";
}

const DATE_FORMAT = new Intl.DateTimeFormat("en-US", { day: "2-digit", month: "short", year: "numeric" });
const DATETIME_FORMAT = new Intl.DateTimeFormat("en-US", {
  day: "2-digit",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
});
const TIME_FORMAT = new Intl.DateTimeFormat("en-US", {
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
});
const NUMBER_FORMAT = new Intl.NumberFormat("en-US");

function finiteNumber(value, fallback = 0) {
  const number = Number(value);
  return Number.isFinite(number) ? number : fallback;
}

export function money(value) {
  return `$${finiteNumber(value).toFixed(4)}`;
}

export function fmtDate(iso) {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return String(iso).slice(0, 10);
  return DATE_FORMAT.format(date);
}

export function fmtDateTime(iso) {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return String(iso);
  return DATETIME_FORMAT.format(date);
}

export function fmtTime(iso) {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return TIME_FORMAT.format(date);
}

export function fmtNumber(value) {
  return NUMBER_FORMAT.format(finiteNumber(value));
}

export function truncate(text, length = 160) {
  const value = String(text || "");
  if (value.length <= length) return value;
  return `${value.slice(0, length - 1).trimEnd()}…`;
}

function parseTimestamp(value) {
  const raw = String(value || "").trim();
  if (!raw) return null;
  const parts = raw.split(":").map(Number);
  if (parts.some((part) => !Number.isFinite(part) || part < 0)) return null;
  if (parts.length === 2) return parts[0] * 60 + parts[1];
  if (parts.length === 3) return parts[0] * 3600 + parts[1] * 60 + parts[2];
  return null;
}

export function youtubeAt(url, timestamp) {
  if (!url) return "#";
  const seconds = parseTimestamp(timestamp);
  if (seconds == null) return url;
  const separator = url.includes("?") ? "&" : "?";
  return `${url}${separator}t=${Math.max(0, Math.floor(seconds))}s`;
}

// Local triage
const TRIAGE_KEY = "ars.triage.v1";
export const TRIAGE_OPTIONS = {
  pending: { label: "Pending", tone: "neutral", icon: "CircleAlert" },
  in_review: { label: "In review", tone: "warn", icon: "Search" },
  adopted: { label: "Adopted", tone: "success", icon: "CircleCheck" },
  discarded: { label: "Discarded", tone: "danger", icon: "Ban" },
};

let triageCache = null;

function readTriage() {
  if (triageCache) return triageCache;
  let stored = {};
  try {
    stored = JSON.parse(localStorage.getItem(TRIAGE_KEY) || "{}") || {};
    if (typeof stored !== "object" || Array.isArray(stored)) stored = {};
  } catch {
    stored = {};
  }
  triageCache = stored;
  return triageCache;
}

function persistTriage() {
  try {
    localStorage.setItem(TRIAGE_KEY, JSON.stringify(triageCache || {}));
  } catch {
    // Without localStorage, triage is kept in memory for the session.
  }
}

export function getIdeaStatus(folder, ideaId) {
  return readTriage()[`${folder}::${ideaId}`] || "pending";
}

export function setIdeaStatus(folder, ideaId, status) {
  const map = readTriage();
  const key = `${folder}::${ideaId}`;
  if (!status || status === "pending") delete map[key];
  else map[key] = status;
  persistTriage();
  // Persist decisions on the server so other views can read them.
  if (folder && ideaId) {
    api.setDecision(folder, ideaId, status || "pending").catch(() => {});
  }
  return status || "pending";
}

export function hydrateTriageFromServer(decisions) {
  const map = {};
  for (const [key, value] of Object.entries(decisions || {})) {
    const status = typeof value === "string" ? value : value?.status;
    if (status && status !== "pending") map[key] = status;
  }
  triageCache = map;
  persistTriage();
}
