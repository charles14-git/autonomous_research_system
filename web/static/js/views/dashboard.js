import { api } from "../api.js?v=18";
import { h, mount } from "../dom.js?v=18";
import { icon } from "../icons.js?v=18";
import { levelLabel, money, truncate, WEIGHT_LABELS } from "../format.js?v=18";
import { button, emptyState, loadingBlock, toast } from "../ui.js?v=18";

function dateLabel(iso) {
  const date = iso ? new Date(iso) : new Date();
  if (Number.isNaN(date.getTime())) return "";
  return date
    .toLocaleDateString("en-GB", { weekday: "short", day: "2-digit", month: "short", year: "numeric" })
    .replace(/,/g, "")
    .toUpperCase();
}

function claimState(report) {
  const claims = report?.claims || {};
  const total = Number(claims.total) || 0;
  const verified = Number(claims.verified) || 0;
  return { total, verified, pending: Math.max(0, total - verified) };
}

function buildStage(stageSlot, overview, reports, stats, ctx) {
  if (!stageSlot) return;
  const input = h("input", {
    class: "stage-url-input",
    type: "url",
    placeholder: "Paste a YouTube URL…",
    "aria-label": "YouTube URL",
    autocomplete: "off",
  });
  const form = h(
    "form",
    {
      class: "stage-url-row",
      onsubmit: (event) => {
        event.preventDefault();
        const url = input.value.trim();
        if (!url) {
          toast("Paste a YouTube URL first.", "warn");
          input.focus();
          return;
        }
        ctx.prefillUrl = url;
        ctx.navigate("analyze");
      },
    },
    input,
    button("Analyze video", { type: "submit", variant: "primary", size: "md", className: "stage-analyze-btn" }),
  );

  const hero = h(
    "section",
    { class: "stage-hero" },
    h("div", { class: "stage-hero-eyebrow" }, h("span", { class: "stage-rule" }), "RESEARCH DESK"),
    h("h1", {}, "Turn videos into research decisions."),
    h("p", { class: "stage-hero-sub" }, "Extract ideas, audit the evidence, decide what matters."),
    form,
  );

  let latest = null;
  const report = reports[0];
  if (report) {
    const audit = report.audit || null;
    const claims = claimState(report);
    const status = claims.total > 0 && claims.pending > 0 ? "Needs review" : audit ? "Audited" : "Not audited";
    latest = h(
      "a",
      { class: "stage-plate", href: `#/report/${encodeURIComponent(report.folder)}` },
      h("div", { class: "stage-plate-top" }, h("span", {}, "CURRENT PLATE"), h("b", { class: status === "Needs review" ? "warn" : "" }, status)),
      h(
        "div",
        { class: "stage-plate-main" },
        h("div", { class: "stage-plate-copy" }, h("b", {}, report.title), h("small", {}, `${report.channel || "YouTube"} · ${report.duration_fmt || "-"} · ${report.idea_count ?? 0} ideas`)),
        h("span", { class: "stage-plate-go" }, icon("ArrowRight", { size: 14 })),
      ),
    );
  }

  mount(stageSlot, h("div", { class: "stage-home" }, hero, latest));
}

function onboarding(reports, ctx) {
  return h(
    "section",
    { class: "plate-onboarding" },
    h("div", { class: "plate-onboarding-icon" }, icon("Sparkles", { size: 22 })),
    h("h2", {}, "Your research library starts here"),
    h("p", {}, "Paste a YouTube URL and the system downloads the transcript, extracts all the ideas, evaluates them separately, and generates a report with optional auditing."),
    h(
      "div",
      { class: "plate-onboarding-steps" },
      [
        ["01", "Transcribe", "Chapters and captions in English or Spanish, with local Whisper fallback."],
        ["02", "Extract", "Atomic ideas on any topic, with timestamps and quotes."],
        ["03", "Evaluate", "Plausibility, viability, and benefit against your profile."],
        ["04", "Audit", "A second extractor and an independent judge review the result."],
      ].map(([num, title, text]) =>
        h("div", { class: "plate-onboarding-step" }, h("span", {}, num), h("b", {}, title), h("small", {}, text)),
      ),
    ),
    button("Analyze my first video", { iconName: "Sparkles", variant: "primary", onClick: () => ctx.navigate("analyze") }),
  );
}

function reportTile(report, index, total) {
  const audit = report.audit || null;
  const claims = claimState(report);
  const status = claims.total > 0 && claims.pending > 0 ? "Needs review" : audit ? "Audited" : "Not audited";
  const summary = report.thesis || report.executive_summary || "Open the report to read its thesis and extracted ideas.";
  return h(
    "a",
    { class: "plate-tile", href: `#/report/${encodeURIComponent(report.folder)}` },
    h("div", { class: "plate-tile-top" }, h("b", { class: status === "Needs review" ? "warn" : "" }, status)),
    h("h3", {}, report.title),
    h("p", {}, truncate(summary, 180)),
    h(
      "div",
      { class: "plate-tile-foot" },
      h("span", {}, h("b", {}, (report.channel || "YouTube").toUpperCase()), ` · ${report.duration_fmt || "-"} · ${report.idea_count ?? 0} ideas · ${money(report.cost_usd)}`),
      h("span", { class: "plate-tile-go" }, icon("ArrowRight", { size: 13 })),
    ),
  );
}

function noteRow({ label, value, tone = "", onClick = null }) {
  const content = [
    h("span", { class: "plate-note-label" }, label),
    h("b", {}, value),
    icon("ArrowRight", { size: 12, className: "plate-note-arrow" }),
  ];
  if (onClick) {
    return h("button", { class: `plate-note${tone ? ` ${tone}` : ""}`, type: "button", onclick: onClick }, ...content);
  }
  return h("div", { class: `plate-note${tone ? ` ${tone}` : ""}` }, ...content);
}

