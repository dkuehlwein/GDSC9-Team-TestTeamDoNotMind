// World headline: world ocean protected share and gap count.
import * as api from "./api";
import { append, byId, clear, h } from "./dom";
import { count, pct } from "./format";
import { indicatorIcon } from "./icons";
import { M_KM2, state } from "./state";
import { gapDatasetIds, overlapLayersParam, protectedLayerIds, protectedNote } from "./views";

/** World headline — "World ocean: x% protected, y gaps". It is always on and always
 *  follows the current gap types and gap rule, whatever the URL or selection. It must not touch
 *  the details panel: it is refreshed while a place is picked too. */
let headlineSeq = 0;
export async function showWorldHeadline() {
  const seq = ++headlineSeq;
  const el = byId("world-headline");
  try {
    const view = state.view;
    const [ind, gaps, extra] = await Promise.all([
      api.getIndicators(["world"], undefined, protectedLayerIds()).catch(() => null),
      api.getGaps(["world"], { datasets: gapDatasetIds() }).catch(() => null),
      // The analysis views put their own world figure in the headline.
      view === "well-protected"
        ? api
            .getSiteLevels(["world"], { datasets: gapDatasetIds() })
            .then((l) => (l.level_counts ? `${count(l.level_counts.well_protected)} well protected sites` : null))
            .catch(() => null)
        : view === "overlap" && overlapLayersParam() !== null
          ? api
              .getOverlap(["world"], { layers: overlapLayersParam() ?? undefined })
              .then((o) =>
                typeof o.overlap_km2 === "number" ? `${M_KM2(o.overlap_km2)} where 2+ types overlap` : null,
              )
              .catch(() => null)
          : Promise.resolve(null),
    ]);
    if (seq !== headlineSeq) return; // a newer toggle already asked; drop this stale answer
    const p = ind?.indicators.find((r) => r.indicator === "pct_protected");
    const pctText = p && typeof p.value === "number" ? pct(p.value) : null;
    const gapCount = extra ? undefined : gaps?.total;
    if (!pctText && gapCount === undefined) {
      el.hidden = true;
      return;
    }
    clear(el);
    // One inline text run (not flex items), so spaces and the comma stay where they belong and a
    // narrow screen wraps between phrases (.hl-part is nowrap), never inside one.
    append(
      el,
      indicatorIcon("pct_protected", 16),
      h(
        "span",
        { class: "hl-text" },
        h(
          "span",
          { class: "hl-part" },
          "World ocean: ",
          h("strong", {}, pctText ?? "—"),
          ` protected${protectedNote()}`,
        ),
        gapCount !== undefined ? ", " : null,
        gapCount !== undefined ? h("span", { class: "hl-part" }, `${count(gapCount)} gaps`) : null,
        extra ? ", " : null,
        extra ? h("span", { class: "hl-part" }, extra) : null,
      ),
    );
    el.hidden = false;
  } catch {
    if (seq === headlineSeq) el.hidden = true;
  }
}
