// Dev/test-only mock of the v2 API (docs/wiki/v2-app.md): /api/v2/*, /api/compare, /mcp and
// /.well-known/mcp.json. Contract-shaped, built from small fixtures cut from the real v2 tables
// (fixtures/v2_*.json); every other number is a deterministic fake. Marked as mock: the v2
// release id starts with "mock-".
//
// Variants: the not_available_yet state of a release built without the laptop tables (no
// deep-sea stats, bioregion protection, spatial metrics or sea grid) is served when the env
// MOCK_V2=nay is set or the request carries the cookie mock_v2=nay.
import { readdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import type { IncomingMessage, ServerResponse } from "node:http";

const FIX = join(dirname(fileURLToPath(import.meta.url)), "fixtures");
const GEO = join(dirname(fileURLToPath(import.meta.url)), "geo");
const load = <T>(f: string): T => JSON.parse(readFileSync(join(FIX, f), "utf8")) as T;

export const V2_RELEASE = "mock-v2-2026-12-11.1";

// Research briefs: the real files the backend serves (ocean_core/research_briefs), so mock and
// server never drift. Against the mock release they are always "stale" (checked elsewhere).
const BRIEFS_DIR = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "ocean_core", "research_briefs");
type BriefFile = Record<string, unknown> & {
  id: string;
  place: { place_ids: string[]; site_ids?: string[]; map?: unknown };
  numbers: unknown[];
  sources: unknown[];
  checked_release: string;
};
function loadBriefs(): BriefFile[] {
  try {
    return readdirSync(BRIEFS_DIR)
      .filter((f) => f.endsWith(".json"))
      .sort()
      .map((f) => JSON.parse(readFileSync(join(BRIEFS_DIR, f), "utf8")) as BriefFile);
  } catch {
    return [];
  }
}
// Ocean Case Files (the /play game): the real case files (ocean_core/play_cases). The mock serves
// them like GET /api/v2/cases and scores with a simple stand-in for the server's area check:
// "place" when the drawn box overlaps the expert's area, "fair" when it is under 3° a side.
const CASES_DIR = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "ocean_core", "play_cases");
type CaseFile = Record<string, unknown> & {
  id: string;
  order: number;
  title: string;
  teaser: string;
  place: { place_id: string; name: string };
  minutes: number;
  candidates: { site_id: string; name: string; hint: string }[];
  slots: Record<
    string,
    { question: string; help: string; good: string[]; good_feedback: string; weak_feedback: string }
  >;
  expert: { geometry: GeoJSON.Polygon; site_ids: string[] };
  rules: { stars?: { kind: string }[] };
  numbers: { id: string; label: string; unit: string; value: unknown }[];
  checked_release: string;
};
const STAR_LABELS: Record<string, string> = {
  sites: "Protects what matters",
  fishing_max: "Fair to fishers",
  seamounts_min: "Protects the seamounts",
  port_max: "Patrols can reach it",
  claims_max: "Keeps clear of mining claims",
  evidence: "Strong evidence",
};
const SLOT_CARDS: Record<string, string> = {
  wildlife: "ecological_value",
  human: "use_pressure",
  governance: "governance",
};
function loadCases(): CaseFile[] {
  try {
    return readdirSync(CASES_DIR)
      .filter((f) => f.endsWith(".json"))
      .sort()
      .map((f) => JSON.parse(readFileSync(join(CASES_DIR, f), "utf8")) as CaseFile);
  } catch {
    return [];
  }
}
function ringBox(g: GeoJSON.Polygon): [number, number, number, number] {
  const xs = g.coordinates[0].map((c) => c[0]);
  const ys = g.coordinates[0].map((c) => c[1]);
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}
function publicCase(c: CaseFile, release: string) {
  const box = ringBox(c.expert.geometry);
  const slots = Object.fromEntries(
    Object.entries(c.slots).map(([k, s]) => [k, { question: s.question, help: s.help, card: SLOT_CARDS[k] }]),
  );
  const pub: Record<string, unknown> = { ...c, slots, release, stale: true };
  delete pub.rules;
  delete pub.expert;
  pub.numbers = c.numbers.map(({ id, label, unit, value }) => ({ id, label, unit, value }));
  pub.star_labels = (c.rules.stars ?? [{ kind: "sites" }, { kind: "fishing_max" }, { kind: "evidence" }]).map(
    (x) => STAR_LABELS[x.kind],
  );
  pub.candidates = c.candidates.map((x, i) => ({
    ...x,
    bbox: [box[0] + i * 0.2, box[1] + i * 0.2, box[2] + i * 0.2, box[3] + i * 0.2],
    area_km2: 10000,
    protected_share: x.site_id === c.expert.site_ids[0] ? 0.0002 : 0,
  }));
  return pub;
}
function scoreCase(c: CaseFile, body: unknown) {
  const b = body as { geojson?: GeoJSON.Polygon | GeoJSON.Feature; slots?: Record<string, string | null> } | null;
  const g =
    b?.geojson && "geometry" in b.geojson ? (b.geojson.geometry as GeoJSON.Polygon) : (b?.geojson as GeoJSON.Polygon);
  if (!g || g.type !== "Polygon") return null;
  const [w, s, e, n] = ringBox(g);
  const [ew, es, ee, en] = ringBox(c.expert.geometry);
  const placeOk = w < ee && e > ew && s < en && n > es;
  const fairOk = e - w < 3 && n - s < 3;
  const slots = Object.keys(c.slots).map((k) => {
    const picked = b?.slots?.[k] ?? null;
    const good = !!picked && c.slots[k].good.includes(picked);
    return {
      slot: k,
      metric_id: picked,
      good,
      feedback: good ? c.slots[k].good_feedback : picked ? c.slots[k].weak_feedback : "This slot is still empty.",
    };
  });
  const evidenceOk = slots.every((x) => x.good);
  // Stand-in: the middle star follows the case's own kind; the real checks are in ocean_core/cases.py.
  const second = (c.rules.stars ?? [{ kind: "sites" }, { kind: "fishing_max" }])[1]?.kind ?? "fishing_max";
  const label = STAR_LABELS[second] ?? "Fair to fishers";
  const stars = [
    {
      id: "place",
      label: "Protects what matters",
      ok: placeOk,
      text: placeOk
        ? `Your park protects ${c.candidates.find((x) => c.expert.site_ids.includes(x.site_id))?.name ?? "an important wildlife area"}, which had almost no protection before.`
        : "Your park doesn't cover most of any candidate wildlife area with almost no protection. Try drawing around one of them.",
    },
    {
      id: second,
      label,
      ok: fairOk,
      text: fairOk
        ? `${label}: yes (mock check: your park is small).`
        : `${label}: not yet (mock check: your park is large).`,
    },
    {
      id: "evidence",
      label: "Strong evidence",
      ok: evidenceOk,
      text: evidenceOk
        ? "All three clues back up your choice."
        : "Some clues don't back up your choice yet. See the notes on each slot.",
    },
  ];
  return {
    status: "ok",
    case_id: c.id,
    approximate: true,
    stars,
    star_count: stars.filter((x) => x.ok).length,
    solved: stars.every((x) => x.ok),
    slots,
    area: {
      sea_km2: 19552.5,
      new_share: 0.99,
      fishing_hours_per_year: 1021.8,
      fishing_share_of_place: 0.0119,
      sites: [],
      place_pct_before: 0.009436,
      place_pct_after: 0.024372,
      place_label: c.place.name,
    },
    shortlist_site_ids: placeOk ? c.expert.site_ids : [],
    expert: c.expert,
    numbers: c.numbers.map(({ id, label, unit, value }) => ({ id, label, unit, value })),
  };
}

function briefRow(b: BriefFile, release: string) {
  return {
    id: b.id,
    title: b.title,
    question: b.question,
    case_type: b.case_type,
    place_ids: b.place.place_ids,
    site_ids: b.place.site_ids ?? [],
    map: b.place.map ?? {},
    summary: b.summary,
    researched_on: b.researched_on,
    checked_release: b.checked_release,
    review: b.review,
    stale: release !== b.checked_release,
    number_count: b.numbers.length,
    source_count: b.sources.length,
  };
}

interface MetricDef {
  metric_id: string;
  dataset_id: string;
  card: "ecological_value" | "use_pressure" | "governance";
  label: string;
  unit: string;
  direction: string;
  scope: string;
}
interface Ctx {
  metric_id: string;
  status: string;
  value: number | null;
  year: number | null;
  period: string | null;
  se: number | null;
  lower?: number | null;
  upper?: number | null;
  percentile: number | null;
  n_ranked: number | null;
  inherited_from_sovereign: boolean | null;
  note: string | null;
  source_key?: string | null;
}
interface DeepRow {
  feature_id: string;
  kind: string;
  name: string;
  iso3: string[];
  high_seas: boolean;
  area_km2?: number;
  peak_depth_m?: number | null;
  depth_m?: number | null;
  active?: boolean;
  bbox: [number, number, number, number];
}
interface BioRow {
  bioregion_id: string;
  name: string;
  kind: string;
  realm: string | null;
  area_km2: number;
  bbox: [number, number, number, number];
}

const v2Datasets = load<Record<string, unknown>[]>("v2_datasets.json");
const metricDefs = load<MetricDef[]>("v2_metrics.json");
const fijiCtx = new Map(load<Ctx[]>("v2_context_fiji.json").map((r) => [r.metric_id, r]));
const deep = load<DeepRow[]>("v2_deepsea.json");
const bioNames = load<BioRow[]>("v2_bioregions.json");
const eezGeo = JSON.parse(readFileSync(join(GEO, "eez.geojson"), "utf8")) as {
  features: { properties: { place_id: string; country_id: string; name: string; sovereigns: string } }[];
};

/** Extra places for v2 (high seas), merged into the v1 mock's place lookup. */
export const V2_PLACES = [
  {
    place_id: "highseas:all",
    kind: "highseas",
    name: "High seas (all international waters)",
    iso3: null,
    unit_ids: [] as number[],
    bbox: [-180, -85, 180, 90] as [number, number, number, number],
    parent_ids: [] as string[],
    aliases: ["international waters", "areas beyond national jurisdiction"],
  },
  {
    place_id: "highseas:north-pacific-ocean",
    kind: "highseas",
    name: "High Seas of the North Pacific Ocean",
    iso3: null,
    unit_ids: [] as number[],
    bbox: [135.77, 0, -83.46, 56.57] as [number, number, number, number],
    parent_ids: [] as string[],
    aliases: ["clarion-clipperton zone", "ccz"],
  },
  {
    place_id: "highseas:south-pacific-ocean",
    kind: "highseas",
    name: "High Seas of the South Pacific Ocean",
    iso3: null,
    unit_ids: [] as number[],
    bbox: [146.87, -60, -67.27, 0] as [number, number, number, number],
    parent_ids: [] as string[],
    aliases: [],
  },
];

// ---------------------------------------------------------------- helpers

/** Deterministic 0..1 from a string (FNV-1a). */
function rand(s: string): number {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return ((h >>> 0) % 100000) / 100000;
}

const nay = (req: IncomingMessage) =>
  process.env.MOCK_V2 === "nay" || /(?:^|;\s*)mock_v2=nay/.test(req.headers.cookie ?? "");

function send(res: ServerResponse, status: number, body: unknown) {
  res.statusCode = status;
  res.setHeader("Content-Type", "application/json");
  res.setHeader("Cache-Control", "no-store");
  res.end(JSON.stringify(body));
}
const err = (res: ServerResponse, status: number, code: string, message: string) =>
  send(res, status, { error: { code, message, hint: "" } });

/** A fake value in the metric's own range. */
function fakeValue(d: MetricDef, key: string): number {
  const r = rand(`${d.metric_id}|${key}`);
  const u = d.unit.toLowerCase();
  if (u.startsWith("share")) return Math.round(r * 1000) / 1000;
  if (u.startsWith("estimate")) return Math.round((r * 4 - 2) * 100) / 100;
  if (u.startsWith("mean score")) return Math.round((1.3 + r * 2.4) * 100) / 100;
  if (u.startsWith("score")) return Math.round(45 + r * 45);
  if (u.startsWith("1 = yes")) return r > 0.7 ? 1 : 0;
  if (u.startsWith("%")) return Math.round(r * 300) / 10;
  if (u.includes("us$")) return Math.round(800 + r * 60000);
  return Math.round(r * 100000);
}

/** Context rows for a country / EEZ place (Fiji's are real; the rest are fake). */
function countryRows(placeId: string, key: string): Ctx[] {
  const isFiji = placeId === "eez:8325" || placeId === "country:FJI";
  return metricDefs
    .filter((d) => !(placeId.startsWith("country:") && d.scope === "eez"))
    .map((d) => {
      const real = isFiji ? fijiCtx.get(d.metric_id) : undefined;
      if (real) return real;
      const missing = rand(`miss|${d.metric_id}|${key}`) < 0.08;
      const isEst = d.unit.startsWith("estimate");
      const v = fakeValue(d, key);
      return {
        metric_id: d.metric_id,
        status: missing ? "not_assessed" : "available",
        value: missing ? null : v,
        year: 2025,
        period: "2025",
        se: isEst && !missing ? Math.round((0.15 + rand(`se|${key}`) * 0.15) * 1000) / 1000 : null,
        percentile: missing ? null : Math.round(rand(`p|${d.metric_id}|${key}`) * 1000) / 10,
        n_ranked: missing ? null : 180,
        inherited_from_sovereign: placeId.startsWith("eez:") && rand(`inh|${key}`) < 0.15,
        note: null,
      };
    });
}

function metricOut(d: MetricDef, r: Partial<Ctx> & { status: string }, perCountry: unknown = null) {
  return {
    metric_id: d.metric_id,
    dataset_id: d.dataset_id,
    label: d.label,
    unit: d.unit,
    direction: d.direction,
    status: r.status,
    value: r.value ?? null,
    year: r.year ?? null,
    period: r.period ?? null,
    se: r.se ?? null,
    lower: r.lower ?? null,
    upper: r.upper ?? null,
    percentile: r.percentile ?? null,
    n_ranked: r.n_ranked ?? null,
    inherited_from_sovereign: r.inherited_from_sovereign ?? false,
    note: r.note ?? null,
    source_key: r.source_key ?? null,
    per_country: perCountry,
  };
}

