// Dev/test-only mock of the backend HTTP API described in docs/wiki/contracts.md.
// Enabled with VITE_MOCK=1 for `vite` and `vite preview`. Never part of the production build.
import { existsSync, readFileSync, statSync, createReadStream } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import type { IncomingMessage, ServerResponse } from "node:http";
import type { Plugin } from "vite";
import { createV2Mock, type MockIndicator, V2_PLACES } from "./v2";

const HERE = dirname(fileURLToPath(import.meta.url));
const FIX = join(HERE, "fixtures");
const GEO = join(HERE, "geo");
// Real tiles from the pipeline, used when they exist (MOCK_TILES=geojson forces the GeoJSON stand-ins).
const RELEASE_TILES =
  process.env.MOCK_TILES === "geojson" ? join(HERE, "no-tiles") : resolve(HERE, "../../release/tiles");

interface Place {
  place_id: string;
  kind: string;
  name: string;
  iso3: string | null;
  unit_ids: number[];
  bbox: [number, number, number, number];
  parent_ids: string[];
  aliases: string[];
}
interface UnitStat {
  area: number;
  prot: number;
  high: number;
  imp: number;
  imp_prot: number;
  iso3: string;
}

const load = <T>(f: string): T => JSON.parse(readFileSync(join(FIX, f), "utf8")) as T;
const places = load<{ places: Place[] }>("places.json").places;
const byId = new Map(places.map((p) => [p.place_id, p]));
const datasets =
  load<{ dataset_id: string; category?: string; status?: string; release_date?: string }[]>("datasets.json");
const importantNow = datasets
  .filter((d) => d.category === "important" && d.status === "available")
  .map((d) => d.dataset_id.toUpperCase());
const importantLater = datasets.filter((d) => d.category === "important" && d.status !== "available");
const importantDefinition =
  `Important areas are ${importantNow.join(", ") || "none yet"}.` +
  (importantNow.includes("KBA") ? " KBAs also cover land: only their part at sea is used." : "") +
  (importantLater.length
    ? ` Added when released: ${importantLater.map((d) => `${d.dataset_id.toUpperCase()} (${d.release_date})`).join(", ")}.`
    : "");
// Generated from ocean_core/glossary.py on the real release (see docs/wiki/contracts.md).
const glossary = load<unknown[]>("glossary.json");
// Generated from ocean_core/howto.py (tests/backend/test_chat_howto.py keeps it equal).
const howTo = load<{ id: string; task: string; steps: string[] }[]>("how_to.json");
const stats = load<{ release: string; mpatlas_iso3: string[]; units: Record<string, UnitStat> }>("unit_stats.json");
const mpatlasIso = new Set(stats.mpatlas_iso3);
let uploadSeq = 0;

// World place: a synthetic "World ocean" covering everything.
const WORLD_PLACE: Place = {
  place_id: "world",
  kind: "world",
  name: "World ocean",
  iso3: null,
  unit_ids: Object.keys(stats.units).map(Number),
  bbox: [-180, -85, 180, 85],
  parent_ids: [],
  aliases: ["global", "ocean", "high seas"],
};
byId.set("world", WORLD_PLACE);

// Sites: a lookup of clicked features, built from the mock geo so /api/sites works.
interface SiteRow {
  dataset: string;
  id: string;
  name: string;
  designation?: string;
  status?: string;
  iucn_cat?: string;
  is_gap?: boolean;
  protected_share?: number;
  bbox: [number, number, number, number];
  protection_level?: string;
}
function featureBBox(geom: { coordinates?: unknown }): [number, number, number, number] {
  let w = Infinity,
    s = Infinity,
    e = -Infinity,
    n = -Infinity;
  const walk = (c: unknown): void => {
    if (Array.isArray(c) && typeof c[0] === "number") {
      const [x, y] = c as number[];
      w = Math.min(w, x);
      e = Math.max(e, x);
      s = Math.min(s, y);
      n = Math.max(n, y);
    } else if (Array.isArray(c)) c.forEach(walk);
  };
  walk(geom.coordinates);
  return Number.isFinite(w) ? [w, s, e, n] : [-10, -10, 10, 10];
}
const sites = new Map<string, SiteRow>();
for (const name of ["ebsa", "wdpa-mpa", "wdpa-oecm", "mpatlas"]) {
  try {
    const fc = JSON.parse(readFileSync(join(GEO, `${name}.geojson`), "utf8")) as {
      features: { properties: Record<string, unknown>; geometry: { coordinates?: unknown } }[];
    };
    for (const f of fc.features) {
      const p = f.properties ?? {};
      const id = String(p.feature_id ?? p.id ?? "");
      if (!id) continue;
      sites.set(`${name}:${id}`, {
        dataset: name,
        id,
        name: String(p.name ?? id),
        designation: p.designation ? String(p.designation) : undefined,
        status: p.status ? String(p.status) : undefined,
        protection_level: p.protection_level ? String(p.protection_level) : undefined,
        // Same gap rule as the backend: under 0.1% protected.
        is_gap: typeof p.protected_share === "number" ? p.protected_share < 0.001 : p.is_gap === true,
        protected_share: typeof p.protected_share === "number" ? p.protected_share : undefined,
        bbox: featureBBox(f.geometry),
      });
    }
  } catch {
    /* no fixture */
  }
}

/** Name search over the mock sites, best match first (exact, prefix, word, contains). */
function searchSites(q: string, wanted: string[]) {
  const words = q.split(/\s+/);
  const out: { score: number; row: { dataset: string; id: string; name: string } & Record<string, unknown> }[] = [];
  for (const st of sites.values()) {
    if (st.dataset === "mpatlas" || (wanted.length && !wanted.includes(st.dataset))) continue;
    const n = norm(st.name);
    const score =
      n === q ? 0 : n.startsWith(q) ? 1 : ` ${n}`.includes(` ${q}`) ? 2 : words.every((w) => n.includes(w)) ? 3 : -1;
    if (score < 0) continue;
    const [w, s, e, nn] = st.bbox;
    out.push({
      score,
      row: {
        dataset: st.dataset,
        id: st.id,
        name: st.name,
        kind: st.dataset.startsWith("wdpa") ? "protected" : "important",
        area_km2: Math.round((e - w) * (nn - s) * 900),
        bbox: st.bbox,
        iso3: [],
      },
    });
  }
  return out.sort((a, b) => a.score - b.score || a.row.name.localeCompare(b.row.name)).map((x) => x.row);
}

