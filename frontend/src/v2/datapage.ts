// Data & Methods (/data): unified technical & transparency hub merging Sources & Licences
// (with human category filters and plain-English Quality checks) + API, MCP & GIS (/data#api).
// Its section bar (datanav.ts) also links the Methodology page (/methods) as the middle section.
// GeoJSON upload moved directly onto /map.
import { clear } from "../dom";
import {
  getDatasets,
  getJson,
  getMcpDiscovery,
  mcpCall,
  type DatasetsResponse,
  type McpCall,
  type Permissions,
  type QualityCheck,
  type V2Dataset,
} from "./api";
import { LAYERS } from "./catalog";
import { compact } from "./format";
import { GROUP_LABELS, type DatasetGroup } from "./pillars";
import { copyText, noteRelease, releaseLine, update } from "./state";
import { dataSectionNav, markDataSection } from "./datanav";
import { emptyBox, errorBox, h, loading } from "./ui";

type SortCol = "name" | "as_of" | "licence";

let root: HTMLElement;
let built = false;
let activeTab: "sources" | "api" = "sources";
let groupFilter: "all" | DatasetGroup = "all";
let searchQuery = "";
let sortState: { col: SortCol; dir: "asc" | "desc" } | null = null;
let data: DatasetsResponse | null = null;

// The four licence questions, in plain words, shown together in one "What's allowed" cell
// (2026-12-13: the table had a column each and did not fit the page). Credit ("Cite as") and the
// quality check moved into each row's Details.
const PERMS: { key: keyof Permissions; label: string; help: string }[] = [
  { key: "raw_download", label: "Download", help: "Can the original shapes be downloaded from this service?" },
  { key: "tiles", label: "On the map", help: "May the shapes be shown on the map, and at what detail?" },
  { key: "derived", label: "Figures", help: "May we publish numbers computed from it?" },
  { key: "commercial", label: "Commercial use", help: "Does the licence allow commercial use?" },
];

/** Datasets whose Details row is open (kept across sorting and filtering). */
const openDetails = new Set<string>();

/** The licence name without its explanation: "UNEP-WCMC WDPA terms of use (non-commercial)" ->
 *  "UNEP-WCMC WDPA terms of use". The full text is in the row's Details. */
