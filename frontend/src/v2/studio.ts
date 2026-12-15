// Layer Studio (left sidebar): Quick Views, the Visible Now stack (opacity, order, only, ×),
// Layered / Overlaps only, and the 5 human-group catalogue with search.
import { byId, clear } from "../dom";
import { compact } from "./format";
import { byLayerId, byLensId, LAYERS, LENSES, PILLARS, SHADE_IDS, type LayerDef } from "./catalog";
import type { V2Map } from "./map";
import type { V2Dataset } from "./api";
import { formatLayerLabel } from "./pillars";
import { toast, update, view } from "./state";
import { h, swatch } from "./ui";
import { moveLayer, withLayer } from "./urlstate";

let map: V2Map;
let datasets = new Map<string, V2Dataset>();
let search = "";

export function setStudioDatasets(rows: V2Dataset[]) {
  datasets = new Map(rows.map((d) => [d.dataset_id, d]));
  renderCatalog();
}

export function setupStudio(m: V2Map) {
  map = m;
  byId<HTMLInputElement>("layer-search").addEventListener("input", (e) => {
    search = (e.target as HTMLInputElement).value;
    renderCatalog();
  });
  byId("mode-stack").addEventListener("click", () => update({ mode: "stack" }));
  byId("mode-overlap").addEventListener("click", () => update({ mode: "overlap" }));
  byId("hide-all").addEventListener("click", () => {
    update({ layers: [], lens: null });
    toast("All layers hidden");
  });
}

export function toggleLayer(id: string, on?: boolean) {
  const has = view.layers.includes(id);
  const want = on ?? !has;
  if (want === has) return;
  const l = byLayerId.get(id);
  if (want) {
    const removed = view.layers.filter((x) => SHADE_IDS.has(id) && SHADE_IDS.has(x) && x !== id);
    update({ layers: withLayer(view.layers, id, SHADE_IDS), lens: null });
    toast(
      removed.length
        ? `${l?.name ?? id} on (replaces ${byLayerId.get(removed[0])?.name ?? removed[0]}: one country shade at a time)`
        : `${l?.name ?? id} on`,
    );
  } else {
    update({ layers: view.layers.filter((x) => x !== id), lens: null });
    toast(`${l?.name ?? id} off`);
  }
}

export function applyLens(id: string) {
  const lens = byLensId.get(id);
  if (!lens) return;
  const opacity: Record<string, number> = { ...view.opacity };
  for (const l of lens.layers) delete opacity[l];
  Object.assign(opacity, lens.opacity ?? {});
  update({ lens: id, layers: [...lens.layers], opacity, mode: "stack" });
  toast(`Quick view: ${lens.name}`);
}

export function renderStudio() {
  renderLenses();
  renderStack();
  renderCatalog();
}

function renderLenses() {
  const grid = byId("lens-grid");
  clear(grid);
  for (const lens of LENSES) {
    const active = view.lens === lens.id;
    grid.append(
      h(
        "button",
        {
          type: "button",
          class: `lens ${active ? "is-active" : ""}`,
          "aria-pressed": String(active),
          "aria-description": lens.desc,
          title: lens.desc,
          "data-lens": lens.id,
          onclick: () => applyLens(lens.id),
        },
        h("span", { class: "lens-name" }, lens.name),
      ),
    );
  }
}

/** Short state of a layer that is not drawn (shown as a small tag with the full text as title). */
function availability(l: LayerDef): { short: string; long: string } | null {
  const a = map?.availability.get(l.id);
  if (a === "no-tiles") return { short: "No tiles", long: "No map tiles for this layer" };
  if (a === "loading") return { short: "…", long: "Loading" };
  return null;
}
function availDot(l: LayerDef) {
  const a = availability(l);
  return a ? h("span", { class: "avail-dot", title: a.long, role: "img", "aria-label": a.long }) : null;
}
function availTag(l: LayerDef) {
  const a = availability(l);
  return a
    ? h(
        "span",
        { class: "avail-tag", title: a.long },
        h("span", { "aria-hidden": "true" }, a.short),
        h("span", { class: "sr-only" }, a.long),
      )
    : null;
}