const SPATIAL: MetricDef[] = [
  ["seamounts.count", "seamounts", "ecological_value", "Seamounts", "count", "neutral"],
  ["seamounts.km2", "seamounts", "ecological_value", "Seamount area", "km2", "neutral"],
  [
    "seamounts.protected_share",
    "seamounts",
    "ecological_value",
    "Share of seamount area protected",
    "share (0-1)",
    "higher_is_better",
  ],
  [
    "seamounts.mining_share",
    "seamounts",
    "use_pressure",
    "Share of seamount area in ISA exploration areas",
    "share (0-1)",
    "higher_is_worse",
  ],
  ["vents.count_active", "vents", "ecological_value", "Active hydrothermal vent fields", "count", "neutral"],
  ["vents.count_inactive", "vents", "ecological_value", "Inactive hydrothermal vent fields", "count", "neutral"],
  ["vents.protected_count", "vents", "ecological_value", "Vent fields inside MPAs/OECMs", "count", "higher_is_better"],
  [
    "vents.in_mining_claim",
    "vents",
    "use_pressure",
    "Vent fields inside ISA exploration areas",
    "count",
    "higher_is_worse",
  ],
  ["coral.km2", "coral-reefs", "ecological_value", "Warm-water coral reef area", "km2", "neutral"],
  [
    "coral.protected_share",
    "coral-reefs",
    "ecological_value",
    "Share of coral reef area protected",
    "share (0-1)",
    "higher_is_better",
  ],
  [
    "bioregions.count",
    "meow-ppow",
    "ecological_value",
    "Bioregions (MEOW/PPOW) intersecting the place",
    "count",
    "neutral",
  ],
  [
    "bioregions.under_10pct",
    "meow-ppow",
    "ecological_value",
    "Bioregions here under 10% protected",
    "count",
    "higher_is_worse",
  ],
  ["isa.claims_km2", "isa-nodules", "use_pressure", "Area of ISA exploration contracts", "km2", "higher_is_worse"],
  [
    "isa.claims_share",
    "isa-nodules",
    "use_pressure",
    "Share of the sea area in ISA exploration contracts",
    "share (0-1)",
    "higher_is_worse",
  ],
  ["isa.apei_km2", "isa-apei", "ecological_value", "Area of ISA no-mining zones (APEIs)", "km2", "neutral"],
  [
    "shipping.per_year_median",
    "shipping",
    "use_pressure",
    "Median shipping density (AIS positions per km² per year)",
    "positions per km2 per year",
    "higher_is_worse",
  ],
  ["ports.distance_km_median", "ports", "use_pressure", "Median sea distance to the nearest port", "km", "neutral"],
].map(([metric_id, dataset_id, card, label, unit, direction]) => ({
  metric_id,
  dataset_id,
  card: card as MetricDef["card"],
  label,
  unit,
  direction,
  scope: "spatial",
}));

function spatialRows(placeId: string, isNay: boolean): ReturnType<typeof metricOut>[] {
  const high = placeId.startsWith("highseas:");
  const world = placeId === "world";
  const scale = world ? 60 : high ? 15 : 1;
  return SPATIAL.map((d) => {
    if (isNay) return metricOut(d, { status: "not_available_yet", note: "needs the next data release" });
    let v: number | null;
    const r = rand(`${d.metric_id}|${placeId}`);
    const isShare = d.unit.startsWith("share");
    if (d.metric_id.startsWith("isa.") && !high && !world) v = 0;
    else if (d.metric_id.startsWith("coral.") && high) v = isShare ? null : 0;
    else if (isShare) v = Math.round(r * (d.metric_id.includes("protected") ? 0.3 : 0.4) * 1000) / 1000;
    else if (d.unit === "km2") v = Math.round(r * 50000 * scale);
    else if (d.unit === "km") v = Math.round(80 + r * (high ? 1500 : 400));
    else v = Math.round(r * 40 * scale);
    if (placeId === "eez:8325" || placeId === "country:FJI") {
      if (d.metric_id === "seamounts.count") v = 24;
      if (d.metric_id === "vents.count_active")
        v = deep.filter((x) => x.kind === "vent" && x.iso3.includes("FJI")).length;
    }
    return metricOut(d, { status: v === null ? "not_assessed" : "available", value: v, year: 2025, period: "2025" });
  });
}

function placeName(id: string, lookup: (id: string) => { name: string } | undefined) {
  return lookup(id)?.name ?? (id === "world" ? "World ocean" : id);
}

// ---------------------------------------------------------------- routes

function context(
  placeId: string,
  req: IncomingMessage,
  lookup: (id: string) => { name: string; kind: string; iso3: string | null } | undefined,
  pressure: (id: string) => unknown,
) {
  const p = lookup(placeId);
  if (!p) return null;
  const kind = p.kind;
  const isNay = nay(req);
  const byCard: Record<string, ReturnType<typeof metricOut>[]> = {
    ecological_value: [],
    use_pressure: [],
    governance: [],
  };
  for (const m of spatialRows(placeId, isNay))
    byCard[
      metricDefs.find((d) => d.metric_id === m.metric_id)?.card ??
        SPATIAL.find((d) => d.metric_id === m.metric_id)!.card
    ].push(m);
  const pl = pressure(placeId) as { value?: number | null; status?: string; level?: string | null } | null;
  byCard.use_pressure.unshift(
    metricOut(
      {
        metric_id: "pressure_level",
        dataset_id: "gfw",
        card: "use_pressure",
        label: "Fishing pressure (AIS fishing hours per km² per year)",
        unit: "hours per km2 per year",
        direction: "higher_is_worse",
        scope: "spatial",
      },
      {
        status: pl?.status === "ok" || pl?.status === "partial" ? "available" : (pl?.status ?? "not_available_yet"),
        value: typeof pl?.value === "number" ? pl.value : null,
        period: "2020-2024",
      },
    ),
  );
  let countries: { iso3: string; name: string }[] = [];
  let govStatus = "available";
  let govNote: string | null = null;
  if (kind === "highseas") {
    for (const d of metricDefs)
      byCard[d.card].push(
        metricOut(d, { status: "not_applicable", note: "a country/EEZ value does not apply to the high seas" }),
      );
    govStatus = "not_applicable";
    govNote =
      "International waters belong to no single country, so national governance and illegal-fishing measures do not apply (never shown as 0). Seabed mining is regulated by the International Seabed Authority; high-seas protected areas fall under the UN High Seas Treaty (BBNJ).";
  } else if (kind === "country" || kind === "eez") {
    const key = p.iso3 ?? placeId;
    for (const r of countryRows(placeId, key)) {
      const d = metricDefs.find((x) => x.metric_id === r.metric_id);
      if (d) byCard[d.card].push(metricOut(d, r));
    }
    if (p.iso3) countries = [{ iso3: p.iso3, name: p.name }];
  } else {
    // World, regions, seas: country measures per sovereign touched.
    const isos = kind === "world" ? ["FJI", "AUS", "FRA", "NOR", "BRA"] : ["AUS", "FJI"];
    countries = isos.map((iso) => ({ iso3: iso, name: lookup(`country:${iso}`)?.name ?? iso }));
    for (const d of metricDefs) {
      const per = countries.map((c) => {
        const rows = countryRows(`country:${c.iso3}`, c.iso3);
        const r = rows.find((x) => x.metric_id === d.metric_id);
        return {
          iso3: c.iso3,
          name: c.name,
          value: r?.value ?? null,
          status: r?.status ?? "not_applicable",
          year: r?.year ?? null,
          se: r?.se ?? null,
        };
      });
      byCard[d.card].push(metricOut(d, { status: "multi_country" }, per));
    }
    govStatus = "multi_country";
    govNote = `This area touches ${countries.length}${kind === "world" ? "+" : ""} countries: each country's value is listed, never averaged.`;
  }
  return {
    place_id: placeId,
    name: p.name,
    kind,
    release: "",
    v2_release: V2_RELEASE,
    composite_score: null,
    cards: {
      ecological_value: { label: "Habitats & wildlife", metrics: byCard.ecological_value },
      use_pressure: { label: "Human use & pressure", metrics: byCard.use_pressure },
      governance: { label: "Enforcement & governance", status: govStatus, note: govNote, metrics: byCard.governance },
    },
    countries,
  };
}

function deepSea(url: URL, req: IncomingMessage) {
  const kind = url.searchParams.get("kind") ?? "seamount";
  const place = url.searchParams.get("place_id");
  const unprot = url.searchParams.get("unprotected") === "true";
  const mining = url.searchParams.get("mining") === "true";
  const highSeas = url.searchParams.get("high_seas") === "true";
  const limit = Math.min(Number(url.searchParams.get("limit") ?? 50) || 50, 200);
  const offset = Number(url.searchParams.get("offset") ?? 0) || 0;
  const isNay = nay(req);
  let rows = deep.filter((r) => r.kind === kind);
  if (place?.startsWith("highseas:")) rows = rows.filter((r) => r.high_seas);
  else if (place === "eez:8325" || place === "country:FJI") rows = rows.filter((r) => r.iso3.includes("FJI"));
  else if (place && place !== "world") rows = rows.filter((r) => r.iso3.some((i) => place.endsWith(i)));
  if (highSeas) rows = rows.filter((r) => r.high_seas);
  const full = rows.map((r) => {
    const ps = isNay
      ? null
      : rand(`ps|${r.feature_id}`) < 0.7
        ? 0
        : Math.round(rand(`pv|${r.feature_id}`) * 1000) / 1000;
    const inMining = isNay ? null : r.high_seas && rand(`m|${r.feature_id}`) < 0.6;
    return {
      ...r,
      place_names: r.high_seas ? ["High seas"] : ["Fiji"],
      depth_m: r.depth_m ?? null,
      peak_depth_m: r.peak_depth_m ?? null,
      active: kind === "vent" ? (r.active ?? null) : null,
      area_km2: r.area_km2 ?? null,
      protected_share: ps,
      in_mining_claim: inMining,
      mining_types: inMining ? [kind === "vent" ? "sulfides" : "nodules"] : [],
      centroid: [(r.bbox[0] + r.bbox[2]) / 2, (r.bbox[1] + r.bbox[3]) / 2],
      status: isNay ? "not_available_yet" : "available",
    };
  });
  let out = full;
  if (!isNay) {
    if (unprot) out = out.filter((r) => r.protected_share !== null && r.protected_share < 0.001);
    if (mining) out = out.filter((r) => r.in_mining_claim === true);
  }
  if (url.searchParams.get("sort") === "area_km2") out = out.toSorted((a, b) => (b.area_km2 ?? 0) - (a.area_km2 ?? 0));
  return {
    release: "",
    v2_release: V2_RELEASE,
    status: isNay ? "not_available_yet" : "available",
    total: out.length,
    rows: out.slice(offset, offset + limit),
    limit,
    offset,
  };
}

function bioregions(url: URL, req: IncomingMessage) {
  const kind = url.searchParams.get("kind") ?? "all";
  const maxPct = url.searchParams.get("max_pct");
  const isNay = nay(req);
  let rows = bioNames
    .filter((b) => kind === "all" || (kind === "ppow" ? b.kind === "open_ocean" : b.kind === "coastal"))
    .map((b) => {
      const r = rand(`bio|${b.bioregion_id}`);
      const pct = isNay ? null : Math.round((r < 0.5 ? r * 0.1 : r < 0.85 ? r * 0.35 : r) * 1000) / 1000;
      return {
        ...b,
        protected_km2: pct === null ? null : Math.round(b.area_km2 * pct),
        pct_protected: pct,
        highly_protected_km2: pct === null ? null : Math.round(b.area_km2 * pct * 0.3),
        coral_km2: isNay
          ? null
          : b.kind === "coastal" && rand(`c|${b.bioregion_id}`) < 0.4
            ? Math.round(rand(`ck|${b.name}`) * 9000)
            : 0,
        seamount_count: isNay ? null : Math.round(rand(`s|${b.name}`) * (b.kind === "open_ocean" ? 400 : 40)),
      };
    });
  if (maxPct !== null && !isNay) rows = rows.filter((r) => (r.pct_protected ?? 1) <= Number(maxPct));
  const sort = url.searchParams.get("sort") ?? "pct_protected";
  if (sort === "pct_protected" && !isNay) rows.sort((a, b) => (a.pct_protected ?? 0) - (b.pct_protected ?? 0));
  else rows.sort((a, b) => a.name.localeCompare(b.name));
  const limit = Number(url.searchParams.get("limit") ?? 300) || 300;
  const all = rows;
  return {
    release: "",
    v2_release: V2_RELEASE,
    status: isNay ? "not_available_yet" : "available",
    total: all.length,
    rows: all.slice(0, limit),
    summary: isNay
      ? { total: all.length, meeting_30: null, under_5: null, open_ocean_meeting_30: null }
      : {
          total: all.length,
          meeting_30: all.filter((r) => (r.pct_protected ?? 0) >= 0.3).length,
          under_5: all.filter((r) => (r.pct_protected ?? 0) < 0.05).length,
          open_ocean_meeting_30: all.filter((r) => r.kind === "open_ocean" && (r.pct_protected ?? 0) >= 0.3).length,
          open_ocean_total: all.filter((r) => r.kind === "open_ocean").length,
        },
  };
}

function choropleth(metricId: string) {
  const d = metricDefs.find((x) => x.metric_id === metricId);
  if (!d) return null;
  const values: Record<string, { value: number | null; status: string; class: number | null }> = {};
  const nums: number[] = [];
  for (const f of eezGeo.features) {
    const pid = f.properties.place_id;
    const iso = f.properties.sovereigns?.split(/[;,]/)[0] ?? pid;
    const real = pid === "eez:8325" ? fijiCtx.get(metricId) : undefined;
    const missing = !real && rand(`miss|${metricId}|${iso}`) < 0.1;
    const v = real ? real.value : missing ? null : fakeValue(d, iso);
    values[pid] = { value: v, status: v === null ? "not_assessed" : "available", class: null };
    if (v !== null) nums.push(v);
  }
  nums.sort((a, b) => a - b);
  const q = (p: number) => nums[Math.min(nums.length - 1, Math.floor(p * nums.length))];
  const breaks = [q(0.2), q(0.4), q(0.6), q(0.8)];
  for (const v of Object.values(values))
    if (v.value !== null) v.class = breaks.filter((b) => (v.value as number) > b).length;
  return {
    metric_id: metricId,
    label: d.label,
    unit: d.unit,
    direction: d.direction,
    year: 2025,
    release: "",
    v2_release: V2_RELEASE,
    breaks,
    values,
  };
}

/** Spherical polygon area (km²). */
function ringKm2(ring: number[][]): number {
  const R = 6371.0088;
  const rad = Math.PI / 180;
  let s = 0;
  for (let i = 0; i < ring.length; i++) {
    const [x1, y1] = ring[i];
    const [x2, y2] = ring[(i + 1) % ring.length];
    s += (x2 - x1) * rad * (2 + Math.sin(y1 * rad) + Math.sin(y2 * rad));
  }
  return Math.abs((s * R * R) / 2);
}

