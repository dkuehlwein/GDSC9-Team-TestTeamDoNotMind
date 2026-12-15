/**
 * Drag and keyboard resize handles for the v2 map workbench panels:
 * - Layer Studio (--studio-w, right edge of #studio)
 * - Ask the map drawer (--chat-w, left edge of #chat-drawer)
 * - Case drawer (--chat-w, left edge of #case-sec)
 * - Area details drawer (--details-h, top edge of #details)
 * Widths/heights live in CSS variables and persist in localStorage.
 */

const WIDTH_KEY = "gap-v2-panel-widths";
const DETAILS_HEIGHT_KEY = "gap-v2-details-height";

interface WidthPanelSpec {
  id: string;
  panel: HTMLElement;
  cssVar: "--studio-w" | "--chat-w";
  edge: "left" | "right";
  label: string;
  min: number;
  max: number;
  maxRatio: number;
  fallback: number;
}

function loadWidths(): Record<string, number> {
  try {
    return JSON.parse(localStorage.getItem(WIDTH_KEY) ?? "{}") as Record<string, number>;
  } catch {
    return {};
  }
}

function saveWidth(cssVar: string, px: number) {
  try {
    const all = loadWidths();
    all[cssVar] = px;
    localStorage.setItem(WIDTH_KEY, JSON.stringify(all));
  } catch {
    /* private mode */
  }
}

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

function setupWidthHandle(spec: WidthPanelSpec, onResize: () => void) {
  const root = document.documentElement;
  const saved = loadWidths();
  const maxFor = () => Math.max(spec.min, Math.round(Math.min(spec.max, window.innerWidth * spec.maxRatio)));

  const handle = document.createElement("div");
  handle.id = spec.id;
  handle.className = `panel-resizer panel-resizer-${spec.edge}`;
  handle.tabIndex = 0;
  handle.setAttribute("role", "separator");
  handle.setAttribute("aria-orientation", "vertical");
  handle.setAttribute("aria-label", spec.label);
  handle.setAttribute("aria-controls", spec.panel.id);
  handle.setAttribute("aria-valuemin", String(spec.min));
  handle.title = `${spec.label} (drag or use arrow keys; double-click to reset)`;
  spec.panel.appendChild(handle);

  let raf = 0;
  const notify = () => {
    cancelAnimationFrame(raf);
    raf = requestAnimationFrame(onResize);
  };

  const apply = (px: number, persist: boolean) => {
    const w = Math.round(Math.min(maxFor(), Math.max(spec.min, px)));
    root.style.setProperty(spec.cssVar, `${w}px`);
    handle.setAttribute("aria-valuenow", String(w));
    handle.setAttribute("aria-valuemax", String(maxFor()));
    if (persist) saveWidth(spec.cssVar, w);
    notify();
    return w;
  };

  const current = () => {
    const rectW = spec.panel.getBoundingClientRect().width;
    if (rectW > 0) return rectW;
    const varW = parseFloat(getComputedStyle(root).getPropertyValue(spec.cssVar));
    return Number.isFinite(varW) && varW > 0 ? varW : (saved[spec.cssVar] ?? spec.fallback);
  };

  apply(saved[spec.cssVar] ?? spec.fallback, false);

  const sync = () => {
    handle.hidden = spec.panel.hidden;
  };
  sync();
  new MutationObserver(sync).observe(spec.panel, { attributes: true, attributeFilter: ["hidden"] });

  handle.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    handle.setPointerCapture(e.pointerId);
    const startX = e.clientX;
    const startW = current();
    document.body.classList.add("is-resizing");
    const move = (ev: PointerEvent) => {
      const dx = ev.clientX - startX;
      // Right-edge handle grows when dragged right; left-edge handle grows when dragged left.
      apply(spec.edge === "right" ? startW + dx : startW - dx, false);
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

  handle.addEventListener("dblclick", () => apply(spec.fallback, true));

  handle.addEventListener("keydown", (e) => {
    const step = e.shiftKey ? 60 : 16;
    const grow = spec.edge === "right" ? "ArrowRight" : "ArrowLeft";
    const shrink = spec.edge === "right" ? "ArrowLeft" : "ArrowRight";
    let next: number | null = null;
    if (e.key === grow) next = current() + step;
    else if (e.key === shrink) next = current() - step;
    else if (e.key === "Home") next = spec.min;
    else if (e.key === "End") next = maxFor();
    if (next === null) return;
    e.preventDefault();
    apply(next, true);
  });

  window.addEventListener("resize", () => apply(current(), false));
}

function setupDetailsHeightHandle(panel: HTMLElement, onResize: () => void) {
  const root = document.documentElement;
  const min = 140;
  const maxFor = () => Math.max(min, Math.round(window.innerHeight * 0.65));

  const handle = document.createElement("div");
  handle.id = "resizer-details";
  handle.className = "panel-resizer panel-resizer-top";
  handle.tabIndex = 0;
  handle.setAttribute("role", "separator");
  handle.setAttribute("aria-orientation", "horizontal");
  handle.setAttribute("aria-label", "Resize area details panel");
  handle.setAttribute("aria-controls", panel.id);
  handle.setAttribute("aria-valuemin", String(min));
  handle.title = "Resize area details panel (drag or use arrow keys; double-click to reset)";
  panel.appendChild(handle);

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

export function setupV2Resize(onResize: () => void) {
  const studio = document.getElementById("studio");
  const chat = document.getElementById("chat-drawer");
  const caseSec = document.getElementById("case-sec");
  const details = document.getElementById("details");

  if (studio) {
    setupWidthHandle(
      {
        id: "resizer-studio",
        panel: studio,
        cssVar: "--studio-w",
        edge: "right",
        label: "Resize Layer Studio",
        min: 240,
        max: 560,
        maxRatio: 0.45,
        fallback: 320,
      },
      onResize,
    );
  }
  if (chat) {
    setupWidthHandle(
      {
        id: "resizer-chat",
        panel: chat,
        cssVar: "--chat-w",
        edge: "left",
        label: "Resize Ask the map panel",
        min: 300,
        max: 640,
        maxRatio: 0.48,
        fallback: 380,
      },
      onResize,
    );
  }
  if (caseSec) {
    setupWidthHandle(
      {
        id: "resizer-case",
        panel: caseSec,
        cssVar: "--chat-w",
        edge: "left",
        label: "Resize case panel",
        min: 300,
        max: 640,
        maxRatio: 0.48,
        fallback: 380,
      },
      onResize,
    );
  }
  if (details) {
    setupDetailsHeightHandle(details, onResize);
  }
}