const ICON = {
  up: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 19V5M6 11l6-6 6 6"/></svg>',
  down: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M6 13l6 6 6-6"/></svg>',
  opacity:
    '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8"/><path d="M12 4a8 8 0 0 1 0 16z" fill="currentColor"/></svg>',
  only: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="3" fill="currentColor"/><circle cx="12" cy="12" r="8"/></svg>',
  close: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 7l10 10M17 7L7 17"/></svg>',
  info: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.5"/></svg>',
};
function iconBtn(icon: keyof typeof ICON, label: string, onclick: () => void, extra: Record<string, unknown> = {}) {
  const b = h("button", { type: "button", class: "ico-btn", "aria-label": label, title: label, onclick, ...extra });
  b.innerHTML = ICON[icon];
  return b;
}

/** Layers whose opacity row is open. */
const opOpen = new Set<string>();

function renderStack() {
  const list = byId("stack-list");
  clear(list);
  byId("stack-count").textContent = String(view.layers.length);
  // The folded studio's button says how many layers are on, so the folded state hides nothing.
  const openLabel = document.querySelector("#studio-open span");
  if (openLabel) openLabel.textContent = view.layers.length ? `Layers (${view.layers.length})` : "Layers";
  byId("mode-stack").setAttribute("aria-pressed", String(view.mode === "stack"));
  byId("mode-overlap").setAttribute("aria-pressed", String(view.mode === "overlap"));
  if (!view.layers.length) {
    list.append(h("li", { class: "stack-empty" }, "No layers visible. Pick a quick view or turn on layers below."));
    return;
  }
  view.layers.forEach((id, i) => {
    const l = byLayerId.get(id);
    if (!l) return;
    const op = view.opacity[id] ?? l.opacity;
    const sliderId = `op-${id}`;
    const opRowId = `oprow-${id}`;
    const open = opOpen.has(id);
    const opRow = h("div", { class: "stack-op", id: opRowId, hidden: !open });
    const input = h("input", {
      type: "range",
      id: sliderId,
      min: 10,
      max: 100,
      step: 5,
      value: op,
      class: "range",
      "aria-valuetext": `${op}%`,
    });
    const out = h("output", { for: sliderId, class: "op-val" }, `${op}%`);
    input.addEventListener("input", () => {
      out.textContent = `${input.value}%`;
      input.setAttribute("aria-valuetext", `${input.value}%`);
      update({ opacity: { ...view.opacity, [id]: Number(input.value) } });
    });
    opRow.append(h("label", { for: sliderId, class: "op-label" }, `Opacity of ${l.name}`), input, out);
    const opBtn = iconBtn(
      "opacity",
      `Opacity of ${l.name} (${op}%)`,
      () => {
        if (opOpen.has(id)) opOpen.delete(id);
        else opOpen.add(id);
        const nowOpen = opOpen.has(id);
        opRow.hidden = !nowOpen;
        opBtn.setAttribute("aria-expanded", String(nowOpen));
        if (nowOpen) input.focus();
      },
      { "aria-expanded": String(open), "aria-controls": opRowId, "data-op": id },
    );
    const displayLabel = formatLayerLabel(l.name, l.aka);
    list.append(
      h(
        "li",
        { class: "stack-row", "data-layer": id },
        h(
          "div",
          { class: "stack-top" },
          swatch(map.swatch(id), l.shape),
          h("span", { class: "stack-name", title: displayLabel }, displayLabel),
          availDot(l),
          h(
            "span",
            { class: "stack-btns" },
            iconBtn("up", `Move ${l.name} up`, () => update({ layers: moveLayer(view.layers, id, -1) }), {
              disabled: i === 0,
              class: "ico-btn is-extra",
            }),
            iconBtn("down", `Move ${l.name} down`, () => update({ layers: moveLayer(view.layers, id, 1) }), {
              disabled: i === view.layers.length - 1,
              class: "ico-btn is-extra",
            }),
            iconBtn("only", `Show only ${l.name}`, () => update({ layers: [id], lens: null }), {
              class: "ico-btn is-extra",
            }),
            opBtn,
            iconBtn("close", `Hide ${l.name}`, () => toggleLayer(id, false)),
          ),
        ),
        opRow,
      ),
    );
  });
}

