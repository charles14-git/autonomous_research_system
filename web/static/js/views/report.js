import { api } from "../api.js?v=18";
import { h, mount } from "../dom.js?v=18";
import { icon } from "../icons.js?v=18";
import {
  ACTION_ORDER,
  ACTION_TONES,
  ADOPTION_STATUS,
  actionLabel,
  fmtDate,
  fmtDateTime,
  fmtNumber,
  getIdeaStatus,
  levelColor,
  levelLabel,
  LEVEL_PERCENT,
  LEVEL_TONES,
  money,
  setIdeaStatus,
  TRIAGE_OPTIONS,
  truncate,
  typeLabel,
  valueLabel,
  valueTone,
  VERDICT_LABELS,
  VERDICT_TONES,
  WEIGHT_LABELS,
  weightTone,
  youtubeAt,
} from "../format.js?v=18";
import {
  badge,
  button,
  confirmDialog,
  copyToClipboard,
  emptyState,
  iconButton,
  levelBadge,
  levelMeter,
  loadingBlock,
  openDrawer,
  paragraphs,
  sectionCard,
  statTile,
  toast,
} from "../ui.js?v=18";
import { progressRing } from "../components/charts.js?v=18";

const TABS = [
  ["summary", "Summary", "FileCode"],
  ["ideas", "Ideas", "Sparkles"],
  ["coverage", "Coverage", "Layers3"],
  ["visual", "Visual", "Eye"],
  ["audit", "Audit", "ShieldCheck"],
  ["verification", "Verification", "TextSearch"],
  ["transcript", "Transcript", "TextSearch"],
  ["appendix", "Appendix", "Table"],
];

const STANCE_LABELS = { supports: "Supports", contradicts: "Contradicts", context: "Context" };
const STANCE_TONES = { supports: "success", contradicts: "danger", context: "neutral" };

function normalizeClaim(value) {
  return String(value || "").trim().toLowerCase().replace(/\s+/g, " ");
}

const HORIZONS = [
  ["short", "Short term", "0–4 weeks"],
  ["medium", "Medium term", "1–3 months"],
  ["long", "Long term", "3+ months"],
];
const BENEFIT_WEIGHT = { high: 3, medium: 2, low: 1, uncertain: 0 };
const EFFORT_WEIGHT = { low: 3, medium: 2, high: 1, uncertain: 0 };
const VALUE_WEIGHT = { high: 3, medium: 2, low: 1 };

function tabHref(folder, tab, ideaId = null) {
  const base = `#/report/${encodeURIComponent(folder)}/${tab}`;
  return ideaId ? `${base}/${encodeURIComponent(ideaId)}` : base;
}

function safeUrl(url) {
  // Only http(s) links are opened in a new tab.
  return /^https?:\/\//i.test(String(url || "")) ? url : "#";
}

function triageBadge(folder, ideaId) {
  const status = getIdeaStatus(folder, ideaId);
  if (status === "pending") return null;
  const meta = TRIAGE_OPTIONS[status] || TRIAGE_OPTIONS.pending;
  return badge(meta.label, meta.tone, { iconName: meta.icon });
}

// Drawer
function detailSection(title, ...children) {
  return h(
    "section",
    { class: "detail-section" },
    h("h3", {}, title),
    ...children.filter((child) => child != null),
  );
}

function bulletList(items, emptyText = "Not specified.") {
  if (!items || !items.length) return h("p", { class: "detail-empty" }, emptyText);
  return h("ul", { class: "detail-list" }, items.map((item) => h("li", {}, item)));
}

function triageBar(folder, ideaId, onChange) {
  const bar = h("div", { class: "triage-bar" });
  function render() {
    const current = getIdeaStatus(folder, ideaId);
    bar.replaceChildren(
      ...Object.entries(TRIAGE_OPTIONS).map(([value, meta]) =>
        h(
          "button",
          {
            class: `triage-btn tone-${meta.tone}${current === value ? " is-active" : ""}`,
            type: "button",
            onclick: () => {
              setIdeaStatus(folder, ideaId, value);
              render();
              onChange?.();
            },
          },
          icon(meta.icon, { size: 13 }),
          meta.label,
        ),
      ),
    );
  }
  render();
  return bar;
}

function quoteList(quotes, videoUrl) {
  if (!quotes || !quotes.length) return h("p", { class: "detail-empty" }, "No verbatim quotes.");
  return h(
    "div",
    { class: "quote-list" },
    quotes.map((quote) => {
      const check = quote.check || "";
      const checkLabel = { exact: "verified", approximate: "approximate", not_found: "not found" }[check];
      const checkTone = { exact: "success", approximate: "warn", not_found: "danger" }[check] || "neutral";
      return h(
        "blockquote",
        { class: "quote-card" },
        h(
          "div",
          { class: "quote-top" },
          h(
            "a",
            {
              class: "quote-time",
              href: youtubeAt(safeUrl(videoUrl), quote.time),
              target: "_blank",
              rel: "noopener",
              title: "Open this minute on YouTube",
            },
            icon("CirclePlay", { size: 13 }),
            quote.time || "—",
          ),
          checkLabel ? badge(`Quote ${checkLabel}`, checkTone) : null,
        ),
        h("p", {}, `“${quote.quote}”`),
      );
    }),
  );
}

function adoptionSection(idea, report, adoption) {
  if (!adoption) {
    return detailSection(
      "Adoption in the project",
      h("p", { class: "detail-empty" }, "No adoption analysis yet. Analyze this idea against the current repository and record the verdict to see it here."),
    );
  }
  const meta = ADOPTION_STATUS[adoption.status] || ADOPTION_STATUS.not_analyzed;
  const briefHost = h("div", {});
  if (adoption.has_brief) {
    briefHost.append(h("p", { class: "detail-empty" }, "Loading adoption brief…"));
    api.adoption(report.folder, idea.id)
      .then(({ adoption: detail }) => {
        if (!detail?.brief_markdown) {
          briefHost.replaceChildren();
          return;
        }
        briefHost.replaceChildren(
          h("details", { class: "brief-details" }, h("summary", {}, "View full adoption brief"), h("pre", { class: "brief-pre" }, detail.brief_markdown)),
        );
      })
      .catch(() => briefHost.replaceChildren());
  }
  return detailSection(
    "Adoption in the project",
    h(
      "div",
      { class: "adoption-block" },
      h(
        "div",
        { class: "adoption-head" },
        badge(meta.label, meta.tone, { iconName: meta.icon }),
        adoption.updated_at ? h("span", { class: "adoption-date" }, `Updated ${fmtDateTime(adoption.updated_at)}`) : null,
      ),
      adoption.summary ? h("p", { class: "adoption-summary" }, adoption.summary) : null,
      adoption.decision ? h("p", { class: "rationale" }, h("strong", {}, "Decision: "), adoption.decision) : null,
      adoption.repo_areas?.length ? h("div", { class: "sub-block" }, h("h4", {}, "Repository areas"), h("div", { class: "chapter-chips" }, adoption.repo_areas.map((area) => badge(area, "neutral")))) : null,
      adoption.files?.length ? h("div", { class: "sub-block" }, h("h4", {}, "Files"), bulletList(adoption.files)) : null,
      adoption.tests?.length ? h("div", { class: "sub-block" }, h("h4", {}, "Tests"), bulletList(adoption.tests)) : null,
      adoption.commits?.length ? h("div", { class: "sub-block" }, h("h4", {}, "Commits"), bulletList(adoption.commits)) : null,
      adoption.next_step ? h("p", { class: "rationale" }, h("strong", {}, "Next step: "), adoption.next_step) : null,
      briefHost,
    ),
  );
}

