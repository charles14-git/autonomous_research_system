// Reusable visual components: badges, buttons, modals, drawer, toasts.
import { h } from "./dom.js?v=18";
import { icon } from "./icons.js?v=18";
import { LEVEL_TONES, levelLabel } from "./format.js?v=18";
// Custom select
let selectMenuEl = null;
let openSelectState = null;
let selectTypeahead = "";
let selectTypeaheadAt = 0;

function getSelectMenu() {
  if (!selectMenuEl) {
    selectMenuEl = h("div", { class: "app-select-menu", id: "app-select-menu", role: "listbox" });
    document.body.append(selectMenuEl);
  }
  return selectMenuEl;
}

function closeSelectMenu({ focusHost = false } = {}) {
  if (!openSelectState) return;
  const { host } = openSelectState;
  openSelectState = null;
  host.setAttribute("aria-expanded", "false");
  host.removeAttribute("aria-activedescendant");
  if (selectMenuEl) selectMenuEl.classList.remove("is-open", "is-above");
  document.removeEventListener("pointerdown", onSelectOutside, true);
  document.removeEventListener("keydown", onSelectMenuKeyDown, true);
  window.removeEventListener("resize", onSelectViewportChange);
  window.removeEventListener("scroll", onSelectViewportChange, true);
  if (focusHost) host.focus();
}

function onSelectOutside(event) {
  if (!openSelectState) return;
  const target = event.target;
  if (target === openSelectState.host || target.closest?.(".app-select-menu")) return;
  closeSelectMenu();
}

function onSelectViewportChange(event) {
  if (!openSelectState) return;
  if (event?.type === "scroll" && selectMenuEl?.contains(event.target)) return;
  closeSelectMenu();
}

function positionSelectMenu() {
  if (!openSelectState || !selectMenuEl) return;
  const rect = openSelectState.host.getBoundingClientRect();
  const menuWidth = selectMenuEl.offsetWidth;
  const menuHeight = selectMenuEl.offsetHeight;
  const pad = 8;
  const left = Math.min(Math.max(pad, rect.left), Math.max(pad, window.innerWidth - menuWidth - pad));
  const below = rect.bottom + 4;
  const above = rect.top - menuHeight - 4;
  const placeAbove = below + menuHeight > window.innerHeight - pad && above >= pad;
  selectMenuEl.classList.toggle("is-above", placeAbove);
  selectMenuEl.style.left = `${Math.round(left)}px`;
  selectMenuEl.style.top = `${Math.round(placeAbove ? above : Math.min(below, window.innerHeight - menuHeight - pad))}px`;
}

function setSelectActive(index, { scroll = true } = {}) {
  if (!openSelectState || !selectMenuEl) return;
  const items = [...selectMenuEl.children];
  if (!items.length) return;
  const next = Math.max(0, Math.min(items.length - 1, index));
  openSelectState.index = next;
  items.forEach((item, i) => item.classList.toggle("is-active", i === next));
  const active = items[next];
  if (active) {
    openSelectState.host.setAttribute("aria-activedescendant", active.id);
    if (scroll) active.scrollIntoView({ block: "nearest" });
  }
}

function chooseSelectOption(host, index) {
  const option = host._options()[index];
  if (!option) return;
  const previous = host.value;
  host._value = option.value;
  host._render();
  closeSelectMenu({ focusHost: true });
  if (previous !== option.value) {
    host.dispatchEvent(new Event("input", { bubbles: true }));
    host.dispatchEvent(new Event("change", { bubbles: true }));
  }
}

