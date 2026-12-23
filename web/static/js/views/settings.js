import { api } from "../api.js?v=18";
import { h, mount } from "../dom.js?v=18";
import { icon } from "../icons.js?v=18";
import { money } from "../format.js?v=18";
import { badge, button, emptyState, loadingBlock, pageHeader, sectionCard, toast } from "../ui.js?v=18";
import { openModelPicker } from "../components/modelPicker.js?v=18";

const REASONING_OPTIONS = [
  ["none", "Off"],
  ["minimal", "Minimal"],
  ["low", "Low"],
  ["medium", "Medium"],
  ["high", "High"],
  ["default", "Default"],
  ["auto", "Automatic"],
];

const MODEL_FIELDS = [
  {
    key: "extract_model",
    label: "Extraction model",
    hint: "Reads each segment and extracts atomic ideas. Used heavily: it should be low-cost.",
    iconName: "Sparkles",
  },
  {
    key: "evaluate_model",
    label: "Evaluation and synthesis model",
    hint: "Consolidates duplicates, evaluates plausibility, viability, and benefit, and writes the report.",
    iconName: "BrainCircuit",
  },
  {
    key: "audit_extract_model",
    label: "Audit extractor",
    hint: "Independent second extractor that re-reads the transcript to look for omissions.",
    iconName: "Search",
  },
  {
    key: "audit_judge_model",
    label: "Audit judge",
    hint: "Compares the report with the transcript and the second extractor. Requires good reasoning.",
    iconName: "ShieldCheck",
  },
  {
    key: "verify_query_model",
    label: "Query model · verification",
    hint: "Turns each strong claim into an English academic query for OpenAlex. A low-cost model is enough.",
    iconName: "Search",
  },
  {
    key: "verify_judge_model",
    label: "Claim verification judge",
    hint: "Reads OpenAlex abstracts and issues a conservative verdict with sources.",
    iconName: "TextSearch",
  },
];

const NUMBER_FIELDS = [
  { key: "max_cost_usd_per_video", label: "Budget per video (USD)", hint: "Cap for analyses and audits.", step: "0.01", iconName: "Percent" },
  { key: "extract_max_tokens", label: "Maximum extraction tokens", hint: "Output limit per segment.", step: "500", iconName: "Hash" },
  { key: "evaluate_max_tokens", label: "Maximum evaluation tokens", hint: "Report output limit.", step: "1000", iconName: "Hash" },
  { key: "audit_extract_max_tokens", label: "Maximum audit tokens · extractor", hint: "Output limit per audited segment.", step: "500", iconName: "Hash" },
  { key: "audit_judge_max_tokens", label: "Maximum audit tokens · judge", hint: "Verdict output limit.", step: "1000", iconName: "Hash" },
  { key: "verify_judge_max_tokens", label: "Maximum verification tokens · judge", hint: "Verdict output limit for each claim.", step: "500", iconName: "Hash" },
  { key: "segment_max_words", label: "Maximum words per segment", hint: "Larger segments = fewer calls and less detail.", step: "100", iconName: "Ruler" },
  { key: "segment_max_seconds", label: "Maximum seconds per segment", hint: "Splits long chapters, such as code chapters.", step: "30", iconName: "Timer" },
  { key: "request_timeout_seconds", label: "Request timeout (seconds)", hint: "Maximum wait time for OpenRouter.", step: "10", iconName: "Timer" },
  { key: "extract_temperature", label: "Extraction temperature", hint: "Low = more faithful and repeatable.", step: "0.05", iconName: "SlidersHorizontal" },
  { key: "evaluate_temperature", label: "Evaluation temperature", hint: "Low = more stable evaluations.", step: "0.05", iconName: "SlidersHorizontal" },
];

function numberInput(value, onChange, step = "1") {
  const input = h("input", { class: "input", type: "number", step, value: String(value ?? "") });
  input.addEventListener("input", () => {
    const parsed = Number(input.value);
    if (Number.isFinite(parsed)) onChange(parsed);
  });
  return input;
}