function openIdeaDrawer(idea, report, { onStatusChange = null, memory = null, adoptions = null } = {}) {
  const videoUrl = report.video.url;
  const evidence = idea.evidence || {};
  const benefit = idea.benefit || {};
  const related = memory?.relations?.[`${report.folder}::${idea.id}`] || [];
  const adoption = adoptions?.[`${report.folder}::${idea.id}`] || null;
  const visualEvidence = evidence.visual_evidence || [];
  const content = h(
    "div",
    { class: "drawer-stack" },
    h(
      "div",
      { class: "drawer-badges" },
      badge(`${idea.id} · ${typeLabel(idea.type)}`, "neutral"),
      badge(actionLabel(idea.recommended_action), ACTION_TONES[idea.recommended_action] || "neutral", { dot: true }),
      triageBadge(report.folder, idea.id),
    ),
    h("p", { class: "drawer-summary" }, idea.summary || ""),
    detailSection("Mechanism", h("p", {}, idea.mechanism || "Not specified.")),
    idea.relevance ? detailSection("Relevance to your profile", h("p", {}, idea.relevance)) : null,
    detailSection(
      "Evaluation",
      h(
        "div",
        { class: "score-grid" },
        h("div", { class: "score-item" }, h("span", { class: "score-label" }, "Plausibility"), levelMeter(idea.plausibility)),
        h("div", { class: "score-item" }, h("span", { class: "score-label" }, "Evidence"), levelBadge(evidence.level || "insufficient")),
        h("div", { class: "score-item" }, h("span", { class: "score-label" }, "Viability"), levelBadge(idea.viability)),
        h("div", { class: "score-item" }, h("span", { class: "score-label" }, "Effort"), levelBadge(idea.effort)),
        h("div", { class: "score-item" }, h("span", { class: "score-label" }, "Confidence"), levelBadge(idea.confidence)),
      ),
      idea.plausibility?.rationale ? h("p", { class: "rationale" }, idea.plausibility.rationale) : null,
      idea.viability?.rationale ? h("p", { class: "rationale" }, idea.viability.rationale) : null,
    ),
    detailSection(
      "Benefit by horizon",
      h(
        "div",
        { class: "benefit-rows" },
        HORIZONS.map(([key, label, span]) =>
          h(
            "div",
            { class: "benefit-row" },
            h("div", { class: "benefit-head" }, h("strong", {}, label), h("span", {}, span), levelMeter(benefit[key])),
            benefit[key]?.rationale ? h("p", { class: "rationale" }, benefit[key].rationale) : null,
          ),
        ),
      ),
    ),
    adoptionSection(idea, report, adoption),
    detailSection(
      "Cross-video memory",
      related.length
        ? h(
            "div",
            { class: "memory-related-list" },
            related.map((item) =>
              h(
                "a",
                { class: "memory-related-item", href: `#/report/${encodeURIComponent(item.folder)}/ideas/${encodeURIComponent(item.idea_id)}` },
                badge(item.idea_id, "info"),
                h("div", { class: "memory-related-text" }, h("strong", {}, item.title), h("span", {}, truncate(item.report_title, 64))),
                badge(actionLabel(item.action), ACTION_TONES[item.action] || "neutral", { dot: true }),
              ),
            ),
          )
        : h("p", { class: "detail-empty" }, "No connections with other videos yet. When a related idea appears in another report, it will be shown here."),
    ),
    detailSection(
      "Evidence in the video",
      evidence.rationale ? h("p", { class: "rationale" }, evidence.rationale) : null,
      quoteList(evidence.quotes, videoUrl),
      evidence.video_claims?.length
        ? h("div", { class: "sub-block" }, h("h4", {}, "Claims in the video"), bulletList(evidence.video_claims))
        : null,
      evidence.verification_needed?.length
        ? h("div", { class: "sub-block" }, h("h4", {}, "To verify outside the video"), bulletList(evidence.verification_needed))
        : null,
    ),
    visualEvidence.length
      ? detailSection(
          "Visual evidence",
          h(
            "div",
            { class: "drawer-visual-list" },
            visualEvidence.map((item) =>
              h(
                "div",
                { class: "drawer-visual-item" },
                item.frame
                  ? h("a", { class: "drawer-visual-thumb", href: youtubeAt(safeUrl(videoUrl), item.time), target: "_blank", rel: "noopener" }, h("img", { src: api.frameUrl(report.folder, item.frame), alt: `Frame at ${item.time}`, loading: "lazy" }))
                  : null,
                h(
                  "div",
                  { class: "drawer-visual-text" },
                  h("div", { class: "drawer-visual-head" }, badge(`[${item.time || "—"}]`, "info", { iconName: "Eye" }), item.frame ? h("code", {}, item.frame) : null),
                  h("p", {}, item.observation),
                ),
              ),
            ),
          ),
        )
      : null,
    detailSection(
      "Dependencies and risks",
      h("div", { class: "sub-block" }, h("h4", {}, "Dependencies"), bulletList(idea.dependencies)),
      h("div", { class: "sub-block" }, h("h4", {}, "Risks and limits"), bulletList(idea.risks)),
      h("div", { class: "sub-block" }, h("h4", {}, "Missing information"), bulletList(idea.missing_info)),
    ),
    idea.next_step
      ? h("div", { class: "next-step-box" }, icon("ArrowUpRight", { size: 17 }), h("div", {}, h("span", { class: "next-step-label" }, "Next step"), h("p", {}, idea.next_step)))
      : null,
  );

  return openDrawer({
    title: idea.title,
    subtitle: `${idea.id} · ${typeLabel(idea.type)} · ${levelLabel(idea.plausibility?.level, "—")} plausibility`,
    content,
    actions: [triageBar(report.folder, idea.id, onStatusChange)],
    width: 620,
  });
}

// Summary
function ideaMiniCard(idea, report, onStatusChange, memory = null, adoptions = null) {
  return h(
    "button",
    {
      class: "featured-idea idea-open-btn",
      type: "button",
      "data-idea-id": idea.id,
      onclick: () => openIdeaDrawer(idea, report, { onStatusChange, memory, adoptions }),
    },
    h(
      "div",
      { class: "featured-top" },
      badge(`${idea.id} · ${actionLabel(idea.recommended_action)}`, ACTION_TONES[idea.recommended_action] || "neutral", { dot: true }),
      h("span", { class: "featured-type" }, typeLabel(idea.type)),
    ),
    h("h3", {}, idea.title),
    h("p", {}, truncate(idea.summary, 150)),
    h(
      "div",
      { class: "featured-foot" },
      h("span", { class: "mini-triage" }, triageBadge(report.folder, idea.id)),
      h("span", { class: "featured-go" }, "View details ", icon("ArrowUpRight", { size: 14 })),
    ),
  );
}

function overviewTab(state) {
  const { report, audit } = state;
  const ideas = report.evaluation.ideas || [];
  const byId = Object.fromEntries(ideas.map((idea) => [idea.id, idea]));
  const topIds = report.evaluation.top_idea_ids?.length ? report.evaluation.top_idea_ids : ideas.slice(0, 4).map((idea) => idea.id);
  const topIdeas = topIds.map((id) => byId[id]).filter(Boolean);
  const refreshAfterTriage = () => {
    if (state.activeTab !== "summary") return;
    for (const card of content.querySelectorAll("[data-idea-id]")) {
      const host = card.querySelector(".mini-triage");
      if (host) host.replaceChildren(triageBadge(report.folder, card.dataset.ideaId) || "");
    }
  };
  const main = h(
    "div",
    { class: "report-col-main" },
    sectionCard(
      "Executive summary",
      { iconName: "FileCode", subtitle: "The video's main takeaway, oriented toward deciding what to do." },
      paragraphs(report.evaluation.executive_summary, "executive-summary"),
      report.evaluation.video_thesis
        ? h("div", { class: "thesis-box" }, icon("Quote", { size: 18 }), h("div", {}, h("span", { class: "thesis-label" }, "Central thesis"), h("p", {}, report.evaluation.video_thesis)))
        : null,
    ),
    topIdeas.length
      ? sectionCard(
          "Highlighted ideas",
          { iconName: "Sparkles", subtitle: "The ideas the report considers most relevant to your profile." },
          h("div", { class: "featured-grid" }, topIdeas.map((idea) => ideaMiniCard(idea, report, refreshAfterTriage, state.memory, state.adoptions))),
        )
      : null,
  );

  const side = h(
    "div",
    { class: "report-col-side" },
    sectionCard(
      "Fit with your profile",
      { iconName: "Target", subtitle: report.profile?.name ? `${report.profile.name} · v${report.profile?.version || "-"}` : "" },
      h(
        "div",
        { class: "value-block" },
        h("span", { class: "value-caption" }, "Rating for your profile"),
        badge(valueLabel(report.evaluation.value_for_profile), valueTone(report.evaluation.value_for_profile), { dot: true }),
      ),
      h(
        "div",
        { class: "profile-snapshot" },
        (report.profile?.snapshot?.priorities || []).slice(0, 4).map((priority) =>
          h("div", { class: "snapshot-row" }, h("span", {}, priority.name), badge(WEIGHT_LABELS[priority.weight] || "—", weightTone(priority.weight))),
        ),
      ),
      button("Edit profile", { iconName: "Pencil", size: "sm", onClick: () => { location.hash = "#/profile"; } }),
    ),
    audit
      ? sectionCard(
          "Audit",
          { iconName: "ShieldCheck", actions: [button("View audit", { size: "sm", onClick: () => state.setTab("audit") })] },
          h(
            "div",
            { class: "audit-mini" },
            badge(`Completeness ${levelLabel(audit.judgment.completeness)}`, LEVEL_TONES[audit.judgment.completeness] || "neutral"),
            badge(`Fidelity ${levelLabel(audit.judgment.fidelity)}`, LEVEL_TONES[audit.judgment.fidelity] || "neutral"),
          ),
          h(
            "p",
            { class: "audit-mini-line" },
            `${audit.judgment.omissions?.length || 0} omissions · ${audit.judgment.possible_inventions?.length || 0} possible inventions`,
          ),
          h("p", { class: "audit-mini-verdict" }, truncate(audit.judgment.verdict, 155)),
        )
      : sectionCard(
          "Audit",
          { iconName: "ShieldCheck" },
          h("p", { class: "muted" }, "This report does not have an independent audit yet."),
          button("Audit now", { iconName: "ShieldCheck", variant: "primary", size: "sm", onClick: () => state.triggerAudit() }),
        ),
    report.warnings?.length || report.evaluation.main_limitations?.length
      ? sectionCard(
          "Warnings and limits",
          { iconName: "TriangleAlert" },
          h("div", { class: "warning-list" }, (report.warnings || []).map((warning) => h("div", { class: "warning-row" }, icon("TriangleAlert", { size: 14 }), h("span", {}, warning)))),
          report.evaluation.main_limitations?.length
            ? h("div", { class: "sub-block" }, h("h4", {}, "Limitations noted by the evaluation"), bulletList(report.evaluation.main_limitations))
            : null,
        )
      : null,
  );

  const claims = report.evaluation.claims_to_verify || [];
  const content = h(
    "div",
    { class: "tab-stack" },
    h("div", { class: "report-columns" }, main, side),
    claims.length
      ? sectionCard(
          "Claims to verify",
          {
            iconName: "CircleAlert",
            subtitle: "Look them up in academic sources with OpenAlex and get a conservative verdict. You can also review them all in the Verification tab.",
            actions: [button("Open verification", { iconName: "TextSearch", size: "sm", onClick: () => state.setTab("verification") })],
          },
          h(
            "div",
            { class: "claims-grid" },
            claims.map((claim, index) => {
              const record = state.getVerification(claim.claim);
              return h(
                "article",
                { class: "claim-card" },
                h("div", { class: "claim-num" }, String(index + 1).padStart(2, "0")),
                h(
                  "div",
                  { class: "claim-content" },
                  h("h4", {}, claim.claim),
                  claim.why ? h("p", {}, claim.why) : null,
                  h(
                    "div",
                    { class: "claim-ideas" },
                    (claim.idea_ids || []).map((id) => badge(id, "neutral")),
                    record ? badge(VERDICT_LABELS[record.verdict] || "Insufficient", VERDICT_TONES[record.verdict] || "neutral", { dot: true }) : null,
                  ),
                  h(
                    "div",
                    { class: "claim-actions" },
                    record
                      ? button("View result", { size: "sm", iconName: "ArrowUpRight", onClick: () => state.setTab("verification") })
                      : button("Verify", { size: "sm", iconName: "TextSearch", onClick: () => { state.triggerVerify([{ claim: claim.claim, why: claim.why, idea_ids: claim.idea_ids }]).catch(() => {}); } }),
                  ),
                ),
              );
            }),
          ),
        )
      : null,
  );
  return content;
}