function onSelectMenuKeyDown(event) {
  if (!openSelectState) return;
  const { host, index } = openSelectState;
  const options = host._options();
  if (event.key === "Escape") {
    event.preventDefault();
    event.stopPropagation();
    closeSelectMenu({ focusHost: true });
  } else if (event.key === "Tab") {
    closeSelectMenu();
  } else if (event.key === "ArrowDown") {
    event.preventDefault();
    event.stopPropagation();
    setSelectActive(index + 1);
  } else if (event.key === "ArrowUp") {
    event.preventDefault();
    event.stopPropagation();
    setSelectActive(index - 1);
  } else if (event.key === "Home") {
    event.preventDefault();
    event.stopPropagation();
    setSelectActive(0);
  } else if (event.key === "End") {
    event.preventDefault();
    event.stopPropagation();
    setSelectActive(options.length - 1);
  } else if (event.key === "Enter" || event.key === " ") {
    event.preventDefault();
    event.stopPropagation();
    chooseSelectOption(host, index);
  } else if (event.key.length === 1 && !event.ctrlKey && !event.metaKey && !event.altKey) {
    const now = Date.now();
    selectTypeahead = (now - selectTypeaheadAt < 700 ? selectTypeahead : "") + event.key.toLowerCase();
    selectTypeaheadAt = now;
    const match = options.findIndex((option) => option.label.toLowerCase().startsWith(selectTypeahead));
    if (match >= 0) {
      event.preventDefault();
      setSelectActive(match);
    }
  }
}

function openSelectFor(host, { fromEnd = false } = {}) {
  if (host.hasAttribute("disabled")) return;
  const options = host._options();
  if (!options.length) return;
  if (openSelectState) closeSelectMenu();
  const menu = getSelectMenu();
  const selectedValue = host.value;
  let selectedIndex = options.findIndex((option) => option.value === selectedValue);
  if (selectedIndex < 0) selectedIndex = fromEnd ? options.length - 1 : 0;
  menu.replaceChildren(
    ...options.map((option, index) => {
      const item = h(
        "button",
        {
          class: `app-select-option${option.value === selectedValue ? " is-selected" : ""}`,
          type: "button",
          role: "option",
          id: `app-select-option-${index}`,
          "data-value": option.value,
          "aria-selected": option.value === selectedValue ? "true" : "false",
        },
        option.label,
      );
      item.addEventListener("click", () => chooseSelectOption(host, index));
      item.addEventListener("pointerenter", () => setSelectActive(index, { scroll: false }));
      return item;
    }),
  );
  openSelectState = { host, index: selectedIndex };
  host.setAttribute("aria-expanded", "true");
  menu.classList.remove("is-open", "is-above");
  menu.style.left = "0px";
  menu.style.top = "0px";
  menu.style.minWidth = `${Math.max(80, Math.round(host.getBoundingClientRect().width))}px`;
  positionSelectMenu();
  setSelectActive(selectedIndex, { scroll: false });
  void menu.offsetWidth;
  menu.classList.add("is-open");
  document.addEventListener("pointerdown", onSelectOutside, true);
  document.addEventListener("keydown", onSelectMenuKeyDown, true);
  window.addEventListener("resize", onSelectViewportChange);
  window.addEventListener("scroll", onSelectViewportChange, true);
}

class AppSelect extends HTMLElement {
  constructor() {
    super();
    this._value = null;
    this._labelEl = null;
    this._ready = false;
  }

  connectedCallback() {
    if (!this.hasAttribute("role")) this.setAttribute("role", "combobox");
    if (!this.hasAttribute("tabindex")) this.setAttribute("tabindex", "0");
    if (!this.hasAttribute("aria-haspopup")) this.setAttribute("aria-haspopup", "listbox");
    if (!this.hasAttribute("aria-expanded")) this.setAttribute("aria-expanded", "false");
    if (!this._ready) {
      this._ready = true;
      this.addEventListener("click", (event) => {
        if (this.hasAttribute("disabled")) return;
        event.preventDefault();
        if (openSelectState?.host === this) closeSelectMenu();
        else openSelectFor(this);
      });
      this.addEventListener("keydown", (event) => {
        if (openSelectState?.host === this || this.hasAttribute("disabled")) return;
        if (event.key === "Enter" || event.key === " " || event.key === "ArrowDown" || event.key === "ArrowUp") {
          event.preventDefault();
          openSelectFor(this, { fromEnd: event.key === "ArrowUp" });
        }
      });
    }
    this._render();
  }

