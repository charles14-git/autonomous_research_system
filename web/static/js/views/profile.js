import { api } from "../api.js?v=18";
import { h, mount } from "../dom.js?v=18";
import { icon } from "../icons.js?v=18";
import { WEIGHT_LABELS, weightTone } from "../format.js?v=18";
import { badge, button, confirmDialog, emptyState, iconButton, loadingBlock, openModal, pageHeader, sectionCard, toast } from "../ui.js?v=18";

const WEIGHTS = Object.entries(WEIGHT_LABELS);

function promptProfileName({ title, initial = "", confirmLabel = "Create profile" }) {
  return new Promise((resolve) => {
    const input = h("input", {
      class: "input",
      type: "text",
      value: initial || "",
      placeholder: "Profile name",
      autocomplete: "off",
      spellcheck: "false",
    });
    let settled = false;
    let modalRef = null;
    const finish = (value) => {
      if (settled) return;
      settled = true;
      modalRef?.close();
      resolve(value);
    };
    modalRef = openModal({
      title,
      size: "md",
      content: h("label", { class: "form-field" }, h("span", { class: "form-label" }, "Profile name"), input),
      actions: [
        button("Cancel", { variant: "ghost", onClick: () => finish(null) }),
        button(confirmLabel, { variant: "primary", onClick: () => finish(input.value.trim() || null) }),
      ],
      onClose: () => {
        if (!settled) {
          settled = true;
          resolve(null);
        }
      },
    });
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        finish(input.value.trim() || null);
      }
    });
    setTimeout(() => input.focus(), 30);
  });
}

function autoId(name) {
  return String(name || "")
    .toLowerCase()
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "") || "priority";
}

function inputControl(value, onInput, { placeholder = "", multiline = false, rows = 2 } = {}) {
  if (multiline) {
    const el = h("textarea", { class: "textarea", rows: String(rows), placeholder, spellcheck: "false" });
    el.value = value || "";
    el.addEventListener("input", () => onInput(el.value));
    return el;
  }
  const el = h("input", { class: "input", type: "text", placeholder, autocomplete: "off" });
  el.value = value || "";
  el.addEventListener("input", () => onInput(el.value));
  return el;
}

function editableList(items, { placeholder = "", addLabel = "Add", multiline = false, rows = 2 } = {}) {
  const host = h("div", { class: "edit-list" });
  function render() {
    const rowsNodes = items.map((item, index) =>
      h(
        "div",
        { class: "edit-list-row" },
        inputControl(item, (value) => { items[index] = value; }, { placeholder, multiline, rows }),
        iconButton("Trash2", { label: "Remove", size: "sm", variant: "danger", onClick: () => { items.splice(index, 1); render(); } }),
      ),
    );
    host.replaceChildren(
      ...rowsNodes,
      button(addLabel, { iconName: "Plus", size: "sm", onClick: () => { items.push(""); render(); } }),
    );
  }
  render();
  return host;
}

function priorityEditor(priorities, onChange = null) {
  const host = h("div", { class: "priority-edit-list" });
  function render() {
    const cards = priorities.map((priority, index) =>
      h(
        "div",
        { class: "priority-edit-card" },
        h(
          "div",
          { class: "priority-edit-top" },
          h("span", { class: "priority-handle" }, String(index + 1).padStart(2, "0")),
          inputControl(
            priority.name,
            (value) => {
              priority.name = value;
              if (priority._autoId || !priority.id) priority.id = autoId(value);
              onChange?.();
            },
            { placeholder: "Priority name" },
          ),
          h(
            "app-select",
            {
              class: "select priority-weight",
              "aria-label": "Priority weight",
              onchange: (event) => {
                priority.weight = event.target.value;
                onChange?.();
              },
            },
            WEIGHTS.map(([value, label]) => h("option", { value, selected: priority.weight === value || null }, label)),
          ),
          iconButton("Trash2", {
            label: "Remove priority",
            size: "sm",
            variant: "danger",
            onClick: () => {
              priorities.splice(index, 1);
              render();
              onChange?.();
            },
          }),
        ),
        inputControl(priority.description, (value) => { priority.description = value; }, { placeholder: "Description: what this priority means and how it should influence the evaluation.", multiline: true, rows: 2 }),
      ),
    );
    host.replaceChildren(
      ...cards,
      button("Add priority", {
        iconName: "Plus",
        size: "sm",
        onClick: () => {
          priorities.push({ id: "", name: "", weight: "medium", description: "", _autoId: true });
          render();
          onChange?.();
        },
      }),
    );
  }
  render();
  return host;
}