function shortLicence(l: string | null | undefined): string {
  if (!l) return "Not stated";
  const cut = l.split(/\s\(|;\s|,\s|\.\s/)[0].trim();
  return cut.length > 48 ? `${cut.slice(0, 46).trimEnd()}…` : cut;
}

const PERM_TEXT: Record<string, [string, string]> = {
  allowed: ["Allowed", "ok"],
  yes: ["Yes", "ok"],
  blocked: ["Not allowed", "no"],
  no: ["No", "no"],
  capped: ["Simplified (zoom ≤ 6)", "warn"],
  check: ["Being checked", "warn"],
  capped_or_check: ["Simplified, being checked", "warn"],
  allowed_nc: ["Non-commercial only", "warn"],
  share_alike: ["Share-alike", "warn"],
  unknown: ["Unknown", "warn"],
  gdsc_only: ["For this challenge only", "warn"],
  "n/a": ["No shapes (table only)", "na"],
};

// Datasets with no shapes of their own that the map still shows by shading each country's waters.
const SHADED = new Set(LAYERS.filter((l) => l.source.type === "shade" && l.datasetId).map((l) => l.datasetId!));

const PERM_NOTE: Record<string, string> = {
  gdsc_only:
    "The licence does not allow these shapes on public web maps. The challenge organizers asked us to show them for the GDSC challenge, so they are on the map here; they come off if this tool is ever published outside the challenge.",
};

function permCell(key: keyof Permissions, v: string | null | undefined, datasetId?: string) {
  if (v === null || v === undefined || v === "") return h("span", { class: "perm perm-na" }, "Not stated");
  if (key === "tiles" && v === "n/a" && datasetId && SHADED.has(datasetId))
    return h("span", { class: "perm perm-ok" }, "Shown as country shading");
  const [text, tone] = PERM_TEXT[v] ?? [v.replace(/_/g, " "), "warn"];
  return h("span", { class: `perm perm-${tone}`, title: PERM_NOTE[v] }, PERM_NOTE[v] ? `${text} *` : text);
}

function qualityCell(d: V2Dataset) {
  const q = d.quality as
    Record<string, QualityCheck> | (QualityCheck & { categories?: Record<string, QualityCheck> }) | null | undefined;
  let fixed = 0,
    flagged = 0,
    quarantined = d.quarantined_count ?? 0;
  if (q) {
    const cats = "categories" in q && q.categories ? q.categories : (q as Record<string, QualityCheck>);
    for (const c of Object.values(cats)) {
      if (!c || typeof c !== "object") continue;
      fixed += c.fixed ?? 0;
      flagged += c.flagged ?? 0;
      if (!d.quarantined_count) quarantined += c.quarantined ?? 0;
    }
  }
  const hasCounts = typeof d.kept_count === "number";
  const headline = hasCounts
    ? `${compact(d.kept_count!)} records · passed`
    : q
      ? "Quality check passed"
      : "No check summary";

  const notes: string[] = [];
  if (fixed) notes.push(`${compact(fixed)} geometry or country-code repairs applied automatically during ingest.`);
  if (flagged)
    notes.push(`${compact(flagged)} optional fields were missing in the source and kept as empty (never zero).`);
  if (quarantined) notes.push(`${compact(quarantined)} unreadable or invalid rows excluded.`);
  if (!notes.length && (hasCounts || q)) notes.push("All records passed geometry, schema, and range checks.");

  return h("div", {}, h("span", { class: "q-head" }, headline), ...notes.map((n) => h("p", {}, n)));
}

export function renderData(el: HTMLElement) {
  root = el;
  activeTab = location.hash === "#api" ? "api" : "sources";
  if (!built) build();
  syncTab();
  if (activeTab === "sources" && data) drawTable();
}

function syncTab() {
  const bar = root.querySelector(".data-sections");
  if (bar) markDataSection(bar, activeTab);
  const srcPanel = root.querySelector<HTMLElement>("#data-tab-sources");
  const apiPanel = root.querySelector<HTMLElement>("#data-tab-api");
  if (srcPanel) srcPanel.hidden = activeTab !== "sources";
  if (apiPanel) apiPanel.hidden = activeTab !== "api";
  if (activeTab === "api" && !apiInitialized) {
    apiInitialized = true;
    void loadTools();
    void runDemo(currentDemo);
  }
}

function build() {
  built = true;
  clear(root);
  const origin = location.origin;

  const hero = h(
    "header",
    { class: "hero" },
    h("span", { class: "eyebrow" }, "Data & Methods"),
    h("h1", { id: "data-h" }, "Open data, clear methods, and one public API"),
    h(
      "p",
      { class: "hero-text" },
      "See where every figure comes from and what each licence allows, read how each figure is calculated, or connect your own AI agent, script or GIS software to the live release.",
    ),
  );

  const tabBar = dataSectionNav(activeTab, (sec) => {
    activeTab = sec === "api" ? "api" : "sources";
    syncTab();
    if (activeTab === "sources" && data) drawTable();
  });

  // Tab 1: Sources & Licences
  const filterBar = h("div", { class: "seg", role: "group", "aria-label": "Filter datasets by category" });
  const cats: ["all" | DatasetGroup, string][] = [
    ["all", "All"],
    ["protection", GROUP_LABELS.protection],
    ["ecology", GROUP_LABELS.ecology],
    ["pressure", GROUP_LABELS.pressure],
    ["governance", GROUP_LABELS.governance],
    ["reference", GROUP_LABELS.reference],
  ];
  for (const [k, label] of cats) {
    filterBar.append(
      h(
        "button",
        {
          type: "button",
          class: "seg-btn",
          "data-dfilter": k,
          "aria-pressed": String(groupFilter === k),
          onclick: () => {
            groupFilter = k;
            drawTable();
          },
        },
        label,
      ),
    );
  }

  const searchInput = h("input", {
    type: "search",
    id: "data-search",
    class: "input input-sm data-search",
    placeholder: "Filter datasets, licences or sources…",
    "aria-label": "Filter datasets",
    value: searchQuery,
    oninput: (e: Event) => {
      searchQuery = (e.target as HTMLInputElement).value;
      drawTable();
    },
  });

  const controls = h("div", { class: "data-controls" }, searchInput, filterBar);

  const sourcesTab = h(
    "div",
    { id: "data-tab-sources", "aria-labelledby": "dtab-sources", class: "section-stack" },
    h("div", { class: "panel-head" }, h("h2", {}, "Datasets, licences & quality checks"), controls),
    h("div", { class: "panel panel-flush", id: "data-table" }, loading("Loading dataset catalogue…")),
    dataStandardsStrip(),
  );

  // Tab 2: API, MCP & GIS
  const apiTab = h(
    "div",
    { id: "data-tab-api", "aria-labelledby": "dtab-api", class: "section-stack", hidden: true },
    integrationOverview(origin),
    connectSection(origin),
    playgroundSection(),
    h(
      "section",
      { class: "panel", "aria-labelledby": "tools-h" },
      h(
        "div",
        { class: "panel-head" },
        h("h2", { id: "tools-h" }, "Available MCP tools"),
        h("a", { class: "link-btn", href: "/api/docs" }, "Matching REST routes in API docs ↗"),
      ),
      h("div", { id: "tool-grid", class: "tool-grid" }, loading("Loading tools…")),
    ),
  );

  root.append(h("div", { class: "page-inner" }, hero, tabBar, sourcesTab, apiTab));
  void loadDatasets();
}

async function loadDatasets() {
  try {
    data = await getDatasets();
    noteRelease(data);
  } catch (e) {
    const box = root.querySelector<HTMLElement>("#data-table");
    if (box) {
      clear(box);
      box.append(errorBox(`Could not load the dataset list: ${(e as Error).message}`));
    }
    return;
  }
  drawTable();
}

function sortValue(d: V2Dataset, col: SortCol): string | number | null {
  switch (col) {
    case "name":
      return (d.plain_name || d.title || d.dataset_id).toLowerCase();
    case "as_of":
      return d.as_of ?? d.release_date ?? null;
    case "licence":
      return d.licence ? d.licence.toLowerCase() : null;
  }
}

function matchesSearch(d: V2Dataset, q: string): boolean {
  if (!q) return true;
  const grp = GROUP_LABELS[(d.group ?? "reference") as DatasetGroup] ?? d.group ?? "";
  const haystack = [
    d.plain_name,
    d.title,
    d.dataset_id,
    d.licence,
    d.as_of,
    d.release_date,
    grp,
    d.permissions?.attribution,
  ]
    .filter(Boolean)
    .join(" ")
    .toLowerCase();
  return haystack.includes(q);
}

function drawTable() {
  for (const b of root.querySelectorAll<HTMLButtonElement>("[data-dfilter]"))
    b.setAttribute("aria-pressed", String(b.dataset.dfilter === groupFilter));
  const box = root.querySelector<HTMLElement>("#data-table");
  if (!box || !data) return;
  clear(box);
  const q = searchQuery.trim().toLowerCase();
  const rows = data.datasets.filter((d) => (groupFilter === "all" || d.group === groupFilter) && matchesSearch(d, q));
  if (!rows.length) return void box.append(emptyBox("No datasets match this filter."));

  if (sortState) {
    const { col, dir } = sortState;
    rows.sort((a, b) => {
      const va = sortValue(a, col);
      const vb = sortValue(b, col);
      if (va === null && vb === null) return 0;
      if (va === null) return 1;
      if (vb === null) return -1;
      const cmp =
        typeof va === "number" && typeof vb === "number"
          ? va - vb
          : String(va).localeCompare(String(vb), undefined, { numeric: true });
      return dir === "asc" ? cmp : -cmp;
    });
  }

  const sortTh = (col: SortCol, label: string, defaultDir: "asc" | "desc", title?: string) => {
    const active = sortState?.col === col;
    const ariaSort = active ? (sortState!.dir === "asc" ? "ascending" : "descending") : "none";
    const indicator = active ? (sortState!.dir === "asc" ? "▲" : "▼") : "⇅";
    return h(
      "th",
      { scope: "col", "aria-sort": ariaSort, ...(title ? { title } : {}) },
      h(
        "button",
        {
          type: "button",
          class: `sort-btn${active ? " is-sorted" : ""}`,
          "data-dsort": col,
          onclick: () => {
            sortState = active ? { col, dir: sortState!.dir === "asc" ? "desc" : "asc" } : { col, dir: defaultDir };
            drawTable();
          },
        },
        h("span", {}, label),
        h("span", { class: "sort-ind", "aria-hidden": "true" }, indicator),
      ),
    );
  };

  const table = h(
    "table",
    { class: "table table-data", id: "sources-table" },
    h("caption", { class: "sr-only" }, "Data sources and licence permissions"),
    h(
      "thead",
      {},
      h(
        "tr",
        {},
        sortTh("name", "Dataset", "asc"),
        sortTh("as_of", "Updated", "desc"),
        sortTh("licence", "Licence", "asc"),
        h("th", { scope: "col", title: "What the licence lets this tool and you do" }, "What's allowed"),
        h("th", { scope: "col" }, h("span", { class: "sr-only" }, "Details")),
      ),
    ),
  );
  // One <tbody> per dataset: its row plus a Details row (credit, quality check, full licence).
  const bodies: HTMLElement[] = [];
  for (const d of rows) {
    const name = d.plain_name || d.title || d.dataset_id;
    const grp = GROUP_LABELS[(d.group ?? "reference") as DatasetGroup] ?? d.group ?? "Reference";
    const detailId = `ds-detail-${d.dataset_id}`;
    const isOpen = openDetails.has(d.dataset_id);
    const notes = PERMS.map((p) => d.permissions?.[p.key])
      .filter((v): v is string => !!v && !!PERM_NOTE[v])
      .filter((v, i, a) => a.indexOf(v) === i)
      .map((v) => PERM_NOTE[v]);
    const detail = h(
      "tr",
      { class: "ds-detail", id: detailId, hidden: !isOpen },
      h(
        "td",
        { colspan: 5 },
        h(
          "dl",
          { class: "ds-detail-grid" },
          h("dt", {}, "Cite as"),
          h("dd", {}, d.permissions?.attribution || "Not stated"),
          h("dt", {}, "Quality check"),
          h("dd", { class: "cell-q" }, qualityCell(d)),
          h("dt", {}, "Full licence"),
          h("dd", { class: "cell-lic-full" }, d.licence ?? "Not stated", ...notes.map((n) => h("p", {}, `* ${n}`))),
          h("dt", {}, "Source"),
          h(
            "dd",
            {},
            d.source_url
              ? h("a", { href: d.source_url, rel: "noopener noreferrer", target: "_blank" }, d.title ?? d.dataset_id)
              : (d.title ?? d.dataset_id),
          ),
        ),
      ),
    );
    const toggle = h(
      "button",
      {
        type: "button",
        class: "btn btn-sm ds-toggle",
        "aria-expanded": String(isOpen),
        "aria-controls": detailId,
        "aria-label": `Details for ${name}`,
        onclick: () => {
          const open = detail.hidden;
          detail.hidden = !open;
          toggle.setAttribute("aria-expanded", String(open));
          if (open) openDetails.add(d.dataset_id);
          else openDetails.delete(d.dataset_id);
        },
      },
      "Details",
    );
    bodies.push(
      h(
        "tbody",
        { "data-dataset": d.dataset_id },
        h(
          "tr",
          {},
          h(
            "th",
            { scope: "row", class: "cell-name" },
            h("span", { class: "ds-name" }, name),
            h("span", { class: "cell-sub" }, grp),
            d.status && d.status !== "available"
              ? h(
                  "span",
                  { class: "pill pill-not-available-yet" },
                  d.status === "upcoming" ? "No data" : d.status.replace(/_/g, " "),
                )
              : null,
          ),
          h("td", { class: "num" }, d.as_of ?? d.release_date ?? "—"),
          h("td", { class: "cell-lic", title: d.licence ?? undefined }, shortLicence(d.licence)),
          h(
            "td",
            { class: "cell-perms" },
            h(
              "dl",
              { class: "perm-grid" },
              ...PERMS.flatMap((p) => [
                h("dt", { title: p.help }, p.label),
                h("dd", {}, permCell(p.key, d.permissions?.[p.key] ?? null, d.dataset_id)),
              ]),
            ),
          ),
          h("td", { class: "cell-more" }, toggle),
        ),
        detail,
      ),
    );
  }
  table.append(...bodies);
  const total = data.datasets.length;
  const countText =
    rows.length === total
      ? `${rows.length} dataset${rows.length === 1 ? "" : "s"} shown`
      : `${rows.length} of ${total} datasets shown`;
  const rel = releaseLine(data);
  box.append(
    h("div", { class: "table-wrap" }, table),
    h("p", { class: "table-note" }, rel ? `${countText} · ${rel}.` : `${countText}.`),
  );
}

// ---------------------------------------------------------------- Tab 2: API, MCP & GIS

interface Demo {
  id: string;
  title: string;
  tool: string;
  args: Record<string, unknown>;
  rest: string | { method: "POST"; path: string; body: unknown };
  map: { place?: string; lens?: string; page?: "map" | "plan"; view?: string };
}

const DEMO_POLYGON = {
  type: "Feature",
  properties: { name: "Proposed reserve" },
  geometry: {
    type: "Polygon",
    coordinates: [
      [
        [178.0, -18.5],
        [179.6, -18.5],
        [179.6, -17.2],
        [178.0, -17.2],
        [178.0, -18.5],
      ],
    ],
  },
};

const DEMOS: Demo[] = [
  {
    id: "context",
    title: "Full conservation and governance profile for Fiji's waters",
    tool: "get_place_context",
    args: { place_id: "eez:8325" },
    rest: "/api/v2/context?place_id=eez:8325",
    map: { place: "eez:8325", lens: "enforcement" },
  },
  {
    id: "priorities",
    title: "Top unprotected wildlife sites under Urgent Threats weighting",
    tool: "rank_priorities",
    args: { scope: "sites", strategy: "urgent_threats", unprotected: true, limit: 5 },
    rest: "/api/v2/priorities?scope=sites&strategy=urgent_threats&unprotected=true&limit=5",
    map: { page: "plan", view: "sites" },
  },
  {
    id: "deep",
    title: "Unprotected seamounts inside seabed mining claims",
    tool: "search_deep_sea",
    args: { kind: "seamount", unprotected: true, mining: true, limit: 5 },
    rest: "/api/v2/deep-sea?kind=seamount&unprotected=true&mining=true&limit=5",
    map: { place: "highseas:all", lens: "mining" },
  },
  {
    id: "bio",
    title: "Ocean ecosystems farthest from the 30% goal",
    tool: "compare_bioregions",
    args: { kind: "all", max_pct: 0.05, sort: "pct_protected", limit: 5 },
    rest: "/api/v2/bioregions?kind=all&max_pct=0.05&sort=pct_protected&limit=5",
    map: { page: "plan", view: "ecosystems" },
  },
  {
    id: "area",
    title: "Analyse a proposed reserve drawn as GeoJSON",
    tool: "analyze_area",
    args: { geojson: DEMO_POLYGON },
    rest: { method: "POST", path: "/api/v2/analyze-area", body: { geojson: DEMO_POLYGON } },
    map: { place: "eez:8325", lens: "gaps" },
  },
  {
    id: "shade",
    title: "Rule of law for every country's waters (map shading)",
    tool: "get_choropleth",
    args: { metric_id: "wgi.rl" },
    rest: "/api/v2/choropleth?metric_id=wgi.rl",
    map: { lens: "enforcement" },
  },
];

let currentDemo = DEMOS[0];
let apiInitialized = false;

function connectSection(origin: string) {
  const snippets: Record<string, { label: string; desc: string; code: string }> = {
    mcp: {
      label: "Claude / Cursor (MCP)",
      desc: "Add this configuration to Claude Desktop, Claude Code, or Cursor for live access to every dataset, measure, and map link. No API key required.",
      code: JSON.stringify(
        { mcpServers: { "ocean-protection-gaps": { type: "http", url: `${origin}/mcp` } } },
        null,
        2,
      ),
    },
    python: {
      label: "Python / Jupyter",
      desc: "Call the same public REST endpoints from a notebook or analysis script.",
      code: `import requests
BASE = "${origin}"

# Official protection indicators
ind = requests.get(f"{BASE}/api/indicators", params={"place_id": "country:FJI"}).json()

# Wildlife value, Human use & Governance dossier
ctx = requests.get(f"{BASE}/api/v2/context", params={"place_id": "eez:8325"}).json()

# Unified priority ranking
prio = requests.get(f"{BASE}/api/v2/priorities", params={"scope": "sites", "strategy": "balanced", "limit": 10}).json()`,
    },
    gis: {
      label: "QGIS / STAC / Map tiles",
      desc: "Browse the STAC catalogue or stream cloud-native PMTiles vector layers directly into QGIS or MapLibre.",
      code: `# STAC catalogue
${origin}/stac/catalog.json
# Tile base URL and available layers
${origin}/api/tiles.json
# OpenAPI interactive docs
${origin}/api/docs`,
    },
  };
  const pre = h("pre", { class: "code", id: "snippet", tabindex: "0" });
  const desc = h("p", { class: "muted", id: "snippet-desc" });
  const tabs = h("div", { class: "subtabs subtabs-sm", role: "tablist", "aria-label": "Client setup" });
  let cur = "mcp";
  const show = (k: string) => {
    cur = k;
    pre.textContent = snippets[k].code;
    desc.textContent = snippets[k].desc;
    for (const b of tabs.querySelectorAll<HTMLButtonElement>("button"))
      b.setAttribute("aria-selected", String(b.dataset.client === k));
  };
  for (const [k, s] of Object.entries(snippets))
    tabs.append(
      h("button", { type: "button", role: "tab", class: "subtab", "data-client": k, onclick: () => show(k) }, s.label),
    );
  const sec = h(
    "section",
    { class: "panel" },
    h("div", { class: "panel-head" }, h("h2", {}, "Connect in 30 seconds"), tabs),
    h(
      "div",
      { class: "snippet-head" },
      desc,
      h(
        "button",
        {
          type: "button",
          class: "btn btn-sm",
          id: "copy-snippet",
          onclick: () => copyText(snippets[cur].code, "Copied snippet"),
        },
        "Copy snippet",
      ),
    ),
    pre,
  );
  show("mcp");
  return sec;
}

function playgroundSection() {
  const list = h("div", { class: "demo-list", role: "group", "aria-label": "Example API & MCP calls" });
  for (const d of DEMOS)
    list.append(
      h(
        "button",
        {
          type: "button",
          class: "demo",
          "data-demo": d.id,
          "aria-pressed": String(d === currentDemo),
          onclick: () => void runDemo(d),
        },
        h("span", { class: "demo-title" }, d.title),
        h("code", { class: "demo-tool" }, d.tool),
      ),
    );
  return h(
    "section",
    { class: "panel", "aria-labelledby": "pg-h" },
    h(
      "div",
      { class: "panel-head" },
      h("h2", { id: "pg-h" }, "Try it: live playground"),
      h("code", { class: "pill pill-core" }, "POST /mcp"),
    ),
    h(
      "p",
      { class: "muted" },
      "Pick a query below to execute a real MCP tool call against this server and inspect the exact JSON request and response.",
    ),
    h(
      "div",
      { class: "pg-grid" },
      list,
      h(
        "div",
        { class: "pg-out" },
        h(
          "div",
          { class: "pg-bar" },
          h("span", { class: "pg-meta", id: "pg-meta", role: "status" }, ""),
          h("button", { type: "button", class: "btn btn-sm btn-primary", id: "pg-open" }, "Open on map →"),
        ),
        h("div", { class: "pg-cols" }, codeBox("Request", "pg-req"), codeBox("Response (JSON)", "pg-res")),
        h("p", { class: "muted small", id: "pg-link" }),
      ),
    ),
  );
}

function codeBox(title: string, id: string) {
  return h(
    "div",
    { class: "code-box" },
    h(
      "div",
      { class: "code-head" },
      h("span", {}, title),
      h(
        "button",
        {
          type: "button",
          class: "mini-btn mini-text",
          onclick: () => copyText(document.getElementById(id)?.textContent ?? "", `Copied ${title.toLowerCase()}`),
        },
        "Copy",
      ),
    ),
    h("pre", { class: "code", id, tabindex: "0" }),
  );
}

const pretty = (v: unknown, max = 6000) => {
  const s = typeof v === "string" ? v : JSON.stringify(v, null, 2);
  return s.length > max ? `${s.slice(0, max)}\n… (${(s.length - max).toLocaleString("en-GB")} more characters)` : s;
};

async function runDemo(d: Demo) {
  currentDemo = d;
  for (const b of root.querySelectorAll<HTMLButtonElement>("[data-demo]"))
    b.setAttribute("aria-pressed", String(b.dataset.demo === d.id));
  const req = root.querySelector<HTMLElement>("#pg-req")!;
  const res = root.querySelector<HTMLElement>("#pg-res")!;
  const meta = root.querySelector<HTMLElement>("#pg-meta")!;
  const targetPath =
    d.map.page === "plan" ? `/plan?view=${d.map.view ?? "sites"}` : `/map${d.map.place ? `?place=${d.map.place}` : ""}`;
  root.querySelector<HTMLElement>("#pg-link")!.textContent = `View: ${location.origin}${targetPath}`;
  root.querySelector<HTMLButtonElement>("#pg-open")!.onclick = () => {
    update({
      page: d.map.page ?? "map",
      view: d.map.view ?? null,
      place: d.map.place ?? null,
      lens: null,
      at: null,
    });
    if (d.map.lens) document.dispatchEvent(new CustomEvent("v2lens", { detail: d.map.lens }));
  };
  meta.textContent = `Calling ${d.tool}…`;
  req.textContent = pretty({
    jsonrpc: "2.0",
    id: 1,
    method: "tools/call",
    params: { name: d.tool, arguments: d.args },
  });
  res.textContent = "";
  let call: McpCall | null;
  try {
    call = await mcpCall("tools/call", { name: d.tool, arguments: d.args });
  } catch {
    call = null;
  }
  if (currentDemo !== d) return;
  if (call?.ok) {
    req.textContent = pretty(call.request);
    res.textContent = pretty(call.structured ?? call.response);
    meta.textContent = `${d.tool} · ${call.ms} ms · via MCP`;
    return;
  }
  const t0 = performance.now();
  try {
    let body: unknown;
    if (typeof d.rest === "string") {
      body = await getJson(d.rest);
      req.textContent = `GET ${d.rest}`;
    } else {
      const r = await fetch(d.rest.path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(d.rest.body),
      });
      body = await r.json();
      req.textContent = `POST ${d.rest.path}\n\n${pretty(d.rest.body)}`;
    }
    res.textContent = pretty(body);
    meta.textContent = `${d.tool} · ${Math.round(performance.now() - t0)} ms · via REST`;
  } catch (e) {
    res.textContent = pretty(call?.response ?? (e as Error).message);
    meta.textContent = `${d.tool} failed: ${(e as Error).message}`;
  }
}

