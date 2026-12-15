// v2 Display menu: text size, colour-blind-safe map colours, and map labels toggle.
// Shares localStorage keys with v1's display.ts (gap-text-size, gap-palette) so choices carry over.
import { byId } from "../dom";
import { setPalette as usePalette, type PaletteId } from "../layers";
import type { V2Map } from "./map";

const SIZE_KEY = "gap-text-size";
const PALETTE_KEY = "gap-palette";
const LABELS_KEY = "gap-labels";

export const TEXT_SIZES = [90, 100, 110, 125];

function load(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function save(key: string, value: string | null) {
  try {
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, value);
  } catch {
    /* private mode */
  }
}

export function textSize(): number {
  const n = Number(load(SIZE_KEY));
  return TEXT_SIZES.includes(n) ? n : 100;
}

export function paletteChoice(): PaletteId {
  return load(PALETTE_KEY) === "cb" ? "cb" : "default";
}

export function labelsChoice(): boolean {
  return load(LABELS_KEY) !== "off";
}

export function setupV2Display(map: V2Map, onVisualChange: () => void) {
  const btn = document.getElementById("v2-display-open");
  const panel = document.getElementById("v2-display-panel");
  if (!btn || !panel) return;

  const setTextSize = (pct: number) => {
    const n = TEXT_SIZES.includes(pct) ? pct : 100;
    save(SIZE_KEY, n === 100 ? null : String(n));
    document.documentElement.style.fontSize = n === 100 ? "" : `${n}%`;
    const i = TEXT_SIZES.indexOf(n);
    byId("v2-text-size-value").textContent = `${n}%`;
    byId("v2-text-smaller").setAttribute("aria-disabled", String(i === 0));
    byId("v2-text-larger").setAttribute("aria-disabled", String(i === TEXT_SIZES.length - 1));
    byId("v2-text-reset").setAttribute("aria-disabled", String(n === 100));
    map.mv.map.resize();
  };

  const stepSize = (d: number) =>
    setTextSize(TEXT_SIZES[Math.max(0, Math.min(TEXT_SIZES.length - 1, TEXT_SIZES.indexOf(textSize()) + d))]);

  const setPalette = (id: PaletteId) => {
    save(PALETTE_KEY, id === "cb" ? "cb" : null);
    usePalette(id);
    byId("v2-palette-default").setAttribute("aria-pressed", String(id === "default"));
    byId("v2-palette-cb").setAttribute("aria-pressed", String(id === "cb"));
    map.mv.applyPalette();
    onVisualChange();
  };

  const setLabels = (on: boolean) => {
    save(LABELS_KEY, on ? null : "off");
    byId<HTMLInputElement>("v2-labels-toggle").checked = on;
    map.mv.setLabelsVisible(on);
  };

  // Native popover when supported, lightweight toggle fallback otherwise.
  if (Object.hasOwn(HTMLElement.prototype, "popover")) {
    panel.addEventListener("toggle", (e) => {
      btn.setAttribute("aria-expanded", String((e as ToggleEvent).newState === "open"));
    });
  } else {
    panel.hidden = true;
    const setOpen = (open: boolean, focusBtn = false) => {
      panel.hidden = !open;
      btn.setAttribute("aria-expanded", String(open));
      if (focusBtn) btn.focus();
    };
    btn.addEventListener("click", () => setOpen(panel.hidden));
    byId("v2-display-menu").addEventListener("keydown", (e) => {
      if (e.key === "Escape" && !panel.hidden) {
        e.stopPropagation();
        setOpen(false, true);
      }
    });
    document.addEventListener("click", (e) => {
      if (!panel.hidden && !byId("v2-display-menu").contains(e.target as Node)) setOpen(false);
    });
  }

  byId("v2-text-smaller").addEventListener("click", () => stepSize(-1));
  byId("v2-text-larger").addEventListener("click", () => stepSize(1));
  byId("v2-text-reset").addEventListener("click", () => setTextSize(100));
  byId("v2-palette-default").addEventListener("click", () => setPalette("default"));
  byId("v2-palette-cb").addEventListener("click", () => setPalette("cb"));
  byId<HTMLInputElement>("v2-labels-toggle").addEventListener("change", (e) => {
    setLabels((e.target as HTMLInputElement).checked);
  });

  window.addEventListener("storage", (e) => {
    if (e.key === SIZE_KEY) setTextSize(textSize());
    if (e.key === PALETTE_KEY) setPalette(paletteChoice());
    if (e.key === LABELS_KEY) setLabels(labelsChoice());
  });

  // Apply stored preferences on startup.
  setTextSize(textSize());
  setPalette(paletteChoice());
  setLabels(labelsChoice());
}
