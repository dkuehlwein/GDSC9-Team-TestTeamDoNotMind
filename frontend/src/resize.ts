/**
 * Drag handles that resize the left (filters) and right (chat) panels.
 * Each handle sits on the map edge next to its panel, so it hides with it.
 * Widths live in CSS variables and are remembered in localStorage.
 * Keyboard: focus the handle, then arrow keys (Shift = bigger steps), Home/End.
 */

interface PanelSpec {
  panel: HTMLElement;
  cssVar: "--sidebar-w" | "--chat-w";
  side: "left" | "right";
  label: string;
  min: number;
  max: number;
  fallback: number;
}

const KEY = "gap-panel-widths-v2"; // v2: wider default sidebar (tabs layout)

function loadWidths(): Record<string, number> {
  try {
    return JSON.parse(localStorage.getItem(KEY) ?? "{}") as Record<string, number>;
  } catch {
    return {};
  }
}

function saveWidth(cssVar: string, px: number) {
  try {
    const all = loadWidths();
    all[cssVar] = px;
    localStorage.setItem(KEY, JSON.stringify(all));
  } catch {
    /* private mode */
  }
}

export function setupPanelResize(host: HTMLElement, specs: PanelSpec[], onResize: () => void) {
  const saved = loadWidths();
  const root = document.documentElement;
  // Keep the map at least this wide, whatever the panels ask for.
  const maxFor = (s: PanelSpec) => Math.max(s.min, Math.min(s.max, window.innerWidth * 0.45));

  for (const s of specs) {
    const handle = document.createElement("div");
    handle.className = `panel-resizer panel-resizer-${s.side}`;
    handle.tabIndex = 0;
    handle.setAttribute("role", "separator");
    handle.setAttribute("aria-orientation", "vertical");
    handle.setAttribute("aria-label", s.label);
    handle.setAttribute("aria-controls", s.panel.id);
    handle.setAttribute("aria-valuemin", String(s.min));
    handle.title = `${s.label} (drag, or use arrow keys; double-click to reset)`;
    host.appendChild(handle);

    let raf = 0;
    const apply = (px: number, persist: boolean) => {
      const w = Math.round(Math.min(maxFor(s), Math.max(s.min, px)));
      root.style.setProperty(s.cssVar, `${w}px`);
      handle.setAttribute("aria-valuenow", String(w));
      handle.setAttribute("aria-valuemax", String(Math.round(maxFor(s))));
      if (persist) saveWidth(s.cssVar, w);
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(onResize);
      return w;
    };
    const current = () => s.panel.getBoundingClientRect().width || saved[s.cssVar] || s.fallback;
    apply(saved[s.cssVar] ?? s.fallback, false);

    // Show the handle only while its panel is visible.
    const sync = () => {
      handle.hidden = s.panel.hidden;
    };
    sync();
    new MutationObserver(sync).observe(s.panel, { attributes: true, attributeFilter: ["hidden"] });

    handle.addEventListener("pointerdown", (e) => {
      if (e.button !== 0) return;
      e.preventDefault();
      handle.setPointerCapture(e.pointerId);
      const startX = e.clientX;
      const startW = current();
      document.body.classList.add("is-resizing");
      const move = (ev: PointerEvent) => {
        const dx = ev.clientX - startX;
        apply(s.side === "left" ? startW + dx : startW - dx, false);
      };
      const up = () => {
        handle.removeEventListener("pointermove", move);
        handle.removeEventListener("pointerup", up);
        handle.removeEventListener("pointercancel", up);
        document.body.classList.remove("is-resizing");
        apply(current(), true);
      };
      handle.addEventListener("pointermove", move);
      handle.addEventListener("pointerup", up);
      handle.addEventListener("pointercancel", up);
    });

    handle.addEventListener("dblclick", () => apply(s.fallback, true));

    handle.addEventListener("keydown", (e) => {
      const step = e.shiftKey ? 60 : 16;
      // Arrow toward the map makes the panel wider.
      const grow = s.side === "left" ? "ArrowRight" : "ArrowLeft";
      const shrink = s.side === "left" ? "ArrowLeft" : "ArrowRight";
      let next: number | null = null;
      if (e.key === grow) next = current() + step;
      else if (e.key === shrink) next = current() - step;
      else if (e.key === "Home") next = s.min;
      else if (e.key === "End") next = maxFor(s);
      if (next === null) return;
      e.preventDefault();
      apply(next, true);
    });

    window.addEventListener("resize", () => apply(current(), false));
  }
}

