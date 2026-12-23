import { api } from "../api.js?v=18";
import { h, mount } from "../dom.js?v=18";
import { icon } from "../icons.js?v=18";
import {
  ACTION_TONES,
  ADOPTION_STATUS,
  actionLabel,
  getIdeaStatus,
  setIdeaStatus,
  TRIAGE_OPTIONS,
  truncate,
  typeLabel,
} from "../format.js?v=18";
import { badge, button, emptyState, loadingBlock, pageHeader, sectionCard, statTile, toast } from "../ui.js?v=18";

function statusBadge(status, extraClass = "") {
  const meta = TRIAGE_OPTIONS[status] || TRIAGE_OPTIONS.pending;
  const node = badge(meta.label, meta.tone, { iconName: meta.icon });
  if (extraClass) node.classList.add(extraClass);
  return node;
}

function connectionMatrix(memory) {
  const reports = memory.reports || [];
  if (reports.length < 2) return h("p", { class: "empty-hint" }, "At least two reports are needed to see connections.");
  const lookup = new Map();
  for (const link of memory.connections || []) {
    lookup.set(`${link.a}|${link.b}`, link.shared_clusters);
    lookup.set(`${link.b}|${link.a}`, link.shared_clusters);
  }
  const max = Math.max(1, ...(memory.connections || []).map((item) => item.shared_clusters));
  const table = h(
    "table",
    { class: "connection-matrix" },
    h(
      "thead",
      {},
      h("tr", {}, h("th", {}, "Video"), ...reports.map((report) => h("th", { title: report.title }, truncate(report.title, 24)))),
    ),
    h(
      "tbody",
      {},
      reports.map((row) =>
        h(
          "tr",
          {},
          h("th", { title: row.title }, truncate(row.title, 28)),
          ...reports.map((column) => {
            if (row.folder === column.folder) {
              return h("td", { class: "matrix-self", title: `${row.idea_count} ideas in this report` }, String(row.idea_count));
            }
            const count = lookup.get(`${row.folder}|${column.folder}`) || 0;
            const intensity = count ? 0.12 + (count / max) * 0.55 : 0;
            return h(
              "td",
              { class: "matrix-cell", style: count ? { background: `rgba(var(--matrix-rgb), ${intensity.toFixed(2)})`, color: intensity >= 0.34 ? "var(--matrix-strong-fg)" : "var(--matrix-fg)" } : null, title: `${count} concept(s) shared between both videos` },
              count ? String(count) : "·",
            );
          }),
        ),
      ),
    ),
  );
  return h(
    "div",
    { class: "matrix-scroll" },
    table,
    h("p", { class: "matrix-caption" }, "Each cell counts concepts shared between two videos. The diagonal shows the final ideas of that report."),
  );
}

function adoptionFor(adoptions, idea) {
  return adoptions?.[`${idea.folder}::${idea.idea_id}`] || null;
}

function matchesCluster(cluster, filters, adoptions) {
  const q = filters.q.trim().toLowerCase();
  if (q) {
    const haystack = [
      cluster.title,
      ...(cluster.keywords || []),
      ...cluster.ideas.map((idea) => `${idea.report_title} ${idea.title} ${idea.summary}`),
    ].join(" ").toLowerCase();
    if (!haystack.includes(q)) return false;
  }
  if (filters.status === "with_decision" && !cluster.ideas.some((idea) => getIdeaStatus(idea.folder, idea.idea_id) !== "pending")) return false;
  if (["adopted", "in_review", "discarded"].includes(filters.status) && !cluster.ideas.some((idea) => getIdeaStatus(idea.folder, idea.idea_id) === filters.status)) return false;
  if (filters.type !== "all" && !cluster.ideas.some((idea) => idea.type === filters.type)) return false;
  if (filters.adoption !== "all") {
    const statusOf = (idea) => adoptionFor(adoptions, idea)?.status || "not_analyzed";
    const ok = cluster.ideas.some((idea) => {
      const status = statusOf(idea);
      if (filters.adoption === "analyzed") return status !== "not_analyzed";
      if (filters.adoption === "implemented") return ["implemented", "verified"].includes(status);
      return status === filters.adoption;
    });
    if (!ok) return false;
  }
  return true;
}