// MPAtlas level per important site, deterministic for the mock: a site with
// 30%+ protected is well protected, every third other site is not assessed, the rest are not
// well protected. Same field names as the backend (ocean_core/release.py mpatlas_level).
type Level = "well_protected" | "not_well_protected" | "partly_assessed" | "not_assessed";
const LEVELS: Level[] = ["well_protected", "not_well_protected", "partly_assessed", "not_assessed"];
const levelOf = new Map<string, { level: Level; share: number | null; coverage: number | null }>();
let li = 0;
for (const [key, st] of sites) {
  if (st.dataset !== "ebsa") continue;
  const ps = st.protected_share ?? 0;
  const v =
    ps >= 0.3
      ? { level: "well_protected" as Level, share: ps, coverage: 1 }
      : li++ % 3 === 0
        ? { level: "not_assessed" as Level, share: null, coverage: null }
        : { level: "not_well_protected" as Level, share: Math.min(ps, 0.1), coverage: 1 };
  levelOf.set(key, v);
}
const levelCounts = (keys: string[]) =>
  Object.fromEntries(LEVELS.map((l) => [l, keys.filter((k) => levelOf.get(k)?.level === l).length]));

const norm = (s: string) =>
  s
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .trim();
const KIND_ORDER: Record<string, number> = {
  country: 0,
  region: 1,
  subregion: 2,
  iho: 3,
  eez: 4,
  highseas: 5,
  world: 8,
};

/** Levenshtein, bounded — used only for the small did_you_mean suggestion list. */
function editDistance(a: string, b: string): number {
  const m = a.length,
    n = b.length;
  if (Math.abs(m - n) > 3) return 99;
  const row = Array.from({ length: n + 1 }, (_, i) => i);
  for (let i = 1; i <= m; i++) {
    let prev = row[0];
    row[0] = i;
    for (let j = 1; j <= n; j++) {
      const tmp = row[j];
      row[j] = Math.min(row[j] + 1, row[j - 1] + 1, prev + (a[i - 1] === b[j - 1] ? 0 : 1));
      prev = tmp;
    }
  }
  return row[n];
}

function send(res: ServerResponse, status: number, body: unknown) {
  res.statusCode = status;
  res.setHeader("Content-Type", "application/json");
  res.setHeader("Cache-Control", "no-store");
  res.end(JSON.stringify(body));
}
const error = (res: ServerResponse, status: number, code: string, message: string, hint = "") =>
  send(res, status, { error: { code, message, hint } });

const summary = (p: Place) => ({ place_id: p.place_id, kind: p.kind, name: p.name, iso3: p.iso3, bbox: p.bbox });

function searchPlaces(q: string, kind: string | null, limit: number) {
  const nq = norm(q);
  const scored: [number, Place][] = [];
  for (const p of places) {
    if (kind && !kind.split(",").includes(p.kind)) continue;
    if (!nq) {
      scored.push([KIND_ORDER[p.kind] ?? 9, p]);
      continue;
    }
    const names = [p.name, ...p.aliases].map(norm);
    let s = -1;
    if (p.iso3 && norm(p.iso3) === nq && p.kind === "country") s = 0;
    else if (names.some((n) => n === nq)) s = 1;
    else if (names.some((n) => n.startsWith(nq))) s = 2;
    else if (names.some((n) => n.split(/[\s-]+/).some((w) => w.startsWith(nq)))) s = 3;
    else if (names.some((n) => n.includes(nq))) s = 4;
    if (s >= 0) scored.push([s * 10 + (KIND_ORDER[p.kind] ?? 9), p]);
  }
  scored.sort((a, b) => a[0] - b[0] || a[1].name.localeCompare(b[1].name));
  const result = scored.slice(0, limit).map(([, p]) => summary(p));

  // Did_you_mean is filled only when there are no results (fuzzy typo matches).
  let didYouMean: ReturnType<typeof summary>[] = [];
  if (!result.length && nq) {
    const near: [number, Place][] = [];
    for (const p of places) {
      if (kind && !kind.split(",").includes(p.kind)) continue;
      const best = Math.min(...[p.name, ...p.aliases].map((n) => editDistance(nq, norm(n))));
      if (best <= 3) near.push([best, p]);
    }
    near.sort((a, b) => a[0] - b[0] || (KIND_ORDER[a[1].kind] ?? 9) - (KIND_ORDER[b[1].kind] ?? 9));
    didYouMean = near.slice(0, 5).map(([, p]) => summary(p));
  }
  return { places: result, did_you_mean: didYouMean };
}

// Mock heuristic for "has overseas territories" (the fixture has no sovereign/territory split):
// a country with many sea units, e.g. France (35) yes, Germany or Algeria (2) no.
function hasTerritories(place: { kind?: string; unit_ids: number[] } | undefined) {
  return !!place && place.kind === "country" && place.unit_ids.length > 5;
}

