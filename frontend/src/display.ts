// Display menu in the header: theme (Auto / Light / Dark), text size and map colours (standard
// or colour-blind safe). Each choice is saved
// in this browser (localStorage); index.html applies the saved theme and text size before first paint.
import { byId } from "./dom";
import { setPalette as usePalette, type PaletteId } from "./layers";
import { renderLayerList } from "./layer-panel";
import { renderMapLegend } from "./legend";
import { mv } from "./state";
import { renderViews } from "./views";

export type Theme = "auto" | "light" | "dark";
const THEME_KEY = "gap-theme";
const darkQuery = matchMedia("(prefers-color-scheme: dark)");

function load(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null; // private mode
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

export function themeChoice(): Theme {
  const t = load(THEME_KEY);
  return t === "light" || t === "dark" ? t : "auto";
}

/** Theme tokens (style.css data-theme blocks), then the base map, which reads the same tokens. */
function applyTheme(choice: Theme) {
  const meta = document.querySelector<HTMLMetaElement>('meta[name="color-scheme"]');
  if (meta) meta.content = choice === "auto" ? "light dark" : choice;
  const dark = choice === "dark" || (choice === "auto" && darkQuery.matches);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  mv.applyTheme();
}

export function setTheme(choice: Theme) {
  save(THEME_KEY, choice === "auto" ? null : choice);
  applyTheme(choice);
  for (const r of document.querySelectorAll<HTMLInputElement>('input[name="theme"]')) r.checked = r.value === choice;
}

// ---------------------------------------------------------------- text size

const SIZE_KEY = "gap-text-size";
/** Root font size steps in %. Every font size in style.css is in rem, so text scales with it;
 *  the layout holds at the largest step at 1280 x 720 and on phones. */
export const TEXT_SIZES = [90, 100, 110, 125];

export function textSize(): number {
  const n = Number(load(SIZE_KEY));
  return TEXT_SIZES.includes(n) ? n : 100;
}

export function setTextSize(pct: number) {
  const n = TEXT_SIZES.includes(pct) ? pct : 100;
  save(SIZE_KEY, n === 100 ? null : String(n));
  document.documentElement.style.fontSize = n === 100 ? "" : `${n}%`;
  const i = TEXT_SIZES.indexOf(n);
  byId("text-size-value").textContent = `${n}%`;
  // aria-disabled, not disabled: a button that disables itself would drop the keyboard focus.
  byId("text-smaller").setAttribute("aria-disabled", String(i === 0));
  byId("text-larger").setAttribute("aria-disabled", String(i === TEXT_SIZES.length - 1));
  byId("text-reset").setAttribute("aria-disabled", String(n === 100));
  mv.map.resize(); // the header and panels may have changed height
}

const stepSize = (d: number) =>
  setTextSize(TEXT_SIZES[Math.max(0, Math.min(TEXT_SIZES.length - 1, TEXT_SIZES.indexOf(textSize()) + d))]);

// ---------------------------------------------------------------- map colours

const PALETTE_KEY = "gap-palette";
export const paletteChoice = (): PaletteId => (load(PALETTE_KEY) === "cb" ? "cb" : "default");

/** Switch the dataset colours: map layers, legend, layer and view swatches. */
export function setPalette(id: PaletteId) {
  save(PALETTE_KEY, id === "cb" ? "cb" : null);
  usePalette(id);
  for (const r of document.querySelectorAll<HTMLInputElement>('input[name="palette"]')) r.checked = r.value === id;
  mv.applyPalette();
  renderLayerList();
  renderViews();
  renderMapLegend();
}

function setOpen(open: boolean, focusButton = false) {
  byId("display-panel").hidden = !open;
  const btn = byId("display-open");
  btn.setAttribute("aria-expanded", String(open));
  if (focusButton) btn.focus();
}

export function setupDisplayMenu() {
  const btn = byId("display-open");
  const panel = byId("display-panel");
  if (Object.hasOwn(HTMLElement.prototype, "popover")) {
    panel.addEventListener("toggle", (e) => {
      btn.setAttribute("aria-expanded", String((e as ToggleEvent).newState === "open"));
    });
  } else {
    panel.hidden = true;
    btn.addEventListener("click", () => setOpen(panel.hidden));
    // Esc closes the menu and returns focus to its button; a click elsewhere closes it.
    byId("display-menu").addEventListener("keydown", (e) => {
      if (e.key === "Escape" && !panel.hidden) {
        e.stopPropagation();
        setOpen(false, true);
      }
    });
    document.addEventListener("click", (e) => {
      if (!panel.hidden && !byId("display-menu").contains(e.target as Node)) setOpen(false);
    });
  }

  for (const r of document.querySelectorAll<HTMLInputElement>('input[name="theme"]')) {
    r.checked = r.value === themeChoice();
    r.addEventListener("change", () => r.checked && setTheme(r.value as Theme));
  }
  // Auto follows the OS live; a forced theme ignores it.
  darkQuery.addEventListener("change", () => {
    if (themeChoice() === "auto") applyTheme("auto");
  });
  window.addEventListener("storage", (e) => {
    if (e.key !== THEME_KEY) return;
    const choice = themeChoice();
    applyTheme(choice);
    for (const r of document.querySelectorAll<HTMLInputElement>('input[name="theme"]')) r.checked = r.value === choice;
  });
  applyTheme(themeChoice());

  byId("text-smaller").addEventListener("click", () => stepSize(-1));
  byId("text-larger").addEventListener("click", () => stepSize(1));
  byId("text-reset").addEventListener("click", () => setTextSize(100));
  setTextSize(textSize());

  // Before boot draws any layer, so the first paint already uses the saved palette.
  usePalette(paletteChoice());
  for (const r of document.querySelectorAll<HTMLInputElement>('input[name="palette"]')) {
    r.checked = r.value === paletteChoice();
    r.addEventListener("change", () => r.checked && setPalette(r.value as PaletteId));
  }
}