// Ideas
function matchesIdea(idea, filters, folder) {
  const q = filters.q.trim().toLowerCase();
  if (q) {
    const haystack = [idea.id, idea.title, idea.summary, idea.mechanism, idea.relevance, ...(idea.evidence?.video_claims || [])]
      .join(" ")
      .toLowerCase();
    if (!haystack.includes(q)) return false;
  }
  if (filters.action !== "all" && idea.recommended_action !== filters.action) return false;
  if (filters.type !== "all" && idea.type !== filters.type) return false;
  if (filters.status !== "all" && getIdeaStatus(folder, idea.id) !== filters.status) return false;
  return true;
}

function ideaSortScore(idea, mode) {
  if (mode === "benefit") {
    const b = idea.benefit || {};
    return (BENEFIT_WEIGHT[b.short?.level] || 0) + (BENEFIT_WEIGHT[b.medium?.level] || 0) + (BENEFIT_WEIGHT[b.long?.level] || 0);
  }
  if (mode === "plausibility") return VALUE_WEIGHT[idea.plausibility?.level] || 0;
  if (mode === "effort") return EFFORT_WEIGHT[idea.effort?.level] || 0;
  if (mode === "title") return idea.title || "";
  return 0;
}

function ideaCard(idea, state, onStatusChange) {
  const report = state.report;
  const evidence = idea.evidence || {};
  const benefit = idea.benefit || {};
  const status = getIdeaStatus(report.folder, idea.id);
  const related = state.memory?.relations?.[`${report.folder}::${idea.id}`] || [];
  const relatedVideos = new Set(related.map((item) => item.folder)).size;
  const open = () => openIdeaDrawer(idea, report, { onStatusChange, memory: state.memory, adoptions: state.adoptions });
  return h(
    "article",
    {
      class: `idea-card card${status !== "pending" ? ` status-${status}` : ""}`,
      tabindex: "0",
      role: "button",
      onclick: open,
      onkeydown: (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          open();
        }
      },
    },
    h(
      "div",
      { class: "idea-head" },
      h("span", { class: "idea-id" }, idea.id),
      h("div", { class: "idea-badges" }, badge(typeLabel(idea.type), "neutral"), badge(actionLabel(idea.recommended_action), ACTION_TONES[idea.recommended_action] || "neutral", { dot: true }), triageBadge(report.folder, idea.id)),
    ),
    h("h3", { class: "idea-title" }, idea.title),
    h("p", { class: "idea-summary" }, truncate(idea.summary, 195)),
    h(
      "div",
      { class: "idea-signals" },
      h("span", { class: "signal" }, h("span", { class: "signal-label" }, "Plausibility"), levelMeter(idea.plausibility, { showLabel: false })),
      h("span", { class: "signal" }, h("span", { class: "signal-label" }, "Viability"), levelBadge(idea.viability)),
      h("span", { class: "signal" }, h("span", { class: "signal-label" }, "Effort"), levelBadge(idea.effort)),
    ),
    h(
      "div",
      { class: "idea-benefits" },
      HORIZONS.map(([key, label]) =>
        h("div", { class: "benefit-mini" }, h("span", { class: "benefit-mini-label" }, label.replace(" term", "")), levelMeter(benefit[key]?.level || "uncertain", { showLabel: false })),
      ),
    ),
    h(
      "div",
      { class: "idea-foot" },
      h(
        "span",
        { class: "idea-foot-left" },
        h("span", { class: "idea-evidence" }, icon("Quote", { size: 13 }), `${evidence.quotes?.length || 0} quote${(evidence.quotes?.length || 0) === 1 ? "" : "s"} · ${levelLabel(evidence.level, "—")}`),
        related.length ? h("span", { class: "idea-memory-link", title: "Appears related in other videos" }, icon("BrainCircuit", { size: 13 }), `${relatedVideos} video${relatedVideos === 1 ? "" : "s"}`) : null,
      ),
      h("span", { class: "idea-open" }, "Open details", icon("ArrowUpRight", { size: 14 })),
    ),
  );
}

function ideasTab(state) {
  const { report } = state;
  const filters = state.ideaFilters;
  const ideas = report.evaluation.ideas || [];
  const typeOptions = [...new Set(ideas.map((idea) => idea.type))];
  const grid = h("div", { class: "ideas-grid" });
  const count = h("span", { class: "result-count" });

  function update() {
    let rows = ideas.filter((idea) => matchesIdea(idea, filters, report.folder));
    if (filters.sort === "title") rows.sort((a, b) => String(ideaSortScore(a, "title")).localeCompare(String(ideaSortScore(b, "title")), "en-US"));
    else if (filters.sort !== "order") rows = [...rows].sort((a, b) => ideaSortScore(b, filters.sort) - ideaSortScore(a, filters.sort));
    count.textContent = `${rows.length} of ${ideas.length} ideas`;
    if (!rows.length) {
      grid.replaceChildren(emptyState("Search", "No ideas match", "Try other words or change the filters."));
      return;
    }
    grid.replaceChildren(...rows.map((idea) => ideaCard(idea, state, refresh)));
  }

  function refresh() {
    update();
  }

  const search = h("input", {
    class: "input search-input",
    type: "search",
    value: filters.q,
    placeholder: "Search by title, mechanism, or summary…",
    "aria-label": "Search ideas",
    oninput: (event) => {
      filters.q = event.target.value;
      update();
    },
  });
  const select = (label, key, options) =>
    h(
      "app-select",
      {
        class: "select",
        "aria-label": label,
        onchange: (event) => {
          filters[key] = event.target.value;
          update();
        },
      },
      options.map(([value, text]) => h("option", { value, selected: filters[key] === value || null }, text)),
    );

  const toolbar = h(
    "div",
    { class: "ideas-toolbar card" },
    h("div", { class: "search-wrap" }, icon("Search", { size: 16 }), search),
    select("Action", "action", [["all", "All actions"], ...ACTION_ORDER.map((key) => [key, actionLabel(key)])]),
    select("Type", "type", [["all", "All types"], ...typeOptions.map((type) => [type, typeLabel(type)])]),
    select("Status", "status", [["all", "All statuses"], ...Object.entries(TRIAGE_OPTIONS).map(([key, meta]) => [key, meta.label])]),
    select("Sort", "sort", [["order", "Report order"], ["benefit", "Best benefit"], ["plausibility", "Highest plausibility"], ["effort", "Lowest effort"], ["title", "Title A–Z"]]),
    count,
  );

  const node = h("div", { class: "tab-stack" }, toolbar, grid);
  update();
  return node;
}

