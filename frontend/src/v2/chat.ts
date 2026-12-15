// "Ask the map": a small v2 chat drawer on the same POST /api/chat as the classic view.
// The agent's move_map / set_filters actions are applied through the v2 state.
// Partner theme 5 (docs/wiki/partner-themes.md PT-5.1–5.3): the selected drawn area goes along
// (by reference on the server), the reply names the data tools used with links to /methods, the
// chat is kept in localStorage (Clear asks first), the last map change can be undone and a
// running answer can be stopped (AbortController; the server then ends the agent).
import { byId, clear } from "../dom";
import {
  errorFor,
  errorText,
  readLines,
  renderAnswer,
  type ChatAction,
  type ChatMessage,
  type ChatResponse,
} from "../chat";
import { t } from "../i18n";
import { activeArea } from "./area";
import { byLayerId, LAYERS } from "./catalog";
import { DRAWN_ID, moveCamera } from "./places";
import { toast, update, view } from "./state";
import { h } from "./ui";
import type { ViewState } from "./urlstate";

const EXAMPLES = [
  "How much of Fiji's waters is protected?",
  "Which important areas in Australia have no protection?",
  "Show the Coral Sea",
];
/** Shown instead of the city examples while a drawn or uploaded area is selected. */
const AREA_EXAMPLE = "What would protecting my drawn area add?";

export const CHAT_STORE_KEY = "gdsc-v2-chat";
const MAX_MESSAGES = 20; // contract: at most 20 messages
const MAX_CHARS = 2000; // contract: each at most 2000 characters
const MAX_KEPT = 60; // bubbles kept in the browser
const MAX_AREA_CHARS = 500_000; // the server takes up to 512 KB of area GeoJSON (chat-contract.md)
const TIMEOUT_MS = 60_000; // the server gives up at 45 s (504); this only catches a dead connection

/** One bubble. Only user + bot pairs go back to the server; errors are shown, never sent. */
interface Entry {
  kind: "user" | "bot" | "error";
  text: string;
  tools?: { name: string; ok?: boolean }[];
  changes?: string[];
}
/** The map before the chat's last change (what Undo puts back). */
type Snapshot = Pick<ViewState, "page" | "place" | "site" | "layers" | "lens" | "tab" | "at" | "mode">;
interface Saved {
  v: 1;
  entries: Entry[];
  undo: Snapshot | null;
  /** Index of the entry whose bubble carries the Undo button. */
  undoAt: number | null;
  draft: string;
}

const state: Saved = load();
let busy = false;
let seq = 0; // Clear during a request drops its late answer
let activeCtrl: AbortController | null = null;
let stopRequested = false;

function load(): Saved {
  const empty: Saved = { v: 1, entries: [], undo: null, undoAt: null, draft: "" };
  try {
    const raw = localStorage.getItem(CHAT_STORE_KEY);
    if (!raw) return empty;
    const s = JSON.parse(raw) as Partial<Saved>;
    if (s.v !== 1 || !Array.isArray(s.entries)) return empty;
    const entries = s.entries
      .filter(
        (e): e is Entry =>
          !!e && typeof e.text === "string" && (e.kind === "user" || e.kind === "bot" || e.kind === "error"),
      )
      .slice(-MAX_KEPT);
    const undoAt = typeof s.undoAt === "number" && s.undoAt < entries.length && s.undo ? s.undoAt : null;
    return {
      v: 1,
      entries,
      undo: undoAt === null ? null : (s.undo ?? null),
      undoAt,
      draft: typeof s.draft === "string" ? s.draft.slice(0, MAX_CHARS) : "",
    };
  } catch {
    return empty;
  }
}

function save() {
  try {
    if (!state.entries.length && !state.draft) localStorage.removeItem(CHAT_STORE_KEY);
    else localStorage.setItem(CHAT_STORE_KEY, JSON.stringify(state));
  } catch {
    /* private mode or full: the chat still works, it is just not kept */
  }
}

function pushEntry(e: Entry): number {
  state.entries.push(e);
  if (state.entries.length > MAX_KEPT) {
    const drop = state.entries.length - MAX_KEPT;
    state.entries = state.entries.slice(drop);
    if (state.undoAt !== null) state.undoAt = state.undoAt - drop >= 0 ? state.undoAt - drop : null;
    if (state.undoAt === null) state.undo = null;
  }
  return state.entries.length - 1;
}

