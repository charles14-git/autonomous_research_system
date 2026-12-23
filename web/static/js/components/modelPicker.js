// OpenRouter model picker with search, price, and context.
import { api } from "../api.js?v=18";
import { h } from "../dom.js?v=18";
import { icon } from "../icons.js?v=18";
import { button, emptyState, loadingBlock, openModal } from "../ui.js?v=18";

let cachedModels = null;

export async function openModelPicker({ title = "Choose model", subtitle = "", onPick, selected = "" }) {
  const listHost = h("div", { class: "model-picker-list" });
  const search = h("input", {
    class: "input search-input",
    type: "search",
    placeholder: "Search by ID or name: deepseek, gemini, luna…",
    "aria-label": "Search models",
  });
  const priceSelect = h(
    "app-select",
    { class: "select", "aria-label": "Price filter" },
    h("option", { value: "all" }, "Any price"),
    h("option", { value: "0.10" }, "Input ≤ $0.10 / M"),
    h("option", { value: "0.50" }, "Input ≤ $0.50 / M"),
    h("option", { value: "1.00" }, "Input ≤ $1.00 / M"),
  );
  let rows = [];
  let modalRef = null;
  let closed = false;

  function priceText(value) {
    if (value === null || value === undefined) return "variable";
    const number = Number(value);
    return Number.isFinite(number) ? `$${number.toFixed(4)}` : "variable";
  }

  function renderRows() {
    const needle = search.value.trim().toLowerCase();
    const maxPrice = priceSelect.value === "all" ? Infinity : Number(priceSelect.value);
    const filtered = rows
      .filter((row) => {
        if (maxPrice === Infinity) return true;
        return row.prompt_usd_per_million !== null && row.prompt_usd_per_million !== undefined && row.prompt_usd_per_million <= maxPrice;
      })
      .filter((row) => !needle || row.id.toLowerCase().includes(needle) || String(row.name || "").toLowerCase().includes(needle))
      .slice(0, 120);
    if (!filtered.length) {
      listHost.replaceChildren(emptyState("Search", "No matching models", "Try another name or widen the price filter."));
      return;
    }
    listHost.replaceChildren(
      h(
        "div",
        { class: "table-scroll model-table-wrap" },
        h(
          "table",
          { class: "data-table model-table" },
          h("thead", {}, h("tr", {}, ["Model", "Input / M", "Output / M", "Context", ""].map((col) => h("th", {}, col)))),
          h(
            "tbody",
            {},
            filtered.map((row) =>
              h(
                "tr",
                { class: row.id === selected ? "is-selected" : "" },
                h("td", {}, h("div", { class: "model-id" }, row.id === selected ? icon("Check", { size: 14 }) : null, h("code", {}, row.id)), h("span", { class: "model-name" }, row.name || "")),
                h("td", { class: "num" }, priceText(row.prompt_usd_per_million)),
                h("td", { class: "num" }, priceText(row.completion_usd_per_million)),
                h("td", { class: "num" }, row.context_length ? `${Math.round(row.context_length / 1000)}k` : "—"),
                h(
                  "td",
                  {},
                  button("Use", {
                    size: "sm",
                    variant: "primary",
                    onClick: () => {
                      onPick?.(row);
                      modalRef?.close();
                    },
                  }),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }

  const content = h(
    "div",
    { class: "model-picker" },
    h("div", { class: "model-picker-filters" }, h("div", { class: "search-wrap grow" }, icon("Search", { size: 16 }), search), priceSelect),
    listHost,
  );
  search.addEventListener("input", renderRows);
  priceSelect.addEventListener("change", renderRows);
  modalRef = openModal({
    title,
    subtitle: subtitle || "Public OpenRouter catalog sorted by input price.",
    content,
    size: "xl",
    onClose: () => { closed = true; },
  });

  async function loadModels() {
    listHost.replaceChildren(loadingBlock("Fetching OpenRouter catalog…"));
    try {
      if (!cachedModels) cachedModels = (await api.models("", 1000)).models || [];
      if (closed) return;
      rows = cachedModels;
      renderRows();
      search.focus();
    } catch (error) {
      if (closed) return;
      listHost.replaceChildren(
        emptyState(
          "TriangleAlert",
          "Could not load the catalog",
          error.message || "Unknown error",
          button("Retry", { iconName: "RefreshCw", onClick: loadModels }),
        ),
      );
    }
  }

  loadModels();
}
