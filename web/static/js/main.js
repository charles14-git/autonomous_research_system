// Panel shell: hash navigation, background jobs, and view mounting.
import { api } from "./api.js?v=18";
import { h, mount } from "./dom.js?v=18";
import { icon } from "./icons.js?v=18";
import { fmtDateTime, fmtTime, hydrateTriageFromServer, levelLabel, money, VERDICT_LABELS } from "./format.js?v=18";
import { button, closeAllOverlays, emptyState, iconButton, initCustomTooltips, progressiveText, toast } from "./ui.js?v=18";
import { jobResultHash, jobStatusMeta, jobTitle } from "./components/jobCard.js?v=18";
import { renderDashboard } from "./views/dashboard.js?v=18";
import { renderLibrary } from "./views/library.js?v=18";
import { renderMemory } from "./views/memory.js?v=18";
import { renderAnalyze } from "./views/analyze.js?v=18";
import { renderAudits } from "./views/audits.js?v=18";
import { renderProfile } from "./views/profile.js?v=18";
import { renderSettings } from "./views/settings.js?v=18";
import { renderReport } from "./views/report.js?v=18";

const TABS = [
  { id: "dashboard", label: "Home", icon: "LayoutDashboard" },
  { id: "library", label: "Library", icon: "Library" },
  { id: "memory", label: "Memory", icon: "BrainCircuit" },
  { id: "analyze", label: "Analysis", icon: "Sparkles" },
  { id: "audits", label: "Audit", icon: "ShieldCheck" },
  { id: "profile", label: "Profile", icon: "Target" },
  { id: "settings", label: "Settings", icon: "Settings2" },
];

const state = {
  overview: null,
  config: null,
  currentJob: null,
  prefillUrl: "",
  viewCleanup: null,
  pollTimer: null,
  pollTimeout: null,
  watchedJobId: null,
  closedJobs: new Set(),
  activeTab: "dashboard",
};

const viewRoot = h("main", { id: "view-root", class: "view-root sheet", tabindex: "-1" });
const tabButtons = new Map();
let appShell;
let stageHome;
let systemDot;
let systemLabel;
let systemDetail;
let systemClaims;
let systemQueue;
let themeToggleButton;
let navCollapseButton;
let stageProfileSelect;
let profileSwitching = false;
let navCollapsed = false;
let jobDock = null;
let dockExpanded = false;
let routeToken = 0;