// Coverage
function coverageTab(state) {
  const { report } = state;
  const coverage = report.coverage || {};
  const segments = coverage.segments || [];
  const segmentMeta = Object.fromEntries((report.segments || []).map((segment) => [segment.id, segment]));
  const totalSeconds = Math.max(1, ...segments.map((segment) => Number(segment.end) || 0));
  const maxRaw = Math.max(1, ...segments.map((segment) => (segment.raw_ids || []).length));
  const timeline = h(
    "div",
    { class: "coverage-timeline", role: "img", "aria-label": "Video coverage timeline" },
    segments.map((segment) => {
      const count = (segment.raw_ids || []).length;
      const width = ((Number(segment.end) - Number(segment.start)) / totalSeconds) * 100;
      const density = count === 0 ? 0 : count / maxRaw;
      const meta = segmentMeta[segment.id] || {};
      return h("div", {
        class: `timeline-seg${density > 0.6 ? " is-dense" : density > 0.25 ? " is-medium" : count > 0 ? " is-light" : " is-empty"}`,
        style: { width: `${Math.max(1, width)}%` },
        title: `${segment.id} · ${segment.start_fmt}–${segment.end_fmt} · ${meta.title || ""} · ${count} raw ideas`,
      }, h("span", {}, segment.id));
    }),
  );
  const segmentCards = segments.map((segment) => {
    const meta = segmentMeta[segment.id] || {};
    return h(
      "article",
      { class: "coverage-card" },
      h(
        "div",
        { class: "coverage-head" },
        h("span", { class: "idea-id" }, segment.id),
        h("span", { class: "coverage-time" }, `${segment.start_fmt}–${segment.end_fmt}`),
        h("span", { class: "coverage-raw" }, `${(segment.raw_ids || []).length} raw · ${(segment.final_idea_ids || []).length} final`),
      ),
      h("h4", {}, meta.title || segment.title || segment.id),
      (segment.chapters || []).length
        ? h("div", { class: "chapter-chips" }, segment.chapters.map((chapter) => badge(chapter.title, "neutral", { title: `${chapter.start_fmt}–${chapter.end_fmt}` })))
        : null,
      segment.extraction_note ? h("p", { class: "coverage-note" }, segment.extraction_note) : (segment.raw_ids || []).length === 0 ? h("p", { class: "coverage-note muted" }, "No substantive ideas in this segment.") : null,
      (segment.final_idea_ids || []).length
        ? h("div", { class: "coverage-ideas" }, segment.final_idea_ids.map((id) => badge(id, "info")))
        : null,
    );
  });
  const unassigned = coverage.unassigned || [];
  const mapped = coverage.mapped_raw || 0;
  const totalRaw = coverage.total_raw || 0;
  const pct = totalRaw ? Math.round((mapped / totalRaw) * 100) : 100;
  const checks = { exact: 0, approximate: 0, not_found: 0 };
  for (const idea of report.evaluation.ideas || []) for (const quote of idea.evidence?.quotes || []) if (quote.check in checks) checks[quote.check] += 1;

  return h(
    "div",
    { class: "tab-stack" },
    sectionCard(
      "Coverage map",
      { iconName: "Layers3", subtitle: "Each segment of the video was analyzed separately; the line shows where ideas were concentrated." },
      timeline,
      h("div", { class: "timeline-legend" }, h("span", {}, h("i", { class: "legend-swatch is-dense" }), "Most ideas"), h("span", {}, h("i", { class: "legend-swatch is-medium" }), "Medium density"), h("span", {}, h("i", { class: "legend-swatch is-light" }), "Few ideas"), h("span", {}, h("i", { class: "legend-swatch is-empty" }), "No substantive ideas")),
      h("div", { class: "coverage-list" }, segmentCards),
    ),
    h(
      "div",
      { class: "report-columns" },
      sectionCard(
        "Traceability",
        { iconName: "Route", subtitle: "No raw idea is lost without a trace." },
        h(
          "div",
          { class: "mini-stats" },
          h("div", {}, h("strong", { class: "num" }, totalRaw), h("span", {}, "raw")),
          h("div", {}, h("strong", { class: "num" }, coverage.total_final ?? (report.evaluation.ideas || []).length), h("span", {}, "final")),
          h("div", {}, h("strong", { class: "num" }, mapped), h("span", {}, "assigned")),
          h("div", {}, h("strong", { class: "num" }, unassigned.length), h("span", {}, "unassigned")),
        ),
        h("div", { class: "progress-track" }, h("span", { class: "progress-fill", style: { width: `${pct}%` } })),
        h("p", { class: "progress-caption" }, `${pct}% of raw ideas were assigned or justified.`),
        unassigned.length
          ? h("div", { class: "unassigned-list" }, unassigned.map((item) => h("div", { class: "unassigned-row" }, badge(item.raw_id, "warn"), h("span", {}, item.title), h("small", {}, item.reason))))
          : h("div", { class: "success-note" }, icon("CircleCheck", { size: 15 }), "All raw ideas were assigned."),
      ),
      sectionCard(
        "Quote verification",
        { iconName: "Quote", subtitle: "Automatic check against the clean transcript." },
        h(
          "div",
          { class: "quote-check-grid" },
          h("div", { class: "quote-check tone-success" }, h("strong", { class: "num" }, checks.exact), h("span", {}, "exact")),
          h("div", { class: "quote-check tone-warn" }, h("strong", { class: "num" }, checks.approximate), h("span", {}, "approximate")),
          h("div", { class: "quote-check tone-danger" }, h("strong", { class: "num" }, checks.not_found), h("span", {}, "not found")),
        ),
        h("p", { class: "muted" }, "Approximate or not-found quotes are flagged on each idea card so you can review them by hand."),
      ),
    ),
  );
}

// Audit
function findingEmpty(iconName, text) {
  return h("div", { class: "success-note" }, icon(iconName, { size: 15 }), text);
}

