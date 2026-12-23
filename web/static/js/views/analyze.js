import { api } from "../api.js?v=18";
import { h, mount } from "../dom.js?v=18";
import { icon } from "../icons.js?v=18";
import { fmtDateTime, INBOX_STATUS, money, truncate } from "../format.js?v=18";
import { badge, button, field, iconButton, loadingBlock, pageHeader, sectionCard, toast } from "../ui.js?v=18";
import { renderJobCard, jobStatusMeta, jobTitle, jobResultHash } from "../components/jobCard.js?v=18";
import { openModelPicker } from "../components/modelPicker.js?v=18";

const EXAMPLE_VIDEOS = [
  ["Market regimes", "https://www.youtube.com/watch?v=dzGEf3QWmXU"],
  ["Optimization and validation", "https://www.youtube.com/watch?v=qcUCBLRcGLA"],
  ["Logistic regression", "https://www.youtube.com/watch?v=jh4OlQQUaMc"],
];

const STEPS = [
  ["Youtube", "Transcribe", "Gets chapters and captions; cleans the transcript with timestamps."],
  ["Layers3", "Segment", "Groups short chapters and splits long ones so no detail is lost."],
  ["Sparkles", "Extract", "A low-cost model turns each segment into atomic ideas with citations."],
  ["Target", "Evaluate", "Another model consolidates and judges plausibility, viability, and benefit against your profile."],
  ["ShieldCheck", "Audit", "Optional: a second extractor and an independent judge review quality."],
];

function jobSummaryRow(job) {
  const status = jobStatusMeta(job);
  return h(
    "button",
    {
      class: "job-mini-row",
      type: "button",
      onclick: () => {
        const detail = job.results?.find((item) => item.ok && item.folder);
        if (detail) location.hash = jobResultHash(job, detail);
      },
    },
    h("span", { class: `job-mini-icon tone-${status.tone}` }, icon(status.icon, { size: 15 })),
    h("span", { class: "job-mini-main" }, h("strong", {}, jobTitle(job)), h("span", {}, `${fmtDateTime(job.created_at)} · ${job.results?.length || 0} result(s)`)),
    badge(status.label, status.tone),
  );
}