// Navigation
function parseRoute() {
  const raw = location.hash.replace(/^#\/?/, "") || "dashboard";
  const parts = raw.split("/").filter(Boolean).map((part) => {
    try {
      return decodeURIComponent(part);
    } catch {
      return part;
    }
  });
  const name = parts[0] || "dashboard";
  return { name, parts };
}

function navigate(path) {
  const target = `#/${path}`;
  if (location.hash === target) renderRoute();
  else location.hash = target;
}

function updateActiveTab(tabId) {
  state.activeTab = tabId;
  for (const [id, buttonEl] of tabButtons) {
    const active = id === tabId;
    buttonEl.classList.toggle("active", active);
    if (active) buttonEl.setAttribute("aria-current", "page");
    else buttonEl.removeAttribute("aria-current");
  }
}

// Shell
function sealSvg() {
  return `<svg class="stage-seal" viewBox="0 0 120 120" aria-hidden="true">
    <circle cx="60" cy="60" r="56" fill="#dcddf3"/>
    <defs><path id="stage-seal-path" d="M60,60 m-43,0 a43,43 0 1,1 86,0 a43,43 0 1,1 -86,0"/></defs>
    <g class="seal-ring"><text font-family="JetBrains Mono, monospace" font-size="7.2" letter-spacing="1.7" fill="#16181a"><textPath href="#stage-seal-path">AUTONOMOUS \u00b7 RESEARCH \u00b7 LOCAL PANEL \u00b7 AUDITED \u00b7 21 DEC 2026 \u00b7 </textPath></text></g>
    <circle cx="60" cy="60" r="24" fill="none" stroke="#16181a" stroke-width="1"/>
    <path d="M60 26v17M60 77v17M26 60h17M77 60h17" stroke="#16181a" stroke-width="1"/>
    <text id="stage-seal-count" x="60" y="64" text-anchor="middle" font-family="Figtree, sans-serif" font-weight="700" font-size="11" fill="#16181a">\u2014</text>
  </svg>`;
}

function currentTheme() {
  return document.documentElement.getAttribute("data-theme") === "light" ? "light" : "dark";
}

function syncThemeToggle() {
  const theme = currentTheme();
  const next = theme === "dark" ? "light" : "dark";
  if (themeToggleButton) {
    themeToggleButton.replaceChildren(
      icon(next === "light" ? "Sun" : "Moon", { size: 12 }),
      h("span", {}, next.toUpperCase()),
    );
    themeToggleButton.setAttribute("aria-label", `Switch to ${next} mode`);
    themeToggleButton.setAttribute("data-tooltip", `Switch to ${next} mode`);
  }
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute("content", theme === "dark" ? "#0c0c0e" : "#16181a");
}

function syncNavCollapse() {
  if (appShell) appShell.classList.toggle("nav-collapsed", navCollapsed);
  if (navCollapseButton) {
    navCollapseButton.replaceChildren(icon(navCollapsed ? "ChevronDown" : "ChevronUp", { size: 12 }));
    const label = navCollapsed ? "Expand navigation" : "Collapse navigation";
    navCollapseButton.setAttribute("aria-label", label);
    navCollapseButton.setAttribute("aria-expanded", String(!navCollapsed));
    navCollapseButton.setAttribute("data-tooltip", label);
  }
}

function setNavCollapsed(value) {
  navCollapsed = Boolean(value);
  try {
    localStorage.setItem("ars-nav-collapsed", navCollapsed ? "1" : "0");
  } catch {
    // Storage can be unavailable; the current session still collapses.
  }
  syncNavCollapse();
}

function setTheme(theme) {
  const next = theme === "light" ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", next);
  try {
    localStorage.setItem("ars-theme", next);
  } catch {
    // Storage can be unavailable in private browsing; the session still switches.
  }
  syncThemeToggle();
}

function setTabMeta(tabId, value) {
  const meta = tabButtons.get(tabId)?.querySelector(".stage-tab-meta");
  if (meta) meta.textContent = value;
}

function updateNavMeta(overview) {
  const stats = overview?.stats || {};
  const ops = overview?.ops || {};
  const pending = Number(ops.inbox?.pending) || 0;
  setTabMeta("dashboard", "");
  setTabMeta("library", String(stats.reports ?? overview?.reports?.length ?? ""));
  setTabMeta("memory", "");
  setTabMeta("analyze", pending > 0 ? String(pending) : "");
  setTabMeta("audits", `${stats.audited ?? 0}/${stats.reports ?? overview?.reports?.length ?? 0}`);
  setTabMeta("profile", "");
  setTabMeta("settings", "");
}

function buildNav() {
  const tabList = h("nav", { class: "stage-nav", "aria-label": "Sections" });
  TABS.forEach((tab, index) => {
    const buttonEl = h(
      "button",
      {
        class: "stage-tab",
        type: "button",
        onclick: () => navigate(tab.id),
      },
      icon(tab.icon, { size: 14, className: "stage-tab-icon" }),
      h("span", { class: "stage-tab-label" }, tab.label),
      h("span", { class: "stage-tab-meta" }, ""),
    );
    tabButtons.set(tab.id, buttonEl);
    tabList.append(buttonEl);
  });

  const brand = h(
    "button",
    { class: "stage-brand", type: "button", "aria-label": "Autonomous Research System - go to Home", onclick: () => navigate("dashboard") },
    h("span", {
      class: "stage-brand-mark",
      "aria-hidden": "true",
      html: `<svg viewBox="0 0 26 26" fill="none"><circle cx="13" cy="13" r="10" stroke="currentColor" stroke-width="1.2"/><path d="M13 0v26M0 13h26" stroke="currentColor" stroke-width="1"/><circle cx="13" cy="13" r="3.4" fill="#dcddf3"/></svg>`,
    }),
    h("span", { class: "stage-brand-text" }, h("b", {}, "Autonomous"), h("span", {}, "RESEARCH SYSTEM")),
  );

  stageHome = h("div", { id: "stage-slot", class: "stage-slot" });
  systemDot = h("i", { class: "stage-status-dot" });
  systemLabel = h("b", {}, "LOADING");
  systemDetail = h("span", {}, "");
  systemClaims = h("span", {}, "");
  systemQueue = h("span", {}, "");
  themeToggleButton = h("button", {
    class: "theme-toggle",
    type: "button",
    onclick: () => setTheme(currentTheme() === "dark" ? "light" : "dark"),
  });
  navCollapseButton = h("button", {
    class: "nav-collapse",
    type: "button",
    onclick: () => setNavCollapsed(!navCollapsed),
  });
  syncThemeToggle();
  syncNavCollapse();

  stageProfileSelect = h("app-select", {
    class: "stage-profile-select",
    "aria-label": "Active profile",
    onchange: (event) => switchActiveProfile(event.target.value),
  });
  const stageProfile = h(
    "div",
    { class: "stage-profile" },
    h(
      "div",
      { class: "stage-profile-head" },
      h("span", { class: "stage-profile-label" }, icon("Target", { size: 12 }), h("span", {}, "Profile")),
      h("a", { class: "stage-profile-link", href: "#/profile" }, "Manage"),
    ),
    stageProfileSelect,
  );

  const footer = h(
    "div",
    { class: "stage-foot" },
    h(
      "div",
      { class: "stage-status" },
      h("div", { class: "stage-status-head" }, systemDot, systemLabel),
      systemDetail,
      systemClaims,
      systemQueue,
    ),
    h("div", { class: "stage-seal-wrap", html: sealSvg() }),
  );

  return h(
    "aside",
    { class: "stage-panel", "aria-label": "Research system stage" },
    brand,
    h("div", { class: "stage-nav-head" }, h("span", {}, "INDEX"), h("div", { class: "stage-head-actions" }, themeToggleButton, navCollapseButton)),
    tabList,
    stageHome,
    h("div", { class: "stage-bottom" }, stageProfile, footer),
  );
}

function updateProfileSwitcher(overview) {
  if (!stageProfileSelect) return;
  const profiles = Array.isArray(overview?.profiles) ? overview.profiles : [];
  const activeId = overview?.active_profile_id || overview?.profile?.id || "";
  const rows = profiles.length
    ? profiles
    : overview?.profile
      ? [{ id: overview.profile.id || "sample", name: overview.profile.name || overview.profile.owner || "Profile" }]
      : [];
  if (!rows.length) {
    stageProfileSelect.replaceChildren(h("option", { value: "" }, "No profile selected"));
    stageProfileSelect.value = "";
    stageProfileSelect.disabled = true;
    return;
  }
  stageProfileSelect.replaceChildren(
    ...rows.map((profile) => h("option", { value: profile.id, selected: profile.id === activeId || null }, profile.name || profile.id)),
  );
  if (activeId && rows.some((profile) => profile.id === activeId)) stageProfileSelect.value = activeId;
  stageProfileSelect.disabled = profileSwitching;
}

async function switchActiveProfile(profileId) {
  const activeId = state.overview?.active_profile_id || state.overview?.profile?.id || "";
  if (!profileId || profileId === activeId || profileSwitching) return;
  profileSwitching = true;
  if (stageProfileSelect) stageProfileSelect.disabled = true;
  try {
    const result = await api.activateProfile(profileId);
    if (state.overview) {
      state.overview = {
        ...state.overview,
        profile: result.profile,
        profiles: result.profiles,
        active_profile_id: result.active_id,
      };
    }
    updateProfileSwitcher(state.overview);
    await refreshShell();
    toast(`Profile "${result.profile?.name || profileId}" is now active.`, "success");
    if (parseRoute().name === "report") navigate("library");
    else await renderRoute();
  } catch (error) {
    updateProfileSwitcher(state.overview);
    toast(error.message, "error");
  } finally {
    profileSwitching = false;
    if (stageProfileSelect) stageProfileSelect.disabled = false;
  }
}

function updateSystemChip() {
  const overview = state.overview;
  const configured = Boolean(overview?.api_key_configured);
  if (systemDot) systemDot.className = `stage-status-dot${configured ? " is-ok" : " is-error"}`;
  if (systemLabel) systemLabel.textContent = configured ? "SYSTEM READY" : "KEY MISSING";
  if (systemDetail) systemDetail.textContent = configured ? "" : "OpenRouter key not configured";
  if (overview) {
    const ops = overview.ops || {};
    const total = ops.claims_total ?? 0;
    const verified = ops.claims_verified ?? 0;
    const pending = ops.inbox?.pending ?? 0;
    if (systemClaims) systemClaims.textContent = total ? `${verified}/${total} claims` : "";
    if (systemQueue) systemQueue.textContent = pending > 0 ? `${pending} queued` : ops.inbox_paused ? "Queue paused" : "";
    const sealCount = document.getElementById("stage-seal-count");
    if (sealCount) {
      const audited = overview.stats?.audited ?? 0;
      const reports = overview.stats?.reports ?? overview.reports?.length ?? 0;
      sealCount.textContent = `${audited}/${reports}`;
    }
    updateNavMeta(overview);
    updateProfileSwitcher(overview);
  } else {
    if (systemClaims) systemClaims.textContent = "";
    if (systemQueue) systemQueue.textContent = "";
  }
}

// Job dock
function ensureJobDock() {
  if (!jobDock) {
    jobDock = h("div", { class: "job-dock", id: "job-dock", "aria-live": "polite" });
    document.body.append(jobDock);
  }
  return jobDock;
}

function renderJobDock(job) {
  const dock = ensureJobDock();
  const activeProfile = state.overview?.active_profile_id || "sample";
  const jobProfile = String(job?.options?.profile_id || "sample");
  if (!job || state.closedJobs.has(job.id) || jobProfile !== activeProfile) {
    dock.classList.remove("is-visible");
    return;
  }
  const running = job.status === "queued" || job.status === "running";
  const progress = job.progress || {};
  const percent = Math.max(0, Math.min(100, Number(progress.percent || 0)));
  const okResult = (job.results || []).find((result) => result.ok);
  const results = job.results || [];
  const iconName = running ? "Loader" : job.status === "done" ? "CircleCheck" : "CircleAlert";
  const tone = running ? "info" : job.status === "done" ? "success" : "danger";
  const events = job.events || [];
  const actions = [];
  if (!running && okResult) {
    const resultLabel = job.kind === "audit" ? "View audit" : job.kind === "verify" ? "View verification" : "Open report";
    actions.push(
      button(resultLabel, {
        iconName: "ArrowUpRight",
        variant: "primary",
        size: "sm",
        onClick: () => {
          location.hash = jobResultHash(job, okResult);
          state.closedJobs.add(job.id);
          renderJobDock(state.currentJob);
        },
      }),
    );
  }
  if (running) {
    actions.push(
      button("View progress", {
        size: "sm",
        onClick: () => {
          navigate("analyze");
        },
      }),
    );
  }
  actions.push(button("Hide", { size: "sm", onClick: () => { state.closedJobs.add(job.id); renderJobDock(state.currentJob); } }));

  dock.replaceChildren(
    h(
      "div",
      { class: `job-dock-card tone-${tone}` },
      h(
        "div",
        { class: "job-dock-head" },
        h("span", { class: `job-dock-icon tone-${tone}` }, icon(iconName, { size: 17, className: running ? "spin" : "" })),
        h("div", { class: "job-dock-title" }, h("strong", {}, jobTitle(job)), h("span", {}, `${jobStatusMeta(job).label} · ${fmtDateTime(job.created_at)}`)),
        iconButton("X", { label: "Hide", size: "sm", onClick: () => { state.closedJobs.add(job.id); renderJobDock(state.currentJob); } }),
      ),
      h(
        "div",
        { class: "job-dock-body" },
        h("div", { class: "job-dock-message" }, progress.message || "Preparing…"),
        h("div", { class: "progress-track" }, h("span", { class: `progress-fill${running ? " is-running" : ""}`, style: { width: `${percent}%` } })),
        h("div", { class: "job-dock-meta" }, h("span", {}, `${Math.round(percent)}%`), h("span", {}, progress.total > 1 ? `Target ${Math.min(progress.current_target || 1, progress.total)} of ${progress.total}` : "1 target"), h("span", {}, results.length ? `${results.length} result${results.length === 1 ? "" : "s"}` : "")),
        !running
          ? h(
              "div",
              { class: "job-dock-results" },
              results.map((result) => {
                if (result.ok && job.kind === "analyze") {
                  return h("div", { class: "dock-result" }, icon("CircleCheck", { size: 14 }), h("span", {}, `${result.title || result.folder} · ${result.ideas ?? "—"} ideas · ${money(result.cost_usd)}`));
                }
                if (result.ok && job.kind === "audit") {
                  return h("div", { class: "dock-result" }, icon("ShieldCheck", { size: 14 }), h("span", {}, `${result.title || result.folder} · ${levelLabel(result.completeness)} / ${levelLabel(result.fidelity)}`));
                }
                if (result.ok && job.kind === "verify") {
                  const verdicts = Object.entries(result.verdicts || {})
                    .map(([key, value]) => `${VERDICT_LABELS[key] || key} ${value}`)
                    .join(" · ");
                  return h("div", { class: "dock-result" }, icon("TextSearch", { size: 14 }), h("span", {}, `${result.title || result.folder} · ${result.verified ?? 0} verified${verdicts ? ` · ${verdicts}` : ""}`));
                }
                return h("div", { class: "dock-result is-error" }, icon("CircleAlert", { size: 14 }), h("span", {}, result.error || "Error"));
              }),
            )
          : null,
        h(
          "button",
          { class: "job-dock-toggle", type: "button", onclick: () => { dockExpanded = !dockExpanded; renderJobDock(state.currentJob); } },
          dockExpanded ? "Hide activity" : `View activity (${events.length})`,
          icon(dockExpanded ? "ChevronUp" : "ChevronDown", { size: 13 }),
        ),
        dockExpanded
          ? h(
              "div",
              { class: "job-dock-events" },
              events.slice(-10).map((event) => h("div", { class: `job-event tone-${event.level || "info"}` }, h("span", { class: "job-event-time num" }, fmtTime(event.at)), h("span", {}, event.message))),
            )
          : null,
        h("div", { class: "job-dock-actions" }, actions),
      ),
    ),
  );
  dock.classList.add("is-visible");
}

function stopWatching() {
  if (state.pollTimer) clearInterval(state.pollTimer);
  if (state.pollTimeout) clearTimeout(state.pollTimeout);
  state.pollTimer = null;
  state.pollTimeout = null;
  state.watchedJobId = null;
}

function watchJob(jobId, initialJob = null) {
  stopWatching();
  state.watchedJobId = jobId;
  state.currentJob = initialJob || state.currentJob;
  state.closedJobs.delete(jobId);
  dockExpanded = false;
  if (state.currentJob) {
    renderJobDock(state.currentJob);
    document.dispatchEvent(new CustomEvent("job:update", { detail: state.currentJob }));
  }
  let finished = false;
  async function poll() {
    if (state.watchedJobId !== jobId) return;
    try {
      const job = await api.job(jobId);
      if (state.watchedJobId !== jobId) return;
      state.currentJob = job;
      renderJobDock(job);
      document.dispatchEvent(new CustomEvent("job:update", { detail: job }));
      if (job.status === "done" || job.status === "error") {
        if (finished) return;
        finished = true;
        stopWatching();
        document.dispatchEvent(new CustomEvent("job:finished", { detail: job }));
        if (job.status === "done") {
          const okCount = (job.results || []).filter((item) => item.ok).length;
          const doneLabel = job.kind === "audit" ? "Audit finished" : job.kind === "verify" ? "Verification finished" : "Analysis finished";
          toast(`${doneLabel}: ${okCount} result${okCount === 1 ? "" : "s"} ready.`, "success");
        } else {
          toast(job.error || "The job finished with errors.", "error", 6000);
        }
        refreshShell().catch(() => {});
      }
    } catch (error) {
      // Retry transient network failures on the next poll.
      console.warn("Could not query the job", error);
    }
  }
  state.pollTimeout = setTimeout(poll, 350);
  state.pollTimer = setInterval(poll, 1300);
}

async function resumeJobs() {
  try {
    const { jobs } = await api.jobs();
    const list = jobs || [];
    const active = list.find((job) => job.status === "running") || list.find((job) => job.status === "queued");
    if (active) watchJob(active.id, active);
  } catch {
    // The panel keeps working without the jobs backend.
  }
}

// View context
async function refreshShell() {
  try {
    const overview = await api.overview();
    state.overview = overview;
    state.config = overview.config;
    updateSystemChip();
    if (state.currentJob) renderJobDock(state.currentJob);
    return overview;
  } catch {
    return state.overview;
  }
}

async function startAnalyze(payload) {
  const job = await api.analyze(payload);
  watchJob(job.id, job);
  return job;
}

async function startAudit(targets, options = {}) {
  const job = await api.audit({ targets, ...options });
  watchJob(job.id, job);
  return job;
}

async function startVerify(folder, payload = {}) {
  const job = await api.verify(folder, payload);
  watchJob(job.id, job);
  return job;
}

const ctx = {
  navigate,
  rerender: () => renderRoute(),
  refreshShell,
  startAnalyze,
  startAudit,
  startVerify,
  getCurrentJob: () => state.currentJob,
  get overview() {
    return state.overview;
  },
  get config() {
    return state.config;
  },
  set prefillUrl(value) {
    state.prefillUrl = value;
  },
  get prefillUrl() {
    const value = state.prefillUrl;
    state.prefillUrl = "";
    return value;
  },
};

// Router
async function renderRoute() {
  const token = ++routeToken;
  closeAllOverlays();
  if (state.viewCleanup) {
    try {
      state.viewCleanup();
    } catch {
      // cleanup must never block navigation
    }
    state.viewCleanup = null;
  }
  const route = parseRoute();
  let renderer;
  let params = {};
  let active = route.name;
  if (route.name === "report") {
    renderer = renderReport;
    params = { folder: route.parts[1], tab: route.parts[2] || "summary", ideaId: route.parts[3] || null };
    if (!params.folder) {
      navigate("library");
      return;
    }
    active = "library";
  } else {
    const renderers = {
      dashboard: renderDashboard,
      library: renderLibrary,
      memory: renderMemory,
      analyze: renderAnalyze,
      audits: renderAudits,
      profile: renderProfile,
      settings: renderSettings,
    };
    renderer = renderers[route.name];
    if (!renderer) {
      navigate("dashboard");
      return;
    }
  }
  updateActiveTab(active);
  if (appShell) {
    appShell.classList.toggle("is-home", active === "dashboard");
    appShell.dataset.view = route.name;
  }
  if (stageHome) stageHome.replaceChildren();
  window.scrollTo({ top: 0, behavior: "auto" });
  const host = document.createElement("div");
  host.className = "route-host";
  viewRoot.replaceChildren(host);
  try {
    const cleanup = await renderer(host, ctx, route.name === "report" ? params : undefined);
    if (token !== routeToken) {
      if (typeof cleanup === "function") cleanup();
      return;
    }
    if (route.name !== "dashboard" && route.name !== "report") progressiveText(host);
    state.viewCleanup = typeof cleanup === "function" ? cleanup : null;
  } catch (error) {
    if (token !== routeToken) return;
    console.error(error);
    if (stageHome) stageHome.replaceChildren();
    mount(host, emptyState("TriangleAlert", "Something went wrong while rendering this view", error.message || "Unknown error", button("Back to home", { iconName: "LayoutDashboard", onClick: () => navigate("dashboard") })));
  }
}

// Startup
async function boot() {
  try {
    navCollapsed = localStorage.getItem("ars-nav-collapsed") === "1";
  } catch {
    navCollapsed = false;
  }
  initCustomTooltips();
  appShell = h(
    "div",
    { class: "app-shell" },
    buildNav(),
    h(
      "div",
      { class: "sheet-wrap" },
      h("span", { class: "sheet-cross tl", "aria-hidden": "true" }),
      h("span", { class: "sheet-cross tr", "aria-hidden": "true" }),
      viewRoot,
    ),
  );
  mount(document.getElementById("app"), appShell);
  syncNavCollapse();
  updateSystemChip();

  if (!location.hash) history.replaceState(null, "", "#/dashboard");
  window.addEventListener("hashchange", renderRoute);

  try {
    const [overview, decisions] = await Promise.all([
      api.overview(),
      api.decisions().catch(() => ({ decisions: {} })),
    ]);
    state.overview = overview;
    state.config = overview.config;
    hydrateTriageFromServer(decisions.decisions || {});
  } catch (error) {
    console.warn(error);
  }
  updateSystemChip();
  await renderRoute();
  resumeJobs();
}

boot();