export async function renderDashboard(root, ctx) {
  const stageSlot = document.getElementById("stage-slot");
  if (stageSlot) mount(stageSlot, loadingBlock("Reading your library."));
  mount(root, loadingBlock("Reading your library."));
  let overview;
  try {
    overview = await api.overview();
  } catch (error) {
    if (stageSlot) mount(stageSlot, h("div", { class: "stage-hero stage-hero-error" }, h("h1", {}, "Library offline."), h("p", { class: "stage-hero-sub" }, error.message || "Could not reach the local API.")));
    mount(
      root,
      emptyState(
        "TriangleAlert",
        "Could not load the dashboard",
        error.message,
        button("Retry", { iconName: "RefreshCw", onClick: () => renderDashboard(root, ctx) }),
      ),
    );
    return;
  }

  const reports = overview.reports || [];
  const stats = overview.stats || {};
  const ops = overview.ops || {};
  buildStage(stageSlot, overview, reports, stats, ctx);

  const claimsTotal = Number(ops.claims_total) || reports.reduce((sum, report) => sum + claimState(report).total, 0);
  const claimsVerified = Number(ops.claims_verified) || reports.reduce((sum, report) => sum + claimState(report).verified, 0);
  const claimsPending = Math.max(0, claimsTotal - claimsVerified);
  const auditedCount = stats.audited ?? reports.filter((report) => report.audit).length;
  const reportCount = stats.reports ?? reports.length;
  const latest = reports[0] || null;

  const metrics = [
    { label: "Reports", value: String(reportCount), hint: `${auditedCount} / ${reportCount} audited` },
    { label: "Final ideas", value: String(stats.ideas ?? 0), hint: `${stats.raw_ideas ?? 0} raw extracted` },
    { label: "Analysis cost", value: money(stats.cost_usd), hint: `audits ${money(stats.audit_cost_usd)}` },
    { label: "Strong claims", value: `${claimsVerified}/${claimsTotal}`, hint: claimsPending > 0 ? `${claimsPending} need review` : "all verified", hot: claimsPending > 0 },
  ];

  const sheetTop = h(
    "header",
    { class: "sheet-top" },
    h(
      "div",
      { class: "sheet-tokens" },
      h("span", {}, h("b", {}, "OVERVIEW")),
      h("span", {}, dateLabel(overview.generated_at)),
    ),
    h(
      "div",
      { class: "sheet-actions" },
      button("Library", { iconName: "Library", size: "sm", onClick: () => ctx.navigate("library") }),
      button("New analysis", { iconName: "Plus", size: "sm", variant: "primary", onClick: () => ctx.navigate("analyze") }),
    ),
  );

  const metricsRow = h(
    "section",
    { class: "plate-metrics" },
    metrics.map((metric) =>
      h(
        "div",
        { class: `plate-metric${metric.hot ? " hot" : ""}` },
        h("small", {}, metric.label),
        h("div", { class: "plate-metric-value" }, h("b", {}, metric.value), h("span", {}, metric.hint)),
      ),
    ),
  );

  const inbox = ops.inbox || {};
  const adoptions = ops.adoptions || {};
  const notes = [
    noteRow({
      label: "Claims",
      value: claimsPending > 0 ? `${claimsPending} unverified` : `${claimsVerified}/${claimsTotal} verified`,
      tone: claimsPending > 0 ? "warn" : "",
      onClick: latest ? () => ctx.navigate(`report/${encodeURIComponent(latest.folder)}/verification`) : () => ctx.navigate("audits"),
    }),
    noteRow({
      label: "Queue",
      value: `${inbox.pending ?? 0} pending`,
      onClick: () => ctx.navigate("analyze"),
    }),
    noteRow({
      label: "Audits",
      value: `${auditedCount} of ${reportCount}`,
      onClick: () => ctx.navigate("audits"),
    }),
    noteRow({
      label: "Adoption",
      value: `${adoptions.implemented ?? 0} adopted`,
      onClick: () => ctx.navigate("memory"),
    }),
  ];

  const priorities = (overview.profile?.priorities || []).slice(0, 4);
  const profileRows = priorities.length
    ? priorities.map((priority) =>
        h(
          "div",
          { class: "plate-profile-row" },
          h("span", {}, priority.name),
          h("b", { title: WEIGHT_LABELS[priority.weight] || priority.weight || "" }, WEIGHT_LABELS[priority.weight] || priority.weight || "—"),
        ),
      )
    : [h("div", { class: "plate-profile-row" }, h("span", {}, "No profile weights configured"), h("b", {}, "—"))];

  const sheet = h(
    "div",
    { class: "plate-home" },
    sheetTop,
    metricsRow,
    reports.length ? h("section", { class: "plate-grid" }, reports.slice(0, 4).map((report, index) => reportTile(report, index, reports.length))) : onboarding(reports, ctx),
    h(
      "section",
      { class: "plate-bottom" },
      h(
        "div",
        { class: "plate-notes-col" },
        h("div", { class: "plate-section-head" }, h("h2", {}, "Desk notes"), h("a", { href: "#/audits" }, "Open audit →")),
        h("div", { class: "plate-notes" }, notes),
      ),
      h(
        "div",
        { class: "plate-profile-col" },
        h("div", { class: "plate-section-head" }, h("h2", {}, overview.profile?.name ? `Evaluation profile · ${overview.profile.name}` : "Evaluation profile"), h("a", { href: "#/profile" }, "Edit →")),
        h("div", { class: "plate-profile" }, profileRows),
      ),
    ),
  );

  mount(root, sheet);
}