function indicators(ids: string[], includeTerritories = true, includeDisputed = false) {
  const unitIds = new Set<number>();
  for (const id of ids) {
    const place = byId.get(id);
    if (!place) continue;
    // Without territories, keep only the mainland unit (the first) of each place.
    const units = includeTerritories ? place.unit_ids : place.unit_ids.slice(0, 1);
    units.forEach((u) => unitIds.add(u));
  }
  let area = 0,
    prot = 0,
    imp = 0,
    impProt = 0;
  // The 10 cells of the face model (km²; wdpa_* inside WDPA designated/OECM, other_* outside;
  // s full/high, r unresolved, l less protected, u no level, n no MPAtlas record).
  const cells: Record<string, number> = Object.fromEntries(
    ["wdpa_s", "wdpa_r", "wdpa_l", "wdpa_u", "wdpa_n", "other_s", "other_r", "other_l", "other_u", "other_n"].map(
      (k) => [k, 0],
    ),
  );
  for (const u of unitIds) {
    const s = stats.units[String(u)];
    if (!s) continue;
    area += s.area;
    prot += s.prot;
    imp += s.imp;
    impProt += s.imp_prot;
    // Face model (ocean_core/indicators.py strict_result, release 2026-12-15.1): strict over the
    // whole area; data_coverage = share of recorded protection with a known MPAtlas level. The mock
    // has no faces, so each unit's cells are fixtures from its WDPA and MPAtlas areas:
    // - a country MPAtlas rates (mpatlas_iso3): strict inside WDPA up to its WDPA area, the rest of
    //   its WDPA "less protected"; Portugal (PRT) has 60% of its strict area outside WDPA, like the
    //   Azores network (2024) the WDPA does not list yet, plus some less protected MPAtlas-only area;
    // - Germany (DEU): its WDPA is "less protected" and 5% of its waters is an MPAtlas zone group
    //   whose level is unresolved (the Wadden Sea zones sharing one shape), so strict is 0.0%
    //   confirmed with area unresolved;
    // - anything else: WDPA with no MPAtlas record (e.g. none in Fiji).
    let c: Partial<Record<string, number>>;
    if (mpatlasIso.has(s.iso3)) {
      const out = s.iso3 === "PRT" ? 0.6 : 0;
      const ws = Math.min(s.prot, s.high * (1 - out));
      const os = s.high - ws;
      const ol = s.iso3 === "PRT" ? Math.min(s.high * 0.3, Math.max(0, s.area - s.prot - os)) : 0;
      c = { wdpa_s: ws, wdpa_l: s.prot - ws, other_s: os, other_l: ol };
    } else if (s.iso3 === "DEU") c = { wdpa_l: s.prot, other_r: Math.max(0, (s.area - s.prot) * 0.05) };
    else c = { wdpa_n: s.prot };
    let used = 0;
    for (const [k, v] of Object.entries(c)) {
      cells[k] += v ?? 0;
      used += v ?? 0;
    }
    cells.other_n += Math.max(0, s.area - used);
  }
  const high = cells.wdpa_s + cells.other_s;
  const recorded = area - cells.other_n;
  const resolved = high + cells.wdpa_l + cells.other_l;
  const unresolvedKm2 = cells.wdpa_r + cells.other_r;
  const coverage = recorded > 0 ? Math.min(1, resolved / recorded) : 1;
  const scope = {
    place_ids: ids,
    include_territories: includeTerritories,
    includes_territories: includeTerritories,
    sea_area_count: unitIds.size,
    area_km2: Math.round(area),
    territories_available: ids.some((id) => hasTerritories(byId.get(id))),
    // Disputed waters (contract: left out by default). The mock has no claim pieces, so Argentina
    // stands in: it names the Falklands / Malvinas claim the real release leaves out.
    include_disputed: includeDisputed,
    disputed_available: ids.includes("country:ARG"),
    disputed_excluded:
      ids.includes("country:ARG") && !includeDisputed
        ? ["Overlapping claim Falkland / Malvinas Islands: United Kingdom / Argentina"]
        : [],
    disputed_included:
      ids.includes("country:ARG") && includeDisputed
        ? ["Overlapping claim Falkland / Malvinas Islands: United Kingdom / Argentina"]
        : [],
  };
  const base = { scope, release: stats.release, method: "atomic-units-geodesic" };
  return {
    scope,
    release: stats.release,
    indicators: [
      {
        ...base,
        indicator: "pct_protected",
        value: area ? prot / area : null,
        numerator_km2: prot,
        denominator_km2: area,
        data_coverage: 1,
        status: area ? "ok" : "not_assessed",
        datasets: ["wdpa-mpa", "wdpa-oecm"],
        caveats: ["status_missing_not_unimportant", "indicative_only"],
      },
      !area
        ? {
            ...base,
            indicator: "pct_highly_protected",
            value: null,
            numerator_km2: null,
            denominator_km2: null,
            data_coverage: 0,
            status: "not_assessed",
            datasets: ["mpatlas"],
            caveats: ["empty_scope"],
          }
        : resolved > 0 || recorded <= 0
          ? {
              ...base,
              indicator: "pct_highly_protected",
              value: high / area,
              numerator_km2: high,
              denominator_km2: area,
              data_coverage: coverage,
              status: coverage >= 0.999 ? "ok" : "partial",
              datasets: ["mpatlas"],
              caveats: [
                ...(recorded <= 0 ? ["no_protection_recorded"] : coverage < 0.999 ? ["mpatlas_partial_coverage"] : []),
                ...(unresolvedKm2 > 0 ? ["mpatlas_unresolved_shared_geometry"] : []),
                ...(cells.other_s > 0 ? ["mpatlas_strict_outside_wdpa"] : []),
              ],
              share_less_protected: (cells.wdpa_l + cells.other_l) / area,
              share_unassessed: (cells.wdpa_u + cells.other_u) / area,
              share_unresolved: unresolvedKm2 / area,
              unresolved_km2: Math.round(unresolvedKm2 * 1000) / 1000,
              unresolved_records: unresolvedKm2 > 0 ? 3 : 0,
              breakdown: Object.fromEntries(Object.entries(cells).map(([k, v]) => [k, Math.round(v * 1000) / 1000])),
            }
          : {
              ...base,
              indicator: "pct_highly_protected",
              value: null,
              numerator_km2: null,
              denominator_km2: area,
              data_coverage: 0,
              status: "not_assessed",
              datasets: ["mpatlas"],
              caveats: ["mpatlas_partial_coverage"],
              share_less_protected: 0,
              share_unassessed: 0,
              share_unresolved: unresolvedKm2 / area,
              unresolved_km2: unresolvedKm2,
              unresolved_records: 0,
              breakdown: Object.fromEntries(Object.entries(cells).map(([k, v]) => [k, Math.round(v * 1000) / 1000])),
            },
      imp
        ? {
            ...base,
            indicator: "pct_important_protected",
            value: impProt / imp,
            numerator_km2: impProt,
            denominator_km2: imp,
            data_coverage: 1,
            status: "ok",
            datasets: ["ebsa", "wdpa-mpa", "wdpa-oecm"],
            caveats: ["status_missing_not_unimportant"],
          }
        : {
            ...base,
            indicator: "pct_important_protected",
            value: null,
            numerator_km2: 0,
            denominator_km2: 0,
            data_coverage: 0,
            status: "not_assessed",
            datasets: ["ebsa"],
            caveats: ["status_missing_not_unimportant"],
          },
      {
        ...base,
        indicator: "pressure_level",
        value: null,
        numerator_km2: null,
        denominator_km2: null,
        data_coverage: 0,
        status: "not_available_yet",
        datasets: [],
        caveats: ["pressure_not_available_yet"],
      },
    ],
  };
}