/** Completed question + answer pairs, then the new question; starts with a user turn. */
function apiMessages(question: string): ChatMessage[] {
  const out: ChatMessage[] = [];
  const es = state.entries;
  for (let i = 0; i < es.length - 1; i++) {
    if (es[i].kind === "user" && es[i + 1].kind === "bot") {
      out.push({ role: "user", content: es[i].text.slice(0, MAX_CHARS) });
      out.push({ role: "assistant", content: es[i + 1].text.slice(0, MAX_CHARS) });
      i++;
    }
  }
  out.push({ role: "user", content: question });
  // The list alternates and ends with the question, so an odd-length tail starts with a user turn.
  return out.length > MAX_MESSAGES ? out.slice(-(MAX_MESSAGES - 1)) : out;
}

export function closeChat() {
  const drawer = document.getElementById("chat-drawer");
  const toggle = document.getElementById("chat-toggle");
  if (!drawer || drawer.hidden) return;
  drawer.hidden = true;
  toggle?.setAttribute("aria-expanded", "false");
  toggle?.classList.remove("is-active");
  document.body.classList.remove("chat-open");
}

export function setupChat(onToggle: () => void) {
  const drawer = byId("chat-drawer");
  const toggle = byId("chat-toggle");
  const input = byId<HTMLTextAreaElement>("chat-input");
  const setOpen = (open: boolean) => {
    drawer.hidden = !open;
    toggle.setAttribute("aria-expanded", String(open));
    toggle.classList.toggle("is-active", open);
    document.body.classList.toggle("chat-open", open);
    if (open) {
      renderExamples();
      input.focus();
      scrollDown();
    } else toggle.focus();
    onToggle();
    setTimeout(onToggle, 230);
  };
  toggle.addEventListener("click", () => setOpen(drawer.hidden));
  byId("chat-close").addEventListener("click", () => setOpen(false));
  drawer.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    if (!byId("chat-confirm").hidden) {
      e.stopPropagation();
      hideConfirm();
      return;
    }
    setOpen(false);
  });
  byId<HTMLFormElement>("chat-form").addEventListener("submit", (e) => {
    e.preventDefault();
    if (busy) return; // keep the draft; Send comes back when the answer arrives
    const q = input.value.trim();
    if (!q) return;
    input.value = "";
    state.draft = "";
    void ask(q);
  });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      if (e.isComposing || e.keyCode === 229) return;
      e.preventDefault();
      byId<HTMLFormElement>("chat-form").requestSubmit();
    }
  });
  input.addEventListener("input", () => {
    state.draft = input.value.slice(0, MAX_CHARS);
    save();
  });
  byId("chat-stop").addEventListener("click", stop);
  byId("chat-clear").addEventListener("click", showConfirm);
  byId("chat-clear-no").addEventListener("click", hideConfirm);
  byId("chat-clear-yes").addEventListener("click", clearChat);

  input.value = state.draft;
  renderAll();
}

function renderExamples() {
  const ex = byId("chat-examples");
  clear(ex);
  ex.hidden = state.entries.length > 0;
  const qs = view.place === DRAWN_ID && activeArea() ? [AREA_EXAMPLE, ...EXAMPLES.slice(0, 2)] : EXAMPLES;
  // Asked in the page language: the model answers in the language it is asked in (PT-6).
  for (const q of qs.map((e) => t(e)))
    ex.append(h("button", { type: "button", class: "chip", onclick: () => void ask(q) }, q));
}

const scrollDown = () => {
  const log = byId("chat-log");
  log.scrollTop = log.scrollHeight;
};

function renderAll() {
  const log = byId("chat-log");
  clear(log);
  state.entries.forEach((e, i) => log.append(bubble(e, i)));
  byId("chat-clear").hidden = state.entries.length === 0;
  renderExamples();
  scrollDown();
}

/** The data tools behind an answer, in plain words, with the /methods section where it fits. */
const TOOL_INFO: Record<string, [string, string | null]> = {
  get_indicators: ["protection figures", "m-protected"],
  compare_places: ["place comparison", "m-protected"],
  compare_bioregions: ["bioregion protection", "m-protected"],
  get_gaps: ["gap list", "m-important"],
  get_overlap: ["overlap of important areas", "m-important"],
  get_site: ["site details", "m-important"],
  search_deep_sea: ["seamounts and vents", "m-important"],
  analyze_area: ["drawn-area analysis", "m-drawn"],
  get_place_context: ["habitats, use and governance", "m-wiring"],
  get_choropleth: ["country metric", "m-wiring"],
  get_report: ["place report", "m-wiring"],
  protection_progress: ["protection over the years", "m-protected"],
  country_drivers: ["what holds it back", "m-wiring"],
  rank_priorities: ["priority screening", "m-missing"],
  species_in_area: ["wildlife records", "m-species"],
  explain_indicator: ["indicator method", "m-wiring"],
  export_analysis: ["analysis export", "m-cite"],
  get_quality_report: ["data quality checks", "m-missing"],
  list_datasets: ["dataset list", null],
  search_places: ["place search", null],
  search_sites: ["site search", null],
  get_glossary: ["glossary", null],
  get_how_to: ["how-to steps", null],
  map_link: ["map link", null],
};