function auditTab(state) {
  const { report, audit } = state;
  if (!audit) {
    return h(
      "div",
      { class: "tab-stack" },
      sectionCard(
        "Quality audit",
        { iconName: "ShieldCheck", subtitle: "An independent second extractor and a judge review the report against the transcript." },
        emptyState(
          "ShieldCheck",
          "This report does not have an audit yet",
          "The audit looks for substantive omissions, inventions, and wrong attributions. It does not pay again for the original extraction.",
          button("Audit now", { iconName: "ShieldCheck", variant: "primary", onClick: () => state.triggerAudit() }),
        ),
      ),
    );
  }
  const judgment = audit.judgment || {};
  const omissions = judgment.omissions || [];
  const inventions = judgment.possible_inventions || [];
  const otherIssues = judgment.other_issues || [];
  const models = audit.models || {};
  const usage = audit.usage || {};
  const ideaById = Object.fromEntries((report.evaluation.ideas || []).map((idea) => [idea.id, idea]));
  const goToIdea = (ideaId) => {
    if (!ideaById[ideaId]) return;
    state.initialIdeaId = ideaId;
    state.setTab("ideas");
  };

  return h(
    "div",
    { class: "tab-stack" },
    h(
      "section",
      { class: "card audit-hero" },
      h(
        "div",
        { class: "audit-rings" },
        progressRing(LEVEL_PERCENT[judgment.completeness] ?? 50, { label: "Completeness", valueText: levelLabel(judgment.completeness), color: levelColor(judgment.completeness, "#a33a2b"), size: 142 }),
        progressRing(LEVEL_PERCENT[judgment.fidelity] ?? 50, { label: "Fidelity", valueText: levelLabel(judgment.fidelity), color: levelColor(judgment.fidelity, "#a33a2b"), size: 142 }),
      ),
      h(
        "div",
        { class: "audit-hero-text" },
        h("div", { class: "eyebrow" }, "Audit verdict"),
        h("h2", {}, `${omissions.length} omissions · ${inventions.length} possible inventions · ${otherIssues.length} other issues`),
        paragraphs(judgment.verdict, "audit-verdict"),
        judgment.recommendation ? h("div", { class: "recommendation-box" }, icon("ArrowUpRight", { size: 16 }), h("div", {}, h("span", { class: "thesis-label" }, "Recommendation"), h("p", {}, judgment.recommendation))) : null,
        h(
          "div",
          { class: "audit-meta" },
          h("span", {}, icon("BrainCircuit", { size: 14 }), `${models.extract || "—"} + ${models.judge || "—"}`),
          h("span", {}, icon("Timer", { size: 14 }), fmtDateTime(audit.generated_at)),
          h("span", {}, icon("Percent", { size: 14 }), `${money(usage.total_cost_usd)} analysis`),
          button("Re-audit", { iconName: "RefreshCw", size: "sm", onClick: () => state.triggerAudit() }),
        ),
      ),
    ),
    sectionCard(
      `Omissions detected (${omissions.length})`,
      { iconName: "Search", subtitle: "Substantive ideas the current report does not cover; each one shows the closest idea and why it is not covered." },
      omissions.length
        ? h(
            "div",
            { class: "finding-list" },
            omissions.map((item) =>
              h(
                "article",
                { class: "finding-card" },
                h(
                  "div",
                  { class: "finding-head" },
                  badge(`Importance ${levelLabel(item.importance)}`, LEVEL_TONES[item.importance] || "neutral", { dot: true }),
                  (item.timestamps || []).map((ts) => h("a", { class: "quote-time", href: youtubeAt(safeUrl(report.video.url), ts), target: "_blank", rel: "noopener" }, icon("CirclePlay", { size: 13 }), ts)),
                  item.closest_current_idea_id ? badge(`Closest: ${item.closest_current_idea_id}`, "neutral") : null,
                ),
                h("h4", {}, item.title),
                h("p", { class: "finding-summary" }, item.summary),
                item.why_it_matters ? h("p", { class: "rationale" }, h("strong", {}, "Why it matters: "), item.why_it_matters) : null,
                item.why_not_covered ? h("p", { class: "rationale" }, h("strong", {}, "Why it is not covered: "), item.why_not_covered) : null,
                item.evidence_quote ? h("blockquote", { class: "quote-card" }, h("p", {}, `“${item.evidence_quote}”`)) : null,
              ),
            ),
          )
        : findingEmpty("CircleCheck", "No substantive omissions were detected."),
    ),
    sectionCard(
      `Possible inventions or wrong attributions (${inventions.length})`,
      { iconName: "TriangleAlert", subtitle: "Ideas in the report whose core would not be supported by the transcript." },
      inventions.length
        ? h(
            "div",
            { class: "finding-list" },
            inventions.map((item) =>
              h(
                "article",
                { class: "finding-card" },
                h("div", { class: "finding-head" }, badge(item.idea_id, "neutral"), badge(`Severity ${levelLabel(item.severity)}`, LEVEL_TONES[item.severity] || "neutral", { dot: true }), ideaById[item.idea_id] ? button(`View details ${item.idea_id}`, { size: "sm", iconName: "ArrowUpRight", onClick: () => goToIdea(item.idea_id) }) : null),
                h("p", { class: "finding-summary" }, item.reason),
                item.transcript_quote ? h("blockquote", { class: "quote-card" }, h("p", {}, `“${item.transcript_quote}”`)) : null,
              ),
            ),
          )
        : findingEmpty("CircleCheck", "No relevant inventions or wrong attributions were detected."),
    ),
    otherIssues.length
      ? sectionCard(
          `Other issues (${otherIssues.length})`,
          { iconName: "Info" },
          h(
            "div",
            { class: "finding-list" },
            otherIssues.map((item) =>
              h(
                "article",
                { class: "finding-card" },
                h("div", { class: "finding-head" }, badge(item.idea_id, "neutral"), badge(`Severity ${levelLabel(item.severity)}`, LEVEL_TONES[item.severity] || "neutral", { dot: true }), ideaById[item.idea_id] ? button(`View details ${item.idea_id}`, { size: "sm", iconName: "ArrowUpRight", onClick: () => goToIdea(item.idea_id) }) : null),
                h("p", { class: "finding-summary" }, item.issue),
              ),
            ),
          ),
        )
      : null,
    sectionCard(
      "Audit methodology",
      { iconName: "BrainCircuit" },
      h(
        "div",
        { class: "meta-grid" },
        h("div", {}, h("span", {}, "Independent extractor"), h("code", {}, models.extract || "—")),
        h("div", {}, h("span", {}, "Audit judge"), h("code", {}, models.judge || "—")),
        h("div", {}, h("span", {}, "Independent ideas"), h("strong", { class: "num" }, audit.counts?.audit_raw_ideas ?? "—")),
        h("div", {}, h("span", {}, "Audit cost"), h("strong", { class: "num" }, money(usage.total_cost_usd))),
      ),
      h("p", { class: "muted" }, "The audit is a model-assisted judgment. Omissions and objections should be reviewed against the video before correcting the report."),
    ),
  );
}

// Visual evidence
const VISUAL_KIND_LABELS = {
  slide: "Slide",
  code: "Code",
  chart: "Chart",
  table: "Table",
  demo: "Demo",
  face: "Face / talking head",
  other: "Other",
};

function visualKindTone(kind) {
  if (kind === "code") return "info";
  if (kind === "chart" || kind === "table") return "accent";
  if (kind === "slide" || kind === "demo") return "success";
  return "neutral";
}

function visualTab(state) {
  const report = state.report;
  const visual = report.visual || { enabled: false, available: false, frames: [], warnings: [] };
  const frames = visual.frames || [];
  if (!visual.enabled) {
    return h(
      "div",
      { class: "tab-stack" },
      sectionCard(
        "Visual evidence",
        { iconName: "Eye", subtitle: "Visual analysis was disabled for this video." },
        emptyState("Eye", "This report was generated without visual analysis", "Enable it in Analysis when launching the video to extract slides, code, and charts."),
      ),
    );
  }
  if (!frames.length) {
    return h(
      "div",
      { class: "tab-stack" },
      sectionCard(
        "Visual evidence",
        { iconName: "Eye", subtitle: "No analyzed frames in this report." },
        emptyState("Eye", "Could not obtain visual evidence", (visual.warnings || [])[0] || "The report was generated from the transcript alone."),
      ),
    );
  }
  const useful = frames.filter((frame) => frame.kind !== "face" && (frame.visible_text || frame.description || frame.key_points?.length)).length;
  return h(
    "div",
    { class: "tab-stack" },
    sectionCard(
      "Visual evidence",
      {
        iconName: "Eye",
        subtitle: `${frames.length} frames analyzed with ${visual.model || "vision model"} · ${useful} with useful visual content.`,
      },
      h(
        "div",
        { class: "visual-summary-strip" },
        badge(`${frames.length} frames`, "info", { iconName: "Eye" }),
        badge(`${useful} with useful information`, "success"),
        badge("Local + vision hybrid", "neutral"),
        ...(visual.warnings || []).map((warning) => h("p", { class: "visual-warning" }, warning)),
      ),
      h(
        "div",
        { class: "visual-gallery" },
        frames.map((frame) => {
          const kindLabel = VISUAL_KIND_LABELS[frame.kind] || frame.kind || "Other";
          return h(
            "article",
            { class: `card visual-card${frame.error ? " is-error" : ""}` },
            h(
              "a",
              { class: "visual-image-link", href: youtubeAt(safeUrl(report.video.url), frame.time_fmt), target: "_blank", rel: "noopener", title: "Open this minute on YouTube" },
              h("img", { src: api.frameUrl(report.folder, frame.file), alt: `Frame at ${frame.time_fmt}`, loading: "lazy" }),
              h("span", { class: "visual-time" }, icon("CirclePlay", { size: 13 }), frame.time_fmt),
            ),
            h(
              "div",
              { class: "visual-body" },
              h("div", { class: "visual-head" }, badge(kindLabel, visualKindTone(frame.kind)), frame.chapter ? h("span", { class: "visual-chapter" }, truncate(frame.chapter, 45)) : null),
              frame.error
                ? h("p", { class: "visual-error" }, `Could not analyze: ${frame.error}`)
                : [
                    frame.title ? h("h4", {}, frame.title) : null,
                    frame.visible_text ? h("pre", { class: "visual-text" }, frame.visible_text) : null,
                    frame.description ? h("p", { class: "visual-description" }, frame.description) : null,
                    frame.key_points?.length ? h("ul", { class: "visual-points" }, frame.key_points.map((point) => h("li", {}, point))) : null,
                    frame.uncertain?.length ? h("div", { class: "visual-uncertain" }, icon("TriangleAlert", { size: 13 }), h("span", {}, frame.uncertain.join(" · "))) : null,
                  ],
            ),
          );
        }),
      ),
    ),
  );
}

// Verification
function sourceMeta(source) {
  const parts = [];
  if (source.year) parts.push(String(source.year));
  if (source.authors?.length) parts.push(source.authors.slice(0, 3).join(", ") + (source.authors.length > 3 ? " et al." : ""));
  if (source.venue) parts.push(source.venue);
  if (source.cited_by != null) parts.push(`${source.cited_by} citations`);
  return parts.join(" · ");
}