const DETAILS_HEIGHT_KEY = "gap-details-height-v1";

function loadDetailsHeight(): number | null {
  try {
    const raw = localStorage.getItem(DETAILS_HEIGHT_KEY);
    if (!raw) return null;
    const n = Number(raw);
    return Number.isFinite(n) && n > 0 ? n : null;
  } catch {
    return null;
  }
}

function saveDetailsHeight(px: number | null) {
  try {
    if (px === null) localStorage.removeItem(DETAILS_HEIGHT_KEY);
    else localStorage.setItem(DETAILS_HEIGHT_KEY, String(px));
  } catch {
    /* private mode */
  }
}

/**
 * Horizontal drag handle on the bottom edge of the map to resize the details strip vertically.
 * When unset (default, or after double-click), the strip auto-sizes up to 36vh.
 */
export function setupDetailsResize(host: HTMLElement, panel: HTMLElement, onResize: () => void) {
  const root = document.documentElement;
  const min = 160;
  const maxFor = () => Math.max(min, Math.round(window.innerHeight * 0.65));

  const handle = document.createElement("div");
  handle.className = "panel-resizer panel-resizer-bottom";
  handle.tabIndex = 0;
  handle.setAttribute("role", "separator");
  handle.setAttribute("aria-orientation", "horizontal");
  handle.setAttribute("aria-label", "Resize details panel");
  handle.setAttribute("aria-controls", panel.id);
  handle.setAttribute("aria-valuemin", String(min));
  handle.title = "Resize details panel (drag, or use arrow keys; double-click to reset)";
  host.appendChild(handle);

  let raf = 0;
  const notify = () => {
    cancelAnimationFrame(raf);
    raf = requestAnimationFrame(onResize);
  };
  const apply = (px: number, persist: boolean) => {
    const h = Math.round(Math.min(maxFor(), Math.max(min, px)));
    root.style.setProperty("--details-h", `${h}px`);
    panel.classList.add("is-sized");
    handle.setAttribute("aria-valuenow", String(h));
    handle.setAttribute("aria-valuemax", String(maxFor()));
    if (persist) saveDetailsHeight(h);
    notify();
    return h;
  };
  const reset = () => {
    root.style.removeProperty("--details-h");
    panel.classList.remove("is-sized");
    handle.removeAttribute("aria-valuenow");
    handle.setAttribute("aria-valuemax", String(maxFor()));
    saveDetailsHeight(null);
    notify();
  };
  const current = () => panel.getBoundingClientRect().height || Math.round(window.innerHeight * 0.36);

  const saved = loadDetailsHeight();
  if (saved !== null) apply(saved, false);
  else handle.setAttribute("aria-valuemax", String(maxFor()));

  const sync = () => {
    handle.hidden = panel.hidden;
  };
  sync();
  new MutationObserver(sync).observe(panel, { attributes: true, attributeFilter: ["hidden"] });

  handle.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    handle.setPointerCapture(e.pointerId);
    const startY = e.clientY;
    const startH = current();
    document.body.classList.add("is-resizing-row");
    const move = (ev: PointerEvent) => {
      apply(startH + (startY - ev.clientY), false);
    };
    const up = () => {
      handle.removeEventListener("pointermove", move);
      handle.removeEventListener("pointerup", up);
      handle.removeEventListener("pointercancel", up);
      document.body.classList.remove("is-resizing-row");
      apply(current(), true);
    };
    handle.addEventListener("pointermove", move);
    handle.addEventListener("pointerup", up);
    handle.addEventListener("pointercancel", up);
  });

  handle.addEventListener("dblclick", reset);

  handle.addEventListener("keydown", (e) => {
    const step = e.shiftKey ? 60 : 16;
    let next: number | null = null;
    if (e.key === "ArrowUp") next = current() + step;
    else if (e.key === "ArrowDown") next = current() - step;
    else if (e.key === "Home") next = min;
    else if (e.key === "End") next = maxFor();
    if (next === null) return;
    e.preventDefault();
    apply(next, true);
  });

  window.addEventListener("resize", () => {
    if (panel.classList.contains("is-sized")) apply(current(), false);
    else handle.setAttribute("aria-valuemax", String(maxFor()));
  });
}