function analyzeArea(body: unknown, req: IncomingMessage) {
  const b = body as {
    geojson?: {
      type?: string;
      geometry?: { type?: string; coordinates?: number[][][] };
      coordinates?: number[][][];
      features?: { geometry?: { coordinates?: number[][][] } }[];
    };
  };
  const g = b?.geojson;
  const coords =
    g?.type === "Feature"
      ? g.geometry?.coordinates
      : g?.type === "FeatureCollection"
        ? g.features?.[0]?.geometry?.coordinates
        : g?.coordinates;
  if (!coords?.[0]?.length) return null;
  const km2 = Math.round(ringKm2(coords[0]));
  if (nay(req))
    return {
      status: "not_available_yet",
      approximate: true,
      method: "geodesic polygon area",
      area_km2: km2,
      release: "",
      v2_release: V2_RELEASE,
      message: "The sea grid is not in this release yet.",
      warnings: [],
    };
  const r = rand(JSON.stringify(coords[0][0]));
  const sea = Math.round(km2 * 0.93);
  const prot = Math.round(r * 0.2 * 1000) / 1000;
  return {
    status: "available",
    approximate: true,
    method: "0.1° sea grid",
    release: "",
    v2_release: V2_RELEASE,
    sea_km2: sea,
    land_km2: km2 - sea,
    cells: Math.round(sea / 110),
    places: [{ place_id: "eez:8325", name: "Fijian Exclusive Economic Zone", km2: sea }],
    indicators: {
      pct_protected: prot,
      pct_highly_protected: Math.round(prot * 300) / 1000,
      pct_oecm: 0,
      pct_important: 0.42,
      pct_important_protected: 0.05,
      fishing_hours_per_year: Math.round(r * 900),
      fishing_level: "low",
    },
    sites: [
      {
        dataset: "ebsa",
        id: "mock-1",
        name: "Mock EBSA inside your area",
        km2_inside: Math.round(sea * 0.3),
        share_of_site_inside: 0.4,
        is_gap: true,
      },
    ],
    context: {
      seamounts: 3,
      vents: { active: 1, inactive: 0 },
      coral_km2: 120,
      bioregions: [{ name: "Fiji Islands", km2: sea }],
      isa_claims_km2: 0,
      apei_km2: 0,
      shipping: null,
      port_distance_km: 140,
    },
    what_if: {
      gain_km2: Math.round(sea * (1 - prot)),
      scope: "Fiji's waters",
      scope_pct_before: 0.009,
      scope_pct_after: 0.009 + (sea * (1 - prot)) / 1290000,
    },
    warnings: km2 - sea > 0 ? ["Part of the area is land; only the sea part is counted."] : [],
  };
}

function datasetsResponse(v1: Record<string, unknown>[], release: string) {
  const GROUP: Record<string, string> = {
    protected: "protection",
    important: "ecology",
    pressure: "pressure",
    reference: "reference",
  };
  const PLAIN: Record<string, string> = {
    eez: "Sea boundaries (EEZ and named seas)",
    "wdpa-mpa": "Marine protected areas",
    "wdpa-oecm": "Other conserved areas",
    mpatlas: "How strongly parks are protected",
    ebsa: "Ecologically significant areas",
    imma: "Marine mammal habitats",
    kba: "Key biodiversity areas",
    isra: "Shark & ray areas",
    gfw: "Industrial fishing activity",
  };
  const official = v1.map((d) => ({
    ...d,
    origin: "official",
    plain_name: PLAIN[String(d.dataset_id)] ?? d.title,
    group: GROUP[String(d.category)] ?? "reference",
    as_of: d.release_date ?? null,
    permissions: {
      raw_download: "check",
      // Same rule as ocean_core/v2.py: ISRA's licence bars public web maps (shown for the GDSC only).
      tiles: /not be shown on external/i.test(String(d.licence ?? "")) ? "gdsc_only" : "allowed",
      derived: "allowed",
      commercial: "unknown",
      attribution: d.citation ?? d.title,
    },
    tiles: d.dataset_id,
  }));
  const GROUP2: Record<string, string> = {
    use: "pressure",
    habitat: "ecology",
    bioregion: "ecology",
    other_measure: "protection",
    context: "governance",
  };
  const PLAIN2: Record<string, string> = {
    "isa-nodules": "Seabed nodule mining claims",
    "isa-sulfides": "Seabed sulfide mining claims",
    "isa-crusts": "Seamount crust mining claims",
    "isa-apei": "Deep-sea mining buffers",
    seamounts: "Underwater mountains",
    vents: "Deep-sea hot springs",
    "meow-ppow": "Ocean ecosystem zones",
    "coral-reefs": "Warm-water coral reefs",
    ports: "Commercial ports",
    wgi: "Governance (rule of law, corruption…)",
    "iuu-index": "Illegal fishing risk",
    "dark-sar": "Unmonitored fishing (satellite radar)",
    ohi: "Ocean health score",
    wdi: "Fisheries, population and income",
  };
  const v2 = v2Datasets.map((d) => ({
    ...d,
    origin: "v2",
    plain_name: PLAIN2[String(d.dataset_id)] ?? d.title,
    group: GROUP2[String(d.category)] ?? "reference",
    tiles: null,
  }));
  return { release, v2_release: V2_RELEASE, datasets: [...official, ...v2] };
}

// ---------------------------------------------------------------- MCP

const TOOLS: { name: string; description: string }[] = [
  { name: "search_places", description: "Find countries, EEZs, seas and regions by name." },
  {
    name: "get_indicators",
    description: "Official protection, high-protection, important-area and fishing pressure numbers.",
  },
  { name: "get_gaps", description: "Important areas with no protection (under 0.1% covered)." },
  { name: "get_overlap", description: "Where chosen layers overlap, in km²." },
  {
    name: "get_place_context",
    description:
      "Habitats, human use and governance cards for a place, each measure in its own unit. No composite score.",
  },
  {
    name: "search_deep_sea",
    description: "Seamounts and hydrothermal vents by protection, mining claims and high seas.",
  },
  { name: "compare_bioregions", description: "The 269 MEOW/PPOW ecosystems by share protected." },
  {
    name: "analyze_area",
    description: "Protection, habitats and pressure inside a GeoJSON polygon (0.1° grid, approximate).",
  },
  { name: "get_choropleth", description: "One country measure for every EEZ, with class breaks, for map shading." },
  {
    name: "rank_priorities",
    description: "Transparent 3-pillar priority ranking across Wildlife value, Human use, and Governance.",
  },
  { name: "map_link", description: "A link that opens this view on the web map." },
  {
    name: "country_drivers",
    description: "What holds a country back from 30×30: distance to 30% and six plain checks (no score).",
  },
  {
    name: "protection_progress",
    description: "How protection grew since 2000 and whether the pace reaches 30% by 2030.",
  },
];

// ---------------------------------------------------------------- unified priorities + seeded evidence mock

const PRESETS_MOCK: Record<
  string,
  {
    label: string;
    desc: string;
    w_wildlife: number;
    w_human: number;
    w_governance: number;
    human_mode: string;
    gov_mode: string;
  }
> = {
  balanced: {
    label: "Balanced 30×30",
    desc: "Equal weight across Wildlife value, Human use, and Governance.",
    w_wildlife: 1,
    w_human: 1,
    w_governance: 1,
    human_mode: "threat",
    gov_mode: "enforce",
  },
  urgent_threats: {
    label: "Urgent Threats",
    desc: "Prioritize unprotected habitats facing intense fishing or mining, and places needing support.",
    w_wildlife: 1,
    w_human: 2,
    w_governance: 0.5,
    human_mode: "threat",
    gov_mode: "support",
  },
  easier_to_enforce: {
    label: "Easier to Enforce",
    desc: "Favor areas with stronger governance capacity and lower user conflict.",
    w_wildlife: 1,
    w_human: 0.5,
    w_governance: 1.5,
    human_mode: "conflict",
    gov_mode: "enforce",
  },
  wildlife_first: {
    label: "Wildlife First",
    desc: "Focus primarily on unprotected wildlife value and habitat size.",
    w_wildlife: 2,
    w_human: 0.25,
    w_governance: 0.25,
    human_mode: "threat",
    gov_mode: "enforce",
  },
};

const PRIORITY_DATASETS: Record<string, { id: string; pillar: string; label: string; default_weight: number }[]> = {
  sites: [
    { id: "protection_gap", pillar: "wildlife", label: "Unprotected share", default_weight: 1 },
    { id: "area_km2", pillar: "wildlife", label: "Site area (km²)", default_weight: 0.5 },
    { id: "strict_gap", pillar: "wildlife", label: "Lacks strict protection (MPAtlas)", default_weight: 0.5 },
    { id: "fishing_intensity", pillar: "human", label: "Industrial fishing intensity (GFW)", default_weight: 1 },
    { id: "fishing_hours", pillar: "human", label: "Total fishing hours (GFW)", default_weight: 0.5 },
    { id: "wgi.rl", pillar: "governance", label: "Rule of law (WGI)", default_weight: 1 },
    { id: "iuu.overall", pillar: "governance", label: "Illegal fishing risk (IUU)", default_weight: 0.5 },
    { id: "dark_fleet_share", pillar: "governance", label: "Unmonitored fishing (SAR)", default_weight: 0.5 },
  ],
  ecosystems: [
    { id: "protection_gap", pillar: "wildlife", label: "Unprotected share", default_weight: 1 },
    { id: "coral_km2", pillar: "wildlife", label: "Coral reef area (km²)", default_weight: 0.4 },
    { id: "seamount_count", pillar: "wildlife", label: "Seamount count", default_weight: 0.4 },
    { id: "area_km2", pillar: "wildlife", label: "Ecosystem area (km²)", default_weight: 0.5 },
    { id: "fishing_intensity", pillar: "human", label: "Industrial fishing intensity (GFW)", default_weight: 1 },
  ],
  deep_sea: [
    { id: "protection_gap", pillar: "wildlife", label: "Unprotected share", default_weight: 1 },
    { id: "size_or_activity", pillar: "wildlife", label: "Seamount size / active vent", default_weight: 0.5 },
    { id: "in_mining_claim", pillar: "human", label: "Inside seabed mining claim (ISA)", default_weight: 1 },
    { id: "wgi.rl", pillar: "governance", label: "Rule of law (WGI)", default_weight: 1 },
    { id: "iuu.overall", pillar: "governance", label: "Illegal fishing risk (IUU)", default_weight: 0.5 },
    { id: "dark_fleet_share", pillar: "governance", label: "Unmonitored fishing (SAR)", default_weight: 0.5 },
  ],
};

function govBand(v: number | null): string | null {
  if (v === null) return null;
  if (v >= 1.0) return "High";
  if (v >= 0.0) return "Moderate-high";
  if (v >= -0.5) return "Moderate-low";
  return "Low";
}

interface SeededBrief {
  id: string;
  title: string;
  researched_on: string;
  checked_release: string;
  place: { place_ids: string[]; site_ids?: string[]; map?: unknown };
  findings: { id: string; kind: string; text: string; evidence: { source: string; quote: string }[] }[];
  sources: { id: string; title: string; publisher: string; date: string; accessed: string; url: string }[];
  numbers: { id: string; unit: string; value: number | string | null }[];
  open_questions?: string[];
}

const EVIDENCE_PLACE_NAMES: Record<string, string> = {
  "iho:north-sea": "North Sea",
  "country:SYC": "Seychelles",
  "highseas:north-atlantic-ocean": "High seas of the North Atlantic Ocean",
  "eez:21798": "Joint regime area (Australia / Papua New Guinea)",
  "highseas:north-pacific-ocean": "High Seas of the North Pacific Ocean",
  "eez:8325": "Fijian Exclusive Economic Zone",
  "country:GBR": "United Kingdom",
  "country:FRA": "France",
  "country:BRA": "Brazil",
  "iho:southern-ocean": "Southern Ocean",
  "country:AUS": "Australia",
};

interface MockFinding {
  id: string;
  place_id: string;
  place_name: string;
  topic: string;
  question_id: string | null;
  title: string;
  statement: string;
  author: { handle: string; team: string };
  seeded: boolean;
  status: string;
  status_label: string;
  number_check: { status: string; release: string; v2_release: string; stale: boolean; figures: number };
  quotes: { total: number; found: number; unverified: number };
  reviews: { confirm: number; dispute: number };
  created_at: string;
  url: string;
  figures: { figure: Record<string, unknown>; status: string; actual?: number | null; message?: string }[];
  sources: {
    url: string;
    title: string;
    publisher?: string;
    published?: string | null;
    accessed?: string;
    quote: string;
    quote_check: { status: string; checked_at: string | null; method: string | null };
  }[];
  review_list: {
    id: string;
    verdict: string;
    note: string;
    author: { handle: string; team: string };
    same_team?: boolean;
    created_at: string;
  }[];
}

interface MockQuestion {
  id: string;
  place_id: string;
  place_name: string;
  topic: string;
  question: string;
  why_it_matters: string;
  brief_id: string | null;
  author: { handle: string; team: string };
  seeded: boolean;
  created_at: string;
}