async function readBody(req: IncomingMessage): Promise<Buffer> {
  const chunks: Buffer[] = [];
  for await (const c of req) chunks.push(c as Buffer);
  return Buffer.concat(chunks);
}

function parseMultipartFile(body: Buffer, contentType: string): { filename: string; data: string } | null {
  const m = /boundary=(?:"([^"]+)"|([^;]+))/.exec(contentType);
  if (!m) return null;
  const boundary = `--${m[1] ?? m[2]}`;
  const text = body.toString("utf8");
  for (const part of text.split(boundary)) {
    const headerEnd = part.indexOf("\r\n\r\n");
    if (headerEnd < 0) continue;
    const headers = part.slice(0, headerEnd);
    const fn = /filename="([^"]*)"/.exec(headers);
    if (!fn) continue;
    return { filename: fn[1], data: part.slice(headerEnd + 4).replace(/\r\n$/, "") };
  }
  return null;
}

async function upload(req: IncomingMessage, res: ServerResponse) {
  const body = await readBody(req);
  if (body.length > 5 * 1024 * 1024) return error(res, 413, "too_large", "File is larger than 5 MB.");
  const file = parseMultipartFile(body, req.headers["content-type"] ?? "");
  if (!file) return error(res, 400, "no_file", "No file was sent. Choose a GeoJSON file.");
  if (!/\.(geojson|json)$/i.test(file.filename)) {
    return error(
      res,
      400,
      "unsupported_type",
      `Unsupported file type for '${file.filename}'. Only GeoJSON files (.geojson or .json, a FeatureCollection) are accepted.`,
    );
  }
  let parsed: { type?: string; features?: { properties?: Record<string, unknown> }[] };
  try {
    parsed = JSON.parse(file.data);
  } catch {
    return error(
      res,
      400,
      "invalid_json",
      `Could not parse '${file.filename}' as JSON. Only GeoJSON files (.geojson or .json) are accepted.`,
    );
  }
  if (parsed?.type !== "FeatureCollection" || !Array.isArray(parsed.features)) {
    return error(
      res,
      400,
      "not_feature_collection",
      'File is not a valid GeoJSON FeatureCollection (expected a JSON object with "type": "FeatureCollection" and a "features" array).',
    );
  }
  for (const f of parsed.features) f.properties = { ...(f.properties ?? {}), dataset: "UPLOADED" };
  uploadSeq += 1;
  send(res, 200, {
    status: "ok",
    upload_id: `upload-${uploadSeq}`,
    message: `Uploaded '${file.filename}' successfully: ${parsed.features.length} feature(s) added to the map.`,
    feature_count: parsed.features.length,
    quality: { checked: parsed.features.length, fixed: 0, flagged: 0, quarantined: 0 },
    geojson: parsed,
  });
}

