import { api } from "../api.js?v=18";
import { h, mount } from "../dom.js?v=18";
import { icon } from "../icons.js?v=18";
import { fmtDateTime, levelColor, LEVEL_PERCENT, levelLabel, money, truncate } from "../format.js?v=18";
import { badge, button, emptyState, loadingBlock, pageHeader, statTile, toast } from "../ui.js?v=18";
import { progressRing } from "../components/charts.js?v=18";
import { renderJobCard } from "../components/jobCard.js?v=18";

export async function renderAudits(root, ctx) {
  mount(root, loadingBlock("Loading audits…"));
  let reports = [];
  let filter = "all";
  let currentJob = ctx.getCurrentJob ? ctx.getCurrentJob() : null;
  const grid = h("div", { class: "audit-grid" });
  const jobHost = h("div", { class: "job-host" });
  const statsHost = h("div", { class: "stats-host" });
  const filterBar = h("div", { class: "filter-chips" });
  const headerActions = h("div", { class: "head-action-group" });

  function renderJob() {
    jobHost.replaceChildren(currentJob ? renderJobCard(currentJob) : document.createTextNode(""));
  }

  async function load() {
    try {
      ({ reports } = await api.reports());
    } catch (error) {
      mount(root, emptyState("TriangleAlert", "Could not load audits", error.message, button("Retry", { iconName: "RefreshCw", onClick: () => renderAudits(root, ctx) })));
      return;
    }
    renderAll();
  }

  function auditCard(report) {
    const audit = report.audit;
    const actions = [];
    if (audit) {
      actions.push(button("View audit", { iconName: "ArrowUpRight", size: "sm", variant: "primary", onClick: () => { location.hash = `#/report/${encodeURIComponent(report.folder)}/audit`; } }));
      actions.push(button("Re-audit", { iconName: "RefreshCw", size: "sm", onClick: () => trigger([report.folder]) }));
    } else {
      actions.push(button("Audit report", { iconName: "ShieldCheck", size: "sm", variant: "primary", onClick: () => trigger([report.folder]) }));
    }
    return h(
      "article",
      { class: `card audit-card${audit ? " is-audited" : " is-pending"}` },
      h(
        "div",
        { class: "audit-card-head" },
        h("div", { class: "audit-card-badges" }, audit ? badge("Audited", "success", { iconName: "ShieldCheck" }) : badge("Pending", "warn", { dot: true }), badge(report.channel || "—", "neutral")),
        h("span", { class: "report-date" }, fmtDateTime(audit?.generated_at || report.generated_at)),
      ),
      h("h3", { class: "audit-card-title" }, report.title),
      h("p", { class: "audit-card-meta" }, `${report.duration_fmt || "-"} · ${report.idea_count} ideas`),
      audit
        ? h(
            "div",
            { class: "audit-card-body" },
            h(
              "div",
              { class: "audit-rings small" },
              progressRing(LEVEL_PERCENT[audit.completeness] ?? 50, { label: "Compl.", valueText: levelLabel(audit.completeness), color: levelColor(audit.completeness), size: 84, thickness: 8 }),
              progressRing(LEVEL_PERCENT[audit.fidelity] ?? 50, { label: "Fidel.", valueText: levelLabel(audit.fidelity), color: levelColor(audit.fidelity), size: 84, thickness: 8 }),
            ),
            h(
              "div",
              { class: "audit-card-findings" },
              h("div", { class: "finding-counts" }, h("div", {}, h("strong", { class: "num" }, audit.omissions), h("span", {}, "omissions")), h("div", {}, h("strong", { class: "num" }, audit.inventions), h("span", {}, "possible inventions"))),
              audit.verdict ? h("p", { class: "audit-mini-verdict" }, truncate(audit.verdict, 120)) : null,
              h("span", { class: "audit-cost" }, icon("Percent", { size: 13 }), `${money(audit.cost_usd)}`),
            ),
          )
        : h("div", { class: "audit-pending-note" }, icon("Info", { size: 15 }), h("p", {}, "No audit yet. A second extractor and judge will review it against the transcript.")),
      h("div", { class: "audit-card-actions" }, actions),
    );
  }

  function renderAll() {
    const audited = reports.filter((report) => report.audit);
    const pending = reports.filter((report) => !report.audit);
    const shown = filter === "audited" ? audited : filter === "pending" ? pending : reports;
    const totalAudits = audited.length;
    const totalOmissions = reports.reduce((sum, report) => sum + (report.audit?.omissions || 0), 0);
    const totalInventions = reports.reduce((sum, report) => sum + (report.audit?.inventions || 0), 0);
    const auditCost = reports.reduce((sum, report) => sum + (report.audit?.cost_usd || 0), 0);

    const stats = h(
      "div",
      { class: "stats-grid" },
      statTile({ label: "Audited", value: `${totalAudits} / ${reports.length}`, hint: `${pending.length} pending`, iconName: "ShieldCheck", tone: "info" }),
      statTile({ label: "Omissions detected", value: totalOmissions, hint: "In audited reports", iconName: "Search", tone: "warn" }),
      statTile({ label: "Possible inventions", value: totalInventions, hint: "To review against the video", iconName: "TriangleAlert", tone: totalInventions ? "danger" : "success" }),
      statTile({ label: "Audit cost", value: money(auditCost), hint: "Original cost reported by OpenRouter", iconName: "Percent", tone: "warn" }),
    );
    statsHost.replaceChildren(stats);

    filterBar.replaceChildren(
      ...[["all", `All (${reports.length})`], ["audited", `Audited (${audited.length})`], ["pending", `Pending (${pending.length})`]].map(([value, label]) =>
        h("button", { class: `filter-chip${filter === value ? " is-active" : ""}`, type: "button", onclick: () => { filter = value; renderAll(); } }, label),
      ),
      h("span", { class: "filter-spacer" }),
      h("span", { class: "result-count" }, `${shown.length} report${shown.length === 1 ? "" : "s"}`),
    );

    if (!reports.length) {
      grid.replaceChildren(emptyState("ShieldCheck", "No reports to audit", "First analyze a video; then you can launch an independent audit from here.", button("Go to Analysis", { iconName: "Sparkles", variant: "primary", onClick: () => { location.hash = "#/analyze"; } })));
    } else if (!shown.length) {
      grid.replaceChildren(emptyState("ShieldCheck", filter === "pending" ? "Everything is audited" : "No audits yet", filter === "pending" ? "No pending reports remain." : "Select a pending report and click \"Audit\"."));
    } else {
      grid.replaceChildren(...shown.map(auditCard));
    }
    headerActions.replaceChildren(
      button(`Audit pending (${pending.length})`, {
        iconName: "ShieldCheck",
        variant: pending.length ? "primary" : "default",
        disabled: !pending.length,
        onClick: () => trigger(pending.map((report) => report.folder)),
      }),
      button("Refresh", { iconName: "RefreshCw", onClick: () => load() }),
    );
  }

  async function trigger(targets) {
    if (!targets.length) return;
    try {
      const job = await ctx.startAudit(targets);
      currentJob = job;
      renderJob();
      toast(`Audit${targets.length > 1 ? "s" : ""} queued (${targets.length}).`, "success");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  const head = pageHeader({
    eyebrow: "Quality",
    title: "Report audit",
    subtitle: "A second extractor and an independent judge review each report against the full transcript.",
    actions: [headerActions],
  });

  mount(
    root,
    h(
      "div",
      { class: "view-stack" },
      head,
      h("div", { class: "audit-overview" }, jobHost),
      statsHost,
      h("div", { class: "card filter-bar-card" }, filterBar),
      grid,
    ),
  );
  renderJob();
  await load();

  const onJobUpdate = (event) => {
    const job = event.detail;
    if (!job) return;
    currentJob = job;
    renderJob();
  };
  const onJobFinished = (event) => {
    const job = event.detail;
    if (job && job.kind === "audit") load();
  };
  document.addEventListener("job:update", onJobUpdate);
  document.addEventListener("job:finished", onJobFinished);
  return () => {
    document.removeEventListener("job:update", onJobUpdate);
    document.removeEventListener("job:finished", onJobFinished);
  };
}