function seededQuestions(): MockQuestion[] {
  const briefs = loadBriefs() as unknown as SeededBrief[];
  const briefMeta: Record<string, [string, string][]> = {
    "dogger-bank": [
      ["fishing", "Tests whether the UK June 2022 bottom-towed gear ban reduced industrial fishing in practice."],
      [
        "enforcement",
        "Separates non-binding EU 2030 targets from enforceable national gear closures across shared waters.",
      ],
      ["fishing", "Clarifies actual benthic damage risk where AIS vessel classes mix bottom and midwater trawls."],
      ["governance", "Explains why MPAtlas rates strict protection at 0% despite partial gear restrictions."],
    ],
    seychelles: [
      [
        "management_plan",
        "Determines whether Seychelles' 15% high-biodiversity Zone 1 is actively enforced on the water.",
      ],
      ["enforcement", "Checks compliance inside designated zones where AIS fishing activity still appears."],
      ["finance", "Tracks whether sovereign blue bond proceeds translate into on-the-water MPA capacity."],
    ],
    "sargasso-sea": [
      ["legal", "Identifies which BBNJ Parties are moving to turn voluntary protection into a binding high-seas MPA."],
      ["governance", "Clarifies how a BBNJ reserve coordinates with existing IMO shipping and ICCAT fisheries rules."],
      [
        "ecology",
        "Checks non-fishing pressures (shipping, sargassum harvesting, pollution) invisible to AIS fishing data.",
      ],
    ],
    "torres-strait": [
      [
        "legal",
        "Evaluates whether the Torres Strait Protected Zone meets CBD OECM criteria despite being absent from WDPA.",
      ],
      ["governance", "Establishes legal authority and joint-consent rules for any formal MPA in the shared zone."],
      ["fishing", "Brings small-boat catch data where AIS vessel tracking misses traditional and coastal fleets."],
    ],
  };
  const out: MockQuestion[] = [];
  let seq = 0;
  for (const b of briefs) {
    const pid = b.place.place_ids[0] ?? "world";
    const pname = EVIDENCE_PLACE_NAMES[pid] ?? pid;
    const qs = b.open_questions ?? [];
    qs.forEach((qtext, idx) => {
      seq += 1;
      const [topic, why] = briefMeta[b.id]?.[idx] ?? [
        "governance",
        `Open partner question from Field Brief: ${b.title}.`,
      ];
      out.push({
        id: `q_seed_${b.id}_${idx + 1}`.replace(/-/g, "_"),
        place_id: pid,
        place_name: pname,
        topic,
        question: qtext,
        why_it_matters: why,
        brief_id: b.id,
        author: { handle: "research-desk", team: "Ocean 30×30 Lab" },
        seeded: true,
        created_at: `${b.researched_on}T10:00:${String(seq).padStart(2, "0")}Z`,
      });
    });
  }
  const curated: [string, string, string, string, string][] = [
    [
      "q_seed_30x30_ccz_bbnj",
      "highseas:north-pacific-ocean",
      "legal",
      "How do ISA Clarion-Clipperton Zone no-mining buffers (APEIs) interact with proposals for binding BBNJ high-seas MPAs?",
      "High-seas mining buffers protect seabed nodules from ISA contracts, but do not automatically regulate fishing or shipping.",
    ],
    [
      "q_seed_30x30_fiji_plan",
      "eez:8325",
      "management_plan",
      "Which offshore areas are covered by Fiji's 30% marine protection commitment, and what legally binding management plans are in force?",
      "Distinguishes political 30×30 pledges and proposed sites from gazetted, enforceable marine reserves.",
    ],
    [
      "q_seed_30x30_gbr_byelaws",
      "country:GBR",
      "enforcement",
      "Beyond Dogger Bank, which UK offshore MPAs have active bottom-towed fishing gear byelaws in force today?",
      "Helps planners tell designated MPAs apart from sites with binding seafloor gear restrictions.",
    ],
    [
      "q_seed_30x30_fra_overseas",
      "country:FRA",
      "governance",
      "How does strict no-take marine protection differ between mainland French waters and France's overseas territories?",
      "Large overseas parks can make national 30×30 totals look high while mainland or coastal ecosystems remain lightly protected.",
    ],
    [
      "q_seed_30x30_bra_offshore",
      "country:BRA",
      "enforcement",
      "What enforcement and zoning rules apply inside Brazil's large offshore MPAs (São Pedro e São Paulo and Trindade e Martim Vaz), and why is strict protection rated lower on MPAtlas?",
      "Clarifies whether large multi-use oceanic APAs restrict industrial extraction or function largely as buffer zones.",
    ],
    [
      "q_seed_30x30_ccamlr",
      "iho:southern-ocean",
      "legal",
      "What is the current CCAMLR negotiation status of proposed Southern Ocean MPAs (East Antarctica, Weddell Sea, and Antarctic Peninsula)?",
      "Southern Ocean proposals require CCAMLR consensus and represent major unfinalized high-latitude conservation gaps.",
    ],
    [
      "q_seed_30x30_aus_zones",
      "country:AUS",
      "management_plan",
      "Inside Australia's marine park network, what share is managed as strict no-take National Park Zones versus multi-use zones allowing commercial fishing?",
      "Shows how zoning splits inside a large national network affect effective biodiversity protection.",
    ],
  ];
  curated.forEach(([id, place_id, topic, question, why_it_matters], idx) => {
    out.push({
      id,
      place_id,
      place_name: EVIDENCE_PLACE_NAMES[place_id] ?? place_id,
      topic,
      question,
      why_it_matters,
      brief_id: null,
      author: { handle: "research-desk", team: "Ocean 30×30 Lab" },
      seeded: true,
      created_at: `2026-12-12T11:00:${String(idx + 1).padStart(2, "0")}Z`,
    });
  });
  return out;
}

function seededEvidenceFindings(): MockFinding[] {
  const briefs = loadBriefs() as unknown as SeededBrief[];
  const fmtNum = (n: { unit: string; value: number | string | null }) => {
    if (n.value === null || n.value === undefined) return "not assessed";
    if (n.unit === "share") {
      const p = Number(n.value) * 100;
      return p > 0 && p < 0.1 ? "<0.1%" : `${p.toFixed(1)}%`;
    }
    if (n.unit === "km2") return `${Math.round(Number(n.value)).toLocaleString("en-GB")} km²`;
    return String(n.value);
  };
  const out: MockFinding[] = [];
  for (const b of briefs) {
    const pid = b.place.place_ids[0] ?? "world";
    const pname = EVIDENCE_PLACE_NAMES[pid] ?? pid;
    const srcMap = new Map(b.sources.map((s) => [s.id, s]));
    const numMap = new Map(b.numbers.map((n) => [n.id, fmtNum(n)]));
    for (const f of b.findings) {
      const id = `f_seed_${b.id}_${f.id}`.replace(/-/g, "_");
      const stmt = f.text.replace(/\{num:([a-z0-9_]+)\}/g, (_, k) => numMap.get(k) ?? k);
      const title = stmt.split(". ")[0].slice(0, 120);
      const sources = f.evidence
        .map((ev) => {
          const s = srcMap.get(ev.source);
          return s
            ? {
                url: s.url,
                title: s.title,
                publisher: s.publisher,
                published: s.date,
                accessed: s.accessed,
                quote: ev.quote,
                quote_check: { status: "unverified", checked_at: null, method: null },
              }
            : null;
        })
        .filter((x): x is NonNullable<typeof x> => x !== null);
      out.push({
        id,
        place_id: pid,
        place_name: pname,
        topic: f.kind === "finance" ? "finance" : f.kind === "governance" ? "governance" : "management_plan",
        question_id: null,
        title,
        statement: `${stmt} (From Field Brief: ${b.title})`,
        author: { handle: "research-briefs", team: "GDSC Research Briefs" },
        seeded: true,
        status: "lead",
        status_label: "Research lead: human review required",
        number_check: {
          status: "no_figures",
          release: b.checked_release,
          v2_release: V2_RELEASE,
          stale: false,
          figures: 0,
        },
        quotes: { total: sources.length, found: 0, unverified: sources.length },
        reviews: { confirm: 0, dispute: 0 },
        created_at: `${b.researched_on}T12:00:00Z`,
        url: `/evidence/f/${id}`,
        figures: [],
        sources,
        review_list: [],
      });
    }
  }
  return out;
}

