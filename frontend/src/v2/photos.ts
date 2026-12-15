// Animal photos for the "What lives here" cards (product-vision.md §10).
// Photos are linked from Wikimedia Commons, never copied: the browser looks up the species'
// Wikidata item by its WoRMS AphiaID (property P850), takes its image (P18), and asks Commons
// for a thumbnail plus author and licence, which every card shows as a credit line.
// One SPARQL call and one Commons call per batch of cards; results are cached for the session.
// A species without a usable photo, or a lookup that fails (offline, mock mode, blocked), keeps
// its group icon.

export interface WikiPhoto {
  url: string;
  page: string;
  author: string | null;
  licence: string | null;
}

const SPARQL = "https://query.wikidata.org/sparql";
const COMMONS = "https://commons.wikimedia.org/w/api.php";
const BATCH = 40;
const CACHE_KEY = "v2.wikiPhotos.v1";

const cache = new Map<number, Promise<WikiPhoto | null>>();
const waiting = new Map<number, (p: WikiPhoto | null) => void>();
let timer: ReturnType<typeof setTimeout> | null = null;

function stored(): Record<string, WikiPhoto | null> {
  try {
    return JSON.parse(sessionStorage.getItem(CACHE_KEY) || "{}") as Record<string, WikiPhoto | null>;
  } catch {
    return {};
  }
}

function remember(id: number, p: WikiPhoto | null) {
  try {
    const all = stored();
    all[id] = p;
    sessionStorage.setItem(CACHE_KEY, JSON.stringify(all));
  } catch {
    /* storage full or blocked: memory cache still works */
  }
}

/** Plain text of Commons' HTML author field ("<a href=…>Name</a>" -> "Name"). */
function plain(html: string | undefined): string | null {
  if (!html) return null;
  // DOMParser builds an inert document: no scripts run and no images load from this HTML.
  const doc = new DOMParser().parseFromString(html, "text/html");
  const text = (doc.body.textContent || "").replace(/\s+/g, " ").trim();
  return text ? text.slice(0, 80) : null;
}

/** Photos beat drawings: Wikidata often lists an SVG diagram beside the real photo. */
function rank(file: string): number {
  return /\.svg$/i.test(file) ? 1 : 0;
}

async function lookup(ids: number[]): Promise<Map<number, WikiPhoto | null>> {
  const out = new Map<number, WikiPhoto | null>(ids.map((id) => [id, null]));
  const query = `SELECT ?id ?img WHERE { VALUES ?id { ${ids.map((i) => `"${i}"`).join(" ")} } ?t wdt:P850 ?id ; wdt:P18 ?img . }`;
  const res = await fetch(`${SPARQL}?format=json&query=${encodeURIComponent(query)}`, {
    headers: { Accept: "application/sparql-results+json" },
  });
  if (!res.ok) throw new Error(`wikidata ${res.status}`);
  const data = (await res.json()) as { results?: { bindings?: { id: { value: string }; img: { value: string } }[] } };
  const fileFor = new Map<number, string>();
  for (const b of data.results?.bindings ?? []) {
    const id = Number(b.id.value);
    const file = decodeURIComponent(b.img.value.split("/").pop() || "");
    const cur = fileFor.get(id);
    if (file && (!cur || rank(file) < rank(cur))) fileFor.set(id, file);
  }
  if (!fileFor.size) return out;

  const titles = [...new Set(fileFor.values())].map((f) => `File:${f}`);
  const params = new URLSearchParams({
    action: "query",
    format: "json",
    origin: "*",
    prop: "imageinfo",
    iiprop: "url|extmetadata",
    iiurlwidth: "160",
    iiextmetadatafilter: "Artist|LicenseShortName",
    titles: titles.join("|"),
  });
  const cres = await fetch(`${COMMONS}?${params}`);
  if (!cres.ok) throw new Error(`commons ${cres.status}`);
  type Info = {
    thumburl?: string;
    descriptionurl?: string;
    extmetadata?: Record<string, { value?: string }>;
  };
  const cdata = (await cres.json()) as {
    query?: {
      normalized?: { from: string; to: string }[];
      pages?: Record<string, { title: string; imageinfo?: Info[] }>;
    };
  };
  const norm = new Map((cdata.query?.normalized ?? []).map((n) => [n.from, n.to]));
  const byTitle = new Map<string, Info>();
  for (const p of Object.values(cdata.query?.pages ?? {})) if (p.imageinfo?.[0]) byTitle.set(p.title, p.imageinfo[0]);
  for (const [id, file] of fileFor) {
    const t = `File:${file}`;
    const info = byTitle.get(norm.get(t) ?? t) ?? byTitle.get(t.replace(/_/g, " "));
    if (!info?.thumburl) continue;
    out.set(id, {
      url: info.thumburl,
      page: info.descriptionurl ?? `https://commons.wikimedia.org/wiki/${encodeURIComponent(t)}`,
      author: plain(info.extmetadata?.Artist?.value),
      licence: plain(info.extmetadata?.LicenseShortName?.value),
    });
  }
  return out;
}

async function flush() {
  timer = null;
  const batch = [...waiting.entries()];
  waiting.clear();
  for (let i = 0; i < batch.length; i += BATCH) {
    const part = batch.slice(i, i + BATCH);
    try {
      const found = await lookup(part.map(([id]) => id));
      for (const [id, done] of part) {
        const p = found.get(id) ?? null;
        remember(id, p);
        done(p);
      }
    } catch {
      // Network or service failure: keep the icons, and try again on the next visit.
      for (const [id, done] of part) {
        cache.delete(id);
        done(null);
      }
    }
  }
}

/** The species' Wikimedia photo, or null (no photo, or lookup failed). Batches calls made in
 *  the same tick into one request. */
export function wikiPhoto(aphiaId: number | null | undefined): Promise<WikiPhoto | null> {
  if (!aphiaId) return Promise.resolve(null);
  const hit = cache.get(aphiaId);
  if (hit) return hit;
  const saved = stored();
  if (String(aphiaId) in saved) {
    const p = Promise.resolve(saved[aphiaId] ?? null);
    cache.set(aphiaId, p);
    return p;
  }
  const p = new Promise<WikiPhoto | null>((resolve) => waiting.set(aphiaId, resolve));
  cache.set(aphiaId, p);
  if (!timer) timer = setTimeout(() => void flush(), 0);
  return p;
}

/** "Photo: author, licence" with a link to the file page on Commons. */
export function creditText(p: { author?: string | null; licence?: string | null }): string {
  return `Photo: ${[p.author || "Wikimedia Commons", p.licence].filter(Boolean).join(", ")}`;
}
