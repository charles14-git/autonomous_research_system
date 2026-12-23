import { api } from "../api.js?v=18";
import { h, mount } from "../dom.js?v=18";
import { icon } from "../icons.js?v=18";
import {
  ACTION_LABELS,
  ACTION_ORDER,
  ACTION_TONES,
  actionLabel,
  fmtDate,
  levelLabel,
  money,
  truncate,
  valueLabel,
  valueTone,
} from "../format.js?v=18";
import { badge, button, emptyState, loadingBlock, pageHeader } from "../ui.js?v=18";
import { stackedActionBar } from "../components/charts.js?v=18";

function matches(report, filters) {
  const q = filters.q.trim().toLowerCase();
  if (q) {
    const haystack = [
      report.title,
      report.channel,
      report.thesis,
      ...(report.top_ideas || []).map((idea) => `${idea.id} ${idea.title} ${idea.summary}`),
    ]
      .join(" ")
      .toLowerCase();
    if (!haystack.includes(q)) return false;
  }
  if (filters.audit === "audited" && !report.audit) return false;
  if (filters.audit === "pending" && report.audit) return false;
  if (filters.value !== "all" && report.value_for_profile !== filters.value) return false;
  if (filters.action !== "all" && !(Number((report.action_counts || {})[filters.action] || 0) > 0)) return false;
  return true;
}

function sortReports(reports, mode) {
  const list = [...reports];
  if (mode === "ideas") list.sort((a, b) => b.idea_count - a.idea_count);
  else if (mode === "cost") list.sort((a, b) => a.cost_usd - b.cost_usd);
  else if (mode === "title") list.sort((a, b) => a.title.localeCompare(b.title, "en-US"));
  else if (mode === "value") {
    const rank = { high: 0, medium: 1, low: 2 };
    list.sort((a, b) => (rank[a.value_for_profile] ?? 3) - (rank[b.value_for_profile] ?? 3));
  } else list.sort((a, b) => String(b.generated_at).localeCompare(String(a.generated_at)));
  return list;
}

function reportCard(report) {
  const audit = report.audit;
  const topIdeas = (report.top_ideas || []).slice(0, 2);
  return h(
    "a",
    { class: "report-card card", href: `#/report/${encodeURIComponent(report.folder)}` },
    h(
      "div",
      { class: "report-card-top" },
      h(
        "div",
        { class: "report-card-badges" },
        badge(`Value ${valueLabel(report.value_for_profile).toLowerCase()}`, valueTone(report.value_for_profile), { dot: true }),
        audit
          ? badge("Audited", "info", { iconName: "ShieldCheck", title: `Completeness ${levelLabel(audit.completeness)} · Fidelity ${levelLabel(audit.fidelity)}` })
          : badge("Not audited", "neutral"),
        report.visual_frames ? badge(`${report.visual_frames} frames`, "accent", { iconName: "Eye" }) : null,
      ),
      h("span", { class: "report-date" }, fmtDate(report.generated_at)),
    ),
    h("h3", { class: "report-card-title" }, report.title),
    h(
      "div",
      { class: "report-card-meta" },
      h("span", {}, icon("Youtube", { size: 13 }), report.channel),
      h("span", {}, icon("Timer", { size: 13 }), report.duration_fmt || "—"),
    ),
    h("p", { class: "report-card-summary" }, truncate(report.thesis || report.executive_summary, 205)),
    topIdeas.length
      ? h(
          "div",
          { class: "report-card-ideas" },
          topIdeas.map((idea) =>
            h(
              "div",
              { class: "mini-idea" },
              badge(`${idea.id} · ${actionLabel(idea.action)}`, ACTION_TONES[idea.action] || "neutral", { dot: true }),
              h("span", {}, idea.title),
            ),
          ),
        )
      : null,
    h(
      "div",
      { class: "report-card-foot" },
      stackedActionBar(report.action_counts || {}, { height: 5 }),
      h(
        "div",
        { class: "report-card-stats" },
        h("span", {}, h("strong", { class: "num" }, report.idea_count), " ideas"),
        h("span", {}, h("strong", { class: "num" }, report.raw_count), " raw"),
        h("span", {}, h("strong", { class: "num" }, money(report.cost_usd))),
        h("span", { class: "report-open" }, "Open", icon("ArrowUpRight", { size: 14 })),
      ),
    ),
  );
}