export async function renderSettings(root, ctx) {
  mount(root, loadingBlock("Loading configuration…"));
  let data;
  try {
    data = await api.config();
  } catch (error) {
    mount(root, emptyState("TriangleAlert", "Could not load configuration", error.message, button("Retry", { iconName: "RefreshCw", onClick: () => renderSettings(root, ctx) })));
    return;
  }
  const draft = { ...data.config };
  let apiKeyConfigured = Boolean(data.api_key_configured);
  let saving = false;
  let savingKey = false;
  const modelInputs = {};
  const statusHost = h("div", { class: "settings-status" });

  function refreshStatus() {
    statusHost.replaceChildren(
      h("div", { class: "status-pill" }, h("span", { class: "system-label" }, "OpenRouter key"), apiKeyConfigured ? badge("Configured in .env", "success", { dot: true }) : badge("Not configured", "danger", { dot: true })),
      h("div", { class: "status-pill" }, h("span", { class: "system-label" }, "Configuration"), badge("SQLite database", "info", { dot: true })),
      h("div", { class: "status-pill" }, h("span", { class: "system-label" }, "Budget"), badge(money(draft.max_cost_usd_per_video), "neutral")),
    );
  }
  refreshStatus();

  function updateModel(key, value) {
    draft[key] = value;
    const input = modelInputs[key];
    if (input) input.value = value;
    refreshStatus();
  }

  function modelSetting(field) {
    const input = h("input", { class: "input model-input", type: "text", value: draft[field.key] || "", spellcheck: "false", autocomplete: "off" });
    input.addEventListener("input", () => { draft[field.key] = input.value.trim(); });
    modelInputs[field.key] = input;
    return h(
      "div",
      { class: "model-setting" },
      h(
        "div",
        { class: "model-setting-head" },
        h("span", { class: "model-setting-icon" }, icon(field.iconName, { size: 16 })),
        h("div", { class: "model-setting-title" }, h("strong", {}, field.label), h("span", {}, field.hint)),
      ),
      h(
        "div",
        { class: "model-setting-control" },
        input,
        button("Choose", {
          iconName: "Search",
          size: "sm",
          onClick: () =>
            openModelPicker({
              title: `Choose model · ${field.label}`,
              subtitle: "OpenRouter catalog sorted by input price.",
              selected: input.value.trim(),
              onPick: (row) => {
                updateModel(field.key, row.id);
                toast(`${row.id} applied to "${field.label}". Save changes to persist it.`, "success");
              },
            }),
        }),
      ),
    );
  }

  const reasoningSelect = (key, label) => {
    const select = h(
      "app-select",
      { class: "select", "aria-label": label, onchange: (event) => { draft[key] = event.target.value; } },
      REASONING_OPTIONS.map(([value, text]) => h("option", { value, selected: draft[key] === value || null }, text)),
    );
    return select;
  };

  async function save() {
    if (saving) return;
    saving = true;
    saveBtn.disabled = true;
    try {
      const result = await api.saveConfig(draft);
      Object.assign(draft, result.config);
      apiKeyConfigured = Boolean(result.api_key_configured);
      refreshStatus();
      toast("Configuration saved. Upcoming jobs will use these values.", "success");
      if (ctx.refreshShell) await ctx.refreshShell();
    } catch (error) {
      toast(error.message, "error");
    } finally {
      saving = false;
      saveBtn.disabled = false;
    }
  }

  const saveBtn = button("Save changes", { iconName: "Save", variant: "primary", onClick: save });
  const discardBtn = button("Discard changes", { iconName: "Undo2", onClick: () => renderSettings(root, ctx) });
  const explorerTarget = h(
    "app-select",
    { class: "select", "aria-label": "Catalog target field" },
    MODEL_FIELDS.map((field) => h("option", { value: field.key }, field.label)),
  );

  function openExplorer() {
    const field = MODEL_FIELDS.find((item) => item.key === explorerTarget.value) || MODEL_FIELDS[0];
    openModelPicker({
      title: "Browse OpenRouter catalog",
      subtitle: `Choosing a model will apply it to "${field.label}".`,
      selected: draft[field.key] || "",
      onPick: (row) => {
        updateModel(field.key, row.id);
        toast(`${row.id} applied to "${field.label}".`, "success");
      },
    });
  }

  const modelsCard = sectionCard(
    "Models",
    { iconName: "BrainCircuit", subtitle: "Each task can use a different model." },
    h("div", { class: "model-settings" }, MODEL_FIELDS.map(modelSetting)),
  );

  const paramsCard = sectionCard(
    "Execution parameters",
    { iconName: "SlidersHorizontal", subtitle: "Budget, token limits, segmentation, and temperature. Changes apply to upcoming jobs." },
    h(
      "div",
      { class: "form-grid three" },
      NUMBER_FIELDS.map((field) =>
        h(
          "label",
          { class: "form-field" },
          h("span", { class: "form-label" }, field.label),
          numberInput(draft[field.key], (value) => { draft[field.key] = value; if (field.key === "max_cost_usd_per_video") refreshStatus(); }, field.step),
          h("span", { class: "form-hint" }, field.hint),
        ),
      ),
    ),
    h("div", { class: "divider" }),
    h(
      "div",
      { class: "form-grid three" },
      h("label", { class: "form-field" }, h("span", { class: "form-label" }, "Reasoning · extraction"), reasoningSelect("extract_reasoning_effort", "Extraction reasoning"), h("span", { class: "form-hint" }, "Off saves tokens and prevents truncation.")),
      h("label", { class: "form-field" }, h("span", { class: "form-label" }, "Reasoning · evaluation"), reasoningSelect("evaluate_reasoning_effort", "Evaluation reasoning"), h("span", { class: "form-hint" }, "Raising it improves judgment but increases cost.")),
      h("label", { class: "form-field" }, h("span", { class: "form-label" }, "Reasoning · audit judge"), reasoningSelect("audit_judge_reasoning_effort", "Judge reasoning"), h("span", { class: "form-hint" }, "The default judge needs low reasoning.")),
    ),
    h("div", { class: "form-actions sticky-actions" }, saveBtn, discardBtn),
  );

  const catalogCard = sectionCard(
    "OpenRouter catalog",
    { iconName: "Orbit", subtitle: "Explore models by price, context, and name. OpenRouter changes fast: here you see the live catalog." },
    h(
      "div",
      { class: "catalog-cta" },
      h("div", { class: "catalog-cta-text" }, icon("Sparkles", { size: 18 }), h("p", {}, "First choose the field you want to change, then browse the catalog with prices per million tokens.")),
      h("div", { class: "catalog-cta-actions" }, explorerTarget, button("Browse catalog", { iconName: "Search", variant: "primary", onClick: openExplorer })),
    ),
    h("p", { class: "muted" }, "Free or very cheap models can be enough for extraction; reserve the more capable ones for evaluation and auditing."),
  );

  const transcriptionMode = h(
    "app-select",
    { class: "select", "aria-label": "Transcription mode", onchange: (event) => { draft.youtube_transcription_mode = event.target.value; } },
    [
      ["auto", "Automatic (captions → Whisper)"],
      ["audio", "Always local Whisper"],
      ["subtitles", "YouTube captions only"],
    ].map(([value, text]) => h("option", { value, selected: (draft.youtube_transcription_mode || "auto") === value || null }, text)),
  );
  const whisperModelSelect = h(
    "app-select",
    { class: "select", "aria-label": "Local Whisper model", onchange: (event) => { draft.whisper_model = event.target.value; } },
    [
      ["tiny", "tiny · fastest, least accurate"],
      ["base", "base · recommended balance"],
      ["small", "small · more accurate, slower"],
      ["medium", "medium · highest quality, much slower"],
    ].map(([value, text]) => h("option", { value, selected: (draft.whisper_model || "base") === value || null }, text)),
  );
  const youtubeBrowser = h(
    "app-select",
    { class: "select", "aria-label": "YouTube cookies from browser", onchange: (event) => { draft.youtube_cookies_from_browser = event.target.value; } },
    [
      ["", "No browser cookies"],
      ["chrome", "Chrome"],
      ["edge", "Edge"],
      ["firefox", "Firefox"],
      ["brave", "Brave"],
      ["chromium", "Chromium"],
    ].map(([value, text]) => h("option", { value, selected: (draft.youtube_cookies_from_browser || "") === value || null }, text)),
  );
  const youtubeProxy = h("input", { class: "input", type: "text", value: draft.youtube_proxy || "", placeholder: "http://127.0.0.1:7890", spellcheck: "false", autocomplete: "off" });
  youtubeProxy.addEventListener("input", () => { draft.youtube_proxy = youtubeProxy.value.trim(); });
  const youtubeCookiesFile = h("input", { class: "input", type: "text", value: draft.youtube_cookies_file || "", placeholder: "C:\\path\\cookies.txt (optional)", spellcheck: "false", autocomplete: "off" });
  youtubeCookiesFile.addEventListener("input", () => { draft.youtube_cookies_file = youtubeCookiesFile.value.trim(); });

  const youtubeCard = sectionCard(
    "YouTube and ingestion",
    { iconName: "Youtube", subtitle: "If YouTube returns 429 when requesting captions, authenticate with cookies from your browser or use a proxy. They are only used locally with yt-dlp." },
    h(
      "div",
      { class: "form-grid" },
      h("label", { class: "form-field" }, h("span", { class: "form-label" }, "Transcription"), transcriptionMode, h("span", { class: "form-hint" }, "In automatic mode it uses captions if available; otherwise, or if YouTube returns 429, it transcribes the audio with local Whisper.")),
      h("label", { class: "form-field" }, h("span", { class: "form-label" }, "Local Whisper model"), whisperModelSelect, h("span", { class: "form-hint" }, "Downloaded from Hugging Face the first time. On CPU, base usually transcribes several times faster than real time.")),
      h("label", { class: "form-field" }, h("span", { class: "form-label" }, "Cookies from browser"), youtubeBrowser, h("span", { class: "form-hint" }, "yt-dlp takes cookies from that browser to authenticate the caption download.")),
      h("label", { class: "form-field" }, h("span", { class: "form-label" }, "Proxy (optional)"), youtubeProxy, h("span", { class: "form-hint" }, "Example: http://127.0.0.1:7890 or socks5://127.0.0.1:1080.")),
      h("label", { class: "form-field" }, h("span", { class: "form-label" }, "cookies.txt file (optional)"), youtubeCookiesFile, h("span", { class: "form-hint" }, "Alternative: leave cookies.txt in the project folder. If it exists, it is used automatically.")),
    ),
    h("p", { class: "muted" }, "With local Whisper the audio is downloaded and transcribed on your machine: it does not use OpenRouter or spend tokens. If YouTube also blocks the audio, configure cookies or a proxy."),
  );

  const visualDefaultToggle = h("input", { type: "checkbox", checked: draft.visual_analysis_default !== false });
  visualDefaultToggle.addEventListener("change", () => { draft.visual_analysis_default = visualDefaultToggle.checked; });
  const visualModelInput = h("input", { class: "input model-input", type: "text", value: draft.visual_model || "", spellcheck: "false", autocomplete: "off" });
  visualModelInput.addEventListener("input", () => { draft.visual_model = visualModelInput.value.trim(); });
  const visualModelPicker = button("Choose", {
    iconName: "Search",
    size: "sm",
    onClick: () =>
      openModelPicker({
        title: "Choose vision model",
        subtitle: "Low-cost vision model for analyzing the selected frames.",
        selected: visualModelInput.value.trim(),
        onPick: (row) => {
          draft.visual_model = row.id;
          visualModelInput.value = row.id;
          toast(`${row.id} applied to visual analysis. Save changes to persist it.`, "success");
        },
      }),
  });
  const visualCard = sectionCard(
    "Visual analysis",
    { iconName: "Eye", className: "visual-settings-card", subtitle: "Cheap hybrid: local frames + low-cost vision model. Enabled by default; it can be turned off per video in Analysis." },
    h(
      "label",
      { class: "checkbox-field" },
      visualDefaultToggle,
      h("span", {}, h("strong", {}, "Enable by default on new videos"), h("small", {}, "If you turn it off here, each new analysis will start without vision unless you enable it manually.")),
    ),
    h(
      "div",
      { class: "form-field" },
      h("span", { class: "form-label" }, "Vision model"),
      h("div", { class: "model-field" }, visualModelInput, visualModelPicker),
      h("span", { class: "form-hint" }, "A low-cost model with image input is recommended. Frames are sent downscaled."),
    ),
    h(
      "div",
      { class: "form-grid three visual-grid" },
      h("label", { class: "form-field" }, h("span", { class: "form-label" }, "Max frames"), numberInput(draft.visual_max_frames, (value) => { draft.visual_max_frames = Math.max(1, Math.round(value)); }, "1"), h("span", { class: "form-hint" }, "Cap per video.")),
      h("label", { class: "form-field" }, h("span", { class: "form-label" }, "Seconds"), numberInput(draft.visual_frame_interval_seconds, (value) => { draft.visual_frame_interval_seconds = Math.max(5, Math.round(value)); }, "1"), h("span", { class: "form-hint" }, "Base sampling; doubled in code/demos.")),
      h("label", { class: "form-field" }, h("span", { class: "form-label" }, "Width (px)"), numberInput(draft.visual_image_width, (value) => { draft.visual_image_width = Math.max(320, Math.round(value)); }, "16"), h("span", { class: "form-hint" }, "Smaller width = fewer tokens.")),
      h("label", { class: "form-field" }, h("span", { class: "form-label" }, "Tokens per frame"), numberInput(draft.visual_max_tokens_per_frame, (value) => { draft.visual_max_tokens_per_frame = Math.max(200, Math.round(value)); }, "50"), h("span", { class: "form-hint" }, "Vision model output limit.")),
    ),
    h("p", { class: "muted" }, "The video is downloaded once at low resolution, frames are extracted, and it is deleted. If the process is interrupted, frames and notes already computed are reused."),
  );

  const keyInput = h("input", {
    class: "input",
    type: "password",
    placeholder: "sk-or-v1-...",
    autocomplete: "off",
    spellcheck: "false",
    "aria-label": "OpenRouter API key",
  });
  const saveKeyBtn = button("Save API key", { iconName: "Save", variant: "primary", onClick: () => saveApiKey() });

  async function saveApiKey() {
    if (savingKey) return;
    const key = keyInput.value.trim();
    if (!key) {
      toast("Paste your OpenRouter API key first.", "warn");
      keyInput.focus();
      return;
    }
    savingKey = true;
    saveKeyBtn.disabled = true;
    try {
      const result = await api.saveOpenRouterKey(key);
      apiKeyConfigured = Boolean(result.api_key_configured);
      keyInput.value = "";
      refreshStatus();
      toast("OpenRouter API key saved.", "success");
      if (ctx.refreshShell) await ctx.refreshShell();
    } catch (error) {
      toast(error.message, "error");
    } finally {
      savingKey = false;
      saveKeyBtn.disabled = false;
    }
  }

  keyInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      saveApiKey();
    }
  });

  const keyCard = sectionCard(
    "Environment and security",
    { iconName: "ShieldCheck" },
    h(
      "div",
      { class: "env-note" },
      h("div", { class: "env-note-icon" }, icon("FolderOpen", { size: 18 })),
      h(
        "div",
        {},
        h("strong", {}, "Project environment file"),
        h("p", {}, "The key lives in "),
        h("code", {}, "data/.env"),
      ),
    ),
    h(
      "div",
      { class: "env-key-form" },
      keyInput,
      saveKeyBtn,
    ),
  );

  mount(
    root,
    h(
      "div",
      { class: "view-stack" },
      pageHeader({
        eyebrow: "System",
        title: "Settings",
        subtitle: "Models, budget, segmentation, ingestion, and OpenRouter catalog.",
        actions: [discardBtn, saveBtn],
      }),
      statusHost,
      h("div", { class: "settings-layout" }, h("div", { class: "settings-main" }, modelsCard, paramsCard), h("div", { class: "settings-side" }, catalogCard, visualCard, youtubeCard, keyCard)),
    ),
  );
}