function integrationOverview(origin: string) {
  return h(
    "section",
    { class: "grid-3", "aria-label": "Integration options", id: "api-overview" },
    h(
      "article",
      { class: "card" },
      h("h3", {}, "AI Agents (MCP)"),
      h("p", { class: "muted small" }, "Streamable HTTP endpoint at POST /mcp for Claude, Cursor, and custom agents."),
      h(
        "div",
        { class: "card-actions" },
        h(
          "button",
          {
            type: "button",
            class: "btn btn-sm btn-primary",
            onclick: () => copyText(`${origin}/mcp`, "Copied MCP endpoint"),
          },
          "Copy MCP endpoint",
        ),
        h("a", { class: "btn btn-sm", href: "/.well-known/mcp.json" }, "Discovery JSON ↗"),
      ),
    ),
    h(
      "article",
      { class: "card" },
      h("h3", {}, "REST API (OpenAPI)"),
      h("p", { class: "muted small" }, "Public JSON endpoints under /api/* with interactive Swagger documentation."),
      h(
        "div",
        { class: "card-actions" },
        h("a", { class: "btn btn-sm btn-primary", href: "/api/docs" }, "Open API docs ↗"),
        h("a", { class: "btn btn-sm", href: "/api/openapi.json" }, "OpenAPI schema ↗"),
      ),
    ),
    h(
      "article",
      { class: "card" },
      h("h3", {}, "GIS & Map Tiles"),
      h("p", { class: "muted small" }, "Browse the STAC 1.0 catalogue or stream PMTiles vector layers directly."),
      h(
        "div",
        { class: "card-actions" },
        h("a", { class: "btn btn-sm btn-primary", href: "/stac/catalog.json" }, "STAC catalogue ↗"),
        h("a", { class: "btn btn-sm", href: "/api/tiles.json" }, "Tile config ↗"),
      ),
    ),
  );
}