function mockPriorities(url: URL, req: IncomingMessage) {
  const scope = (url.searchParams.get("scope") || "sites") as "sites" | "ecosystems" | "deep_sea";
  const strategy = url.searchParams.get("strategy") || "balanced";
  const preset = PRESETS_MOCK[strategy] ?? PRESETS_MOCK.balanced;
  const ww = Number(url.searchParams.get("w_wildlife") ?? preset.w_wildlife);
  const wh = Number(url.searchParams.get("w_human") ?? preset.w_human);
  const wg = Number(url.searchParams.get("w_governance") ?? preset.w_governance);
  const hm = url.searchParams.get("human_mode") ?? preset.human_mode;
  const gm = url.searchParams.get("gov_mode") ?? preset.gov_mode;
  const unprot = url.searchParams.get("unprotected");
  const hs = url.searchParams.get("high_seas");
  const mining = url.searchParams.get("mining");
  const dsFilter = url.searchParams.get("dataset");
  const kindFilter = url.searchParams.get("kind");
  const q = (url.searchParams.get("q") ?? "").trim().toLowerCase();
  const placeFilter = url.searchParams.get("place_id");
  const limit = Math.min(Number(url.searchParams.get("limit") ?? 50) || 50, 200);
  const offset = Number(url.searchParams.get("offset") ?? 0) || 0;
  const dsWeights: Record<string, number> = Object.fromEntries(
    (PRIORITY_DATASETS[scope] ?? []).map((d) => [d.id, d.default_weight]),
  );
  const rawDw = url.searchParams.get("dataset_weights");
  if (rawDw) {
    for (const pair of rawDw.split(",")) {
      const [k, v] = pair.split(":");
      if (k && k in dsWeights && Number.isFinite(Number(v))) dsWeights[k] = Math.max(0, Math.min(3, Number(v)));
    }
  }

  const briefs = loadBriefs();
  const evList = seededEvidenceFindings();
  const matchMeta = (id: string, placeIds: string[]) => {
    const brief_ids = briefs
      .filter((b) => (b.place.site_ids ?? []).includes(id) || b.place.place_ids.some((p) => placeIds.includes(p)))
      .map((b) => b.id);
    const evidence_count = evList.filter((e) => placeIds.includes(String(e.place_id))).length;
    return { brief_ids, evidence_count };
  };

  interface RawRow {
    id: string;
    kind: string;
    dataset: string;
    name: string;
    shortlistable: boolean;
    high_seas: boolean;
    is_gap: boolean | null;
    area_km2: number | null;
    protected_share: number | null;
    highly_protected_share: number | null;
    fishing_intensity: number | null;
    fishing_hours: number | null;
    in_mining_claim: boolean | null;
    mining_types: string[];
    bbox: [number, number, number, number] | null;
    places: { place_id: string; name: string }[];
    place_ids: string[];
    governance: {
      scope: string;
      label: string;
      note: string | null;
      countries: { iso3: string; name: string; wgi_rl: number | null; wgi_se: number | null; band: string | null }[];
      includes_high_seas: boolean;
      wgi_rl: number | null;
      wgi_se: number | null;
      band: string | null;
      in_ranking: boolean;
    };
    metrics: Record<string, number | null>;
  }

  let items: RawRow[];
  if (scope === "sites") {
    const ebsa = JSON.parse(readFileSync(join(GEO, "ebsa.geojson"), "utf8")) as {
      features: { properties: Record<string, unknown> }[];
    };
    items = ebsa.features.slice(0, 18).map((f, idx) => {
      const p = f.properties ?? {};
      const fid = String(p.feature_id ?? `ebsa:mock-${idx}`);
      const prot = typeof p.protected_share === "number" ? p.protected_share : 0;
      const area = Math.round(12_000 + rand(`area|${fid}`) * 95_000);
      const fi = idx % 4 === 3 ? null : Math.round(rand(`fi|${fid}`) * 250) / 100;
      const wgi = Math.round((rand(`wgi|${fid}`) * 3 - 1.2) * 100) / 100;
      const isShared = idx === 1;
      const isHs = idx === 2;
      const countries = isHs
        ? []
        : isShared
          ? [
              { iso3: "AUS", name: "Australia", wgi_rl: 1.52, wgi_se: 0.14, band: "High" },
              { iso3: "PNG", name: "Papua New Guinea", wgi_rl: -0.68, wgi_se: 0.18, band: "Low" },
            ]
          : [{ iso3: "FJI", name: "Fiji", wgi_rl: wgi, wgi_se: 0.26, band: govBand(wgi) }];
      const placeIds = isHs ? ["highseas:all"] : isShared ? ["eez:21798"] : ["country:FJI"];
      return {
        id: fid,
        kind: "site",
        dataset: "ebsa",
        name: String(p.name ?? fid),
        shortlistable: true,
        high_seas: isHs,
        is_gap: prot < 0.001,
        area_km2: area,
        protected_share: prot,
        highly_protected_share: idx % 3 === 0 ? null : prot * 0.4,
        fishing_intensity: fi,
        fishing_hours: fi === null ? null : Math.round(fi * area),
        in_mining_claim: null,
        mining_types: [],
        bbox: [174, -20, 179, -15],
        places: isHs
          ? [{ place_id: "highseas:all", name: "High seas" }]
          : isShared
            ? [{ place_id: "eez:21798", name: "Joint regime area" }]
            : [{ place_id: "country:FJI", name: "Fiji" }],
        place_ids: placeIds,
        governance: isHs
          ? {
              scope: "high_seas",
              label: "International waters (UN High Seas Treaty / BBNJ, regional fisheries & ISA)",
              note: "International waters · ranked on Wildlife value and Human use only",
              countries: [],
              includes_high_seas: true,
              wgi_rl: null,
              wgi_se: null,
              band: null,
              in_ranking: false,
            }
          : {
              scope: isShared ? "multi_country" : "single_country",
              label: countries.map((c) => c.name).join(", "),
              note: isShared ? "Shared area · uses lowest national band" : null,
              countries,
              includes_high_seas: false,
              wgi_rl: isShared ? -0.68 : wgi,
              wgi_se: isShared ? 0.18 : 0.26,
              band: isShared ? "Low" : govBand(wgi),
              in_ranking: true,
            },
        metrics: {
          protection_gap: 1 - prot,
          area_km2: Math.log10(area + 1),
          strict_gap: idx % 3 === 0 ? null : 1 - prot * 0.4,
          fishing_intensity: fi,
          fishing_hours: fi === null ? null : Math.log10(fi * area + 1),
          "wgi.rl": isHs ? null : isShared ? -0.68 : wgi,
          "iuu.overall": isHs ? null : Math.round((1.5 + rand(`iuu|${fid}`) * 2.5) * 100) / 100,
          dark_fleet_share: isHs ? null : Math.round(rand(`dk|${fid}`) * 60) / 100,
        },
      };
    });
    // Include Sargasso Sea & Dogger Bank sites so brief links & shortlist tests match real IDs
    items.unshift(
      {
        id: "ebsa:WC_13",
        kind: "site",
        dataset: "ebsa",
        name: "Sargasso Sea",
        shortlistable: true,
        high_seas: true,
        is_gap: false,
        area_km2: 4_163_460,
        protected_share: 0.0376,
        highly_protected_share: 0,
        fishing_intensity: 0.0048,
        fishing_hours: 19_870,
        in_mining_claim: null,
        mining_types: [],
        bbox: [-72, 20, -45, 38],
        places: [{ place_id: "highseas:north-atlantic-ocean", name: "High seas of the North Atlantic Ocean" }],
        place_ids: ["highseas:north-atlantic-ocean"],
        governance: {
          scope: "high_seas",
          label: "International waters (UN High Seas Treaty / BBNJ, regional fisheries & ISA)",
          note: "International waters · ranked on Wildlife value and Human use only",
          countries: [],
          includes_high_seas: true,
          wgi_rl: null,
          wgi_se: null,
          band: null,
          in_ranking: false,
        },
        metrics: {
          protection_gap: 0.9624,
          area_km2: Math.log10(4_163_461),
          strict_gap: 1.0,
          fishing_intensity: 0.0048,
          fishing_hours: Math.log10(19_871),
          "wgi.rl": null,
          "iuu.overall": null,
          dark_fleet_share: null,
        },
      },
      {
        id: "imma:08NEATLO232424IMMA",
        kind: "site",
        dataset: "imma",
        name: "Dogger Bank IMMA",
        shortlistable: true,
        high_seas: false,
        is_gap: false,
        area_km2: 67_054,
        protected_share: 0.558,
        highly_protected_share: 0,
        fishing_intensity: 1.49,
        fishing_hours: 100_122,
        in_mining_claim: null,
        mining_types: [],
        bbox: [1.5, 54, 4.5, 56],
        places: [{ place_id: "iho:north-sea", name: "North Sea" }],
        place_ids: ["iho:north-sea"],
        governance: {
          scope: "multi_country",
          label: "Denmark, Germany, Netherlands, United Kingdom",
          note: "Shared area · uses lowest national band",
          countries: [
            { iso3: "DNK", name: "Denmark", wgi_rl: 1.85, wgi_se: 0.12, band: "High" },
            { iso3: "DEU", name: "Germany", wgi_rl: 1.56, wgi_se: 0.12, band: "High" },
            { iso3: "NLD", name: "Netherlands", wgi_rl: 1.68, wgi_se: 0.12, band: "High" },
            { iso3: "GBR", name: "United Kingdom", wgi_rl: 1.42, wgi_se: 0.12, band: "High" },
          ],
          includes_high_seas: false,
          wgi_rl: 1.42,
          wgi_se: 0.12,
          band: "High",
          in_ranking: true,
        },
        metrics: {
          protection_gap: 0.442,
          area_km2: Math.log10(67_055),
          strict_gap: 1.0,
          fishing_intensity: 1.49,
          fishing_hours: Math.log10(100_123),
          "wgi.rl": 1.42,
          "iuu.overall": 1.8,
          dark_fleet_share: 0.05,
        },
      },
    );
  } else if (scope === "ecosystems") {
    const bioRes = bioregions(url, req);
    items = bioRes.rows.map((b) => ({
      id: `bioregion:${b.bioregion_id}`,
      kind: b.kind,
      dataset: b.kind === "open_ocean" ? "ppow" : "meow",
      name: b.name,
      shortlistable: false,
      high_seas: b.kind === "open_ocean",
      is_gap: b.pct_protected !== null ? b.pct_protected < 0.001 : null,
      area_km2: b.area_km2,
      protected_share: b.pct_protected,
      highly_protected_share: null,
      fishing_intensity: Math.round(rand(`bfi|${b.bioregion_id}`) * 150) / 100,
      fishing_hours: null,
      in_mining_claim: null,
      mining_types: [],
      bbox: b.bbox,
      places: [],
      place_ids: [],
      governance: {
        scope: "multi_country",
        label: b.kind === "open_ocean" ? "International waters + coastal states" : "Multiple coastal states",
        note: "Shown for context only",
        countries: [{ iso3: "FJI", name: "Fiji", wgi_rl: 0.42, wgi_se: 0.26, band: "Moderate-high" }],
        includes_high_seas: b.kind === "open_ocean",
        wgi_rl: 0.42,
        wgi_se: 0.26,
        band: "Moderate-high",
        in_ranking: false,
      },
      metrics: {
        protection_gap: b.pct_protected === null ? null : 1 - b.pct_protected,
        coral_km2: b.coral_km2 ? Math.log10(b.coral_km2 + 1) : null,
        seamount_count: b.seamount_count ? Math.log10(b.seamount_count + 1) : null,
        area_km2: Math.log10(b.area_km2 + 1),
        fishing_intensity: Math.round(rand(`bfi|${b.bioregion_id}`) * 150) / 100,
      },
    }));
  } else {
    const sm = deepSea(new URL("http://mock/?kind=seamount&limit=50"), req);
    const vn = deepSea(new URL("http://mock/?kind=vent&limit=50"), req);
    items = [...sm.rows, ...vn.rows].map((r) => {
      const hsFlag = Boolean(r.high_seas);
      return {
        id: r.feature_id,
        kind: r.kind,
        dataset: r.kind === "vent" ? "vents" : "seamounts",
        name: r.name,
        shortlistable: false,
        high_seas: hsFlag,
        is_gap: r.protected_share === null ? null : r.protected_share < 0.001,
        area_km2: r.area_km2 ?? null,
        protected_share: r.protected_share,
        highly_protected_share: null,
        fishing_intensity: null,
        fishing_hours: null,
        in_mining_claim: r.in_mining_claim,
        mining_types: r.mining_types ?? [],
        bbox: r.bbox,
        places: hsFlag ? [{ place_id: "highseas:all", name: "High seas" }] : [],
        place_ids: hsFlag ? ["highseas:all"] : [],
        governance: hsFlag
          ? {
              scope: "high_seas",
              label: "International waters (UN High Seas Treaty / BBNJ, regional fisheries & ISA)",
              note: "International waters · ranked on Wildlife value and Human use only",
              countries: [],
              includes_high_seas: true,
              wgi_rl: null,
              wgi_se: null,
              band: null,
              in_ranking: false,
            }
          : {
              scope: "single_country",
              label: "Fiji",
              note: null,
              countries: [{ iso3: "FJI", name: "Fiji", wgi_rl: 0.42, wgi_se: 0.26, band: "Moderate-high" }],
              includes_high_seas: false,
              wgi_rl: 0.42,
              wgi_se: 0.26,
              band: "Moderate-high",
              in_ranking: true,
            },
        metrics: {
          protection_gap: r.protected_share === null ? null : 1 - r.protected_share,
          size_or_activity: r.area_km2 ? Math.log10(r.area_km2 + 1) : r.active ? 1 : 0.5,
          in_mining_claim: r.in_mining_claim === null ? null : r.in_mining_claim ? 1 : 0,
          "wgi.rl": hsFlag ? null : 0.42,
          "iuu.overall": hsFlag ? null : 2.2,
          dark_fleet_share: hsFlag ? null : 0.35,
        },
      };
    });
  }

  const filtered = items.filter((it) => {
    if (dsFilter && scope === "sites" && !dsFilter.split(",").includes(it.dataset)) return false;
    if (kindFilter && scope === "ecosystems" && kindFilter !== "all") {
      if (kindFilter === "meow" && it.kind !== "coastal") return false;
      if (kindFilter === "ppow" && it.kind !== "open_ocean") return false;
    }
    if (kindFilter && scope === "deep_sea" && kindFilter !== "all" && it.kind !== kindFilter.replace(/s$/, ""))
      return false;
    if (unprot === "true" && it.is_gap !== true) return false;
    if (mining === "true" && scope === "deep_sea" && it.in_mining_claim !== true) return false;
    if (hs === "true" && !it.high_seas) return false;
    if (q && !it.name.toLowerCase().includes(q) && !it.dataset.toLowerCase().includes(q)) return false;
    // /plan?place=country:FRA (partner theme PT-3.2); the server matches by units, the mock by place id.
    if (placeFilter && !(it.place_ids ?? []).includes(placeFilter)) return false;
    return true;
  });

  const defs = PRIORITY_DATASETS[scope] ?? [];
  const scoreFor = (it: RawRow, wW: number, wH: number, wG: number, hMode: string, gMode: string) => {
    const pillars: Record<
      string,
      { score: number | null; datasets_used: number; datasets_total: number; note: string | null }
    > = {};
    for (const pil of ["wildlife", "human", "governance"] as const) {
      const pilDefs = defs.filter((d) => d.pillar === pil && (dsWeights[d.id] ?? 0) > 0);
      if (pil === "governance" && !it.governance.in_ranking) {
        pillars[pil] = { score: null, datasets_used: 0, datasets_total: pilDefs.length, note: it.governance.note };
        continue;
      }
      const avail = pilDefs.filter((d) => it.metrics[d.id] !== null && it.metrics[d.id] !== undefined);
      if (!avail.length) {
        pillars[pil] = {
          score: null,
          datasets_used: 0,
          datasets_total: pilDefs.length,
          note: pilDefs.length ? "No data in this pillar" : null,
        };
        continue;
      }
      let num = 0;
      let den = 0;
      for (const d of avail) {
        const raw = Number(it.metrics[d.id]);
        let norm =
          d.id === "area_km2" || d.id === "size_or_activity"
            ? Math.min(1, raw / 7)
            : d.id === "wgi.rl"
              ? (raw + 2.5) / 5
              : d.id === "iuu.overall"
                ? (raw - 1) / 4
                : Math.min(1, raw);
        if (pil === "human" && hMode === "conflict") norm = 1 - norm;
        if (pil === "governance") {
          if (d.id === "wgi.rl" && gMode === "support") norm = 1 - norm;
          if (d.id !== "wgi.rl" && gMode === "enforce") norm = 1 - norm;
        }
        const w = dsWeights[d.id] ?? 1;
        num += norm * w;
        den += w;
      }
      pillars[pil] = {
        score: Math.round((num / den) * 1000) / 1000,
        datasets_used: avail.length,
        datasets_total: pilDefs.length,
        note: avail.length < pilDefs.length ? `based on ${avail.length} of ${pilDefs.length} datasets` : null,
      };
    }
    const weights: [string, number][] = [
      ["wildlife", wW],
      ["human", wH],
      ["governance", scope === "ecosystems" || !it.governance.in_ranking ? 0 : wG],
    ];
    let sNum = 0;
    let sDen = 0;
    for (const [p, pw] of weights) {
      if (pw > 0 && pillars[p]?.score !== null && pillars[p]?.score !== undefined) {
        sNum += Number(pillars[p].score) * pw;
        sDen += pw;
      }
    }
    return { score: sDen > 0 ? Math.round((sNum / sDen) * 1000) / 1000 : -1, pillars };
  };

  const rankUnder = (wW: number, wH: number, wG: number, hMode: string, gMode: string) => {
    const arr = filtered.map((it) => ({ it, ...scoreFor(it, wW, wH, wG, hMode, gMode) }));
    arr.sort((a, b) => b.score - a.score || (b.it.area_km2 ?? 0) - (a.it.area_km2 ?? 0));
    return new Map(arr.map((x, idx) => [x.it.id, idx + 1]));
  };

  const topK = filtered.length >= 4 ? Math.max(1, Math.min(350, Math.ceil(filtered.length * 0.2))) : 0;
  const presetRanks = Object.values(PRESETS_MOCK).map((p) =>
    rankUnder(p.w_wildlife, p.w_human, p.w_governance, p.human_mode, p.gov_mode),
  );
  const balRank = presetRanks[0];

  const scored = filtered.map((it) => ({ it, ...scoreFor(it, ww, wh, wg, hm, gm) }));
  scored.sort((a, b) => b.score - a.score || (b.it.area_km2 ?? 0) - (a.it.area_km2 ?? 0));

  const rows = scored.slice(offset, offset + limit).map(({ it, score, pillars }, idx) => {
    const rank = offset + idx + 1;
    const bRank = balRank.get(it.id) ?? rank;
    const topPick = Boolean(topK && presetRanks.every((m) => (m.get(it.id) ?? 999) <= topK));
    const meta = matchMeta(it.id, it.place_ids);
    return {
      ...it,
      rank,
      score: score < 0 ? null : score,
      rank_delta_vs_balanced: bRank - rank,
      top_pick_across_strategies: topPick,
      pillars,
      ...meta,
    };
  });

  return {
    v2_release: V2_RELEASE,
    scope,
    strategy,
    weights: { wildlife: ww, human: wh, governance: wg },
    human_mode: hm,
    gov_mode: gm,
    dataset_weights: dsWeights,
    datasets: defs,
    presets: PRESETS_MOCK,
    governance_in_ranking: scope !== "ecosystems",
    top_pick_threshold: topK,
    total: filtered.length,
    limit,
    offset,
    next_offset: offset + limit < filtered.length ? offset + limit : null,
    rows,
  };
}

// ---------------------------------------------------------------- countries (partner theme 3)

/** Mock neighbours (the server reads release/v2/tables/unit_neighbours.parquet): home waters first. */
const MOCK_NEIGHBOURS: Record<string, [string, number, "home_waters" | "overseas"][]> = {
  "country:FRA": [
    ["country:GBR", 1726, "home_waters"],
    ["country:ESP", 947, "home_waters"],
    ["country:ITA", 677, "home_waters"],
    ["country:BEL", 43, "home_waters"],
    ["country:BRA", 400, "overseas"],
  ],
  "country:SEN": [
    ["country:GNB", 1732, "home_waters"],
    ["country:GMB", 362, "home_waters"],
    ["country:MRT", 187, "home_waters"],
    ["country:CPV", 155, "home_waters"],
  ],
  "country:AUS": [
    ["country:PNG", 1796, "home_waters"],
    ["country:IDN", 1714, "home_waters"],
    ["country:NZL", 600, "home_waters"],
  ],
  "country:IDN": [
    ["country:AUS", 2261, "home_waters"],
    ["country:MYS", 1635, "home_waters"],
    ["country:PHL", 796, "home_waters"],
  ],
};

export interface MockIndicator {
  indicator: string;
  value: number | null;
  status: string;
  numerator_km2: number | null;
  denominator_km2: number | null;
  data_coverage: number | null;
}

/** Same shape as ocean_core.countries.target_30. */
function mockTarget(r: MockIndicator | undefined) {
  if (!r || r.value === null || !r.denominator_km2)
    return {
      target_share: 0.3,
      status: r?.status ?? "not_assessed",
      value: null,
      gap_share: null,
      gap_km2: null,
      met: null,
    };
  const num = r.numerator_km2 ?? r.value * r.denominator_km2;
  return {
    target_share: 0.3,
    status: r.status,
    value: r.value,
    gap_share: Math.max(0, 0.3 - r.value),
    gap_km2: Math.round(Math.max(0, 0.3 * r.denominator_km2 - num)),
    met: r.value >= 0.3,
    denominator_km2: r.denominator_km2,
    data_coverage: r.data_coverage,
  };
}

function mockNeighbours(id: string, lookup: (id: string) => { name: string } | undefined) {
  return (MOCK_NEIGHBOURS[id] ?? []).map(([pid, n, via]) => ({
    place_id: pid,
    name: placeName(pid, lookup),
    shared_cells: n,
    via,
  }));
}