// Chat (docs/wiki/chat-contract.md). Deterministic by keyword in the last user message:
// "fail" -> 503, "busy" -> 429 (Retry-After), "slow" -> 504, "zoom" -> move_map,
// "ebsa" -> set_filters, "how do i compare" -> the how-to steps (get_how_to), any other
// how-to question ("how do i filter by country?") -> steps without actions, "my area" or
// "drawn area" with a drawn area in the context (PT-5.1) -> an analyze_area answer,
// anything else -> a plain answer about the context's place.
interface ChatBody {
  messages?: { role?: string; content?: unknown }[];
  context?: { places?: string[]; area?: { name?: string; geojson?: unknown } };
}
function placeInText(text: string): Place | undefined {
  const t = norm(text);
  let best: Place | undefined;
  let bestLen = 0;
  for (const p of places) {
    for (const n of [p.name, ...p.aliases].map(norm)) {
      if (n.length < 4 || !t.includes(n)) continue;
      const better =
        n.length > bestLen ||
        (n.length === bestLen && best && (KIND_ORDER[p.kind] ?? 9) < (KIND_ORDER[best.kind] ?? 9));
      if (better) {
        best = p;
        bestLen = n.length;
      }
    }
  }
  return best;
}
function chat(raw: Buffer, res: ServerResponse) {
  let body: ChatBody;
  try {
    body = JSON.parse(raw.toString("utf8") || "{}");
  } catch {
    return error(res, 400, "bad_request", "Body is not JSON.");
  }
  const msgs = Array.isArray(body.messages) ? body.messages : [];
  if (!msgs.length || msgs.length > 20) return error(res, 400, "bad_request", "Send 1 to 20 messages.");
  if (
    msgs.some(
      (m) => typeof m.content !== "string" || m.content.length > 2000 || (m.role !== "user" && m.role !== "assistant"),
    )
  )
    return error(res, 400, "bad_request", "Each message needs a role and at most 2000 characters.");
  const last = msgs[msgs.length - 1];
  if (last.role !== "user") return error(res, 400, "bad_request", "The last message must be from the user.");
  const q = norm(String(last.content));
  if (q.includes("fail"))
    return error(res, 503, "chat_unavailable", "The chat model is not reachable.", "Try again later.");
  if (q.includes("busy")) {
    res.setHeader("Retry-After", "30");
    return error(res, 429, "rate_limited", "Too many requests.", "Wait and retry.");
  }
  if (q.includes("slow")) return error(res, 504, "chat_timeout", "The agent took longer than 45 s.");
  if (q.startsWith("how do i compare")) {
    const guide = howTo.find((g) => g.id === "compare_places");
    return send(res, 200, {
      answer: guide ? guide.steps.map((s) => `- ${s}`).join("\n") : "No how-to found.",
      actions: [],
      tools: [{ name: "get_how_to", ok: true }],
    });
  }
  if (/^(how (do|can|could|should) (i|we|you)|how to|where (is|are|do|can))\b/.test(q)) {
    // Any other how-to question: steps only, never a map change (eval 2026-12-06c).
    return send(res, 200, {
      answer: howTo.map((g) => `- ${g.task}: ${g.steps[0]}`).join("\n"),
      actions: [],
      tools: [{ name: "get_how_to", ok: true }],
    });
  }
  const ctxPlace = body.context?.places?.[0] ? byId.get(body.context.places[0]) : undefined;
  const place = placeInText(String(last.content)) ?? ctxPlace;
  const name = place?.name ?? "the world ocean";
  const ids = place ? [place.place_id] : ["world"];
  const ind = indicators(ids).indicators[0];
  const pctText = typeof ind.value === "number" ? `${(ind.value * 100).toFixed(1)}%` : "not assessed";
  if (q.includes("pacific region")) {
    // A named custom region (the system prompt's Pacific example).
    return send(res, 200, {
      answer:
        "The **Pacific region** (your own region, not an official one): Fiji, Papua New Guinea and the Solomon Islands.",
      actions: [{ type: "move_map", place_ids: ["country:FJI", "country:PNG", "country:SLB"], name: "Pacific region" }],
      tools: [{ name: "search_places", ok: true }],
    });
  }
  if (q.startsWith("show the site ")) {
    // Zoom to a named site (search_sites + move_map site).
    const hit = searchSites(norm(q.slice("show the site ".length)), [])[0];
    if (!hit)
      return send(res, 200, {
        answer: "I could not find that site.",
        actions: [],
        tools: [{ name: "search_sites", ok: true }],
      });
    return send(res, 200, {
      answer: `Zooming to **${hit.name}**.`,
      actions: [{ type: "move_map", site: { dataset: hit.dataset, id: hit.id, name: hit.name } }],
      tools: [{ name: "search_sites", ok: true }],
    });
  }
  if (q.startsWith("fit the box ")) {
    const bbox = q.slice("fit the box ".length).split(",").map(Number);
    return send(res, 200, { answer: "Moved the map.", actions: [{ type: "move_map", bbox }], tools: [] });
  }
  if (q.includes("zoom")) {
    const actions = place
      ? [{ type: "move_map", place_ids: [place.place_id] }]
      : [{ type: "move_map", bbox: [-180, -60, 180, 75] }];
    return send(res, 200, { answer: `Zooming to **${name}**.`, actions, tools: [{ name: "search_places", ok: true }] });
  }
  if (q.includes("my area") || q.includes("drawn area")) {
    const area = body.context?.area;
    if (!area?.geojson)
      return send(res, 200, { answer: "No drawn area is selected on the map.", actions: [], tools: [] });
    return send(res, 200, {
      answer: `Your area **${String(area.name ?? "Your drawn area").slice(0, 200)}**: protecting it would add new protected sea area (mock).`,
      actions: [],
      tools: [{ name: "analyze_area", ok: true }],
    });
  }
  if (q.includes("ebsa")) {
    return send(res, 200, {
      answer: `Showing EBSA gaps in **${name}**:\n- Layers: MPA and EBSA\n- View: gaps (no overlap)\nIndicative only.`,
      actions: [{ type: "set_filters", layers: ["wdpa-mpa", "ebsa"], view: "gaps", gaptypes: ["ebsa"] }],
      tools: [{ name: "get_gaps", ok: true }],
    });
  }
  return send(res, 200, {
    answer: `**${name}** has **${pctText}** of its sea area protected (MPAs and OECMs).\n- Missing status does not mean unimportant\n- Indicative only\nAsk "zoom to ${name}" or "show EBSA gaps".`,
    actions: [],
    tools: [{ name: "get_indicators", ok: true }],
  });
}

function serveFile(req: IncomingMessage, res: ServerResponse, path: string, type: string) {
  if (!existsSync(path)) return error(res, 404, "not_found", "No such file.");
  const size = statSync(path).size;
  res.setHeader("Content-Type", type);
  res.setHeader("Accept-Ranges", "bytes");
  const range = /bytes=(\d+)-(\d*)/.exec(req.headers.range ?? "");
  if (range) {
    const start = Number(range[1]);
    const end = range[2] ? Math.min(Number(range[2]), size - 1) : size - 1;
    res.statusCode = 206;
    res.setHeader("Content-Range", `bytes ${start}-${end}/${size}`);
    res.setHeader("Content-Length", String(end - start + 1));
    createReadStream(path, { start, end }).pipe(res);
  } else {
    res.setHeader("Content-Length", String(size));
    createReadStream(path).pipe(res);
  }
}