function dataStandardsStrip() {
  const item = (title: string, desc: string) =>
    h("div", { class: "card card-soft" }, h("h3", {}, title), h("p", { class: "muted small" }, desc));
  return h(
    "section",
    { class: "section-stack", "aria-labelledby": "data-standards-h", id: "data-standards" },
    h("h2", { id: "data-standards-h" }, "How this data is handled"),
    h(
      "div",
      { class: "grid-3" },
      item("Pinned releases", "Every response carries the exact data release ID so analyses remain reproducible."),
      item(
        "Honest missing data",
        "Unavailable values stay empty with an explicit status; missing data is never turned into 0.",
      ),
      item(
        "Original units & uncertainty",
        "Place profiles keep native units, source years, and confidence bands without hidden composite scores.",
      ),
    ),
  );
}

async function loadTools() {
  const grid = root.querySelector<HTMLElement>("#tool-grid");
  if (!grid) return;
  const [disc, list] = await Promise.all([
    getMcpDiscovery().catch(() => null),
    mcpCall("tools/list", {}).catch(() => null),
  ]);
  const described = new Map<string, string>();
  const ls =
    (list?.response as { result?: { tools?: { name: string; description?: string }[] } } | null)?.result?.tools ?? [];
  for (const t of ls) described.set(t.name, t.description ?? "");
  const names = (disc?.tools ?? []).map((t) => (typeof t === "string" ? t : t.name));
  for (const t of disc?.tools ?? []) if (typeof t !== "string" && t.description) described.set(t.name, t.description);
  const all = [...new Set([...names, ...described.keys()])];
  clear(grid);
  if (!all.length) {
    grid.append(emptyBox("The tool directory could not be loaded."));
    return;
  }
  for (const n of all)
    grid.append(
      h(
        "div",
        { class: "tool" },
        h("code", { class: "tool-name" }, n),
        h(
          "p",
          { class: "tool-desc" },
          (described.get(n) || "").split("\n")[0] || "See the MCP tools/list for details.",
        ),
      ),
    );
}