function toolsLine(tools: { name: string; ok?: boolean }[]): HTMLElement | null {
  const seen = new Map<string, boolean>();
  for (const t of tools) if (t?.name) seen.set(t.name, (seen.get(t.name) ?? false) || t.ok !== false);
  if (!seen.size) return null;
  const p = h("p", { class: "msg-tools" }, "Used: ");
  [...seen].forEach(([name, ok], i) => {
    if (i) p.append(", ");
    const [label, anchor] = TOOL_INFO[name] ?? [name.replace(/_/g, " "), null];
    const text = ok ? label : `${label} (failed)`;
    p.append(
      anchor
        ? h(
            "a",
            {
              href: `/methods#${anchor}`,
              target: "_blank",
              rel: "noopener",
              title: `How the ${label} are made (data tool ${name})`,
            },
            text,
          )
        : h("span", { title: `data tool ${name}` }, text),
    );
  });
  return p;
}

function bubble(e: Entry, index: number): HTMLElement {
  if (e.kind === "user") return h("li", { class: "msg msg-user" }, e.text);
  const li =
    e.kind === "error"
      ? h("li", { class: "msg msg-bot msg-error" }, e.text)
      : h("li", { class: "msg msg-bot" }, renderAnswer(e.text));
  const tools = e.kind === "bot" ? toolsLine(e.tools ?? []) : null;
  if (tools) li.append(tools);
  if (e.changes?.length) li.append(h("p", { class: "msg-done" }, `Map: ${e.changes.join(", ")}`));
  if (state.undoAt === index && state.undo)
    li.append(h("button", { type: "button", class: "btn btn-sm chat-undo", onclick: undoLast }, "Undo map change"));
  return li;
}

function context() {
  const v1Layers = view.layers
    .map((id) => byLayerId.get(id))
    .filter((l) => l?.source.type === "dataset")
    .map((l) => (l!.source as { dataset: string }).dataset);
  const ctx: Record<string, unknown> = {
    places: view.place && view.place !== DRAWN_ID ? [view.place] : [],
    layers: v1Layers,
    view: view.layers.includes("gaps") ? "gaps" : "",
    gaptypes: [],
    layermode: view.mode,
  };
  const area = view.place === DRAWN_ID ? activeArea() : null;
  if (area) {
    // The shape goes along so "what if" questions work; the model sees only its name and box
    // (backend/api/chat.py with_area). Too large a shape: name and box only, and the chat says so.
    const fits = JSON.stringify(area.fc).length <= MAX_AREA_CHARS;
    ctx.area = { name: area.name.slice(0, 200), bbox: area.bbox, ...(fits ? { geojson: area.fc } : {}) };
  }
  return ctx;
}

function setBusy(on: boolean) {
  busy = on;
  const send = byId<HTMLButtonElement>("chat-send");
  const stopBtn = byId<HTMLButtonElement>("chat-stop");
  send.disabled = on;
  send.hidden = on;
  stopBtn.hidden = !on;
  byId("chat-drawer").setAttribute("aria-busy", String(on));
}

function stop() {
  if (!activeCtrl) return;
  stopRequested = true;
  activeCtrl.abort();
}

const snapshot = (): Snapshot => ({
  page: view.page,
  place: view.place,
  site: view.site,
  layers: [...view.layers],
  lens: view.lens,
  tab: view.tab,
  at: view.at ? [view.at[0], view.at[1], view.at[2]] : null,
  mode: view.mode,
});

function undoLast() {
  const s = state.undo;
  if (!s) return;
  state.undo = null;
  state.undoAt = null;
  save();
  update({ page: s.page, place: s.place, site: s.site, layers: s.layers, lens: s.lens, tab: s.tab, mode: s.mode });
  // Newer than the camera request the place change above made, so this one wins.
  void moveCamera(s.at ? { at: s.at } : "view");
  for (const b of document.querySelectorAll(".chat-undo")) b.remove();
  toast("Ask the map: map change undone");
  byId<HTMLTextAreaElement>("chat-input").focus();
}