export async function renderAnalyze(root, ctx) {
  mount(root, loadingBlock("Preparing the form…"));
  let config = ctx.config;
  if (!config) {
    try {
      config = (await api.config()).config;
    } catch {
      config = {};
    }
  }
  const prefill = ctx.prefillUrl || "";
  ctx.prefillUrl = "";

  let profiles = Array.isArray(ctx.overview?.profiles) ? ctx.overview.profiles : [];
  let activeProfileId = ctx.overview?.active_profile_id || ctx.overview?.profile?.id || "";
  try {
    const listing = await api.profiles();
    profiles = listing.profiles || profiles;
    activeProfileId = listing.active_id || activeProfileId;
  } catch {
    // Fall back to the overview data.
  }
  if (!profiles.length && ctx.overview?.profile) {
    const fallback = ctx.overview.profile;
    profiles = [{ id: fallback.id || "sample", name: fallback.name || fallback.owner || "Profile" }];
    activeProfileId = fallback.id || "sample";
  }

  let currentJob = ctx.getCurrentJob ? ctx.getCurrentJob() : null;
  const jobHost = h("div", { class: "job-host" });
  const recentHost = h("div", { class: "recent-jobs" });

  function renderJobHost() {
    if (!currentJob) {
      jobHost.replaceChildren();
      return;
    }
    jobHost.replaceChildren(renderJobCard(currentJob));
  }

  async function loadRecentJobs() {
    try {
      const { jobs } = await api.jobs();
      const rows = (jobs || []).slice(0, 6);
      if (!rows.length) {
        recentHost.replaceChildren(h("p", { class: "empty-hint" }, "No jobs in this session yet."));
        return;
      }
      recentHost.replaceChildren(...rows.map(jobSummaryRow));
    } catch {
      recentHost.replaceChildren(h("p", { class: "empty-hint" }, "Could not read the job history."));
    }
  }

  function modelField(label, value) {
    const input = h("input", { class: "input", type: "text", value: value || "", spellcheck: "false", autocomplete: "off" });
    const pick = button("Choose", {
      iconName: "Search",
      size: "sm",
      onClick: () =>
        openModelPicker({
          title: `Choose model · ${label}`,
          selected: input.value.trim(),
          onPick: (row) => {
            input.value = row.id;
            toast(`${row.id} selected for ${label}.`, "success");
          },
        }),
    });
    return h("div", { class: "model-field" }, input, pick);
  }

  const textarea = h("textarea", {
    class: "textarea urls-textarea",
    rows: "5",
    placeholder: "https://www.youtube.com/watch?v=…\nhttps://www.youtube.com/watch?v=…",
    spellcheck: "false",
    "aria-label": "YouTube URLs, one per line",
  });
  textarea.value = prefill;

  const profileOptionLabel = (profile) => `${profile.name || profile.id}${profile.is_complete === false ? " · incomplete" : ""}`;
  const profileRequirement = h("div", { class: "profile-requirement" });
  const profileSelect = h(
    "select",
    {
      class: "select profile-choice-select",
      "aria-label": "Evaluation profile",
      onchange: async (event) => {
        const previous = activeProfileId;
        const next = event.target.value;
        profileSelect.disabled = true;
        try {
          const result = await api.activateProfile(next);
          activeProfileId = result.active_id || next;
          profiles = result.profiles || profiles;
          if (ctx.refreshShell) await ctx.refreshShell();
          currentJob = null;
          renderJobHost();
          loadRecentJobs();
          refreshInbox();
          refreshProfileAccess();
          toast(`Profile "${result.profile?.name || next}" active for upcoming analyses.`, "success");
        } catch (error) {
          profileSelect.value = previous;
          refreshProfileAccess();
          toast(error.message, "error");
        } finally {
          profileSelect.disabled = false;
        }
      },
    },
    profiles.length
      ? profiles.map((profile) => h("option", { value: profile.id, selected: profile.id === activeProfileId || null }, profileOptionLabel(profile)))
      : h("option", { value: "" }, "No profile available"),
  );

  const extractModel = modelField("extraction", config.extract_model || "");
  const evaluateModel = modelField("evaluation", config.evaluate_model || "");
  const budgetInput = h("input", { class: "input", type: "number", min: "0.01", step: "0.01", value: String(config.max_cost_usd_per_video ?? 0.25) });
  const visualToggle = h("input", { type: "checkbox", checked: config.visual_analysis_default !== false });
  const visualOption = h(
    "label",
    { class: "checkbox-field" },
    visualToggle,
    h(
      "span",
      {},
      h("strong", {}, "Include visual analysis (recommended)"),
      h("small", {}, "Extracts frames of slides, code, and charts and analyzes them with a low-cost vision model. You can turn this off for this video."),
    ),
  );
  const submitBtn = button("Start analysis", { iconName: "Sparkles", variant: "primary", type: "submit", size: "lg" });
  const resetBtn = button("Clear", { iconName: "RefreshCw", onClick: () => { textarea.value = ""; textarea.focus(); } });

  const form = h(
    "form",
    {
      class: "card analyze-form",
      onsubmit: async (event) => {
        event.preventDefault();
        const selected = profiles.find((profile) => profile.id === profileSelect.value);
        if (!selected || selected.is_complete === false) {
          toast("Complete the selected profile in Profile before analyzing.", "warn");
          return;
        }
        const urls = textarea.value.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
        if (!urls.length) {
          toast("Add at least one YouTube URL.", "warn");
          textarea.focus();
          return;
        }
        const budget = Number(budgetInput.value);
        if (!Number.isFinite(budget) || budget <= 0) {
          toast("The budget must be a number greater than zero.", "warn");
          return;
        }
        submitBtn.disabled = true;
        submitBtn.querySelector("span").textContent = "Starting…";
        try {
          const job = await ctx.startAnalyze({
            urls,
            profile_id: profileSelect.value,
            model_extract: extractModel.querySelector("input").value.trim() || null,
            model_evaluate: evaluateModel.querySelector("input").value.trim() || null,
            budget,
            visual_analysis: visualToggle.checked,
          });
          currentJob = job;
          renderJobHost();
          textarea.value = "";
          toast(`Job queued: ${urls.length} video${urls.length === 1 ? "" : "s"}.`, "success");
          loadRecentJobs();
        } catch (error) {
          toast(error.message, "error");
        } finally {
          submitBtn.querySelector("span").textContent = "Start analysis";
          refreshProfileAccess();
        }
      },
    },
    h("div", { class: "form-head" }, h("h2", {}, "Analyze one or more videos"), h("p", {}, "Paste one URL per line. Each video is analyzed separately and saved in its own folder.")),
    field("YouTube URLs", textarea, "Up to 10 videos per job. Regular URLs, youtu.be, shorts, embed, and 11-character IDs are accepted."),
    field("Evaluation profile", profileSelect, "The report is evaluated against this profile's priorities, ecosystem, and guidance."),
    profileRequirement,
    visualOption,
    h(
      "div",
      { class: "example-row" },
      h("span", { class: "filter-label" }, "Try with"),
      ...EXAMPLE_VIDEOS.map(([label, url]) =>
        h("button", { class: "example-chip", type: "button", onclick: () => { textarea.value = url; textarea.focus(); } }, icon("Youtube", { size: 13 }), label),
      ),
    ),
    h(
      "details",
      { class: "advanced" },
      h("summary", {}, icon("SlidersHorizontal", { size: 15 }), "Advanced options"),
      h(
        "div",
        { class: "advanced-grid" },
        field("Extraction model", extractModel, "Low-cost model for reading each segment."),
        field("Evaluation and synthesis model", evaluateModel, "Model that consolidates, evaluates, and writes the report."),
        field("Maximum budget per video (USD)", budgetInput, "The job stops before starting another call if the budget runs out."),
      ),
    ),
    h("div", { class: "form-actions" }, submitBtn, resetBtn),
  );

  // Persistent video queue
  const inboxStatusHost = h("div", { class: "inbox-status" });
  const inboxActions = h("div", { class: "inbox-actions" });
  const inboxList = h("div", { class: "inbox-list" });
  const inboxTextarea = h("textarea", { class: "textarea inbox-textarea", rows: "2", placeholder: "Paste one or more URLs to add them to the persistent queue…", spellcheck: "false" });
  const inboxAddButton = button("Add to queue", { iconName: "Plus", type: "submit" });

  function refreshProfileAccess() {
    const selected = profiles.find((profile) => profile.id === profileSelect.value) || null;
    const issues = Array.isArray(selected?.issues) ? selected.issues : [];
    const complete = Boolean(selected && selected.is_complete !== false && !issues.length);
    if (!selected) {
      profileRequirement.replaceChildren(
        h("span", {}, "Create and configure a profile before analyzing."),
        h("a", { href: "#/profile" }, "Open Profile"),
      );
    } else if (!complete) {
      const detail = issues.length ? issues.join(" · ") : "complete all required sections";
      profileRequirement.replaceChildren(
        h("span", {}, `Complete this profile before analyzing: ${detail}.`),
        h("a", { href: "#/profile" }, "Open Profile"),
      );
    } else {
      profileRequirement.replaceChildren();
    }
    submitBtn.disabled = !complete;
    inboxAddButton.disabled = !complete;
  }

  const inboxForm = h(
    "form",
    {
      class: "inbox-add-form",
      onsubmit: async (event) => {
        event.preventDefault();
        const selected = profiles.find((profile) => profile.id === profileSelect.value);
        if (!selected || selected.is_complete === false) {
          toast("Complete the selected profile in Profile before queueing videos.", "warn");
          return;
        }
        const urls = inboxTextarea.value.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
        if (!urls.length) {
          toast("Paste at least one URL to add it to the queue.", "warn");
          inboxTextarea.focus();
          return;
        }
        inboxAddButton.disabled = true;
        try {
          const result = await api.addInbox(urls, profileSelect.value);
          inboxTextarea.value = "";
          renderInbox(result.inbox);
          if (result.added) toast(`${result.added} video${result.added === 1 ? "" : "s"} added to the persistent queue.`, "success");
          else toast("Those URLs were already queued or in progress.", "info");
        } catch (error) {
          toast(error.message, "error");
        } finally {
          refreshProfileAccess();
        }
      },
    },
    inboxTextarea,
    h("div", { class: "inbox-add-actions" }, h("span", { class: "form-hint" }, "They are processed automatically, one at a time. If you close the panel or power is lost, they stay pending when you return."), inboxAddButton),
  );

  let inboxData = null;

  function inboxItemRow(item) {
    const retryDate = item.retry_at ? new Date(item.retry_at) : null;
    const waitingRetry = item.status === "pending" && retryDate && retryDate.getTime() > Date.now();
    const meta = waitingRetry ? { label: "Waiting", tone: "warn", icon: "Timer" } : (INBOX_STATUS[item.status] || INBOX_STATUS.pending);
    const running = item.status === "running";
    const progress = item.progress || {};
    const title = item.title || item.video_id || item.url;
    return h(
      "div",
      { class: `inbox-item status-${item.status}` },
      h(
        "div",
        { class: "inbox-item-main" },
        h(
          "div",
          { class: "inbox-item-head" },
          badge(meta.label, meta.tone, { iconName: meta.icon }),
          h("strong", { class: "inbox-item-title" }, truncate(title, 70)),
          item.profile_name ? badge(item.profile_name, "neutral") : null,
          h("span", { class: "inbox-item-date" }, `Added ${fmtDateTime(item.added_at)}`),
        ),
        running
          ? h(
              "div",
              { class: "inbox-progress" },
              h("div", { class: "progress-track" }, h("span", { class: "progress-fill is-running", style: { width: `${Math.max(4, Math.min(100, Number(progress.percent) || 0))}%` } })),
              h("span", { class: "inbox-progress-text" }, progress.message || "Processing…"),
            )
          : null,
        item.status === "error" && item.error ? h("p", { class: "inbox-error" }, item.error) : null,
        waitingRetry
          ? h("p", { class: "inbox-retry-note" }, icon("Timer", { size: 13 }), `Automatic retry: ${fmtDateTime(item.retry_at)}${item.error ? ` · ${truncate(item.error, 140)}` : ""}`)
          : null,
        item.status === "pending" ? h("span", { class: "inbox-url" }, item.url) : null,
      ),
      h(
        "div",
        { class: "inbox-item-actions" },
        item.status === "done" && item.folder
          ? button("Open report", { size: "sm", variant: "primary", iconName: "ArrowUpRight", onClick: () => { location.hash = `#/report/${encodeURIComponent(item.folder)}`; } })
          : null,
        inboxData?.paused && item.status === "pending"
          ? button("Process now", { size: "sm", iconName: "Play", onClick: () => resumeInbox() })
          : null,
        !running
          ? iconButton("Trash2", {
              label: "Remove from queue",
              size: "sm",
              variant: "danger",
              onClick: async () => {
                try {
                  const result = await api.removeInboxItem(item.id);
                  renderInbox(result.inbox);
                } catch (error) {
                  toast(error.message, "error");
                }
              },
            })
          : null,
      ),
    );
  }

  async function resumeInbox() {
    try {
      const data = await api.pauseInbox(false);
      renderInbox(data);
      toast("Queue resumed. Pending items will be processed automatically.", "success");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  function renderInbox(data) {
    if (!data) return;
    inboxData = data;
    const counts = data.counts || {};
    inboxStatusHost.replaceChildren(
      ...[
        badge(data.paused ? "Queue paused" : "Queue active", data.paused ? "warn" : "success", { dot: true }),
        badge(`${counts.pending || 0} pending`, "neutral"),
        counts.running ? badge(`${counts.running} running`, "info", { dot: true }) : null,
        counts.done ? badge(`${counts.done} done`, "success") : null,
        counts.error ? badge(`${counts.error} failed`, "danger", { dot: true }) : null,
      ].filter(Boolean),
    );
    const actions = [
      data.paused
        ? button("Resume", { iconName: "Play", size: "sm", variant: "primary", onClick: resumeInbox })
        : button("Pause", { iconName: "Pause", size: "sm", onClick: async () => { try { renderInbox(await api.pauseInbox(true)); } catch (error) { toast(error.message, "error"); } } }),
      counts.error
        ? button("Retry failures", { iconName: "RefreshCw", size: "sm", onClick: async () => { try { const result = await api.retryInbox(); renderInbox(result.inbox); toast(`${result.retried} item(s) returned to pending.`, "success"); } catch (error) { toast(error.message, "error"); } } })
        : null,
      counts.done
        ? button("Clear done", { iconName: "CheckCheck", size: "sm", onClick: async () => { try { const result = await api.clearInboxFinished(); renderInbox(result.inbox); } catch (error) { toast(error.message, "error"); } } })
        : null,
    ].filter(Boolean);
    inboxActions.replaceChildren(...actions);
    const items = data.items || [];
    if (!items.length) {
      inboxList.replaceChildren(h("p", { class: "empty-hint inbox-empty" }, "The queue is empty. Add URLs you want to analyze later or leave processing."));
      return;
    }
    inboxList.replaceChildren(...items.map(inboxItemRow));
  }

  async function refreshInbox() {
    try {
      renderInbox(await api.inbox());
    } catch {
      // silent: the next cycle will retry
    }
  }

  const inboxCard = sectionCard(
    "Persistent video queue",
    {
      iconName: "Timer",
      subtitle: "Daily use: add videos whenever you want and the system analyzes them on its own, one at a time, without paying twice thanks to the cache.",
    },
    h("div", { class: "inbox-top" }, inboxStatusHost, inboxActions),
    inboxForm,
    inboxList,
  );

  const side = h(
    "div",
    { class: "analyze-side" },
    sectionCard(
      "How it works",
      { iconName: "Orbit", subtitle: "A staged pipeline with caching so it can resume." },
      h("div", { class: "pipeline-steps" }, STEPS.map(([iconName, title, text], index) =>
        h("div", { class: "pipeline-step" }, h("span", { class: "pipeline-num" }, String(index + 1)), h("span", { class: "pipeline-icon" }, icon(iconName, { size: 16 })), h("div", {}, h("strong", {}, title), h("span", {}, text))),
      )),
    ),
    sectionCard(
      "Cost and cache",
      { iconName: "Percent" },
      h("p", { class: "muted" }, "The typical cost of a 20 to 35 minute video is a few cents with the default models. Every call is cached: repeating an analysis does not pay again for work already done."),
      h("div", { class: "system-strip vertical" }, h("div", { class: "system-item" }, h("span", { class: "system-label" }, "Current budget"), badge(money(config.max_cost_usd_per_video ?? 0.25), "info")), h("div", { class: "system-item" }, h("span", { class: "system-label" }, "OpenRouter key"), badge(ctx.overview?.api_key_configured ? "Configured" : "Check in Settings", ctx.overview?.api_key_configured ? "success" : "warn", { dot: true }))),
    ),
    sectionCard(
      "Recent jobs",
      { iconName: "History", subtitle: "The latest jobs from this session." },
      recentHost,
    ),
  );

  mount(
    root,
    h(
      "div",
      { class: "view-stack" },
      pageHeader({
        eyebrow: "Analysis",
        title: "New analysis",
        subtitle: "From a URL to a complete report with ideas, coverage, and optional auditing.",
      }),
      h("div", { class: "analyze-layout" }, h("div", { class: "analyze-main" }, form, jobHost, inboxCard), side),
    ),
  );
  renderJobHost();
  loadRecentJobs();
  refreshInbox();
  refreshProfileAccess();
  const inboxTimer = setInterval(() => {
    if (!document.hidden) refreshInbox();
  }, 2000);

  const onJobUpdate = (event) => {
    const job = event.detail;
    if (!job) return;
    currentJob = job;
    renderJobHost();
  };
  const onJobFinished = () => {
    loadRecentJobs();
    refreshInbox();
  };
  document.addEventListener("job:update", onJobUpdate);
  document.addEventListener("job:finished", onJobFinished);
  return () => {
    clearInterval(inboxTimer);
    document.removeEventListener("job:update", onJobUpdate);
    document.removeEventListener("job:finished", onJobFinished);
  };
}