export async function renderProfile(root, ctx, preloaded = null) {
  let data = preloaded;
  if (!data) {
    mount(root, loadingBlock("Loading profile…"));
    try {
      data = await api.profile();
    } catch (error) {
      mount(root, emptyState("TriangleAlert", "Could not load the profile", error.message, button("Retry", { iconName: "RefreshCw", onClick: () => renderProfile(root, ctx) })));
      return;
    }
  }
  let profiles = Array.isArray(data.profiles) ? data.profiles : [];
  let activeId = data.active_id || data.active_profile_id || data.profile?.id || "";
  if (!profiles.length) {
    try {
      const listing = await api.profiles();
      profiles = listing.profiles || [];
      activeId = listing.active_id || activeId;
    } catch {
      profiles = [];
    }
  }
  if (!data.profile || !activeId) {
    async function createFirstProfile() {
      const name = await promptProfileName({ title: "New profile", confirmLabel: "Create profile" });
      if (!name) return;
      try {
        const result = await api.createProfile({ name });
        toast(`Profile "${result.profile?.name || name}" created and activated.`, "success");
        if (ctx.refreshShell) await ctx.refreshShell();
        await renderProfile(root, ctx, result);
      } catch (error) {
        toast(error.message, "error");
      }
    }
    mount(
      root,
      h(
        "div",
        { class: "view-stack" },
        pageHeader({
          eyebrow: "Profile",
          title: "Your evaluation lens",
          subtitle: "Define what value means for your ecosystem. The system will use this version in upcoming analyses and audits.",
        }),
        emptyState(
          "Target",
          "No evaluation profile yet",
          "Create a profile to define the priorities, ecosystem and guidance used by upcoming analyses.",
          button("New profile", { iconName: "Plus", variant: "primary", onClick: createFirstProfile }),
        ),
      ),
    );
    return;
  }
  const draft = JSON.parse(JSON.stringify(data.profile || {}));
  draft.name = draft.name || draft.owner || "Profile";
  draft.version = draft.version || "1.0";
  draft.owner = draft.owner || "";
  draft.summary = draft.summary || "";
  draft.priorities = draft.priorities || [];
  draft.constraints = draft.constraints || [];
  draft.evaluation_guidance = draft.evaluation_guidance || [];
  draft.ecosystem = draft.ecosystem || {};
  draft.ecosystem.description = draft.ecosystem.description || "";
  draft.ecosystem.components = draft.ecosystem.components || [];
  draft.ecosystem.evaluation_guidance = draft.ecosystem.evaluation_guidance || [];
  draft.benefit_horizons = draft.benefit_horizons || { short: "", medium: "", long: "" };
  let saving = false;

  const stateBadge = h("span", {}, badge("Active profile", "info", { dot: true }));

  const quickViewHost = h("div", { class: "profile-quickview" });
  function renderPreview() {
    const counts = Object.fromEntries(WEIGHTS.map(([value]) => [value, 0]));
    for (const priority of draft.priorities) {
      if (priority.weight in counts) counts[priority.weight] += 1;
    }
    quickViewHost.replaceChildren(
      h(
        "div",
        { class: "profile-quickview-head" },
        h(
          "div",
          { class: "profile-quickview-title" },
          h("div", { class: "eyebrow" }, "Quick view"),
          h("h3", {}, draft.name || "Untitled profile"),
          h("p", { class: "profile-quickview-meta" }, `${draft.owner || "No owner"} · v${draft.version || "1.0"}`),
        ),
        badge(`${draft.priorities.length} priorities`, "neutral"),
      ),
      h("div", { class: "profile-quickview-section-head" }, "Active priorities"),
      h(
        "div",
        { class: "profile-quickview-list" },
        draft.priorities.length
          ? draft.priorities.map((priority) =>
              h(
                "div",
                { class: "profile-quickview-priority" },
                h("span", { class: `profile-quickview-priority-dot tone-${weightTone(priority.weight)}` }),
                h("span", { class: "profile-quickview-priority-name" }, priority.name || "Unnamed"),
                badge(WEIGHT_LABELS[priority.weight] || "-", weightTone(priority.weight)),
              ),
            )
          : h("p", { class: "profile-quickview-empty" }, "No priorities yet."),
      ),
      h(
        "div",
        { class: "profile-quickview-weights" },
        WEIGHTS.map(([value, label]) =>
          h(
            "div",
            { class: `profile-quickview-weight tone-${weightTone(value)}` },
            h("span", { class: "profile-quickview-dot" }),
            h("span", { class: "profile-quickview-weight-label" }, label),
            h("strong", {}, String(counts[value] || 0)),
          ),
        ),
      ),
    );
  }

  async function finishProfileChange(result, message) {
    toast(message, "success");
    if (ctx.refreshShell) await ctx.refreshShell();
    await renderProfile(root, ctx, result);
  }

  async function switchProfile(profileId) {
    if (!profileId || profileId === activeId) return;
    try {
      const result = await api.activateProfile(profileId);
      await finishProfileChange(result, `Profile "${result.profile?.name || profileId}" is now active.`);
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async function createProfile() {
    const name = await promptProfileName({ title: "New profile", confirmLabel: "Create profile" });
    if (!name) return;
    try {
      const result = await api.createProfile({ name });
      await finishProfileChange(result, `Profile "${result.profile?.name || name}" created and activated.`);
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async function duplicateProfile() {
    const name = await promptProfileName({
      title: "Duplicate profile",
      initial: `${draft.name || "Profile"} copy`,
      confirmLabel: "Duplicate",
    });
    if (!name) return;
    try {
      const result = await api.createProfile({ name, copy_from: activeId });
      await finishProfileChange(result, `Profile "${result.profile?.name || name}" created and activated.`);
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async function deleteProfile() {
    const confirmed = await confirmDialog({
      title: "Delete profile",
      message: `Delete "${draft.name || activeId}" and all reports analyzed with this profile? This cannot be undone.`,
      confirmLabel: "Delete profile",
      tone: "danger",
    });
    if (!confirmed) return;
    try {
      const result = await api.deleteProfile(activeId);
      const removed = Number(result.deleted_reports) || 0;
      await finishProfileChange(
        result,
        removed ? `Profile deleted. ${removed} report${removed === 1 ? "" : "s"} removed.` : "Profile deleted.",
      );
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async function save() {
    if (saving) return;
    if (!String(draft.name || "").trim()) {
      toast("The profile needs a name.", "warn");
      return;
    }
    if (!draft.priorities.length) {
      toast("You need at least one priority.", "warn");
      return;
    }
    if (draft.priorities.some((priority) => !String(priority.name || "").trim())) {
      toast("All priorities need a name.", "warn");
      return;
    }
    saving = true;
    saveBtn.disabled = true;
    const payload = JSON.parse(JSON.stringify(draft));
    for (const priority of payload.priorities || []) delete priority._autoId;
    try {
      const result = await api.saveProfile(payload);
      await finishProfileChange(result, `Profile "${result.profile?.name || draft.name}" saved. Upcoming analyses and audits will use this version.`);
      return;
    } catch (error) {
      toast(error.message, "error");
    } finally {
      saving = false;
      saveBtn.disabled = false;
    }
  }

  const saveBtn = button("Save changes", { iconName: "Save", variant: "primary", onClick: save });
  const discardBtn = button("Discard changes", { iconName: "Undo2", onClick: () => renderProfile(root, ctx) });

  const profileSelect = h(
    "app-select",
    {
      class: "select profile-switcher-select",
      "aria-label": "Active profile",
      onchange: (event) => switchProfile(event.target.value),
    },
    profiles.map((profile) => h("option", { value: profile.id, selected: profile.id === activeId || null }, profile.name || profile.id)),
  );
  const switcher = h(
    "div",
    { class: "card profile-switcher" },
    h(
      "div",
      { class: "profile-switcher-copy" },
      icon("Layers3", { size: 18 }),
      h("div", {}, h("strong", {}, "Evaluation profiles"), h("span", {}, "Switch the lens used for analyses, or keep a separate profile for each project.")),
    ),
    h(
      "div",
      { class: "profile-switcher-controls" },
      profileSelect,
      button("New", { iconName: "Plus", size: "sm", onClick: createProfile }),
      button("Duplicate", { iconName: "Copy", size: "sm", onClick: duplicateProfile }),
      iconButton("Trash2", { label: "Delete profile", size: "sm", variant: "danger", onClick: deleteProfile }),
    ),
  );

  const form = h(
    "div",
    { class: "profile-form" },
    sectionCard(
      "Profile identity",
      { iconName: "Target", className: "profile-identity-card", subtitle: "Name, version, owner, and overall purpose of this evaluation lens." },
      h("label", { class: "form-field" }, h("span", { class: "form-label" }, "Profile name"), inputControl(draft.name, (value) => { draft.name = value; renderPreview(); }, { placeholder: "Research project, side project, ..." })),
      h(
        "div",
        { class: "form-grid two" },
        h("label", { class: "form-field" }, h("span", { class: "form-label" }, "Version"), inputControl(draft.version, (value) => { draft.version = value; renderPreview(); }, { placeholder: "1.0" })),
        h("label", { class: "form-field" }, h("span", { class: "form-label" }, "Owner / team"), inputControl(draft.owner, (value) => { draft.owner = value; renderPreview(); }, { placeholder: "Your name or team" })),
      ),
      h("label", { class: "form-field" }, h("span", { class: "form-label" }, "Summary"), inputControl(draft.summary, (value) => { draft.summary = value; }, { placeholder: "What this profile is for and what the system should prioritize.", multiline: true, rows: 3 })),
    ),
    sectionCard(
      "Priorities",
      { iconName: "Scale", subtitle: "Each idea's benefit is measured against these priorities and their weights. Drag the order using the number or add new ones." },
      priorityEditor(draft.priorities, renderPreview),
    ),
    sectionCard(
      "Constraints",
      { iconName: "TriangleAlert", subtitle: "Real limits on time, money, infrastructure, or energy that viability must respect." },
      editableList(draft.constraints, { placeholder: "E.g.: low operating cost, little time, intermittent power supply…", addLabel: "Add constraint", multiline: true }),
    ),
    sectionCard(
      "Ecosystem",
      { iconName: "Layers3", subtitle: "What you already have and how the evaluator should interpret it." },
      h("label", { class: "form-field" }, h("span", { class: "form-label" }, "Description"), inputControl(draft.ecosystem.description, (value) => { draft.ecosystem.description = value; }, { placeholder: "Description of the project or ecosystem.", multiline: true, rows: 2 })),
      h("div", { class: "sub-block" }, h("h4", {}, "Components"), editableList(draft.ecosystem.components, { placeholder: "Scripts, notebooks, datasets, local services…", addLabel: "Add component" })),
      h("div", { class: "sub-block" }, h("h4", {}, "Viability guidance"), editableList(draft.ecosystem.evaluation_guidance, { placeholder: "How viability should be judged within this ecosystem.", addLabel: "Add guidance", multiline: true })),
    ),
    sectionCard(
      "Benefit horizons",
      { iconName: "CalendarRange", subtitle: "What short, medium, and long term mean for your profile." },
      h(
        "div",
        { class: "form-grid three" },
        h("label", { class: "form-field" }, h("span", { class: "form-label" }, "Short term"), inputControl(draft.benefit_horizons.short, (value) => { draft.benefit_horizons.short = value; }, { multiline: true, rows: 3, placeholder: "0–4 weeks…" })),
        h("label", { class: "form-field" }, h("span", { class: "form-label" }, "Medium term"), inputControl(draft.benefit_horizons.medium, (value) => { draft.benefit_horizons.medium = value; }, { multiline: true, rows: 3, placeholder: "1–3 months…" })),
        h("label", { class: "form-field" }, h("span", { class: "form-label" }, "Long term"), inputControl(draft.benefit_horizons.long, (value) => { draft.benefit_horizons.long = value; }, { multiline: true, rows: 3, placeholder: "3+ months…" })),
      ),
    ),
    sectionCard(
      "Evaluation guidance",
      { iconName: "ListFilter", subtitle: "Cross-cutting rules for separating plausibility, viability, and benefit." },
      editableList(draft.evaluation_guidance, { placeholder: "Evaluation rule…", addLabel: "Add rule", multiline: true }),
      h("div", { class: "form-actions sticky-actions" }, saveBtn, discardBtn),
    ),
  );

  const aside = h(
    "aside",
    { class: "profile-aside" },
    sectionCard(
      "How this profile is used",
      { iconName: "Info" },
      h("div", { class: "pipeline-steps" }, [
        ["Target", "Benefit lens", "Each idea is judged by its contribution to these priorities, without confusing effort with benefit."],
        ["Layers3", "Contextual viability", "Viability is judged against the tools, services, and infrastructure described in this profile."],
        ["ShieldCheck", "Reproducible evaluation", "The profile is versioned inside each report so you know the criteria used to evaluate it."],
      ].map(([iconName, title, text], index) => h("div", { class: "pipeline-step" }, h("span", { class: "pipeline-num" }, String(index + 1)), h("span", { class: "pipeline-icon" }, icon(iconName, { size: 16 })), h("div", {}, h("strong", {}, title), h("span", {}, text))))),
    ),
    h("div", { class: "card profile-preview-card" }, quickViewHost),
  );
  renderPreview();

  mount(
    root,
    h(
      "div",
      { class: "view-stack" },
      pageHeader({
        eyebrow: "Profile",
        title: "Your evaluation lens",
        subtitle: "Define what value means for your ecosystem. The system will use this version in upcoming analyses and audits.",
        actions: [stateBadge, discardBtn, saveBtn],
      }),
      switcher,
      h("div", { class: "profile-layout" }, form, aside),
    ),
  );
}