function stats(l: LayerDef): string {
  const d = l.datasetId
    ? datasets.get(l.datasetId)
    : l.source.type === "dataset"
      ? datasets.get(l.source.dataset)
      : undefined;
  if (!d) return "";
  const parts = [];
  if (typeof d.kept_count === "number")
    parts.push(`${compact(d.kept_count)} ${l.shape === "shade" ? "rows" : "features"}`);
  if (d.as_of) parts.push(`as of ${d.as_of}`);
  return parts.join(" · ");
}

/** Pillars the user opened or closed; others are open only when they hold a visible layer. */
const pillarChoice = new Map<string, boolean>();
const infoOpen = new Set<string>();

export function renderCatalog() {
  const box = document.getElementById("catalog");
  if (!box) return;
  clear(box);
  const q = search.trim().toLowerCase();
  const on = new Set(view.layers);
  let any = false;
  for (const p of PILLARS) {
    const items = LAYERS.filter(
      (l) => l.pillar === p.id && (!q || `${l.name} ${l.aka} ${l.desc}`.toLowerCase().includes(q)),
    );
    if (!items.length) continue;
    any = true;
    const active = items.filter((l) => on.has(l.id)).length;
    const open = !!q || (pillarChoice.get(p.id) ?? active > 0);
    const bodyId = `pillar-${p.id}`;
    const sec = h(
      "section",
      { class: "pillar" },
      h(
        "button",
        {
          type: "button",
          class: "pillar-head",
          "aria-expanded": String(open),
          "aria-controls": bodyId,
          onclick: () => {
            pillarChoice.set(p.id, !open);
            renderCatalog();
          },
        },
        h("span", { class: "chev", "aria-hidden": "true" }, open ? "▾" : "▸"),
        h("span", { class: "pillar-name" }, p.label),
        h("span", { class: `pillar-count ${active ? "has-on" : ""}` }, `${active}/${items.length}`),
      ),
    );
    const body = h("ul", { class: "pillar-body", id: bodyId, hidden: !open });
    for (const l of items) {
      const cb = h("input", {
        type: "checkbox",
        id: `cb-${l.id}`,
        class: "cb",
        "data-layer": l.id,
        checked: on.has(l.id),
      });
      cb.addEventListener("change", () => toggleLayer(l.id, cb.checked));
      const infoId = `info-${l.id}`;
      const showInfo = infoOpen.has(l.id);
      const st = stats(l);
      const a = availability(l);
      const info = h(
        "div",
        { class: "cat-info", id: infoId, hidden: !showInfo },
        h("span", { class: "cat-aka" }, l.aka),
        l.badge ? h("span", { class: "cat-badge" }, l.badge) : null,
        h("span", { class: "cat-desc" }, l.desc),
        st ? h("span", { class: "cat-stats" }, st) : null,
        a ? h("span", { class: "layer-note" }, a.long) : null,
      );
      const infoBtn = iconBtn(
        "info",
        `About ${l.name}`,
        () => {
          if (infoOpen.has(l.id)) infoOpen.delete(l.id);
          else infoOpen.add(l.id);
          info.hidden = !infoOpen.has(l.id);
          infoBtn.setAttribute("aria-expanded", String(infoOpen.has(l.id)));
        },
        { "aria-expanded": String(showInfo), "aria-controls": infoId },
      );
      const displayLabel = formatLayerLabel(l.name, l.aka);
      body.append(
        h(
          "li",
          { class: `cat-item ${on.has(l.id) ? "is-on" : ""}`, "data-cat": l.id },
          h(
            "div",
            { class: "cat-row" },
            cb,
            h(
              "label",
              { for: `cb-${l.id}`, class: "cat-label", title: displayLabel },
              swatch(map?.swatch(l.id) ?? l.color(), l.shape),
              h("span", { class: "cat-name" }, displayLabel),
            ),
            availTag(l),
            infoBtn,
          ),
          info,
        ),
      );
    }
    sec.append(body);
    box.append(sec);
  }
  if (!any) box.append(h("p", { class: "empty-box" }, `No layers match “${search}”.`));
}