  disconnectedCallback() {
    if (openSelectState?.host === this) closeSelectMenu();
  }

  append(...nodes) {
    super.append(...nodes);
    if (nodes.some((node) => node && node.tagName === "OPTION")) this._render();
  }

  replaceChildren(...nodes) {
    super.replaceChildren(...nodes);
    this._value = null;
    this._render();
  }

  _options() {
    return [...this.children]
      .filter((child) => child.tagName === "OPTION")
      .map((child) => ({
        value: child.hasAttribute("value") ? child.getAttribute("value") : child.textContent,
        label: child.textContent || "",
        selected: child.hasAttribute("selected"),
      }));
  }

  _selectedOption() {
    const options = this._options();
    if (this._value != null) return options.find((option) => option.value === this._value) || null;
    return options.find((option) => option.selected) || options[0] || null;
  }

  _ensureLabel() {
    if (!this._labelEl) this._labelEl = h("span", { class: "app-select-value" });
    if (this._labelEl.parentNode !== this) this.appendChild(this._labelEl);
    return this._labelEl;
  }

  _render() {
    const selected = this._selectedOption();
    this._ensureLabel().textContent = selected ? selected.label : "";
  }

  get value() {
    if (this._value != null) return this._selectedOption() ? this._value : "";
    const selected = this._selectedOption();
    return selected ? selected.value : "";
  }

  set value(next) {
    const value = String(next ?? "");
    this._value = this._options().some((option) => option.value === value) ? value : "";
    this._render();
  }

  get disabled() {
    return this.hasAttribute("disabled");
  }

  set disabled(next) {
    this.toggleAttribute("disabled", Boolean(next));
  }
}

if (!customElements.get("app-select")) customElements.define("app-select", AppSelect);

export function badge(text, tone = "neutral", { dot = false, iconName = null, title = "" } = {}) {
  return h(
    "span",
    { class: `badge tone-${tone}`, title: title || null },
    dot ? h("span", { class: "badge-dot" }) : null,
    iconName ? icon(iconName, { size: 12 }) : null,
    h("span", {}, text),
  );
}

export function button(label, opts = {}) {
  const {
    iconName = null,
    onClick = null,
    variant = "default",
    size = "md",
    title = "",
    type = "button",
    disabled = false,
    className = "",
  } = opts;
  return h(
    "button",
    {
      class: `btn btn-${variant} btn-${size} ${className}`.trim(),
      type,
      title: title || null,
      disabled: disabled || null,
      onclick: onClick,
    },
    iconName ? icon(iconName, { size: size === "sm" ? 14 : 15 }) : null,
    label ? h("span", {}, label) : null,
  );
}

export function iconButton(iconName, { label, onClick, variant = "default", size = "md", disabled = false } = {}) {
  return h(
    "button",
    {
      class: `btn btn-${variant} btn-${size} btn-icon`,
      type: "button",
      title: label,
      "aria-label": label,
      disabled: disabled || null,
      onclick: onClick,
    },
    icon(iconName, { size: size === "sm" ? 14 : 16 }),
  );
}

export function levelBadge(value, fallback = "—") {
  const level = typeof value === "object" && value !== null ? value.level : value;
  const text = levelLabel(level, fallback);
  const tone = LEVEL_TONES[level] || "neutral";
  return badge(text, tone);
}

const LEVEL_WEIGHT = {
  high: 3,
  medium: 2,
  low: 1,
  now: 3,
  small_job: 2,
  considerable_job: 1,
  not_viable_today: 0,
  uncertain: 0,
  insufficient: 0,
  disputed: 1,
};

export function levelMeter(value, { showLabel = true } = {}) {
  const level = typeof value === "object" && value !== null ? value.level : value;
  const weight = LEVEL_WEIGHT[level] ?? 0;
  const tone = LEVEL_TONES[level] || "neutral";
  return h(
    "span",
    { class: "meter", title: levelLabel(level) },
    h(
      "span",
      { class: `meter-bars tone-${tone}`, "aria-hidden": "true" },
      [0, 1, 2].map((index) => h("span", { class: `meter-bar${index < weight ? " is-on" : ""}` })),
    ),
    showLabel ? h("span", { class: "meter-label" }, levelLabel(level)) : null,
  );
}

