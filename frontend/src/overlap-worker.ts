/**
 * Web worker: where map layers overlap, computed from the polygons of the tiles in view (used
 * while tiles/overlap.pmtiles is not published). Runs off the main thread so the
 * map stays responsive. Input: polygons per dataset; output: GeoJSON features
 *   {layer: "ov", n: 2|3}  area in 2 (n=2) or 3+ (n=3) of the "types overlap" datasets
 *   {layer: "lm"}          area in every group of the "overlap only" layer mode
 */
import polygonClipping, { type Geom, type MultiPolygon } from "polygon-clipping";

export interface OverlapRequest {
  id: number;
  /** Polygons (GeoJSON Polygon/MultiPolygon coordinates) per dataset id. */
  geoms: Record<string, Geom[]>;
  /** "Types overlap" view: datasets to count (null = off). */
  types: string[] | null;
  /** "Overlap only" mode: groups that must all be present (null = off). */
  groups: string[][] | null;
}

export interface OverlapResult {
  id: number;
  features: GeoJSON.Feature[];
  error?: string;
  ms: number;
}

const { union, intersection, difference } = polygonClipping;

const unionAll = (gs: Geom[]): MultiPolygon => (gs.length ? union(gs[0], ...gs.slice(1)) : []);
const nonEmpty = (g: MultiPolygon) => g.length > 0;

/** Area in at least two (n=2) and at least three (n=3) of the given unions. */
function countOverlap(unions: MultiPolygon[]): { two: MultiPolygon; three: MultiPolygon } {
  const u = unions.filter(nonEmpty);
  const pairs: MultiPolygon[] = [];
  const triples: MultiPolygon[] = [];
  for (let i = 0; i < u.length; i++) {
    for (let j = i + 1; j < u.length; j++) {
      const ij = intersection(u[i], u[j]);
      if (!nonEmpty(ij)) continue;
      pairs.push(ij);
      for (let k = j + 1; k < u.length; k++) {
        const ijk = intersection(ij, u[k]);
        if (nonEmpty(ijk)) triples.push(ijk);
      }
    }
  }
  const two = unionAll(pairs);
  const three = unionAll(triples);
  return { two: nonEmpty(three) && nonEmpty(two) ? difference(two, three) : two, three };
}

/** Area in every group (a group = the union of its datasets). */
function allOverlap(groupUnions: MultiPolygon[]): MultiPolygon {
  if (groupUnions.length < 2 || groupUnions.some((g) => !nonEmpty(g))) return [];
  return intersection(groupUnions[0], ...groupUnions.slice(1));
}

export function computeOverlap(req: OverlapRequest): OverlapResult {
  const t0 = performance.now();
  const features: GeoJSON.Feature[] = [];
  const cache = new Map<string, MultiPolygon>();
  const dsUnion = (ds: string) => {
    let u = cache.get(ds);
    if (!u) cache.set(ds, (u = unionAll(req.geoms[ds] ?? [])));
    return u;
  };
  const feature = (g: MultiPolygon, props: Record<string, unknown>): GeoJSON.Feature => ({
    type: "Feature",
    properties: props,
    geometry: { type: "MultiPolygon", coordinates: g },
  });
  try {
    if (req.types && req.types.length >= 2) {
      const { two, three } = countOverlap(req.types.map(dsUnion));
      if (nonEmpty(two)) features.push(feature(two, { layer: "ov", n: 2 }));
      if (nonEmpty(three)) features.push(feature(three, { layer: "ov", n: 3 }));
    }
    if (req.groups && req.groups.length >= 2) {
      const lm = allOverlap(
        req.groups.map((g) => unionAll(g.flatMap((ds) => (dsUnion(ds).length ? [dsUnion(ds)] : [])))),
      );
      if (nonEmpty(lm)) features.push(feature(lm, { layer: "lm" }));
    }
    return { id: req.id, features, ms: Math.round(performance.now() - t0) };
  } catch (e) {
    return {
      id: req.id,
      features: [],
      error: String((e as Error)?.message ?? e),
      ms: Math.round(performance.now() - t0),
    };
  }
}

// Worker entry point. Only ever loaded with `new Worker(...)` (mapview.ts), never imported.
const scope = globalThis as unknown as {
  onmessage: (e: MessageEvent<OverlapRequest>) => void;
  postMessage: (m: OverlapResult) => void;
};
scope.onmessage = (e) => scope.postMessage(computeOverlap(e.data));