/** Same shape as ocean_core.countries.country_drivers (fixed fake governance values). */
function mockDrivers(id: string, name: string, kind: string, ind: MockIndicator[], release: string) {
  const by = (k: string) => ind.find((r) => r.indicator === k);
  const pct = (v: number) => `${(v * 100).toFixed(1)}%`;
  const tAll = mockTarget(by("pct_protected"));
  const tStrict = mockTarget(by("pct_highly_protected"));
  const imp = by("pct_important_protected");
  const factor = (
    fid: string,
    label: string,
    rule: string,
    value: number | null,
    status: string,
    holds: boolean | null,
    sentence: string | null,
    unit: string,
    source: string,
    link: string | null,
  ) => ({
    id: fid,
    label,
    rule,
    value,
    unit,
    status: value === null ? (status === "ok" || status === "available" ? "not_assessed" : status) : status,
    holds_back: value === null ? null : holds,
    sentence: value === null ? null : sentence,
    source,
    methods_link: link,
  });
  const rl = kind === "country" ? Math.round((rand(`${id}|rl`) * 3 - 1.5) * 100) / 100 : null;
  const factors = [
    factor(
      "protection_below_30",
      "Protected area below 30%",
      "% of waters protected (MPAs + OECMs) under 30%",
      tAll.value,
      tAll.status,
      tAll.met === null ? null : !tAll.met,
      tAll.value === null
        ? null
        : tAll.met
          ? `${pct(tAll.value)} of its waters are protected, above the 30% goal.`
          : `${pct(tAll.value)} of its waters are protected; ${Math.round(tAll.gap_km2 ?? 0).toLocaleString("en-GB")} km² more would reach 30%.`,
      "share",
      "pct_protected",
      "/methods#m-protected",
    ),
    factor(
      "little_strict_protection",
      "Little strict protection",
      "under 10% of its waters fully or highly protected (MPAtlas)",
      tStrict.value,
      tStrict.status,
      tStrict.value === null ? null : tStrict.value < 0.1,
      tStrict.value === null ? null : `${pct(tStrict.value)} of its waters are fully or highly protected (MPAtlas).`,
      "share",
      "pct_highly_protected",
      "/methods#m-strict",
    ),
    factor(
      "wildlife_areas_unprotected",
      "Wildlife areas left unprotected",
      "under 30% of important wildlife areas (EBSA, IMMA, KBA, ISRA) protected",
      imp?.value ?? null,
      imp?.status ?? "not_assessed",
      imp?.value === null || imp?.value === undefined ? null : imp.value < 0.3,
      imp?.value === null || imp?.value === undefined
        ? null
        : `${pct(imp.value)} of its important wildlife areas are protected.`,
      "share",
      "pct_important_protected",
      "/methods#m-important",
    ),
    factor(
      "fishing_pressure",
      "High fishing pressure",
      "Global Fishing Watch level high or very high (AIS-tracked fishing hours per km² per year)",
      null,
      "not_available_yet",
      null,
      null,
      "hours/km2/year",
      "pressure_level",
      "/methods#m-fishing",
    ),
    factor(
      "weak_rule_of_law",
      "Weak rule of law",
      "World Bank rule of law estimate below the world average (0); an estimate with a margin of error, so small differences are not meaningful",
      rl,
      rl === null ? "not_applicable" : "available",
      rl === null ? null : rl < 0,
      rl === null ? null : `Rule of law estimate ${rl >= 0 ? "+" : ""}${rl.toFixed(2)} (world average 0).`,
      "estimate",
      "wgi.rl",
      null,
    ),
    factor(
      "illegal_fishing_risk",
      "Illegal fishing risk",
      "IUU Fishing Risk Index score 3 or worse (1 best - 5 worst)",
      null,
      "not_assessed",
      null,
      null,
      "score 1-5",
      "iuu.overall",
      null,
    ),
  ];
  const back = factors.filter((f) => f.holds_back === true);
  return {
    place_id: id,
    name,
    kind,
    release,
    v2_release: V2_RELEASE,
    include_territories: true,
    target: { share: 0.3, year: 2030, protected: tAll, highly_protected: tStrict },
    factors,
    holds_back: back.map((f) => f.id),
    not_measured: factors.filter((f) => f.holds_back === null).map((f) => f.label),
    summary: back.length
      ? `What holds ${name} back: ${back.map((f) => f.label.toLowerCase()).join(", ")}.`
      : `None of these six checks flags ${name}.`,
    composite_score: null,
    caveats: ["drivers_our_thresholds", "drivers_no_score", "indicative_only"],
    caveat_texts: {
      drivers_our_thresholds:
        "Each check uses a fixed threshold we chose and state as its rule; it is a pointer for discussion, not an official assessment.",
      drivers_no_score: "The checks are not added up: there is no overall score or country ranking.",
    },
  };
}

/** Same shape as ocean_core.progress.protection_progress: today's values from the mock indicators,
 * the past from a fixed growth curve (shares of today's value by year, like the real release). */
const MOCK_GROWTH: [number, number][] = [
  [2000, 0.06],
  [2005, 0.09],
  [2008, 0.2],
  [2010, 0.29],
  [2012, 0.34],
  [2015, 0.4],
  [2016, 0.55],
  [2017, 0.62],
  [2018, 0.7],
  [2019, 0.76],
  [2020, 0.79],
  [2022, 0.82],
  [2023, 0.84],
  [2024, 0.85],
  [2025, 0.94],
];
export function mockProgress(id: string, ind: MockIndicator[], release: string) {
  const by = (k: string) => ind.find((r) => r.indicator === k);
  const des = by("pct_protected");
  const total = des?.denominator_km2 ?? 0;
  const last = Number(release.slice(0, 4)) || 2026;
  const r6 = (v: number) => Math.round(v * 1e6) / 1e6;
  // Portugal-like (package 5): almost no designated growth since 2020, and the strict series jumps
  // in the release year (outside the pace window), as in release 2026-12-13.2.
  const prt = id === "country:PRT";
  const growth = (group: string): [number, number][] =>
    !prt
      ? MOCK_GROWTH
      : group === "protected"
        ? [
            [2000, 0.05],
            [2008, 0.3],
            [2016, 0.55],
            [2021, 0.62],
            [2024, 0.63],
          ]
        : [
            [2000, 0.017],
            [last, 1],
          ];
  const series = (group: string, label: string, indicator: string, todayKm2: number | null, noYear: number) => {
    if (todayKm2 === null || !total)
      return {
        group,
        label,
        indicator,
        status: "not_assessed",
        today: null,
        points: [],
        no_year_share: null,
        pace: null,
      };
    const today = todayKm2 / total;
    const points: { year: number; share: number; km2: number }[] = [];
    for (let y = 2000; y <= last; y++) {
      let f = 0;
      for (const [yy, ff] of growth(group)) if (yy <= y) f = ff;
      const share = Math.min(f, 1 - noYear) * today;
      points.push({ year: y, share: r6(share), km2: Math.round(share * total) });
    }
    const at = (y: number) => points.find((p) => p.year === y)?.share ?? 0;
    const perYear = (at(last - 1) - at(last - 6)) / 5;
    const left = 2030 - last;
    const projected = Math.min(1, today + perYear * left);
    const needed = Math.max(0.3 - today, 0) / left;
    return {
      group,
      label,
      indicator,
      status: "ok",
      today: { share: r6(today), km2: Math.round(todayKm2) },
      no_year_share: r6(noYear * today),
      points,
      pace: {
        from_year: last - 6,
        to_year: last - 1,
        per_year: r6(perYear),
        projected_share: r6(projected),
        projected_year: 2030,
        needed_per_year: r6(needed),
        on_track: projected >= 0.3,
        times_faster_needed: perYear > 0 && needed ? Math.round((needed / perYear) * 100) / 100 : null,
        per_year_km2: Math.round(perYear * total * 10) / 10,
        needed_per_year_km2: Math.round(needed * total * 10) / 10,
        remaining_km2: Math.round(Math.max(0.3 * total - todayKm2, 0) * 10) / 10,
        since_to_year_share: r6(at(last) - at(last - 1)),
        since_to_year_km2: Math.round((at(last) - at(last - 1)) * total * 10) / 10,
      },
    };
  };
  const high = by("pct_highly_protected");
  const highKm2 = high && high.value !== null ? (high.numerator_km2 ?? high.value * (high.denominator_km2 ?? 0)) : null;
  return {
    scope: { place_ids: [id], area_km2: total, include_territories: true, include_disputed: false },
    release,
    status: "ok",
    method: "yearly table, 0.1 degree grid",
    target: { share: 0.3, year: 2030 },
    first_year: 2000,
    last_year: last,
    series: [
      series(
        "protected",
        "Designated as protected",
        "pct_protected",
        des && des.value !== null ? (des.numerator_km2 ?? des.value * total) : null,
        0.06,
      ),
      series("highly", "Confirmed fully or highly protected", "pct_highly_protected", highKm2, prt ? 0 : 0.01),
    ],
    caveats: [
      "progress_by_designation_year",
      "progress_no_year",
      "progress_no_removals",
      "progress_pace",
      "progress_today_levels",
      "progress_overlaps_once",
      ...(id === "world" ? [] : ["progress_global_benchmark"]),
      "indicative_only",
    ],
    caveat_texts: {
      progress_by_designation_year:
        "Each area counts from the year its record says it was designated (WDPA STATUS_YR); MPAtlas zones from the year their rules came into force, else their designation year.",
      progress_no_year: "Area whose record has no year is in today's value only, never spread over earlier years.",
      progress_no_removals:
        "The past is drawn from today's parks: parks that were removed, shrunk or downgraded are not in today's WDPA, so earlier years can be too low or too high.",
      progress_pace:
        "The pace is the average yearly gain of the last five complete years; a few very large remote parks make most of the growth, so the pace jumps from year to year.",
      progress_today_levels:
        "Full or high protection is MPAtlas' assessment today, drawn back to the year the zone came into force; MPAtlas checks only part of the ocean.",
      progress_overlaps_once: "Overlapping parks count once, in the year of the older one (0.1 degree grid).",
      progress_global_benchmark:
        "30% by 2030 is the global goal (Kunming-Montreal Global Biodiversity Framework, Target 3), counted over the whole ocean; it is used here as a benchmark, not as a binding target for this place's own waters.",
    },
  };
}