export function paragraphs(text, className = "") {
  const value = String(text || "").trim();
  if (!value) return h("div", { class: `paragraphs ${className}` });
  const chunks = value.split(/\n\s*\n/).map((part) => part.trim()).filter(Boolean);
  return h(
    "div",
    { class: `paragraphs ${className}` },
    chunks.map((chunk) => h("p", {}, chunk)),
  );
}

export function field(label, control, hint = "") {
  return h(
    "label",
    { class: "form-field" },
    h("span", { class: "form-label" }, label),
    control,
    hint ? h("span", { class: "form-hint" }, hint) : null,
  );
}

export function emptyState(iconName, title, text = "", action = null) {
  return h(
    "div",
    { class: "empty-state" },
    h("div", { class: "empty-icon" }, icon(iconName, { size: 24 })),
    h("h3", {}, title),
    text ? h("p", {}, text) : null,
    action,
  );
}

export function loadingBlock(text = "Loading…") {
  return h(
    "div",
    { class: "loading-block" },
    h("span", { class: "spinner", "aria-hidden": "true" }),
    h("span", {}, text),
  );
}

export function pageHeader({ eyebrow = "", title, subtitle = "", actions = [] }) {
  return h(
    "header",
    { class: "page-head" },
    h(
      "div",
      { class: "page-head-text" },
      eyebrow ? h("div", { class: "eyebrow" }, eyebrow) : null,
      h("h1", {}, title),
      subtitle ? h("p", { class: "page-sub" }, subtitle) : null,
    ),
    actions && actions.length ? h("div", { class: "page-actions" }, actions) : null,
  );
}

export function sectionCard(title, { iconName = null, subtitle = "", actions = [], className = "", bodyClass = "" } = {}, ...body) {
  return h(
    "section",
    { class: `card ${className}`.trim() },
    title || actions.length
      ? h(
          "div",
          { class: "section-head" },
          h(
            "div",
            { class: "section-head-text" },
            h("h2", { class: "section-title" }, iconName ? icon(iconName, { size: 16 }) : null, title),
            subtitle ? h("p", { class: "section-sub" }, subtitle) : null,
          ),
          actions.length ? h("div", { class: "section-actions" }, actions) : null,
        )
      : null,
    h("div", { class: bodyClass || "section-body" }, ...body),
  );
}

export function statTile({ label, value, hint = "", iconName = null, tone = "neutral", onClick = null }) {
  return h(
    onClick ? "button" : "div",
    {
      class: `stat-tile${onClick ? " is-clickable" : ""}`,
      type: onClick ? "button" : null,
      onclick: onClick,
    },
    h(
      "div",
      { class: "stat-tile-top" },
      h("span", { class: "stat-label" }, label),
      iconName ? h("span", { class: `stat-icon tone-${tone}` }, icon(iconName, { size: 16 })) : null,
    ),
    h("div", { class: "stat-value" }, value),
    hint ? h("div", { class: "stat-hint" }, hint) : null,
  );
}

// Toasts
export function toast(message, tone = "info", ms = 4200) {
  const root = document.getElementById("toast-root");
  if (!root) return;
  const iconName = { success: "CircleCheck", error: "CircleAlert", warn: "TriangleAlert", info: "Info" }[tone] || "Info";
  const node = h(
    "div",
    { class: `toast tone-${tone}`, role: tone === "error" ? "alert" : "status" },
    icon(iconName, { size: 17 }),
    h("span", { class: "toast-msg" }, message),
    h("button", { class: "toast-close", type: "button", "aria-label": "Close", onclick: () => node.remove() }, icon("X", { size: 14 })),
  );
  root.append(node);
  setTimeout(() => {
    node.classList.add("is-leaving");
    setTimeout(() => node.remove(), 250);
  }, ms);
}