// v2 (/v2 page): /api/v2/*, /api/compare, /mcp. High-seas places resolve by id everywhere but are
// only offered by search to the v2 page (Referer /v2), so the v1 page and its tests are unchanged.
for (const hp of V2_PLACES) byId.set(hp.place_id, hp);
const handleV2 = createV2Mock({
  lookup: (id) => byId.get(id),
  pressure: (id) => (byId.has(id) ? indicators([id]).indicators.find((i) => i.indicator === "pressure_level") : null),
  pct: (id) => {
    const row = byId.has(id) ? indicators([id]).indicators.find((i) => i.indicator === "pct_protected") : undefined;
    return { value: row?.value ?? null, status: row?.status ?? "not_assessed" };
  },
  ind: (id) => (byId.has(id) ? (indicators([id]).indicators as unknown as MockIndicator[]) : null),
  v1Datasets: () => datasets as unknown as Record<string, unknown>[],
  release: stats.release,
  readBody: async (req) => {
    try {
      return JSON.parse((await readBody(req)).toString("utf8")) as unknown;
    } catch {
      return null;
    }
  },
});
const fromV2 = (req: IncomingMessage) => !/\/v1(\/|\?|$)/.test(new URL(req.headers.referer ?? "http://x/").pathname);

type Next = (err?: unknown) => void;
async function handle(req: IncomingMessage, res: ServerResponse, next: Next) {
  const url = new URL(req.url ?? "/", "http://mock");
  const p = url.pathname;
  try {
    if (p === "/health") return send(res, 200, { status: "ok", release: stats.release });
    if (await handleV2(req, res, url)) return;
    if (p === "/api/places") {
      const limit = Math.min(Number(url.searchParams.get("limit") ?? 10) || 10, 300);
      const found = searchPlaces(url.searchParams.get("q") ?? "", url.searchParams.get("kind"), limit);
      const nq = norm(url.searchParams.get("q") ?? "");
      const kind = url.searchParams.get("kind");
      if (fromV2(req) && nq) {
        // Same kind filter as the real API: ?kind=country must never offer the high seas.
        const extra = V2_PLACES.filter(
          (hp) =>
            (!kind || kind.split(",").includes(hp.kind)) && [hp.name, ...hp.aliases].some((n) => norm(n).includes(nq)),
        );
        found.places = [...extra.map((hp) => summary(hp)), ...found.places].slice(0, limit);
        if (extra.length) found.did_you_mean = [];
      }
      return send(res, 200, found);
    }
    if (p.startsWith("/api/places/")) {
      const place = byId.get(decodeURIComponent(p.slice("/api/places/".length)));
      if (!place) return error(res, 404, "place_not_found", "Unknown place_id.", "Search with GET /api/places?q=");
      // label_point at the bbox centre; scope facts on the place detail.
      const [w, s, e, n] = place.bbox;
      return send(res, 200, {
        ...place,
        unit_count: place.unit_ids.length,
        label_point: [(w + e) / 2, (s + n) / 2],
        sea_area_count: place.unit_ids.length,
        includes_territories: true,
        territories_included: hasTerritories(place),
      });
    }
    if (p === "/api/datasets") return send(res, 200, datasets);
    if (p === "/api/caveats")
      return send(res, 200, {
        release: stats.release,
        caveats: {
          status_missing_not_unimportant: "A missing protection status does not mean an area is not important.",
          indicative_only: "Findings are indicative only, not a recommendation to protect an area.",
          mpatlas_partial_coverage: "MPAtlas rates only part of the recorded protection; the rest has no known level.",
          // Same texts as ocean_core/indicators.py (the mock's France and Portugal now carry them).
          mpatlas_unresolved_shared_geometry:
            "Some MPAtlas zones share one identical shape but carry conflicting levels (e.g. a no-take zone drawn with its whole park's boundary). That area is 'unresolved': not counted as strict, reported apart (share_unresolved, unresolved_records).",
          mpatlas_strict_outside_wdpa:
            "MPAtlas records fully or highly protected zones here that the WDPA does not contain (e.g. a network the WDPA has not added yet). The two sources are measured independently; neither is capped at the other.",
          no_protection_recorded:
            "No protected area is recorded in WDPA or MPAtlas in this scope. That is the absence of a record, not proof that no protection exists.",
          pressure_not_available_yet:
            "Pressure indicators need the Global Fishing Watch data, which this release does not include yet.",
        },
      });
    if (p === "/api/indicators") {
      const ids = url.searchParams
        .getAll("place_id")
        .flatMap((s) => s.split(","))
        .filter(Boolean);
      const unknown = ids.filter((i) => !byId.has(i));
      if (!ids.length) return error(res, 400, "place_required", "Give at least one place_id.");
      if (unknown.length) return error(res, 404, "place_not_found", `Unknown place_id: ${unknown.join(", ")}`);
      const includeTerr = url.searchParams.get("include_territories") !== "false";
      const includeDisp = url.searchParams.get("include_disputed") === "true";
      return send(res, 200, indicators(ids, includeTerr, includeDisp));
    }
    if (p === "/api/gaps") {
      const ids = url.searchParams
        .getAll("place_id")
        .flatMap((s) => s.split(","))
        .filter(Boolean);
      if (!ids.length) return error(res, 400, "place_required", "Give at least one place_id.");
      const unknown = ids.filter((i) => !byId.has(i));
      if (unknown.length) return error(res, 404, "place_not_found", `Unknown place_id: ${unknown.join(", ")}`);
      // Important areas with no overlapping protection. Mock from EBSA gap features.
      // Mirror the real backend: the array is `sites`, each row carries feature_id/dataset_id.
      // Like the real API: `dataset` (comma-separated ids) filters; omitted = all important datasets.
      const wanted = (url.searchParams.get("dataset") ?? "")
        .split(",")
        .map((x) => x.trim())
        .filter(Boolean);
      const important = new Set(["ebsa", "imma", "kba"]);
      // Gap views: max_share sets the rule (default 0.001, the official "no overlap" rule).
      const maxRaw = url.searchParams.get("max_share");
      const maxShare = maxRaw === null ? 0.001 : Number(maxRaw);
      if (!(maxShare > 0 && maxShare <= 1))
        return error(res, 400, "invalid_parameter", "max_share must be above 0 and at most 1");
      const gapOf = (st: { protected_share?: number | null; is_gap?: boolean }) =>
        typeof st.protected_share === "number" ? st.protected_share < maxShare : !!st.is_gap;
      const all = [...sites.values()]
        .filter((st) => important.has(st.dataset) && (!wanted.length || wanted.includes(st.dataset)) && gapOf(st))
        .map((st) => ({
          name: st.name,
          dataset_id: st.dataset,
          feature_id: st.id,
          bbox: st.bbox,
          is_gap: true,
          protected_share: st.protected_share ?? 0,
          area_km2: Math.round((st.bbox[2] - st.bbox[0]) * (st.bbox[3] - st.bbox[1]) * 900),
        }));
      const limit = Number(url.searchParams.get("limit") ?? 50);
      // Without only_gaps the real API lists every site; the mock lists the gaps and counts levels over all sites.
      const onlyGaps = url.searchParams.get("only_gaps") === "true";
      const keys = [...levelOf.keys()].filter((k) => !wanted.length || wanted.includes(k.split(":")[0]));
      const counted = onlyGaps ? keys.filter((k) => all.some((g) => `${g.dataset_id}:${g.feature_id}` === k)) : keys;
      const siteRows = all.slice(0, limit);
      return send(res, 200, {
        scope: { place_ids: ids },
        release: stats.release,
        dataset: wanted.length ? wanted : null,
        gap_rule: `protected_share < ${maxShare}`,
        max_share: maxShare,
        total: onlyGaps ? all.length : keys.length,
        gap_count: all.length,
        well_min_share: 0.3,
        well_protected_rule: "highly_protected_share >= 0.3 (MPAtlas fully/highly protected)",
        level_counts: levelCounts(counted),
        sites: siteRows,
      });
    }
    if (p === "/api/well-protected") {
      const keys = [...levelOf.keys()];
      const ids = (l: Level) => keys.filter((k) => levelOf.get(k)!.level === l).map((k) => sites.get(k)!.id);
      return send(res, 200, {
        scope: { place_ids: ["world"] },
        release: stats.release,
        dataset: null,
        well_min_share: 0.3,
        well_protected_rule: "highly_protected_share >= 0.3 (MPAtlas fully/highly protected)",
        total: keys.length,
        level_counts: levelCounts(keys),
        feature_ids: {
          well_protected: ids("well_protected"),
          not_well_protected: ids("not_well_protected"),
          partly_assessed: ids("partly_assessed"),
          not_assessed: ids("not_assessed"),
        },
        caveats: ["indicative_only", "mpatlas_partial_coverage", "well_protected_whole_site"],
      });
    }
    if (p === "/api/overlap") {
      const ids = url.searchParams
        .getAll("place_id")
        .flatMap((s) => s.split(","))
        .filter(Boolean);
      if (!ids.length) return error(res, 400, "place_required", "Give at least one place_id.");
      const layers = (url.searchParams.get("layers") ?? "").split(",").filter(Boolean);
      const mode = url.searchParams.get("mode") ?? "two_or_more";
      // Mock: a fixed 10% of the important area (from the unit stats) where the groups overlap.
      const imp = indicators(ids).indicators[2].denominator_km2 ?? 0;
      const groups = (layers.length ? layers : ["ebsa", "imma", "kba"]).map((id) => ({
        id,
        label: id.toUpperCase(),
        layers: [id],
        datasets: [id],
        area_km2: imp,
      }));
      const ok = imp > 0 && groups.length >= 2;
      return send(res, 200, {
        scope: { place_ids: ids },
        release: stats.release,
        method: "atomic-units-geodesic",
        mode,
        group_by: "dataset",
        rule: "mock",
        groups,
        status: ok ? "ok" : "not_assessed",
        overlap_km2: ok ? Math.round(imp * 0.1) : null,
        union_km2: ok ? imp : null,
        share_of_union: ok ? 0.1 : null,
        share_of_scope: null,
        by_count: ok ? { "2": Math.round(imp * 0.1) } : {},
        pairs: [],
        caveats: ["indicative_only", "overlap_from_faces"],
      });
    }
    if (p === "/api/sites") {
      // Find sites by name (real backend: ocean_core/site_search.py).
      const q = norm(url.searchParams.get("q") ?? "");
      if (q.length < 2) return error(res, 400, "invalid_parameter", "q must have at least 2 letters or digits");
      const wanted = (url.searchParams.get("dataset") ?? "")
        .split(",")
        .map((x) => x.trim())
        .filter(Boolean);
      const limit = Math.min(Number(url.searchParams.get("limit") ?? 10) || 10, 50);
      const hits = searchSites(q, wanted);
      return send(res, 200, {
        query: url.searchParams.get("q"),
        release: stats.release,
        datasets: wanted.length ? wanted : ["ebsa", "wdpa-mpa", "wdpa-oecm"],
        total: hits.length,
        sites: hits.slice(0, limit),
      });
    }
    if (p.startsWith("/api/sites/")) {
      const rest = p.slice("/api/sites/".length);
      const slash = rest.indexOf("/");
      if (slash < 0) return error(res, 400, "bad_path", "Expected /api/sites/{dataset}/{id}.");
      const dataset = decodeURIComponent(rest.slice(0, slash));
      const sid = decodeURIComponent(rest.slice(slash + 1));
      const site =
        sites.get(`${dataset}:${sid}`) ??
        sites.get(`${dataset}:${dataset}:${sid}`) ??
        // Layer-named MPA/OECM keys (wdpa-mpa:<id>) carry the bare WDPA id; the tiles say wdpa:<id>.
        sites.get(`${dataset}:wdpa:${sid}`) ??
        (sid.startsWith(`${dataset}:`) ? sites.get(`${dataset}:${sid.slice(dataset.length + 1)}`) : undefined);
      if (!site)
        return error(
          res,
          404,
          "site_not_found",
          `No site ${sid} in ${dataset}.`,
          "Site ids come from the vector tiles.",
        );
      const [w, s, e, n] = site.bbox;
      const lvl = levelOf.get(`${dataset}:${site.id}`) ?? levelOf.get(`${dataset}:${sid}`);
      return send(res, 200, {
        dataset: site.dataset,
        id: site.id,
        name: site.name,
        designation: site.designation,
        status: site.status,
        iucn_cat: site.iucn_cat,
        area_km2: Math.round((e - w) * (n - s) * 900),
        bbox: site.bbox,
        places: [],
        release: stats.release,
        ...(site.dataset === "ebsa"
          ? { protected_share: site.protected_share ?? null, is_gap: site.is_gap ?? null }
          : {}),
        ...(lvl
          ? {
              highly_protected_share: lvl.share,
              mpatlas_coverage: lvl.coverage,
              mpatlas_level: lvl.level,
              well_protected: lvl.level === "well_protected" ? true : lvl.level === "not_well_protected" ? false : null,
            }
          : {}),
      });
    }
    if (p === "/api/help") {
      // The real upload limit is 5 MB, not 10 MB; definitions of "important areas".
      // Mirror the real backend's nested `upload` shape.
      return send(res, 200, {
        release: stats.release,
        upload: {
          max_bytes: 5 * 1024 * 1024,
          max_mb: 5,
          max_features: 5000,
          formats: ["GeoJSON"],
          extensions: [".geojson", ".json"],
          text: "Upload a GeoJSON FeatureCollection, up to 5 MB.",
        },
        // Like ocean_core.catalog.help_strings: derived from the (mock) datasets, not a fixed list.
        important_areas: importantNow,
        definitions: {
          important_areas: importantDefinition,
          gap: "An important area less than 0.1% covered by MPAs or OECMs.",
        },
        glossary,
        how_to: howTo,
      });
    }
    if (p === "/api/tiles.json") return send(res, 200, { base_url: "/tiles/" });
    if (p === "/api/analysis-export") {
      // Like report.py build_analysis: no place = the world; summary rows, then the view's sites.
      const ids = url.searchParams
        .getAll("place_id")
        .flatMap((s) => s.split(","))
        .filter(Boolean);
      const scope = ids.length ? ids : ["world"];
      const view = url.searchParams.get("view") ?? "gaps";
      const summary = scope.map((id) => ({
        place: byId.get(id)?.name ?? (id === "world" ? "World ocean" : id),
        place_ids: id,
      }));
      if (url.searchParams.get("format") === "json")
        return send(res, 200, {
          release: stats.release,
          disclaimer: "Indicative only",
          cite_as: `Ocean Protection Gaps, data release ${stats.release} (mock)`,
          view,
          summary,
          sites: [],
        });
      res.writeHead(200, {
        "Content-Type": "text/csv; charset=utf-8",
        "Content-Disposition": `attachment; filename="ocean-analysis-${stats.release}.csv"`,
      });
      return res.end(
        [
          `# Indicative only (mock); view ${view}`,
          "place,place_ids",
          ...summary.map((r) => `${r.place},${r.place_ids}`),
          "",
          "name,dataset,site_id",
        ].join("\n"),
      );
    }
    if (p === "/api/report") {
      const ids = url.searchParams
        .getAll("place_id")
        .flatMap((s) => s.split(","))
        .filter(Boolean);
      if (!ids.length) return error(res, 400, "place_required", "Give at least one place_id.");
      const rows = ids.map((id) => ({
        place: byId.get(id)?.name ?? (id === "world" ? "World ocean" : id),
        place_ids: id,
      }));
      if (url.searchParams.get("format") === "json")
        return send(res, 200, {
          release: stats.release,
          disclaimer: "Indicative only",
          cite_as: `Ocean Protection Gaps, data release ${stats.release} (mock)`,
          rows,
        });
      res.writeHead(200, {
        "Content-Type": "text/csv; charset=utf-8",
        // Named like the real route (report.py): the release id.
        "Content-Disposition": `attachment; filename="ocean-protection-report-${stats.release}.csv"`,
      });
      return res.end(
        ["# Indicative only (mock)", "place,place_ids", ...rows.map((r) => `${r.place},${r.place_ids}`)].join("\n"),
      );
    }
    if (p === "/api/upload" && req.method === "POST") return await upload(req, res);
    if (p === "/api/chat/status") return send(res, 200, { available: true, model: "mock-chat" });
    if (p === "/api/chat") {
      if (req.method !== "POST") return error(res, 405, "method_not_allowed", "Use POST.");
      return chat(await readBody(req), res);
    }
    if (p.startsWith("/tiles/") && p.endsWith(".pmtiles")) {
      const name = p.slice("/tiles/".length);
      if (name.includes("/") || name.includes("..")) return error(res, 400, "bad_path", "Bad tile path.");
      return serveFile(req, res, join(RELEASE_TILES, name), "application/octet-stream");
    }
    if (p.startsWith("/mock-geo/")) {
      const name = p.slice("/mock-geo/".length);
      if (!/^[a-z0-9-]+\.geojson$/.test(name)) return error(res, 400, "bad_path", "Bad path.");
      return serveFile(req, res, join(GEO, name), "application/geo+json");
    }
  } catch (e) {
    return error(res, 500, "mock_error", String(e));
  }
  next();
}

export function mockApi(): Plugin {
  return {
    name: "gdsc-mock-api",
    configureServer(server) {
      server.middlewares.use((req, res, next) => void handle(req, res, next));
    },
    configurePreviewServer(server) {
      server.middlewares.use((req, res, next) => void handle(req, res, next));
    },
  };
}