function verificationCard(entry, state) {
  const { claim, why, idea_ids: ideaIds = [], record, custom = false } = entry;
  const sources = record?.sources || [];
  const actions = record
    ? button("Re-verify", { iconName: "RefreshCw", size: "sm", onClick: () => state.triggerVerify([{ claim, why, idea_ids: ideaIds }]).catch(() => {}) })
    : button("Verify", { iconName: "TextSearch", size: "sm", variant: "primary", onClick: () => state.triggerVerify([{ claim, why, idea_ids: ideaIds }]).catch(() => {}) });

  const body = record
    ? [
        record.error
          ? h("div", { class: "warning-row" }, icon("TriangleAlert", { size: 14 }), h("span", {}, `Could not complete verification: ${record.error}`))
          : null,
        record.summary ? h("p", { class: "verify-summary" }, record.summary) : null,
        record.suggested_report_note
          ? h("div", { class: "recommendation-box verify-note" }, icon("Pencil", { size: 16 }), h("div", {}, h("span", { class: "thesis-label" }, "How to qualify the claim in the report"), h("p", {}, record.suggested_report_note)))
          : null,
        record.evidence?.length
          ? h(
              "div",
              { class: "verify-evidence" },
              h("h4", {}, "Reading of the sources"),
              record.evidence.map((item) => {
                const source = sources[item.source_index - 1];
                return h(
                  "div",
                  { class: "verify-evidence-row" },
                  badge(STANCE_LABELS[item.stance] || "Context", STANCE_TONES[item.stance] || "neutral", { dot: true }),
                  h("div", {}, h("p", {}, item.note), source ? h("span", { class: "verify-source-ref" }, `Source ${item.source_index}: ${truncate(source.title, 95)}`) : null),
                );
              }),
            )
          : null,
        sources.length
          ? h(
              "div",
              { class: "verify-sources" },
              h("h4", {}, `Sources consulted (${sources.length})`),
              sources.map((source, index) =>
                h(
                  "div",
                  { class: "verify-source-card" },
                  h("div", { class: "verify-source-num" }, String(index + 1)),
                  h(
                    "div",
                    { class: "verify-source-main" },
                    h("a", { class: "verify-source-title", href: safeUrl(source.url), target: "_blank", rel: "noopener" }, source.title, icon("ExternalLink", { size: 13 })),
                    h("span", { class: "verify-source-meta" }, sourceMeta(source) || "No metadata"),
                    source.abstract ? h("details", { class: "verify-abstract" }, h("summary", {}, "View source abstract"), h("p", {}, source.abstract)) : null,
                  ),
                ),
              ),
            )
          : record.error
            ? null
            : h("p", { class: "detail-empty" }, "No sources were retrieved for this claim."),
        record.caveats?.length
          ? h("div", { class: "sub-block" }, h("h4", {}, "Nuances"), bulletList(record.caveats))
          : null,
        h(
          "div",
          { class: "verify-card-foot" },
          record.query ? h("span", {}, h("span", { class: "verify-foot-label" }, "Query"), h("code", {}, record.query)) : null,
          record.checked_at ? h("span", {}, icon("Timer", { size: 13 }), fmtDateTime(record.checked_at)) : null,
        ),
      ]
    : [h("p", { class: "verify-pending-text" }, "This claim has not been checked against external sources yet. Verification searches for papers in OpenAlex and asks a conservative judge to evaluate the evidence.")];

  return h(
    "article",
    { class: `card verify-card${record ? " is-verified" : " is-pending"}` },
    h(
      "div",
      { class: "verify-card-head" },
      h(
        "div",
        { class: "verify-card-badges" },
        record ? badge(VERDICT_LABELS[record.verdict] || "Insufficient", VERDICT_TONES[record.verdict] || "neutral", { dot: true }) : badge("Not verified", "neutral", { dot: true }),
        record ? badge(`Confidence ${levelLabel(record.confidence)}`, LEVEL_TONES[record.confidence] || "neutral") : null,
        custom ? badge("Added claim", "accent") : null,
        ...(ideaIds || []).map((id) => badge(id, "neutral")),
      ),
      actions,
    ),
    h("h3", { class: "verify-claim" }, claim),
    why ? h("p", { class: "verify-why" }, why) : null,
    ...body,
  );
}

function verificationTab(state) {
  const { report } = state;
  const reportClaims = report.evaluation.claims_to_verify || [];
  const records = state.verification?.claims || {};
  const entries = reportClaims.map((claim) => ({
    claim: claim.claim,
    why: claim.why || "",
    idea_ids: claim.idea_ids || [],
    record: state.getVerification(claim.claim),
    custom: false,
  }));
  // Verified claims that were not in the report (added by hand).
  const known = new Set(reportClaims.map((claim) => normalizeClaim(claim.claim)));
  for (const record of Object.values(records)) {
    if (!record || known.has(normalizeClaim(record.claim))) continue;
    entries.push({ claim: record.claim, why: record.why || "", idea_ids: record.idea_ids || [], record, custom: true });
  }
  const pendingClaims = entries.filter((entry) => !entry.record).map(({ claim, why, idea_ids }) => ({ claim, why, idea_ids }));
  const counts = { supported: 0, partial: 0, contradicted: 0, insufficient: 0 };
  for (const entry of entries) if (entry.record) counts[entry.record.verdict] = (counts[entry.record.verdict] || 0) + 1;
  const verified = entries.filter((entry) => entry.record).length;
  const verification = state.verification || {};

  const triggerAll = () => {
    const payload = pendingClaims.length
      ? pendingClaims
      : entries.filter((entry) => !entry.custom).map(({ claim, why, idea_ids }) => ({ claim, why, idea_ids }));
    if (!payload.length) {
      toast("There are no claims to verify.", "warn");
      return;
    }
    state.triggerVerify(payload).catch(() => {});
  };

  const primaryAction = pendingClaims.length
    ? button(`Verify pending (${pendingClaims.length})`, { iconName: "TextSearch", variant: "primary", onClick: triggerAll })
    : button(`Re-verify all (${entries.filter((entry) => !entry.custom).length})`, { iconName: "RefreshCw", onClick: triggerAll });

  const customClaim = h("textarea", { class: "textarea", rows: "2", placeholder: "Write a strong claim you want to check against papers…" });
  const customIds = h("input", { class: "input", type: "text", placeholder: "I01, I03 (optional)", autocomplete: "off" });
  const customForm = h(
    "form",
    {
      class: "custom-claim-form",
      onsubmit: (event) => {
        event.preventDefault();
        const claim = customClaim.value.trim();
        if (claim.length < 8) {
          toast("Write a slightly more complete claim.", "warn");
          return;
        }
        const normalizeIdeaId = (value) => {
          const upper = value.trim().toUpperCase();
          const match = upper.match(/^I?(\d+)$/);
          return match ? `I${match[1].padStart(2, "0")}` : upper;
        };
        const ideaIds = customIds.value.split(/[,\s]+/).map(normalizeIdeaId).filter(Boolean);
        const validIds = ideaIds.filter((id) => (report.evaluation.ideas || []).some((idea) => idea.id === id));
        state.triggerVerify([{ claim, why: "", idea_ids: validIds }]).then(() => {
          customClaim.value = "";
          customIds.value = "";
        }).catch(() => {});
      },
    },
    h("div", { class: "form-head" }, h("h3", {}, "Verify another claim"), h("p", {}, "You can add your own claim, for example one you want to check before adopting an idea.")),
    customClaim,
    h("div", { class: "custom-claim-row" }, customIds, button("Verify claim", { iconName: "TextSearch", variant: "primary", type: "submit" })),
  );

  return h(
    "div",
    { class: "tab-stack" },
    h(
      "section",
      { class: "card verification-hero" },
      h(
        "div",
        { class: "verification-hero-text" },
        h("div", { class: "eyebrow" }, "External evidence"),
        h("h2", {}, `${verified} of ${entries.length} claims verified`),
        h("p", { class: "page-sub" }, "Each claim is turned into an English academic query, up to four papers are searched on OpenAlex, and a conservative judge compares their abstracts with the claim. If the sources cannot evaluate it, the verdict is \"insufficient\"."),
        h("div", { class: "verify-stats" },
          badge(`Supported ${counts.supported}`, "success", { dot: true }),
          badge(`Partial ${counts.partial}`, "warn", { dot: true }),
          badge(`Contradicted ${counts.contradicted}`, "danger", { dot: true }),
          badge(`Insufficient ${counts.insufficient}`, "neutral", { dot: true }),
        ),
        h("div", { class: "verification-meta" },
          h("span", {}, icon("BrainCircuit", { size: 14 }), `${verification.query_model || "—"} → ${verification.judge_model || "—"}`),
          h("span", {}, icon("Orbit", { size: 14 }), "Source: OpenAlex"),
          verification.updated_at ? h("span", {}, icon("Timer", { size: 14 }), `Updated ${fmtDateTime(verification.updated_at)}`) : null,
        ),
      ),
      h("div", { class: "verification-hero-actions" }, primaryAction),
    ),
    entries.length
      ? h("div", { class: "verify-list" }, entries.map((entry) => verificationCard(entry, state)))
      : emptyState("TextSearch", "This report does not include claims to verify", "You can add your own claim below and check it against sources."),
    sectionCard("Custom claim", { iconName: "Pencil", subtitle: "Useful for checking claims that were not in the report or that you want to review before adopting an idea." }, customForm),
  );
}