export async function renderLibrary(root, ctx) {
  mount(root, loadingBlock("Loading library…"));
  let reports = [];
  try {
    ({ reports } = await api.reports());
  } catch (error) {
    mount(root, emptyState("TriangleAlert", "Could not load the library", error.message, button("Retry", { iconName: "RefreshCw", onClick: () => renderLibrary(root, ctx) })));
    return;
  }
  const filters = { q: "", audit: "all", value: "all", action: "all", sort: "recent" };
  const countLabel = h("span", { class: "result-count" });
  const grid = h("div", { class: "report-grid" });

  const searchInput = h("input", {
    class: "input search-input",
    type: "search",
    placeholder: "Search by title, channel, or idea…",
    "aria-label": "Search reports",
    oninput: (event) => {
      filters.q = event.target.value;
      update();
    },
  });

  function chips(key, options) {
    const buttons = options.map(([value, label]) => {
      const btn = h(
        "button",
        {
          class: "filter-chip",
          type: "button",
          "data-key": key,
          "data-value": value,
          onclick: () => {
            filters[key] = value;
            syncControls();
            update();
          },
        },
        label,
      );
      return btn;
    });
    return h("div", { class: "filter-chips" }, buttons);
  }

  function selectControl(key, label, options) {
    const select = h(
      "app-select",
      {
        class: "select",
        "data-key": key,
        "aria-label": label,
        onchange: (event) => {
          filters[key] = event.target.value;
          update();
        },
      },
      options.map(([value, optionLabel]) => h("option", { value }, optionLabel)),
    );
    return select;
  }

  function clearFilters() {
    filters.q = "";
    filters.audit = "all";
    filters.value = "all";
    filters.action = "all";
    filters.sort = "recent";
    render();
  }

  function update() {
    const filtered = sortReports(reports.filter((report) => matches(report, filters)), filters.sort);
    countLabel.textContent = `${filtered.length} of ${reports.length} reports`;
    if (!filtered.length) {
      grid.replaceChildren(
        emptyState(
          "Search",
          "No reports match",
          "Try other words or clear the filters.",
          button("Clear filters", { iconName: "RefreshCw", onClick: clearFilters }),
        ),
      );
      return;
    }
    grid.replaceChildren(...filtered.map(reportCard));
  }

  const toolbar = h(
    "div",
    { class: "library-toolbar card" },
    h("div", { class: "toolbar-row" }, h("div", { class: "search-wrap" }, icon("Search", { size: 16 }), searchInput), countLabel),
    h(
      "div",
      { class: "toolbar-filters" },
      h("div", { class: "filter-block" }, h("span", { class: "filter-label" }, "Audit"), chips("audit", [["all", "All"], ["audited", "Audited"], ["pending", "Pending"]])),
      h("div", { class: "filter-block" }, h("span", { class: "filter-label" }, "Rating"), chips("value", [["all", "All"], ["high", "High"], ["medium", "Medium"], ["low", "Low"]])),
      h("div", { class: "filter-block" }, h("span", { class: "filter-label" }, "Action"), selectControl("action", "Filter by action", [["all", "Any action"], ...ACTION_ORDER.map((key) => [key, ACTION_LABELS[key]])])),
      h("div", { class: "filter-block" }, h("span", { class: "filter-label" }, "Sort"), selectControl("sort", "Sort reports", [["recent", "Most recent"], ["value", "Highest rated"], ["ideas", "Most ideas"], ["cost", "Lowest cost"], ["title", "Title A–Z"]])),
    ),
  );

  function syncControls() {
    searchInput.value = filters.q;
    for (const btn of toolbar.querySelectorAll(".filter-chip")) {
      btn.classList.toggle("is-active", btn.dataset.value === filters[btn.dataset.key]);
    }
    for (const select of toolbar.querySelectorAll("app-select")) {
      const key = select.dataset.key;
      if (key && filters[key] !== undefined) select.value = filters[key];
    }
  }

  function render() {
    syncControls();
    update();
  }

  const head = pageHeader({
    eyebrow: "Library",
    title: "Your research reports",
    subtitle: "Each folder is a video. Search, filter, and open the report you want.",
    actions: [button("New analysis", { iconName: "Sparkles", variant: "primary", onClick: () => { location.hash = "#/analyze"; } })],
  });

  if (!reports.length) {
    mount(
      root,
      h(
        "div",
        { class: "view-stack" },
        head,
        emptyState(
          "Library",
          "The library is empty",
          "Analyze your first video and its report will appear here, with ideas, coverage, audit, and transcript.",
          button("Analyze a video", { iconName: "Sparkles", variant: "primary", onClick: () => { location.hash = "#/analyze"; } }),
        ),
      ),
    );
    return;
  }

  mount(root, h("div", { class: "view-stack" }, head, toolbar, grid));
  render();
}
