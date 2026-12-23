// Progress card for a job (analysis or audit) used by the views.
import { h } from "../dom.js?v=18";
import { icon } from "../icons.js?v=18";
import { fmtDateTime, fmtTime, levelLabel, money, VERDICT_LABELS } from "../format.js?v=18";
import { badge, button } from "../ui.js?v=18";

export function jobStatusMeta(job) {
  if (job.status === "queued") return { label: "Queued", tone: "neutral", icon: "Timer" };
  if (job.status === "running") return { label: "Running", tone: "info", icon: "Loader" };
  if (job.status === "done") return { label: "Completed", tone: "success", icon: "CircleCheck" };
  return { label: "Failed", tone: "danger", icon: "CircleAlert" };
}

export function jobTitle(job) {
  if (job.kind === "audit") return "Quality audit";
  if (job.kind === "verify") return "Claim verification";
  return "Video analysis";
}

export function jobResultHash(job, result) {
  const base = `#/report/${encodeURIComponent(result.folder)}`;
  if (job.kind === "audit") return `${base}/audit`;
  if (job.kind === "verify") return `${base}/verification`;
  return base;
}

export function renderJobCard(job, { compact = false } = {}) {
  if (!job) return null;
  const status = jobStatusMeta(job);
  const progress = job.progress || {};
  const running = job.status === "queued" || job.status === "running";
  const percent = Math.max(0, Math.min(100, Number(progress.percent || 0)));
  const currentIndex = Math.min(Number(progress.current_target || 1), Number(progress.total || 1));
  const events = job.events || [];

  const results = (job.results || []).map((result) => {
    if (result.ok && job.kind === "analyze") {
      return h(
        "div",
        { class: "job-result" },
        h("div", { class: "job-result-main" }, icon("CircleCheck", { size: 16, className: "tone-success" }), h("div", {}, h("strong", {}, result.title || result.folder), h("span", {}, `${result.ideas ?? "—"} ideas · ${money(result.cost_usd)} analysis cost`))),
        button("Open report", { size: "sm", variant: "primary", iconName: "ArrowUpRight", onClick: () => { location.hash = jobResultHash(job, result); } }),
      );
    }
    if (result.ok && job.kind === "audit") {
      return h(
        "div",
        { class: "job-result" },
        h("div", { class: "job-result-main" }, icon("ShieldCheck", { size: 16, className: "tone-info" }), h("div", {}, h("strong", {}, result.title || result.folder), h("span", {}, `Completeness ${levelLabel(result.completeness)} · Fidelity ${levelLabel(result.fidelity)} · ${result.omissions ?? 0} omissions · ${money(result.cost_usd)}`))),
        button("View audit", { size: "sm", variant: "primary", iconName: "ArrowUpRight", onClick: () => { location.hash = jobResultHash(job, result); } }),
      );
    }
    if (result.ok && job.kind === "verify") {
      const verdicts = Object.entries(result.verdicts || {})
        .map(([key, value]) => `${VERDICT_LABELS[key] || key} ${value}`)
        .join(" · ");
      return h(
        "div",
        { class: "job-result" },
        h("div", { class: "job-result-main" }, icon("TextSearch", { size: 16, className: "tone-info" }), h("div", {}, h("strong", {}, result.title || result.folder), h("span", {}, `${result.verified ?? 0} claim(s) verified${verdicts ? ` · ${verdicts}` : ""} · ${money(result.cost_usd)}`))),
        button("View verification", { size: "sm", variant: "primary", iconName: "ArrowUpRight", onClick: () => { location.hash = jobResultHash(job, result); } }),
      );
    }
    return h("div", { class: "job-result is-error" }, icon("CircleAlert", { size: 16 }), h("div", {}, h("strong", {}, "Could not complete"), h("span", {}, result.error || "Unknown error")));
  });

  return h(
    "section",
    { class: `card job-card${compact ? " is-compact" : ""}` },
    h(
      "div",
      { class: "job-head" },
      h("div", { class: "job-title" }, h("span", { class: `job-icon tone-${status.tone}` }, icon(status.icon, { size: 17, className: running ? "spin" : "" })), h("div", {}, h("h3", {}, jobTitle(job)), h("span", { class: "job-meta" }, `Started ${fmtDateTime(job.started_at || job.created_at)} · ${job.targets?.length || 0} target${(job.targets?.length || 0) === 1 ? "" : "s"}`))),
      badge(status.label, status.tone, { dot: true }),
    ),
    h(
      "div",
      { class: "job-progress" },
      h("div", { class: "job-progress-top" }, h("span", {}, progress.message || "Preparing…"), h("span", { class: "num" }, `${Math.round(percent)}%`)),
      h("div", { class: "progress-track" }, h("span", { class: `progress-fill${running ? " is-running" : ""}`, style: { width: `${percent}%` } })),
      h("div", { class: "job-progress-sub" }, h("span", {}, progress.total > 1 ? `Target ${currentIndex} of ${progress.total}` : "One target"), h("span", {}, job.status === "done" && job.finished_at ? `Finished ${fmtDateTime(job.finished_at)}` : "")),
    ),
    results.length ? h("div", { class: "job-results" }, results) : null,
    events.length
      ? h(
          "details",
          { class: "job-events", open: !compact || running ? true : null },
          h("summary", {}, "Activity log"),
          h(
            "div",
            { class: "job-event-list" },
            events.map((event) => h("div", { class: `job-event tone-${event.level || "info"}` }, h("span", { class: "job-event-time num" }, fmtTime(event.at)), h("span", {}, event.message))),
          ),
        )
      : null,
  );
}