export async function renderMemory(root, ctx) {
  mount(root, loadingBlock("Weaving memory across videos…"));
  let memory;
  let adoptionData = { adoptions: {} };
  try {
    [memory, adoptionData] = await Promise.all([
      api.memory(),
      api.adoptions().catch(() => ({ adoptions: {} })),
    ]);
  } catch (error) {
    mount(root, emptyState("TriangleAlert", "Could not build memory", error.message, button("Retry", { iconName: "RefreshCw", onClick: () => renderMemory(root, ctx) })));
    return;
  }
  const adoptionMap = adoptionData.adoptions || {};
  const filters = { q: "", status: "all", type: "all", adoption: "all", sort: "videos" };
  const clustersHost = h("div", { class: "memory-grid" });
  const countHost = h("span", { class: "result-count" });
  const allClusters = memory.clusters || [];
  const typeOptions = [...new Set(allClusters.flatMap((cluster) => cluster.ideas.map((idea) => idea.type)))];

  const DECISION_KEYS = ["adopted", "in_review", "discarded"];

  function adjustDecisionStats(prev, next) {
    const counts = (memory.stats.decisions = memory.stats.decisions || { adopted: 0, in_review: 0, discarded: 0 });
    if (prev !== next) {
      if (DECISION_KEYS.includes(prev)) counts[prev] = Math.max(0, (counts[prev] || 0) - 1);
      if (DECISION_KEYS.includes(next)) counts[next] = (counts[next] || 0) + 1;
    }
  }

  function decisionBadge(count) {
    const node = badge(`${count} decided`, "success", { iconName: "Check" });
    node.classList.add("decision-count-badge");
    return node;
  }

  function ideaRow(idea, cluster) {
    const status = getIdeaStatus(idea.folder, idea.idea_id);
    idea.status = status;
    const adoption = adoptionFor(adoptionMap, idea);
    const adoptionMeta = adoption ? ADOPTION_STATUS[adoption.status] : null;
    const select = h(
      "app-select",
      {
        class: `select triage-select mini-status-${status}`,
        "aria-label": "Idea status",
        onchange: (event) => {
          const next = event.target.value;
          const prev = idea.status || "pending";
          setIdeaStatus(idea.folder, idea.idea_id, next);
          idea.status = next;
          const counts = (cluster.status_counts = cluster.status_counts || {});
          if (prev !== next) {
            if (prev !== "pending") counts[prev] = Math.max(0, (counts[prev] || 0) - 1);
            if (next !== "pending") counts[next] = (counts[next] || 0) + 1;
            adjustDecisionStats(prev, next);
          }
          cluster.active_decisions = DECISION_KEYS.reduce((sum, key) => sum + (counts[key] || 0), 0);
          // Recolor without rebuilding the whole cluster so focus is not lost.
          select.className = `select triage-select mini-status-${next}`;
          const rowBadge = select.closest(".memory-idea-row")?.querySelector(".memory-status-badge");
          if (rowBadge) rowBadge.replaceWith(statusBadge(next, "memory-status-badge"));
          const cardBadge = select.closest(".memory-cluster")?.querySelector(".memory-cluster-head .memory-cluster-badges");
          if (cardBadge) {
            cardBadge.querySelector(".decision-count-badge")?.remove();
            const decided = cluster.active_decisions || 0;
            if (decided) cardBadge.append(decisionBadge(decided));
          }
          refreshSummary();
          toast(next === "pending" ? "Idea returned to pending." : `Idea marked as ${TRIAGE_OPTIONS[next].label.toLowerCase()}.`, "success", 2200);
        },
      },
      ...Object.entries(TRIAGE_OPTIONS).map(([value, meta]) => h("option", { value, selected: value === status || null }, meta.label)),
    );
    return h(
      "div",
      { class: "memory-idea-row" },
      h(
        "div",
        { class: "memory-idea-top" },
        h(
          "div",
          { class: "memory-idea-tags" },
          h("span", { class: "idea-id" }, `${idea.idea_id}`),
          badge(actionLabel(idea.action), ACTION_TONES[idea.action] || "neutral", { dot: true }),
          badge(typeLabel(idea.type), "neutral"),
          statusBadge(status, "memory-status-badge"),
          adoption && adoption.status !== "not_analyzed" && adoptionMeta ? badge(`Adoption: ${adoptionMeta.label}`, adoptionMeta.tone, { iconName: adoptionMeta.icon, title: adoption.summary || "" }) : null,
        ),
        select,
      ),
      h("h4", {}, idea.title),
      h("p", { class: "memory-idea-summary" }, truncate(idea.summary, 155)),
      h(
        "div",
        { class: "memory-idea-foot" },
        h("span", { class: "memory-report" }, icon("Youtube", { size: 12 }), truncate(idea.report_title, 52)),
        h("a", { class: "memory-open", href: `#/report/${encodeURIComponent(idea.folder)}/ideas/${encodeURIComponent(idea.idea_id)}` }, "Open details", icon("ArrowUpRight", { size: 13 })),
      ),
    );
  }

  function clusterCard(cluster) {
    const statusCounts = cluster.status_counts || {};
    const decided = (statusCounts.adopted || 0) + (statusCounts.in_review || 0) + (statusCounts.discarded || 0);
    return h(
      "article",
      { class: "card memory-cluster" },
      h(
        "div",
        { class: "memory-cluster-head" },
        h("div", { class: "memory-cluster-badges" }, badge(`${cluster.video_count} videos`, "info", { iconName: "Layers3" }), badge(`${cluster.idea_count} ideas`, "neutral"), decided ? decisionBadge(decided) : null),
        h("span", { class: "memory-score", title: "Maximum similarity between two ideas in the group" }, `affinity ${Number(cluster.max_score || 0).toFixed(2)}`),
      ),
      h("h3", { class: "memory-cluster-title" }, cluster.title),
      h("div", { class: "memory-keywords" }, (cluster.keywords || []).map((keyword) => h("span", { class: "keyword-chip" }, keyword))),
      h("div", { class: "memory-ideas" }, cluster.ideas.map((idea) => ideaRow(idea, cluster))),
    );
  }

  function updateClusters() {
    let rows = allClusters.filter((cluster) => matchesCluster(cluster, filters, adoptionMap));
    if (filters.sort === "ideas") rows = [...rows].sort((a, b) => b.idea_count - a.idea_count);
    else if (filters.sort === "title") rows = [...rows].sort((a, b) => a.title.localeCompare(b.title, "en-US"));
    else rows = [...rows].sort((a, b) => b.video_count - a.video_count || b.idea_count - a.idea_count);
    countHost.textContent = `${rows.length} of ${allClusters.length} shared concepts`;
    if (!rows.length) {
      clustersHost.replaceChildren(emptyState("BrainCircuit", allClusters.length ? "No concepts match" : "No connections between videos yet", allClusters.length ? "Try other words or change the filters." : "When you analyze more videos, the ideas they share will appear here."));
      return;
    }
    clustersHost.replaceChildren(...rows.map(clusterCard));
  }

  const summaryHost = h("div", {});
  function refreshSummary() {
    summaryHost.replaceChildren(statsRow());
  }

  function statsRow() {
    const stats = memory.stats || {};
    const decisions = stats.decisions || {};
    return h(
      "div",
      { class: "stats-grid" },
      statTile({ label: "Shared concepts", value: stats.clusters ?? allClusters.length, hint: `${stats.cross_video_clusters ?? allClusters.length} connect several videos`, iconName: "BrainCircuit", tone: "info" }),
      statTile({ label: "Connected ideas", value: `${stats.connected_ideas ?? 0} / ${stats.total_ideas ?? 0}`, hint: `${stats.unconnected_ideas ?? 0} not connected yet`, iconName: "Layers3", tone: "success" }),
      statTile({ label: "Videos in memory", value: stats.reports ?? 0, hint: "Each report contributes its final ideas", iconName: "Library", tone: "neutral" }),
      statTile({ label: "Saved decisions", value: (decisions.adopted || 0) + (decisions.in_review || 0) + (decisions.discarded || 0), hint: `${decisions.adopted || 0} adopted · ${decisions.in_review || 0} in review · ${decisions.discarded || 0} discarded`, iconName: "ShieldCheck", tone: "accent" }),
    );
  }

  const searchInput = h("input", {
    class: "input search-input",
    type: "search",
    placeholder: "Search concept, keyword, or video…",
    "aria-label": "Search memory",
    oninput: (event) => { filters.q = event.target.value; updateClusters(); },
  });
  const statusSelect = h(
    "app-select",
    { class: "select", "aria-label": "Filter by decision", onchange: (event) => { filters.status = event.target.value; updateClusters(); } },
    [["all", "Any status"], ["with_decision", "With any decision"], ["adopted", "With adopted"], ["in_review", "With ideas in review"], ["discarded", "With discarded"]].map(([value, label]) => h("option", { value }, label)),
  );
  const typeSelect = h(
    "app-select",
    { class: "select", "aria-label": "Filter by type", onchange: (event) => { filters.type = event.target.value; updateClusters(); } },
    [["all", "All types"], ...typeOptions.map((type) => [type, typeLabel(type)])].map(([value, label]) => h("option", { value }, label)),
  );
  const adoptionSelect = h(
    "app-select",
    { class: "select", "aria-label": "Filter by adoption", onchange: (event) => { filters.adoption = event.target.value; updateClusters(); } },
    [
      ["all", "Any adoption"],
      ["analyzed", "With adoption analysis"],
      ["in_analysis", "Under analysis"],
      ["viable", "Viable"],
      ["already_implemented", "Already implemented"],
      ["partially_implemented", "Partially implemented"],
      ["in_progress", "Being implemented"],
      ["implemented", "Implemented or verified"],
      ["not_viable", "Not viable"],
    ].map(([value, label]) => h("option", { value }, label)),
  );
  const sortSelect = h(
    "app-select",
    { class: "select", "aria-label": "Sort memory", onchange: (event) => { filters.sort = event.target.value; updateClusters(); } },
    [["videos", "Most connected videos"], ["ideas", "Most ideas"], ["title", "Title A–Z"]].map(([value, label]) => h("option", { value }, label)),
  );

  const toolbar = h("div", { class: "card ideas-toolbar memory-toolbar" }, h("div", { class: "search-wrap" }, icon("Search", { size: 16 }), searchInput), statusSelect, typeSelect, adoptionSelect, sortSelect, countHost);

  mount(
    root,
    h(
      "div",
      { class: "view-stack" },
      pageHeader({
        eyebrow: "Memory",
        title: "Cross-video memory",
        subtitle: "Concepts that reappear in several videos, with your saved decisions. The index is local, deterministic, and spends no tokens.",
        actions: [button("Refresh", { iconName: "RefreshCw", onClick: () => renderMemory(root, ctx) })],
      }),
      summaryHost,
      sectionCard("Connections between videos", { iconName: "Orbit", subtitle: "Which videos share concepts and how many." }, connectionMatrix(memory)),
      toolbar,
      clustersHost,
    ),
  );
  refreshSummary();
  updateClusters();
}