// Modals
const overlayClosers = new Set();

export function closeAllOverlays() {
  closeSelectMenu();
  for (const close of [...overlayClosers]) close();
}

function overlayCloseDelay(ms) {
  return window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ? 0 : ms;
}

function openOverlay(content, { onClose = null, className = "" } = {}) {
  const root = document.getElementById("overlay-root");
  const previousFocus = document.activeElement;
  const overlay = h("div", { class: `overlay ${className}`.trim() }, content);
  let closed = false;
  const close = () => {
    if (closed) return;
    closed = true;
    overlayClosers.delete(close);
    document.removeEventListener("keydown", onKey);
    overlay.classList.add("is-closing");
    const finish = () => {
      overlay.remove();
      if (previousFocus && typeof previousFocus.focus === "function") previousFocus.focus();
      if (onClose) onClose();
    };
    const delay = overlayCloseDelay(220);
    if (delay) setTimeout(finish, delay);
    else finish();
  };
  overlayClosers.add(close);
  const onKey = (event) => {
    if (event.key === "Escape") close();
  };
  overlay.addEventListener("mousedown", (event) => {
    if (event.target === overlay) close();
  });
  document.addEventListener("keydown", onKey);
  root.append(overlay);
  overlay.querySelector("[data-autofocus]")?.focus();
  return { close, overlay };
}

export function openModal({ title, subtitle = "", content, actions = [], size = "md", onClose = null }) {
  const closeBtn = iconButton("X", { label: "Close", size: "sm", onClick: () => close() });
  const modal = h(
    "div",
    { class: `modal modal-${size}`, role: "dialog", "aria-modal": "true" },
    h(
      "div",
      { class: "modal-head" },
      h("div", {}, h("h2", {}, title), subtitle ? h("p", { class: "section-sub" }, subtitle) : null),
      closeBtn,
    ),
    h("div", { class: "modal-body" }, content),
    actions.length ? h("div", { class: "modal-foot" }, actions) : null,
  );
  const { close, overlay } = openOverlay(h("div", { class: "modal-backdrop" }), { onClose });
  // The actual backdrop is the overlay; the modal is centered with CSS.
  overlay.append(modal);
  return { close, modal, overlay };
}

export function confirmDialog({ title, message, confirmLabel = "Confirm", cancelLabel = "Cancel", tone = "danger", iconName = "TriangleAlert" }) {
  return new Promise((resolve) => {
    let settled = false;
    const finish = (value) => {
      if (settled) return;
      settled = true;
      close();
      resolve(value);
    };
    const content = h(
      "div",
      { class: "confirm-body" },
      h("div", { class: `confirm-icon tone-${tone}` }, icon(iconName, { size: 22 })),
      h("p", {}, message),
    );
    const { close } = openModal({
      title,
      content,
      onClose: () => {
        if (!settled) {
          settled = true;
          resolve(false);
        }
      },
      actions: [
        button(cancelLabel, { onClick: () => finish(false), variant: "ghost" }),
        button(confirmLabel, {
          onClick: () => finish(true),
          variant: tone === "danger" ? "danger" : "primary",
          iconName: iconName,
        }),
      ],
    });
  });
}