// Transcript
function transcriptTab(state, rerenderTab) {
  const host = h("div", { class: "tab-stack" });
  const build = (text) => {
    const allLines = String(text || "")
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter(Boolean)
      .map((line) => {
        const match = line.match(/^\[([^\]]+)\]\s*(.*)$/);
        return match ? { time: match[1], text: match[2] } : { time: "", text: line };
      });
    const list = h("div", { class: "transcript-list" });
    const count = h("span", { class: "result-count" });
    const renderLines = (q = "") => {
      const needle = q.trim().toLowerCase();
      const rows = needle ? allLines.filter((line) => line.text.toLowerCase().includes(needle)) : allLines;
      count.textContent = `${rows.length} of ${allLines.length} lines`;
      const fragment = document.createDocumentFragment();
      for (const line of rows) {
        const ts = line.time ? h(
          "a",
          { class: "ts-link", href: youtubeAt(safeUrl(state.report.video.url), line.time), target: "_blank", rel: "noopener", title: "Open this minute on YouTube" },
          line.time,
        ) : null;
        fragment.append(h("div", { class: "transcript-row" }, ts, h("p", {}, line.text)));
      }
      list.replaceChildren(fragment);
      if (!rows.length) list.append(emptyState("Search", "No matches in the transcript", "Try another word or phrase."));
    };
    const search = h("input", {
      class: "input search-input",
      type: "search",
      placeholder: "Search the transcript…",
      "aria-label": "Search the transcript",
      oninput: (event) => renderLines(event.target.value),
    });
    host.replaceChildren(
      h("div", { class: "ideas-toolbar card transcript-toolbar" }, h("div", { class: "search-wrap" }, icon("Search", { size: 16 }), search), count),
      h("section", { class: "card transcript-card" }, h("div", { class: "transcript-head" }, icon("TextSearch", { size: 16 }), h("span", {}, "Click any timestamp to open that minute on YouTube.")), list),
    );
    renderLines("");
  };
  if (state.transcriptText != null) {
    build(state.transcriptText);
    return host;
  }
  host.append(loadingBlock("Loading transcript…"));
  api.transcript(state.folder)
    .then(({ text }) => {
      state.transcriptText = text || "";
      if (state.activeTab === "transcript") build(state.transcriptText);
      else if (rerenderTab) rerenderTab();
    })
    .catch((error) => {
      host.replaceChildren(emptyState("TriangleAlert", "Could not load the transcript", error.message));
    });
  return host;
}

// Appendix
function annexTab(state) {
  const { report, audit } = state;
  const usage = report.usage || {};
  const profile = report.profile?.snapshot || {};
  const models = report.models || {};
  const config = report.config || {};
  const download = (kind, label, iconName) =>
    h("a", { class: "btn btn-default btn-sm", href: api.downloadUrl(report.folder, kind), download: "" }, icon(iconName, { size: 14 }), h("span", {}, label));
  const warnings = documentWarnings(report);

  return h(
    "div",
    { class: "tab-stack" },
    sectionCard(
      "Downloads and files",
      { iconName: "FolderOpen", subtitle: "All report artifacts are available to download." },
      h(
        "div",
        { class: "download-row" },
        download("report.md", "Markdown report", "Download"),
        download("report.json", "JSON bundle", "Download"),
        download("transcript.txt", "Transcript", "Download"),
        download("raw_ideas.json", "Raw ideas", "Download"),
        audit ? download("audit.md", "Markdown audit", "Download") : null,
        audit ? download("audit.json", "JSON audit", "Download") : null,
        report.verification?.updated_at || state.verification?.updated_at ? download("verification.md", "Markdown verification", "Download") : null,
        report.verification?.updated_at || state.verification?.updated_at ? download("verification.json", "JSON verification", "Download") : null,
      ),
      h("div", { class: "folder-line" }, h("span", {}, "Folder"), h("code", {}, report.folder), button("Copy", { iconName: "Copy", size: "sm", onClick: () => copyToClipboard(report.folder, "Folder copied.") })),
    ),
    sectionCard(
      "How it was generated",
      { iconName: "BrainCircuit" },
      h(
        "div",
        { class: "meta-grid" },
        h("div", {}, h("span", {}, "Extraction"), h("code", {}, models.extract || "—")),
        h("div", {}, h("span", {}, "Evaluation and synthesis"), h("code", {}, models.evaluate || "—")),
        h("div", {}, h("span", {}, "Transcript"), h("strong", {}, `${fmtNumber(report.transcript?.lines)} lines · ${fmtNumber(report.transcript?.words)} words`)),
        h("div", {}, h("span", {}, "Captions"), h("strong", {}, `${report.video.caption_language || "—"} (${report.video.caption_kind || "—"})`)),
        h("div", {}, h("span", {}, "Segments"), h("strong", { class: "num" }, report.transcript?.extraction_segments ?? "—")),
        h("div", {}, h("span", {}, "Segment limits"), h("strong", {}, `${config.segment_max_words || "—"} words / ${config.segment_max_seconds || "—"} s`)),
        h(
          "div",
          {},
          h("span", {}, "Visual analysis"),
          report.visual?.enabled
            ? h("strong", {}, `${report.visual.analyzed_count ?? 0} frames · ${report.visual.model || "—"}`)
            : h("strong", {}, "Disabled for this analysis"),
        ),
      ),
      h(
        "p",
        { class: "muted" },
        report.visual?.enabled
          ? "The analysis combines the transcript (captions or local Whisper) with frames extracted locally and described by a low-cost vision model."
          : "The analysis uses only the transcript and chapters; visual analysis was disabled.",
      ),
    ),
    sectionCard(
      "Profile used",
      {
        iconName: "Target",
        subtitle: [report.profile?.name, `Version ${report.profile?.version || "-"}`, profile.owner && profile.owner !== report.profile?.name ? profile.owner : ""].filter(Boolean).join(" ? "),
      },
      h("div", { class: "priority-list compact" }, (profile.priorities || []).map((priority) => h("div", { class: "priority-row" }, h("div", { class: "priority-top" }, h("span", { class: "priority-name" }, priority.name), badge(WEIGHT_LABELS[priority.weight] || "—", weightTone(priority.weight))), priority.description ? h("p", { class: "priority-desc" }, priority.description) : null))),
    ),
    warnings ? sectionCard("Limitations", { iconName: "TriangleAlert" }, warnings) : null,
    sectionCard(
      "Usage and cost",
      { iconName: "Percent", subtitle: "Tokens and cost reported by OpenRouter. Cached calls are not charged again." },
      h(
        "div",
        { class: "table-scroll" },
        h(
          "table",
          { class: "data-table" },
          h("thead", {}, h("tr", {}, ["Task", "Model", "Cache", "Input", "Output", "Cost"].map((col) => h("th", {}, col)))),
          h(
            "tbody",
            {},
            (usage.records || []).map((record) => {
              const cost = record.cached
                ? `cached${typeof record.original_cost_usd === "number" ? ` · ${money(record.original_cost_usd)}` : ""}`
                : typeof record.cost_usd === "number" ? money(record.cost_usd) : "not reported";
              return h(
                "tr",
                {},
                h("td", {}, record.task || "—"),
                h("td", {}, h("code", {}, record.model || "—")),
                h("td", {}, record.cached ? badge("cached", "info") : badge("billable", "neutral")),
                h("td", { class: "num" }, record.prompt_tokens != null ? fmtNumber(record.prompt_tokens) : "—"),
                h("td", { class: "num" }, record.completion_tokens != null ? fmtNumber(record.completion_tokens) : "—"),
                h("td", { class: "num" }, cost),
              );
            }),
          ),
        ),
      ),
      h(
        "div",
        { class: "usage-total" },
        h("span", {}, `Analysis cost: ${money(usage.total_cost_usd)}`),
        h("span", {}, `Cost of this run: ${money(usage.execution_cost_usd)}`),
        h("span", {}, `${usage.billable_calls ?? 0} billable calls · ${usage.cached_calls ?? 0} from cache`),
      ),
    ),
  );
}

function documentWarnings(report) {
  const warnings = [...(report.warnings || []), ...(report.evaluation?.main_limitations || [])];
  if (!warnings.length) return null;
  return h("div", { class: "warning-list" }, warnings.map((warning) => h("div", { class: "warning-row" }, icon("TriangleAlert", { size: 14 }), h("span", {}, warning))));
}