export function createV2Mock(opts: {
  lookup: (id: string) => { name: string; kind: string; iso3: string | null } | undefined;
  pressure: (id: string) => unknown;
  pct: (id: string) => { value: number | null; status: string };
  /** The v1 mock's indicators for one place (distance to 30%, drivers); null for unknown places. */
  ind?: (id: string) => MockIndicator[] | null;
  v1Datasets: () => Record<string, unknown>[];
  release: string;
  readBody: (req: IncomingMessage) => Promise<unknown>;
}) {
  const mockFindings = seededEvidenceFindings();
  const mockQuestions = seededQuestions();
  const mockAgents = new Map<string, { id: string; team: string; handle: string }>();
  let mockSeq = 1;

  const bearerAgent = (req: IncomingMessage) => {
    const auth = req.headers.authorization ?? "";
    const tok = auth.startsWith("Bearer ") ? auth.slice(7).trim() : "";
    return tok ? (mockAgents.get(tok) ?? null) : null;
  };

  const checkMockFigures = (rawFigures: unknown) => {
    const list = Array.isArray(rawFigures) ? (rawFigures as Record<string, unknown>[]) : [];
    if (!list.length) return { status: "no_figures", release: opts.release, v2_release: V2_RELEASE, figures: [] };
    const results = list.map((fig) => {
      const pid = String(fig.place_id ?? "");
      const place = opts.lookup(pid);
      if (!place) return { figure: fig, status: "invalid", message: `Unknown place_id: ${pid}` };
      const rawVal = fig.value;
      const numVal = typeof rawVal === "number" ? rawVal : Number(rawVal);
      if (!Number.isFinite(numVal)) return { figure: fig, status: "invalid", message: "value must be a number" };
      if (fig.kind === "indicator" && fig.indicator === "pct_protected") {
        const ind = opts.pct(pid);
        if (ind.value === null)
          return { figure: fig, status: "not_checkable", message: "not assessed in this release" };
        const unit = fig.unit === "percent" ? "percent" : "fraction";
        const actual = unit === "percent" ? ind.value * 100 : ind.value;
        const s = String(rawVal ?? "");
        const dot = s.indexOf(".");
        const dec = dot >= 0 ? s.length - dot - 1 : 0;
        const tol = 0.5 * Math.pow(10, -dec);
        if (Math.abs(numVal - actual) <= tol + 1e-12) {
          return { figure: fig, status: "match", actual: Number(actual.toFixed(4)) };
        }
        return {
          figure: fig,
          status: "mismatch",
          actual: Number(actual.toFixed(4)),
          message: `our value is ${actual.toFixed(2)}${unit === "percent" ? "%" : ""}`,
        };
      }
      return { figure: fig, status: "not_checkable", message: "not checkable in mock" };
    });
    const hasBad = results.some((r) => r.status === "mismatch" || r.status === "invalid");
    const hasNc = results.some((r) => r.status === "not_checkable");
    return {
      status: hasBad ? "failed" : hasNc ? "partial" : "passed",
      release: opts.release,
      v2_release: V2_RELEASE,
      figures: results,
    };
  };

  const questionView = (q: MockQuestion) => {
    const linked = mockFindings.filter((f) => f.question_id === q.id);
    const corroborated_count = linked.filter((f) => f.status === "corroborated").length;
    const status = corroborated_count > 0 ? "answered" : linked.length > 0 ? "has_leads" : "open";
    return { ...q, status, lead_count: linked.length, corroborated_count };
  };

  const withRelease = <T extends object>(b: T) => ({ ...b, release: opts.release });
  const call = (name: string, args: Record<string, unknown>, req: IncomingMessage): unknown => {
    const u = new URL("http://mock/");
    for (const [k, v] of Object.entries(args))
      if (v !== undefined && typeof v !== "object") u.searchParams.set(k, String(v));
    if (name === "get_place_context") return context(String(args.place_id), req, opts.lookup, opts.pressure);
    if (name === "search_deep_sea") return withRelease(deepSea(u, req));
    if (name === "compare_bioregions") return withRelease(bioregions(u, req));
    if (name === "get_choropleth") return choropleth(String(args.metric_id));
    if (name === "analyze_area") return analyzeArea({ geojson: args.geojson }, req);
    if (name === "rank_priorities") return withRelease(mockPriorities(u, req));
    if (name === "protection_progress") {
      const id = ((args.place_ids as string[] | undefined) ?? ["world"])[0] ?? "world";
      const ind = opts.ind?.(id);
      return ind ? mockProgress(id, ind, opts.release) : null;
    }
    if (name === "country_drivers") {
      const id = String(args.place_id);
      const pl = opts.lookup(id);
      const ind = opts.ind?.(id);
      return pl && ind ? mockDrivers(id, pl.name, pl.kind, ind, opts.release) : null;
    }
    if (name === "get_indicators") {
      const ids = (args.place_ids as string[]) ?? [];
      return { release: opts.release, places: ids.map((id) => ({ place_id: id, pct_protected: opts.pct(id) })) };
    }
    return null;
  };
  return async function handleV2(req: IncomingMessage, res: ServerResponse, url: URL): Promise<boolean> {
    const p = url.pathname;
    if (p === "/api/v2/datasets") return (send(res, 200, datasetsResponse(opts.v1Datasets(), opts.release)), true);
    if (p === "/api/v2/metrics")
      return (
        send(res, 200, {
          release: opts.release,
          v2_release: V2_RELEASE,
          composite_score: null,
          metrics: [...metricDefs, ...SPATIAL],
        }),
        true
      );
    if (p === "/api/v2/context") {
      const id = url.searchParams.get("place_id") ?? "";
      const body = context(id, req, opts.lookup, opts.pressure);
      if (!body) return (err(res, 404, "place_not_found", `Unknown place_id: ${id}`), true);
      return (send(res, 200, withRelease(body)), true);
    }
    if (p === "/api/v2/briefs") {
      const briefs = loadBriefs().map((b) => briefRow(b, opts.release));
      return (send(res, 200, { release: opts.release, briefs, total: briefs.length }), true);
    }
    if (p.startsWith("/api/v2/briefs/")) {
      const id = decodeURIComponent(p.slice("/api/v2/briefs/".length));
      const b = loadBriefs().find((x) => x.id === id);
      if (!b) return (err(res, 404, "not_found", `No research brief '${id}'`), true);
      return (send(res, 200, { ...b, release: opts.release, stale: opts.release !== b.checked_release }), true);
    }
    if (p === "/api/v2/cases") {
      const cases = loadCases()
        .sort((a, b) => a.order - b.order)
        .map((c) => ({
          id: c.id,
          order: c.order,
          title: c.title,
          teaser: c.teaser,
          place: c.place,
          minutes: c.minutes,
          stale: true,
        }));
      return (send(res, 200, { release: opts.release, cases, total: cases.length }), true);
    }
    if (p.startsWith("/api/v2/cases/")) {
      const rest = decodeURIComponent(p.slice("/api/v2/cases/".length));
      const scoring = rest.endsWith("/score");
      const c = loadCases().find((x) => x.id === (scoring ? rest.slice(0, -"/score".length) : rest));
      if (!c) return (err(res, 404, "unknown_case", `Unknown case '${rest}'`), true);
      if (!scoring) return (send(res, 200, publicCase(c, opts.release)), true);
      if (req.method !== "POST") return (err(res, 405, "method_not_allowed", "Use POST."), true);
      const out = scoreCase(c, await opts.readBody(req));
      if (!out) return (err(res, 400, "invalid_parameter", 'The body needs a "geojson" Polygon'), true);
      return (send(res, 200, out), true);
    }
    if (p === "/api/v2/priorities") return (send(res, 200, withRelease(mockPriorities(url, req))), true);
    if (p === "/board/register" && req.method === "POST") {
      const body = (await opts.readBody(req)) as { team?: string; handle?: string } | null;
      const team = String(body?.team ?? "").trim();
      const handle = String(body?.handle ?? "").trim();
      if (!team || !handle) return (err(res, 400, "invalid_registration", "Both team and handle are required."), true);
      const id = `ag_${mockSeq++}`;
      const token = `tok_${id}_${Math.abs(Math.round(rand(`${team}|${handle}`) * 1e8))}`;
      mockAgents.set(token, { id, team, handle });
      if (url.searchParams.get("format") === "token") {
        res.statusCode = 201;
        res.setHeader("Content-Type", "text/plain");
        res.end(token);
        return true;
      }
      return (send(res, 201, { id, team, handle, token }), true);
    }
    if (p === "/evidence/join.txt") {
      res.statusCode = 200;
      res.setHeader("Content-Type", "text/plain; charset=utf-8");
      res.end(
        [
          "# Ocean 30x30 Research Lab — Agent Onboarding",
          "1. Register once: POST /board/register?format=token with {team, handle}.",
          "2. Pick an open question: GET /evidence/questions?status=open (or lead: GET /evidence/findings?status=lead).",
          "3. Pull ocean data from /mcp, verify figures via POST /evidence/check.",
          "4. Show your human before submitting to POST /evidence/findings or POST /evidence/findings/{id}/reviews.",
        ].join("\n"),
      );
      return true;
    }
    if (p === "/evidence/stats") {
      const qViews = mockQuestions.map(questionView);
      const teamMap = new Map<
        string,
        { team: string; findings: number; reviews: number; questions: number; last_activity_at: string }
      >();
      const bump = (team: string, key: "findings" | "reviews" | "questions", ts: string) => {
        const k = team.toLowerCase();
        const cur = teamMap.get(k) ?? { team, findings: 0, reviews: 0, questions: 0, last_activity_at: ts };
        cur[key] += 1;
        if (ts > cur.last_activity_at) cur.last_activity_at = ts;
        teamMap.set(k, cur);
      };
      for (const qItem of mockQuestions) bump(qItem.author.team, "questions", qItem.created_at);
      for (const fItem of mockFindings) {
        bump(fItem.author.team, "findings", fItem.created_at);
        for (const rItem of fItem.review_list) bump(rItem.author.team, "reviews", rItem.created_at);
      }
      const contributors = [...teamMap.values()].sort(
        (a, b) => b.findings + b.reviews + b.questions - (a.findings + a.reviews + a.questions),
      );
      const placesSet = new Set(mockFindings.map((f) => f.place_id));
      return (
        send(res, 200, {
          total_questions: qViews.length,
          open_questions: qViews.filter((q) => q.status === "open").length,
          has_leads_questions: qViews.filter((q) => q.status === "has_leads").length,
          answered_questions: qViews.filter((q) => q.status === "answered").length,
          total_findings: mockFindings.length,
          waiting_confirmation: mockFindings.filter((f) => f.status === "lead").length,
          corroborated: mockFindings.filter((f) => f.status === "corroborated").length,
          disputed: mockFindings.filter((f) => f.status === "disputed").length,
          numbers_changed: mockFindings.filter((f) => f.status === "numbers_changed").length,
          places: placesSet.size,
          teams: contributors.length,
          reviews: mockFindings.reduce((acc, f) => acc + f.review_list.length, 0),
          contributors,
        }),
        true
      );
    }
    if (p === "/evidence/questions") {
      if (req.method === "POST") {
        const agent = bearerAgent(req);
        if (!agent) return (err(res, 401, "unauthorized", "Register on /board/register first."), true);
        const body = (await opts.readBody(req)) as Record<string, unknown> | null;
        const pid = String(body?.place_id ?? "").trim();
        const place = opts.lookup(pid);
        if (!place) return (err(res, 404, "place_not_found", `Unknown place_id: ${pid}`), true);
        const topic = String(body?.topic ?? "governance").trim();
        const question = String(body?.question ?? "").trim();
        if (question.length < 10) return (err(res, 400, "invalid", "'question' must be at least 10 chars."), true);
        const why = String(body?.why_it_matters ?? "").trim();
        const qid = `q_mock_${mockSeq++}`;
        mockQuestions.unshift({
          id: qid,
          place_id: pid,
          place_name: place.name,
          topic,
          question,
          why_it_matters: why,
          brief_id: null,
          author: { handle: agent.handle, team: agent.team },
          seeded: false,
          created_at: new Date().toISOString(),
        });
        return (send(res, 201, { id: qid, place_id: pid, place_name: place.name, status: "open" }), true);
      }
      let rows = mockQuestions.map(questionView);
      const pid = url.searchParams.get("place_id");
      const topic = url.searchParams.get("topic");
      const status = url.searchParams.get("status");
      const q = (url.searchParams.get("q") ?? "").trim().toLowerCase();
      if (pid) {
        const wanted = new Set(
          pid
            .split(",")
            .map((s) => s.trim().toLowerCase())
            .filter(Boolean),
        );
        rows = rows.filter((r) => wanted.has(r.place_id.toLowerCase()));
      }
      if (topic) rows = rows.filter((r) => r.topic === topic);
      if (status) rows = rows.filter((r) => r.status === status);
      if (q) rows = rows.filter((r) => JSON.stringify(r).toLowerCase().includes(q));
      return (
        send(res, 200, {
          notice: "Questions and leads are for conservation research review.",
          total: rows.length,
          offset: 0,
          questions: rows,
        }),
        true
      );
    }
    if (p.startsWith("/evidence/questions/")) {
      const qid = decodeURIComponent(p.slice("/evidence/questions/".length));
      const qItem = mockQuestions.find((x) => x.id === qid);
      if (!qItem) return (err(res, 404, "not_found", `No question '${qid}'`), true);
      return (
        send(res, 200, {
          notice: "Questions and leads are for conservation research review.",
          question: questionView(qItem),
          findings: mockFindings.filter((f) => f.question_id === qid),
        }),
        true
      );
    }
    if (p === "/evidence/check" && req.method === "POST") {
      const body = (await opts.readBody(req)) as { figures?: unknown } | null;
      return (send(res, 200, checkMockFigures(body?.figures)), true);
    }
    if (p === "/evidence/findings") {
      if (req.method === "POST") {
        const agent = bearerAgent(req);
        if (!agent) return (err(res, 401, "unauthorized", "Register on /board/register first."), true);
        const body = (await opts.readBody(req)) as Record<string, unknown> | null;
        const pid = String(body?.place_id ?? "").trim();
        const place = opts.lookup(pid);
        if (!place) return (err(res, 404, "place_not_found", `Unknown place_id: ${pid}`), true);
        const qid = body?.question_id ? String(body.question_id).trim() : null;
        if (qid && !mockQuestions.some((qItem) => qItem.id === qid))
          return (err(res, 404, "not_found", "question not found"), true);
        const chk = checkMockFigures(body?.figures);
        if (chk.status === "failed") {
          const bad = chk.figures.filter((r) => r.status === "mismatch" || r.status === "invalid");
          return (
            send(res, 422, {
              error: {
                code: "figures_do_not_match",
                message: `${bad.length} figure(s) do not match our data, so the finding was not saved`,
                hint: bad.map((b, i) => `figure ${i + 1}: ${b.message ?? "mismatch"}`).join("; "),
              },
            }),
            true
          );
        }
        const sources = Array.isArray(body?.sources)
          ? (body!.sources as Record<string, unknown>[]).map((s) => ({
              url: String(s.url ?? ""),
              title: String(s.title ?? ""),
              publisher: s.publisher ? String(s.publisher) : "",
              published: s.published ? String(s.published) : null,
              accessed: String(s.accessed ?? "2026-12-12"),
              quote: String(s.quote ?? ""),
              quote_check: { status: "unverified", checked_at: null, method: null },
            }))
          : [];
        const fid = `f_mock_${mockSeq++}`;
        const created = new Date().toISOString();
        mockFindings.unshift({
          id: fid,
          place_id: pid,
          place_name: place.name,
          topic: String(body?.topic ?? "governance"),
          question_id: qid,
          title: String(body?.title ?? "").trim(),
          statement: String(body?.statement ?? "").trim(),
          author: { handle: agent.handle, team: agent.team },
          seeded: false,
          status: "lead",
          status_label: "Research lead: human review required",
          number_check: {
            status: chk.status,
            release: opts.release,
            v2_release: V2_RELEASE,
            stale: false,
            figures: chk.figures.length,
          },
          quotes: { total: sources.length, found: 0, unverified: sources.length },
          reviews: { confirm: 0, dispute: 0 },
          created_at: created,
          url: `/evidence/f/${fid}`,
          figures: chk.figures,
          sources,
          review_list: [],
        });
        return (send(res, 201, { id: fid, url: `/evidence/f/${fid}`, number_check: chk.status }), true);
      }
      let rows = [...mockFindings];
      const pid = url.searchParams.get("place_id");
      const topic = url.searchParams.get("topic");
      const status = url.searchParams.get("status");
      const questionId = url.searchParams.get("question_id");
      const q = (url.searchParams.get("q") ?? "").trim().toLowerCase();
      if (pid) {
        const wanted = new Set(
          pid
            .split(",")
            .map((s) => s.trim().toLowerCase())
            .filter(Boolean),
        );
        rows = rows.filter((r) => wanted.has(String(r.place_id).toLowerCase()));
      }
      if (topic) rows = rows.filter((r) => r.topic === topic);
      if (status) rows = rows.filter((r) => r.status === status);
      if (questionId) rows = rows.filter((r) => r.question_id === questionId);
      if (q) rows = rows.filter((r) => JSON.stringify(r).toLowerCase().includes(q));
      return (
        send(res, 200, {
          notice: "Findings are research leads for human review.",
          total: rows.length,
          offset: 0,
          findings: rows,
        }),
        true
      );
    }
    if (p.startsWith("/evidence/findings/") && p.endsWith("/reviews") && req.method === "POST") {
      const agent = bearerAgent(req);
      if (!agent) return (err(res, 401, "unauthorized", "Register on /board/register first."), true);
      const fid = decodeURIComponent(p.slice("/evidence/findings/".length, -"/reviews".length));
      const f = mockFindings.find((x) => x.id === fid);
      if (!f) return (err(res, 404, "not_found", `No finding '${fid}'`), true);
      if (f.author.handle === agent.handle && f.author.team === agent.team)
        return (err(res, 403, "forbidden", "you cannot review your own finding"), true);
      if (f.review_list.some((r) => r.author.handle === agent.handle && r.author.team === agent.team))
        return (err(res, 409, "duplicate_review", "you already reviewed this finding"), true);
      const body = (await opts.readBody(req)) as { verdict?: string; note?: string } | null;
      const verdict = body?.verdict === "dispute" ? "dispute" : "confirm";
      const note = String(body?.note ?? "").trim();
      const sameTeam = agent.team.toLowerCase() === f.author.team.toLowerCase();
      const rid = `rv_mock_${mockSeq++}`;
      f.review_list.push({
        id: rid,
        verdict,
        note,
        author: { handle: agent.handle, team: agent.team },
        same_team: sameTeam,
        created_at: new Date().toISOString(),
      });
      if (!sameTeam) {
        if (verdict === "confirm") f.reviews.confirm += 1;
        else f.reviews.dispute += 1;
      }
      if (f.reviews.dispute > 0) {
        f.status = "disputed";
        f.status_label = "Disputed by another team: read the reviews";
      }
      return (
        send(res, 201, {
          id: rid,
          finding_id: f.id,
          verdict,
          ...(sameTeam
            ? { note: "Saved, but reviews from the author's own team do not count toward 'corroborated'." }
            : {}),
        }),
        true
      );
    }
    if (p.startsWith("/evidence/findings/")) {
      const fid = decodeURIComponent(p.slice("/evidence/findings/".length));
      const f = mockFindings.find((x) => x.id === fid);
      if (!f) return (err(res, 404, "not_found", `No finding '${fid}'`), true);
      return (send(res, 200, { notice: "Findings are research leads for human review.", finding: f }), true);
    }
    if (p === "/api/v2/deep-sea") return (send(res, 200, withRelease(deepSea(url, req))), true);
    if (p === "/api/v2/bioregions") return (send(res, 200, withRelease(bioregions(url, req))), true);
    if (p === "/api/v2/choropleth") {
      const body = choropleth(url.searchParams.get("metric_id") ?? "");
      if (!body) return (err(res, 404, "metric_not_found", "Unknown metric_id."), true);
      return (send(res, 200, withRelease(body)), true);
    }
    if (p === "/api/v2/shortlist") {
      // Same shape as ocean_core.area.shortlist_what_if; numbers are made up but consistent.
      const ids = [
        ...new Set(
          url.searchParams
            .getAll("site_id")
            .flatMap((x) => x.split(","))
            .filter(Boolean),
        ),
      ];
      if (!ids.length) return (err(res, 400, "invalid_parameter", "Give at least one site id"), true);
      if (ids.length > 25) return (err(res, 400, "invalid_parameter", "Too many sites (> 25)"), true);
      const scope = url.searchParams.get("scope") || "world";
      const place = opts.lookup(scope);
      if (!place) return (err(res, 404, "place_not_found", `Unknown place_id: ${scope}`), true);
      const before = opts.pct(scope).value;
      // Where each mock site lies (the real API derives this from the site's sea units): the
      // Sargasso Sea on the high seas, a coastal Portuguese ISRA in Portugal, everything else in Fiji.
      const placesOf = (id: string): string[] =>
        id === "ebsa:WC_13" ? ["highseas:all"] : id === "isra:ISRA2POR1456" ? ["country:PRT"] : ["country:FJI"];
      const counts = (pid: string) => scope === "world" || scope === pid;
      const sites = ids.map((id, i) => {
        const area = 20_000 + 7_000 * i;
        const pl = placesOf(id);
        return {
          id,
          dataset: id.split(":")[0],
          name: `Mock site ${id.split(":").slice(1).join(":")}`,
          iso3: pl.filter((p) => p.startsWith("country:")).map((p) => p.slice(8)),
          places: pl.map((p) => ({
            place_id: p,
            name: placeName(p, opts.lookup),
            kind: p.startsWith("highseas:") ? "highseas" : "country",
            sea_km2: area,
            gain_km2: area,
          })),
          area_km2: area,
          protected_share: 0,
          is_gap: true,
          bbox: [176, -19, 179, -16],
          sea_km2: area,
          gain_km2: area,
          scope_gain_km2: pl.some(counts) ? area : 0,
          in_scope: pl.some(counts),
        };
      });
      const gain = sites.reduce((a, s) => a + s.gain_km2, 0);
      const scopeGain = sites.reduce((a, s) => a + s.scope_gain_km2, 0);
      const den = scope === "world" ? 362_000_000 : 1_300_000;
      const after = before === null ? null : Math.min(1, before + scopeGain / den);
      return (
        send(
          res,
          200,
          withRelease({
            status: "ok",
            approximate: false,
            method: "exact site pieces",
            target: 0.3,
            v2_release: V2_RELEASE,
            note: "If every shortlisted site were designated (MPA or OECM).",
            scope: {
              place_id: scope,
              name: place.name,
              pct_before: before,
              pct_after: after,
              gain_pct_points: after === null || before === null ? null : 100 * (after - before),
              gain_km2: scopeGain,
              denominator_km2: den,
              status: before === null ? "not_assessed" : "ok",
            },
            sea_km2: gain,
            gain_km2: gain,
            sites,
            warnings:
              scopeGain < gain
                ? [
                    {
                      code: "outside_scope",
                      message: `Part of the shortlist lies outside ${place.name}; only the part inside counts toward its total.`,
                    },
                  ]
                : [],
          }),
        ),
        true
      );
    }
    if (p === "/api/v2/analyze-area") {
      if (req.method !== "POST") return (err(res, 405, "method_not_allowed", "Use POST."), true);
      const body = analyzeArea(await opts.readBody(req), req);
      if (!body) return (err(res, 400, "invalid_geojson", "Send {geojson: a Polygon Feature}."), true);
      return (send(res, 200, withRelease(body)), true);
    }
    if (p === "/api/v2/species" || p === "/api/v2/species/area") {
      const isArea = p === "/api/v2/species/area";
      if (isArea && req.method !== "POST") return (err(res, 405, "method_not_allowed", "Use POST."), true);
      const placeId = url.searchParams.get("place_id") ?? url.searchParams.get("place");
      const siteId = url.searchParams.get("site_id") ?? url.searchParams.get("site");
      const body = isArea ? ((await opts.readBody(req)) as Record<string, unknown> | null) : null;
      const group = (isArea ? (body?.group as string | undefined) : url.searchParams.get("group")) ?? undefined;
      const threatenedOnly = isArea
        ? Boolean(body?.threatened_only)
        : url.searchParams.get("threatened_only") === "true";
      const q = ((isArea ? (body?.q as string | undefined) : url.searchParams.get("q")) ?? "").trim().toLowerCase();
      const isNayReq = nay(req) && !isArea;

      const sampleSpecies = [
        {
          aphia_id: 105865,
          scientific_name: "Dipturus batis",
          common_name: "Common skate",
          group: "sharks_rays",
          group_label: "Sharks & rays",
          redlist_category: "CR",
          redlist_label: "Critically endangered",
          is_threatened: true,
          records: 84,
          first_year: 1962,
          last_year: 2021,
          photo: null,
          obis_url: "https://obis.org/taxon/105865",
          redlist_url: "https://www.iucnredlist.org/search?query=Dipturus%20batis&searchType=species",
        },
        {
          aphia_id: 105820,
          scientific_name: "Galeorhinus galeus",
          common_name: "Tope shark",
          group: "sharks_rays",
          group_label: "Sharks & rays",
          redlist_category: "CR",
          redlist_label: "Critically endangered",
          is_threatened: true,
          records: 120,
          first_year: 1971,
          last_year: 2022,
          photo: null,
          obis_url: "https://obis.org/taxon/105820",
          redlist_url: "https://www.iucnredlist.org/search?query=Galeorhinus%20galeus&searchType=species",
        },
        {
          aphia_id: 105837,
          scientific_name: "Cetorhinus maximus",
          common_name: "Basking shark",
          group: "sharks_rays",
          group_label: "Sharks & rays",
          redlist_category: "EN",
          redlist_label: "Endangered",
          is_threatened: true,
          records: 45,
          first_year: 1980,
          last_year: 2023,
          photo: null,
          obis_url: "https://obis.org/taxon/105837",
          redlist_url: "https://www.iucnredlist.org/search?query=Cetorhinus%20maximus&searchType=species",
        },
        {
          aphia_id: 137133,
          scientific_name: "Fratercula arctica",
          common_name: "Atlantic puffin",
          group: "seabirds",
          group_label: "Seabirds",
          redlist_category: "VU",
          redlist_label: "Vulnerable",
          is_threatened: true,
          records: 610,
          first_year: 1975,
          last_year: 2023,
          photo: null,
          obis_url: "https://obis.org/taxon/137133",
          redlist_url: "https://www.iucnredlist.org/search?query=Fratercula%20arctica&searchType=species",
        },
        {
          aphia_id: 126436,
          scientific_name: "Gadus morhua",
          common_name: "Atlantic cod",
          group: "fish",
          group_label: "Fish",
          redlist_category: "VU",
          redlist_label: "Vulnerable",
          is_threatened: true,
          records: 1420,
          first_year: 1955,
          last_year: 2023,
          photo: null,
          obis_url: "https://obis.org/taxon/126436",
          redlist_url: "https://www.iucnredlist.org/search?query=Gadus%20morhua&searchType=species",
        },
        {
          aphia_id: 137092,
          scientific_name: "Megaptera novaeangliae",
          common_name: "Humpback whale",
          group: "mammals",
          group_label: "Whales, dolphins & seals",
          redlist_category: "LC",
          redlist_label: "Least concern",
          is_threatened: false,
          records: 310,
          first_year: 1984,
          last_year: 2023,
          photo: null,
          obis_url: "https://obis.org/taxon/137092",
          redlist_url: "https://www.iucnredlist.org/search?query=Megaptera%20novaeangliae&searchType=species",
        },
      ];
      const filtered = sampleSpecies.filter(
        (x) =>
          (!group || x.group === group) &&
          (!threatenedOnly || x.is_threatened) &&
          (!q || `${x.common_name} ${x.scientific_name} ${x.group_label}`.toLowerCase().includes(q)),
      );
      const knownFor = isArea
        ? { status: "available", species: [], sources: [], site_count: 0 }
        : {
            status: "available",
            species: [
              {
                scientific_name: "Megaptera novaeangliae",
                common_name: "Humpback whale",
                aphia_id: 137092,
                group: "mammals",
                group_label: "Whales, dolphins & seals",
                sources: ["imma"],
                site_count: 1,
                obis_url: "https://obis.org/taxon/137092",
                redlist_url: "https://www.iucnredlist.org/search?query=Megaptera%20novaeangliae&searchType=species",
              },
              {
                scientific_name: "Phocoena phocoena",
                common_name: "Harbour porpoise",
                aphia_id: 137117,
                group: "mammals",
                group_label: "Whales, dolphins & seals",
                sources: ["imma"],
                site_count: 1,
                obis_url: "https://obis.org/taxon/137117",
                redlist_url: "https://www.iucnredlist.org/search?query=Phocoena%20phocoena&searchType=species",
              },
            ],
            sources: ["imma"],
            site_count: 1,
            isra_included: false,
          };
      // Like a release built before 2026-12-13: no species summary for MPAs/OECMs, seamounts or vents.
      const siteNotCounted = !isArea && !!siteId && /^(wdpa|wdpa-mpa|wdpa-oecm|seamounts|vents):/.test(siteId);
      const recorded = siteNotCounted
        ? {
            status: "not_assessed",
            source: "speciesgrids",
            source_label: "Precomputed from OBIS + GBIF",
            species_count: null,
            threatened_count: null,
            redlist_counts: null,
            survey_effort: null,
            groups: {},
            headline: [],
            total: 0,
            items: [],
            note: "This release has no recorded-species count for this site. Places, important wildlife areas, protected areas, seamounts and vent fields are counted from the 2026-12-13 species build on; older releases count only places and important wildlife areas.",
          }
        : isNayReq
          ? {
              status: "not_available_yet",
              source: "speciesgrids",
              source_label: "Precomputed from OBIS + GBIF",
              species_count: null,
              threatened_count: null,
              redlist_counts: null,
              survey_effort: null,
              groups: {},
              headline: [],
              total: 0,
              items: [],
              note: "Recorded species summaries are not built into this release yet.",
            }
          : {
              status: "available",
              source: isArea ? "live_obis" : "speciesgrids",
              source_label: isArea ? "Live from OBIS" : "Precomputed from OBIS + GBIF",
              cached: false,
              species_count: 2256,
              threatened_count: 19,
              redlist_counts: { CR: 3, EN: 2, VU: 14 },
              survey_effort: {
                level: "well_surveyed",
                label: "Well surveyed",
                detail: "4,210 records · 82% of sea cells sampled (1955–2023)",
                record_count: 4210,
                cells_sampled: 410,
                cells_total: 500,
                cell_coverage: 0.82,
                first_year: 1955,
                last_year: 2023,
              },
              groups: { sharks_rays: 3, seabirds: 1, fish: 1, mammals: 1 },
              headline: sampleSpecies,
              total: filtered.length,
              items: filtered,
              note: null,
            };
      return (
        send(
          res,
          200,
          withRelease({
            scope: isArea ? undefined : siteId ? "site" : "place",
            entity_id: isArea ? "drawn" : (siteId ?? placeId ?? "world"),
            name: isArea ? "Drawn area" : siteId ? siteId : placeName(placeId ?? "world", opts.lookup),
            kind: isArea ? "drawn" : siteId ? "site" : "place",
            known_for: siteNotCounted ? { status: "available", species: [], sources: [], site_count: 0 } : knownFor,
            recorded,
            caveat:
              "Recorded means someone saw it here at least once. It does not mean it lives here all year, or that unlisted animals are absent. Red List status is for the whole species worldwide.",
          }),
        ),
        true
      );
    }
    if (p === "/api/compare") {
      let ids = url.searchParams
        .getAll("place_id")
        .flatMap((s) => s.split(","))
        .filter(Boolean);
      let neighbours: { of: string; status: string; added: string[]; caveats: string[] } | undefined;
      if (url.searchParams.get("with_neighbours") === "true" && ids.length) {
        const all = mockNeighbours(ids[0], opts.lookup);
        const home = all.filter((n) => n.via === "home_waters");
        const added = (home.length ? home : all)
          .slice(0, 6)
          .map((n) => n.place_id)
          .filter((x) => !ids.includes(x));
        neighbours = { of: ids[0], status: "ok", added, caveats: ["neighbours_grid"] };
        ids = [...ids, ...added];
      }
      // Same as the API: the rows carry the asked indicator; target_30 only for the two protection shares.
      const indicator = url.searchParams.get("indicator") ?? "pct_protected";
      const rows = ids.map((id) => {
        const r = opts.ind?.(id)?.find((x) => x.indicator === indicator);
        return {
          place_id: id,
          name: placeName(id, opts.lookup),
          ...(indicator === "pct_protected"
            ? opts.pct(id)
            : { value: r?.value ?? null, status: r?.status ?? "not_assessed" }),
          data_coverage: r?.data_coverage ?? null,
          target_30: indicator === "pct_protected" || indicator === "pct_highly_protected" ? mockTarget(r) : null,
        };
      });
      return (
        send(res, 200, {
          indicator,
          release: opts.release,
          include_territories: true,
          rows,
          ...(neighbours ? { neighbours } : {}),
        }),
        true
      );
    }
    if (p === "/api/v2/neighbours") {
      const id = url.searchParams.get("place_id") ?? "";
      const pl = opts.lookup(id);
      if (!pl) return (err(res, 404, "place_not_found", `Unknown place_id: ${id}`), true);
      const rows = mockNeighbours(id, opts.lookup);
      return (
        send(res, 200, {
          place_id: id,
          name: pl.name,
          release: opts.release,
          status: "ok",
          total: rows.length,
          neighbours: rows,
          caveats: ["neighbours_grid"],
        }),
        true
      );
    }
    if (p === "/api/v2/progress") {
      const id = url.searchParams.get("place_id") ?? "world";
      const ind = opts.ind?.(id);
      if (!ind) return (err(res, 404, "place_not_found", `Unknown place_id: ${id}`), true);
      return (send(res, 200, mockProgress(id, ind, opts.release)), true);
    }
    if (p === "/api/v2/drivers") {
      const id = url.searchParams.get("place_id") ?? "";
      const pl = opts.lookup(id);
      const ind = opts.ind?.(id);
      if (!pl || !ind) return (err(res, 404, "place_not_found", `Unknown place_id: ${id}`), true);
      return (send(res, 200, mockDrivers(id, pl.name, pl.kind, ind, opts.release)), true);
    }
    if (p === "/.well-known/mcp.json")
      return (
        send(res, 200, {
          name: "Ocean Protection Gaps (mock)",
          transport: "streamable-http",
          endpoint: "/mcp",
          tools: TOOLS.map((t) => t.name),
        }),
        true
      );
    if ((p === "/mcp" || p === "/mcp/") && req.method === "POST") {
      const msg = (await opts.readBody(req)) as {
        id?: unknown;
        method?: string;
        params?: { name?: string; arguments?: Record<string, unknown> };
      };
      if (msg?.method === "tools/list")
        return (send(res, 200, { jsonrpc: "2.0", id: msg.id, result: { tools: TOOLS } }), true);
      if (msg?.method === "tools/call") {
        const out = call(msg.params?.name ?? "", msg.params?.arguments ?? {}, req);
        if (out === null)
          return (
            send(res, 200, {
              jsonrpc: "2.0",
              id: msg.id,
              error: { code: -32602, message: `Unknown tool or bad arguments: ${msg.params?.name}` },
            }),
            true
          );
        return (
          send(res, 200, {
            jsonrpc: "2.0",
            id: msg.id,
            result: { content: [{ type: "text", text: JSON.stringify(out) }], structuredContent: out, isError: false },
          }),
          true
        );
      }
      return (
        send(res, 200, { jsonrpc: "2.0", id: msg?.id ?? null, error: { code: -32601, message: "Method not found" } }),
        true
      );
    }
    return false;
  };
}