export function openDrawer({ title = "", subtitle = "", content, actions = [], width = 560, onClose = null }) {
  const previousFocus = document.activeElement;
  const panel = h("aside", { class: "drawer", style: { "--drawer-w": `${width}px` }, role: "dialog", "aria-modal": "true" });
  const closeBtn = iconButton("X", { label: "Close", onClick: () => close() });
  const head = h(
    "div",
    { class: "drawer-head" },
    h("div", { class: "drawer-head-text" }, h("h2", {}, title), subtitle ? h("p", { class: "section-sub" }, subtitle) : null),
    closeBtn,
  );
  const body = h("div", { class: "drawer-body" }, content);
  const foot = actions.length ? h("div", { class: "drawer-foot" }, actions) : null;
  panel.append(head, body, foot);
  const backdrop = h("div", { class: "drawer-backdrop" });
  const overlay = h("div", { class: "overlay drawer-overlay" }, backdrop, panel);
  const root = document.getElementById("overlay-root");
  let closed = false;
  const close = () => {
    if (closed) return;
    closed = true;
    overlayClosers.delete(close);
    document.removeEventListener("keydown", onKey);
    overlay.classList.add("is-closing");
    const finish = () => {
      overlay.remove();
      if (previousFocus && typeof previousFocus.focus === "function") previousFocus.focus();
      if (onClose) onClose();
    };
    const delay = overlayCloseDelay(220);
    if (delay) setTimeout(finish, delay);
    else finish();
  };
  overlayClosers.add(close);
  const onKey = (event) => {
    if (event.key === "Escape") close();
  };
  backdrop.addEventListener("click", close);
  document.addEventListener("keydown", onKey);
  root.append(overlay);
  requestAnimationFrame(() => overlay.classList.add("is-open"));
  return {
    close,
    panel,
    body,
    setTitle(nextTitle, nextSubtitle = "") {
      head.replaceChildren(
        h("div", { class: "drawer-head-text" }, h("h2", {}, nextTitle), nextSubtitle ? h("p", { class: "section-sub" }, nextSubtitle) : null),
        closeBtn,
      );
    },
  };
}

export async function copyToClipboard(text, okMessage = "Copied to clipboard.") {
  try {
    await navigator.clipboard.writeText(text);
    toast(okMessage, "success");
  } catch {
    toast("Could not copy to clipboard.", "error");
  }
}

// Progressive text
export function infoMark(text) {
  const label = String(text || "").trim();
  if (!label) return null;
  return h(
    "span",
    {
      class: "info-mark",
      tabindex: "0",
      "data-tooltip": label,
      "aria-label": label,
      title: null,
    },
    "i",
  );
}

function appendInfo(target, text) {
  const value = String(text || "").trim();
  if (!target || !value) return;
  if (target.querySelector?.(":scope > .info-mark")) return;
  const mark = infoMark(value);
  if (mark) target.append(mark);
}

export function progressiveText(root) {
  if (!root) return;

  root.querySelectorAll(".form-field").forEach((fieldEl) => {
    const hint = fieldEl.querySelector(":scope > .form-hint");
    const label = fieldEl.querySelector(":scope > .form-label");
    if (hint && label) {
      appendInfo(label, hint.textContent);
      hint.remove();
    }
  });

  root.querySelectorAll(".checkbox-field").forEach((fieldEl) => {
    const small = fieldEl.querySelector("small");
    const strong = fieldEl.querySelector("strong");
    if (small && strong) {
      appendInfo(strong, small.textContent);
      small.remove();
    }
  });

  root.querySelectorAll(".form-head").forEach((head) => {
    const p = head.querySelector("p");
    const title = head.querySelector("h2, h3");
    if (p && title) {
      appendInfo(title, p.textContent);
      p.remove();
    }
  });

  root.querySelectorAll(".model-setting-title").forEach((box) => {
    const desc = box.querySelector("span");
    const title = box.querySelector("strong");
    if (desc && title) {
      appendInfo(title, desc.textContent);
      desc.remove();
    }
  });

  root.querySelectorAll(".pipeline-step").forEach((step) => {
    const title = step.querySelector("strong");
    const desc = step.querySelector("div > span");
    if (title && desc) {
      appendInfo(title, desc.textContent);
      desc.remove();
    }
  });

  root.querySelectorAll(".card").forEach((card) => {
    const title = card.querySelector(".section-title");
    if (!title) return;
    const pieces = [];
    const sub = card.querySelector(".section-sub");
    if (sub) pieces.push(sub.textContent);
    const muted = [...card.querySelectorAll(":scope > .section-body > p.muted, .catalog-cta-text")];
    for (const p of muted) pieces.push(p.textContent);
    const caption = card.querySelector(".matrix-caption");
    if (caption) pieces.push(caption.textContent);
    const inboxHint = card.querySelector(".inbox-add-actions .form-hint");
    if (inboxHint) pieces.push(inboxHint.textContent);
    appendInfo(title, pieces.map((piece) => String(piece || "").trim()).filter(Boolean).join(" "));
    sub?.remove();
    muted.forEach((p) => p.remove());
    caption?.remove();
    inboxHint?.remove();
  });

  root.querySelectorAll(".form-hint").forEach((hint) => hint.remove());
}