// Main view
export async function renderReport(root, ctx, params = {}) {
  const folder = params.folder;
  if (!folder) {
    location.hash = "#/library";
    return null;
  }
  mount(root, loadingBlock("Opening report…"));
  let data;
  let memoryData = { relations: {}, clusters: [] };
  let adoptionData = { adoptions: {} };
  try {
    [data, memoryData, adoptionData] = await Promise.all([
      api.report(folder),
      api.memory().catch(() => ({ relations: {}, clusters: [] })),
      api.adoptions().catch(() => ({ adoptions: {} })),
    ]);
  } catch (error) {
    mount(root, emptyState("TriangleAlert", "Could not open the report", error.message, button("Back to library", { iconName: "Library", onClick: () => { location.hash = "#/library"; } })));
    return null;
  }
  if (!root.isConnected) return null;
  const report = data.report;
  report.folder = folder;
  const rawAudit = data.audit;
  const audit =
    rawAudit && typeof rawAudit === "object" && rawAudit.judgment && typeof rawAudit.judgment === "object"
      ? rawAudit
      : null;
  const verification = data.verification || { claims: {} };
  const state = {
    folder,
    report,
    audit,
    memory: memoryData,
    adoptions: adoptionData.adoptions || {},
    verification,
    activeTab: TABS.some(([id]) => id === params.tab) ? params.tab : "summary",
    initialIdeaId: params.ideaId || null,
    transcriptText: data.has_transcript ? null : "",
    ideaFilters: { q: "", action: "all", type: "all", status: "all", sort: "order" },
  };
  const verificationByClaim = new Map();
  for (const record of Object.values(state.verification?.claims || {})) {
    if (record && record.claim) verificationByClaim.set(normalizeClaim(record.claim), record);
  }
  state.getVerification = (claimText) => verificationByClaim.get(normalizeClaim(claimText)) || null;

  const tabBar = h("div", { class: "subnav", role: "tablist" });
  const tabContent = h("div", { class: "tab-content" });
  const headerHost = h("div", { class: "report-header-host" });

  async function buildTab(tab) {
    if (tab === "summary") return overviewTab(state);
    if (tab === "ideas") return ideasTab(state);
    if (tab === "coverage") return coverageTab(state);
    if (tab === "visual") return visualTab(state);
    if (tab === "audit") return auditTab(state);
    if (tab === "verification") return verificationTab(state);
    if (tab === "transcript") return transcriptTab(state, () => { if (state.activeTab === "transcript") refreshTab(); });
    return annexTab(state);
  }

  async function refreshTab() {
    const node = await buildTab(state.activeTab);
    if (!root.isConnected) return;
    tabContent.replaceChildren(node);
    if (state.activeTab === "ideas" && state.initialIdeaId) {
      const idea = (state.report.evaluation.ideas || []).find((item) => item.id === state.initialIdeaId);
      state.initialIdeaId = null;
      if (idea) openIdeaDrawer(idea, state.report, { onStatusChange: () => { if (state.activeTab === "ideas") refreshTab(); }, memory: state.memory, adoptions: state.adoptions });
    }
  }

  async function setTab(tab, { updateHash = true } = {}) {
    if (!TABS.some(([id]) => id === tab)) tab = "summary";
    state.activeTab = tab;
    for (const btn of tabBar.querySelectorAll(".subnav-btn")) btn.classList.toggle("is-active", btn.dataset.tab === tab);
    if (updateHash) history.replaceState(null, "", tabHref(folder, tab));
    await refreshTab();
  }

  state.setTab = setTab;
  state.triggerVerify = async (claims = null) => {
    try {
      const payload = claims ? { claims } : {};
      const job = await ctx.startVerify(folder, payload);
      toast("Verification started. You can keep browsing while it finishes.", "info");
      return job;
    } catch (error) {
      toast(error.message, "error");
      throw error;
    }
  };

  function buildTabs() {
    const reportClaims = report.evaluation.claims_to_verify || [];
    const verifiedCount = reportClaims.filter((claim) => state.getVerification(claim.claim)).length;
    tabBar.replaceChildren(
      ...TABS.map(([id, label, iconName]) => {
        const isAudit = id === "audit";
        const isVerify = id === "verification";
        const count = id === "ideas" ? (report.evaluation.ideas?.length ?? 0) : isVerify && reportClaims.length ? `${verifiedCount}/${reportClaims.length}` : null;
        const btn = h(
          "button",
          {
            class: `subnav-btn${state.activeTab === id ? " is-active" : ""}`,
            type: "button",
            role: "tab",
            "data-tab": id,
            onclick: () => setTab(id),
          },
          icon(iconName, { size: 14 }),
          h("span", {}, label),
          count != null ? h("span", { class: "subnav-count" }, String(count)) : null,
          isAudit ? (audit ? h("span", { class: "subnav-dot is-on" }) : h("span", { class: "subnav-dot" })) : null,
        );
        return btn;
      }),
    );
  }

  async function openAuditAction() {
    try {
      const job = await ctx.startAudit([folder]);
      if (job) toast("Audit started. You can keep browsing while it finishes.", "info");
    } catch (error) {
      toast(error.message, "error");
    }
  }
  state.triggerAudit = openAuditAction;

  function buildHeader() {
    const auditChip = audit
      ? badge(`Audited · ${levelLabel(audit.judgment.completeness)} completeness`, "info", { iconName: "ShieldCheck" })
      : badge("Not audited", "neutral", { dot: true });
    const verified = (report.evaluation.ideas || []).reduce((sum, idea) => {
      return sum + (idea.evidence?.quotes || []).filter((quote) => quote.check === "exact" || quote.check === "approximate").length;
    }, 0);
    const allQuotes = (report.evaluation.ideas || []).reduce((sum, idea) => sum + (idea.evidence?.quotes || []).length, 0);
    const hero = h(
      "section",
      { class: "card report-hero" },
      h(
        "div",
        { class: "report-crumbs" },
        h("a", { href: "#/library", class: "crumb-link" }, icon("ChevronLeft", { size: 14 }), "Library"),
        h("span", { class: "crumb-sep" }, "/"),
        h("span", {}, truncate(report.video.channel || "Video", 40)),
      ),
      h(
        "div",
        { class: "report-hero-top" },
        h(
          "div",
          { class: "report-hero-text" },
          h("div", { class: "report-hero-badges" }, badge(`Value ${valueLabel(report.evaluation.value_for_profile).toLowerCase()}`, valueTone(report.evaluation.value_for_profile), { dot: true }), auditChip),
          h("h1", {}, report.video.title),
          h(
            "div",
            { class: "report-meta" },
            h("span", {}, icon("Youtube", { size: 14 }), report.video.channel || "unknown"),
            h("span", {}, icon("Timer", { size: 14 }), report.video.duration_fmt || "—"),
            h("span", {}, icon("CalendarDays", { size: 14 }), fmtDate(report.generated_at)),
            h("span", {}, icon("Layers3", { size: 14 }), `${report.transcript?.extraction_segments ?? "—"} segments`),
          ),
        ),
        h(
          "div",
          { class: "report-actions" },
          h("a", { class: "btn btn-default btn-md", href: safeUrl(report.video.url), target: "_blank", rel: "noopener" }, icon("Youtube", { size: 15 }), h("span", {}, "YouTube")),
          h("a", { class: "btn btn-default btn-md", href: api.downloadUrl(folder, "report.md"), download: "" }, icon("Download", { size: 15 }), h("span", {}, "Markdown")),
          h("a", { class: "btn btn-default btn-md", href: api.downloadUrl(folder, "report.json"), download: "" }, icon("Download", { size: 15 }), h("span", {}, "JSON")),
          button(audit ? "Re-audit" : "Audit", { iconName: "ShieldCheck", variant: audit ? "default" : "primary", onClick: openAuditAction }),
          iconButton("Trash2", { label: "Delete report", variant: "danger", onClick: deleteReport }),
        ),
      ),
      report.evaluation.video_thesis
        ? h("div", { class: "thesis-box report-thesis" }, icon("Quote", { size: 18 }), h("div", {}, h("span", { class: "thesis-label" }, "Central thesis of the video"), h("p", {}, report.evaluation.video_thesis)))
        : null,
      h(
        "div",
        { class: "report-stats" },
        statTile({ label: "Final ideas", value: report.evaluation.ideas?.length ?? 0, hint: `${report.coverage?.total_raw ?? 0} raw extracted`, iconName: "Sparkles", tone: "success" }),
        statTile({ label: "Verified quotes", value: `${verified} / ${allQuotes}`, hint: "exact or approximate", iconName: "Quote", tone: "info" }),
        statTile({ label: "Analysis cost", value: money(report.usage?.total_cost_usd), hint: `${report.usage?.billable_calls ?? 0} billable calls`, iconName: "Percent", tone: "warn" }),
        statTile({ label: "Audit", value: audit ? `${levelLabel(audit.judgment.completeness)} / ${levelLabel(audit.judgment.fidelity)}` : "Pending", hint: audit ? `${audit.judgment.omissions?.length || 0} omissions · ${audit.judgment.possible_inventions?.length || 0} inventions` : "Completeness / fidelity", iconName: "ShieldCheck", tone: "accent", onClick: () => setTab("audit") }),
      ),
    );
    headerHost.replaceChildren(hero);
  }

  async function deleteReport() {
    const ok = await confirmDialog({
      title: "Delete report",
      message: `The folder "${folder}" will be deleted along with the report, transcript, and its audit. This action cannot be undone.`,
      confirmLabel: "Delete report",
      tone: "danger",
      iconName: "Trash2",
    });
    if (!ok) return;
    try {
      await api.deleteReport(folder);
      toast("Report deleted.", "success");
      location.hash = "#/library";
    } catch (error) {
      toast(error.message, "error");
    }
  }

  buildHeader();
  buildTabs();
  const page = h("div", { class: "view-stack report-page" }, headerHost, tabBar, tabContent);
  mount(root, page);
  await setTab(state.activeTab, { updateHash: false });

  const onJobFinished = (event) => {
    const job = event.detail;
    if (!job || !["audit", "verify"].includes(job.kind) || job.status !== "done") return;
    const touched = (job.results || []).some((result) => result.ok && result.folder === folder);
    if (touched) ctx.rerender();
  };
  document.addEventListener("job:finished", onJobFinished);
  return () => document.removeEventListener("job:finished", onJobFinished);
}