async function ask(question: string) {
  const q = question.trim().slice(0, MAX_CHARS);
  if (!q || busy) return;
  const log = byId("chat-log");
  hideConfirm();
  const messages = apiMessages(q);
  pushEntry({ kind: "user", text: q });
  save();
  byId("chat-examples").hidden = true;
  byId("chat-clear").hidden = false;
  log.append(h("li", { class: "msg msg-user" }, q));
  const pending = h("li", { class: "msg msg-bot is-pending" }, "Thinking…");
  log.append(pending);
  scrollDown();
  const mySeq = ++seq;
  const ctrl = new AbortController();
  activeCtrl = ctrl;
  stopRequested = false;
  setBusy(true);
  const timer = setTimeout(() => ctrl.abort(), TIMEOUT_MS);
  const before = snapshot();
  const changes: string[] = [];
  let applied = 0;
  let failed: string | null = null;
  let reply: ChatResponse | null = null;
  const apply = (a: ChatAction) => {
    applied++;
    const done = applyAction(a);
    changes.push(...done);
    if (done.length && mySeq === seq) pending.textContent = `${done.join(", ")}. Writing the answer…`;
  };
  try {
    const res = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/x-ndjson, application/json" },
      body: JSON.stringify({ messages, context: context() }),
      signal: ctrl.signal,
    });
    if (!res.ok) failed = await errorText(res);
    else if ((res.headers.get("Content-Type") ?? "").includes("ndjson") && res.body) {
      await readLines(res, async (ev) => {
        if (mySeq !== seq) return;
        if (ev.type === "step") pending.textContent = ev.text;
        else if (ev.type === "action") apply(ev.action);
        else if (ev.type === "done") reply = ev;
        else if (ev.type === "error") failed = errorFor(ev.status, ev);
      });
      if (!reply && !failed) failed = "The chat stopped before it answered. Try again.";
    } else reply = (await res.json()) as ChatResponse;
  } catch (e) {
    failed =
      (e as Error).name === "AbortError"
        ? stopRequested
          ? "Stopped. This question was not answered."
          : "The answer took too long. Try again."
        : "Could not reach the chat. Check your connection and try again.";
  } finally {
    clearTimeout(timer);
    if (activeCtrl === ctrl) activeCtrl = null;
  }
  if (mySeq !== seq) return; // the chat was cleared meanwhile
  const body = reply as ChatResponse | null;
  if (!failed && body) for (const a of (body.actions ?? []).slice(applied)) apply(a);
  pending.remove();
  const entry: Entry =
    failed || !body
      ? { kind: "error", text: failed ?? "The chat returned no answer. Try again." }
      : {
          kind: "bot",
          text: (body.answer ?? "").trim() || "No answer was given. Try asking in a different way.",
          tools: (body.tools ?? []).filter((t) => t && typeof t.name === "string").slice(0, 20),
        };
  if (changes.length) entry.changes = changes;
  const index = pushEntry(entry);
  if (changes.length) {
    // Only the newest map change can be undone: drop the older button.
    for (const b of document.querySelectorAll(".chat-undo")) b.remove();
    state.undo = before;
    state.undoAt = index;
    toast(`Ask the map: ${changes.join(", ")}`);
  }
  save();
  log.append(bubble(entry, index));
  setBusy(false);
  scrollDown();
  byId<HTMLTextAreaElement>("chat-input").focus({ preventScroll: true });
}

function showConfirm() {
  const box = byId("chat-confirm");
  box.hidden = false;
  byId("chat-clear-no").focus();
}

function hideConfirm() {
  const box = byId("chat-confirm");
  if (box.hidden) return;
  box.hidden = true;
  byId("chat-clear").focus();
}

function clearChat() {
  seq++;
  if (activeCtrl) {
    stopRequested = true;
    activeCtrl.abort();
    activeCtrl = null;
  }
  setBusy(false);
  state.entries = [];
  state.undo = null;
  state.undoAt = null;
  save();
  byId("chat-confirm").hidden = true;
  renderAll();
  byId<HTMLTextAreaElement>("chat-input").focus();
  toast("Chat cleared");
}

function applyAction(a: ChatAction): string[] {
  const done: string[] = [];
  if (a.type === "move_map") {
    const m = a as { place_ids?: string[]; bbox?: [number, number, number, number] };
    if (m.place_ids?.length) {
      update({ page: "map", place: m.place_ids[0], site: null, at: null });
      done.push("moved to the place");
    } else if (m.bbox) {
      document.dispatchEvent(new CustomEvent("v2zoom", { detail: { bbox: m.bbox } }));
      done.push("moved the map");
    }
  } else if (a.type === "set_filters") {
    const f = a as { layers?: string[]; view?: string };
    if (f.layers) {
      const ids = f.layers
        .map((n) => LAYERS.find((l) => l.id === n.toLowerCase() || l.aka.toLowerCase() === n.toLowerCase())?.id)
        .filter((x): x is string => !!x);
      if (f.view === "gaps" && !ids.includes("gaps")) ids.unshift("gaps");
      update({ layers: ids, lens: null });
      done.push("changed the layers");
    }
  }
  return done;
}