// Custom tooltips: replaces native title attributes with a single theme-aware popup.
let tooltipReady = false;

export function initCustomTooltips() {
  if (tooltipReady) return;
  tooltipReady = true;

  const tip = h("div", { class: "custom-tooltip", id: "custom-tooltip", role: "tooltip" });
  document.body.append(tip);

  let current = null;
  let showTimer = null;

  function convert(el) {
    if (!(el instanceof Element)) return;
    if (el.hasAttribute("title")) {
      const text = el.getAttribute("title");
      el.removeAttribute("title");
      if (text) el.setAttribute("data-tooltip", text);
    }
    el.querySelectorAll?.("[title]").forEach((node) => {
      const text = node.getAttribute("title");
      node.removeAttribute("title");
      if (text) node.setAttribute("data-tooltip", text);
    });
  }

  function position(el) {
    const rect = el.getBoundingClientRect();
    tip.style.left = "0px";
    tip.style.top = "0px";
    const tipRect = tip.getBoundingClientRect();
    let left = rect.left + rect.width / 2 - tipRect.width / 2;
    left = Math.max(8, Math.min(left, window.innerWidth - tipRect.width - 8));
    let top = rect.top - tipRect.height - 9;
    let placement = "top";
    if (top < 8) {
      top = rect.bottom + 9;
      placement = "bottom";
    }
    const maxLeft = Math.max(8, window.innerWidth - tipRect.width - 8);
    const maxTop = Math.max(8, window.innerHeight - tipRect.height - 8);
    tip.style.left = `${Math.round(Math.max(8, Math.min(left, maxLeft)))}px`;
    tip.style.top = `${Math.round(Math.max(8, Math.min(top, maxTop)))}px`;
    tip.dataset.placement = placement;
  }

  function hide() {
    if (showTimer) clearTimeout(showTimer);
    showTimer = null;
    if (current) current.removeAttribute("aria-describedby");
    current = null;
    tip.classList.remove("is-visible");
  }

  function show(el) {
    const text = el.getAttribute("data-tooltip");
    if (!text) return;
    current = el;
    tip.textContent = text;
    el.setAttribute("aria-describedby", "custom-tooltip");
    tip.classList.add("is-visible");
    position(el);
  }

  function schedule(el) {
    if (!el) return;
    if (el.hasAttribute("title")) convert(el);
    const text = el.getAttribute("data-tooltip");
    if (!text) return;
    if (current === el && tip.classList.contains("is-visible")) return;
    hide();
    showTimer = setTimeout(() => show(el), 280);
  }

  function targetFrom(event) {
    return event.target instanceof Element ? event.target.closest("[data-tooltip], [title]") : null;
  }

  document.addEventListener("mouseover", (event) => {
    const el = targetFrom(event);
    if (el && el !== current) schedule(el);
  });

  document.addEventListener("mouseout", (event) => {
    const from = targetFrom(event);
    const to = event.relatedTarget instanceof Element ? event.relatedTarget.closest("[data-tooltip], [title]") : null;
    if (from && from !== to) hide();
  });

  document.addEventListener("focusin", (event) => {
    const el = targetFrom(event);
    if (el) schedule(el);
  });

  document.addEventListener("focusout", hide);
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") hide();
  });
  window.addEventListener("scroll", () => {
    if (current) position(current);
  }, true);
  window.addEventListener("resize", hide);

  convert(document.body);
  const observer = new MutationObserver((mutations) => {
    for (const mutation of mutations) {
      for (const node of mutation.addedNodes) convert(node);
    }
  });
  observer.observe(document.body, { childList: true, subtree: true });
}
