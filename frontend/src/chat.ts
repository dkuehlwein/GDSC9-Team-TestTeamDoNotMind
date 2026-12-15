// Chat panel: talks to POST /api/chat (docs/wiki/chat-contract.md) and applies the agent's
// actions through the same code paths the UI uses (chat-actions.ts supplies them as hooks).
import { append, byId, clear, h } from "./dom";
import type { BBox } from "./types";

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
}
export interface ChatContext {
  places: string[];
  layers: string[];
  view: string;
  gaptypes: string[];
  group?: string;
  site?: string;
  layermode?: string;
}
export interface SetFiltersAction {
  type: "set_filters";
  layers?: string[];
  view?: string;
  gaptypes?: string[];
  terr?: boolean;
  layermode?: string;
}
/** place_ids (+ optional name for a custom region), one site ({dataset, id}), or a bbox. */
export interface MoveMapAction {
  type: "move_map";
  place_ids?: string[];
  name?: string;
  site?: { dataset: string; id: string; name?: string };
  bbox?: BBox;
}
export type ChatAction = SetFiltersAction | MoveMapAction | { type: string };
export interface ChatResponse {
  answer?: string;
  actions?: ChatAction[];
  tools?: { name: string; ok?: boolean }[];
}

export interface ChatHooks {
  context: () => ChatContext;
  /** Applies one action; returns short "what changed" phrases (empty when nothing changed). */
  apply: (action: ChatAction) => Promise<string[]>;
  /** Called after the panel opens or closes (URL + map resize). */
  onToggle: (open: boolean) => void;
}

const MAX_MESSAGES = 20; // contract: at most 20 messages
const MAX_CHARS = 2000; // contract: each at most 2000 characters
const TIMEOUT_MS = 60_000; // the server gives up at 45 s (504); this only catches a dead connection

/** Inline **bold** as <strong> and *italic* (the model's "*Data: ...*" source line) as <em>;
 *  everything else stays text (no innerHTML). */
function inline(text: string): (Node | string)[] {
  const out: (Node | string)[] = [];
  const re = /\*\*(.+?)\*\*|(?<![*\w])\*(?!\s)([^*]+?)(?<!\s)\*(?![*\w])/g;
  let last = 0;
  for (let m = re.exec(text); m; m = re.exec(text)) {
    if (m.index > last) out.push(text.slice(last, m.index));
    out.push(m[1] !== undefined ? h("strong", {}, m[1]) : h("em", {}, m[2]));
    last = m.index + m[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

/** The answer format: paragraphs, **bold**, *italic*, "- " bullets and "1. " numbered lists. */
export function renderAnswer(text: string): HTMLElement {
  const box = h("div", { class: "chat-answer" });
  let list: HTMLUListElement | HTMLOListElement | null = null;
  let listKind: "ul" | "ol" | null = null;
  let para: string[] = [];
  const flushPara = () => {
    if (para.length) {
      const p = h("p", {});
      para.forEach((l, i) => {
        if (i) p.append(h("br"));
        append(p, ...inline(l));
      });
      box.append(p);
    }
    para = [];
  };
  for (const raw of text.replace(/\r\n?/g, "\n").split("\n")) {
    const line = raw.trimEnd();
    const bullet = /^\s*- (.*)$/.exec(line);
    const ordered = /^\s*\d+\.\s+(.*)$/.exec(line);
    if (bullet || ordered) {
      flushPara();
      const kind = ordered ? "ol" : "ul";
      if (!list || listKind !== kind) {
        list = h(kind, {});
        listKind = kind;
        box.append(list);
      }
      list.append(h("li", {}, ...inline((ordered ?? bullet)![1])));
    } else if (!line.trim()) {
      flushPara();
      list = null;
      listKind = null;
    } else {
      list = null;
      listKind = null;
      para.push(line);
    }
  }
  flushPara();
  return box;
}

export interface ErrorBody {
  error?: { code?: string; message?: string; hint?: string };
}
/** One line of the streamed reply (Accept: application/x-ndjson, chat-contract.md). */
export type StreamEvent =
  | { type: "step"; text: string }
  | { type: "text"; text: string }
  | { type: "text_reset" }
  | { type: "action"; action: ChatAction }
  | ({ type: "done" } & ChatResponse)
  | ({ type: "error"; status: number } & ErrorBody);

/** A readable message for every failure; never a blank bubble. */
export async function errorText(res: Response): Promise<string> {
  let body: ErrorBody | null = null;
  try {
    body = (await res.json()) as ErrorBody;
  } catch {
    /* not JSON */
  }
  return errorFor(res.status, body, res.headers.get("Retry-After"));
}

export function errorFor(status: number, body: ErrorBody | null, retryAfter: string | null = null): string {
  const message = body?.error?.message ?? "";
  const hint = body?.error?.hint ?? "";
  if (status === 429) {
    const secs = Number(retryAfter);
    const wait =
      Number.isFinite(secs) && secs > 0
        ? ` Try again in ${secs} second${secs === 1 ? "" : "s"}.`
        : " Try again in a minute.";
    return `Too many questions for now.${wait}`;
  }
  if (status === 503)
    return `The chat is not available right now.${message ? ` ${message}` : ""} The map and filters still work.`;
  if (status === 504) return "The answer took too long. Try a shorter or simpler question.";
  if (status === 400) return `The question could not be sent: ${message || "bad request"}.${hint ? ` ${hint}` : ""}`;
  return `Something went wrong (${status}).${message ? ` ${message}` : ""}`;
}

/** Reads an NDJSON body line by line, calling onEvent for each parsed line. */
export async function readLines(res: Response, onEvent: (e: StreamEvent) => Promise<void>) {
  const reader = res.body!.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    buf += dec.decode(value ?? new Uint8Array(), { stream: !done });
    let nl: number;
    while ((nl = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, nl).trim();
      buf = buf.slice(nl + 1);
      if (line) await onEvent(JSON.parse(line) as StreamEvent);
    }
    if (done) break;
  }
  if (buf.trim()) await onEvent(JSON.parse(buf) as StreamEvent);
}

export function setupChat(hooks: ChatHooks) {
  const panel = byId("chat-panel");
  const log = byId<HTMLOListElement>("chat-log");
  const form = byId<HTMLFormElement>("chat-form");
  const input = byId<HTMLTextAreaElement>("chat-input");
  const send = byId<HTMLButtonElement>("chat-send");
  const askBtn = byId<HTMLButtonElement>("chat-open");
  const showChatBtn = byId<HTMLButtonElement>("show-chat");
  const closeChatBtn = byId<HTMLButtonElement>("chat-close");
  const status = byId("chat-status");
  let history: ChatMessage[] = [];
  let busy = false;
  let seq = 0; // "New chat" during a request drops its late answer
  let activeCtrl: AbortController | null = null;

  const isOpen = () => !panel.hidden;

  function syncChatButtons(open: boolean) {
    askBtn.setAttribute("aria-expanded", String(open));
    askBtn.title = open ? "Focus Ask the map" : "Open Ask the map";
    closeChatBtn.setAttribute("aria-expanded", String(open));
    showChatBtn.hidden = open;
    showChatBtn.setAttribute("aria-expanded", String(open));
  }

  function setOpen(open: boolean, opts: { focus?: boolean } = {}) {
    if (open === isOpen()) {
      syncChatButtons(open);
      if (open && opts.focus !== false) input.focus();
      return;
    }
    panel.hidden = !open;
    document.body.classList.toggle("chat-open", open);
    syncChatButtons(open);
    hooks.onToggle(open);
    if (open) {
      if (opts.focus !== false) input.focus();
      scrollDown();
    } else if (opts.focus !== false) {
      askBtn.focus();
    }
  }

  const scrollDown = () => {
    log.scrollTop = log.scrollHeight;
  };

  function setBusy(on: boolean) {
    busy = on;
    // Only Send waits: the box stays typeable (and fillable by test tools) while an answer loads.
    send.disabled = on;
    panel.setAttribute("aria-busy", String(on));
  }

  function renderEmpty() {
    clear(log);
    log.append(
      h(
        "li",
        { class: "chat-empty" },
        "Ask about protection, gaps or important areas. The chat can also change the map layers, zoom to a place or a named site, and group places into your own named region.",
      ),
    );
  }

  function addBubble(role: "user" | "assistant" | "error", ...content: (Node | string)[]) {
    log.querySelector(".chat-empty")?.remove();
    const li = h(
      "li",
      { class: `chat-msg chat-${role}` },
      h("span", { class: "sr-only" }, role === "user" ? "You: " : role === "error" ? "Error: " : "Answer: "),
      ...content,
    );
    log.append(li);
    scrollDown();
    return li;
  }

  async function ask(question: string) {
    const q = question.trim().slice(0, MAX_CHARS);
    if (!q || busy) return;
    setOpen(true, { focus: false });
    const mySeq = ++seq;
    addBubble("user", h("p", {}, q));
    history.push({ role: "user", content: q });
    let messages = history.slice(-MAX_MESSAGES);
    while (messages.length && messages[0].role !== "user") messages = messages.slice(1);
    setBusy(true);
    const thinkingText = h("span", { class: "chat-step" }, "Thinking…");
    const thinking = h(
      "li",
      { class: "chat-thinking", "aria-label": "Thinking" },
      h("span", { class: "chat-dots", "aria-hidden": "true" }, h("span", {}), h("span", {}), h("span", {})),
      thinkingText,
    );
    log.append(thinking);
    scrollDown();
    const ctrl = new AbortController();
    activeCtrl = ctrl;
    const timer = setTimeout(() => ctrl.abort(), TIMEOUT_MS);
    let failed: string | null = null;
    let body: ChatResponse | null = null;
    // Actions arrive in the stream before the answer (eval 2026-12-06: the map moved only after
    // the whole reply, 3-8 s after Send); they are applied at once, and only once.
    const changes: string[] = [];
    let applied = 0;
    let draft: HTMLElement | null = null;
    const applyAction = async (action: ChatAction) => {
      applied++;
      try {
        const done = await hooks.apply(action);
        changes.push(...done);
        if (mySeq === seq && done.length) thinkingText.textContent = `${done.join("; ")}. Writing the answer…`;
      } catch (e) {
        console.error("chat action failed", action, e);
      }
    };
    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/x-ndjson, application/json" },
        body: JSON.stringify({ messages, context: hooks.context() }),
        signal: ctrl.signal,
      });
      if (!res.ok) failed = await errorText(res);
      else if ((res.headers.get("Content-Type") ?? "").includes("ndjson") && res.body) {
        await readLines(res, async (ev) => {
          if (mySeq !== seq) return; // a new chat was started meanwhile
          if (ev.type === "step") thinkingText.textContent = ev.text;
          else if (ev.type === "text") {
            // The answer as the model writes it (plain text; formatted once "done" arrives).
            if (!draft) {
              draft = h("li", { class: "chat-msg chat-assistant chat-draft" }, h("p", {}));
              log.insertBefore(draft, thinking);
            }
            draft.firstElementChild!.textContent += ev.text;
            scrollDown();
          } else if (ev.type === "text_reset") {
            draft?.remove();
            draft = null;
          } else if (ev.type === "action") await applyAction(ev.action);
          else if (ev.type === "done") body = ev;
          else if (ev.type === "error") failed = errorFor(ev.status, ev);
        });
        if (!body && !failed) failed = "The chat stopped before it answered. Try again.";
      } else body = (await res.json()) as ChatResponse;
    } catch (e) {
      failed =
        (e as Error).name === "AbortError"
          ? "The answer took too long. Try again."
          : "Could not reach the chat. Check your connection and try again.";
    } finally {
      clearTimeout(timer);
      if (activeCtrl === ctrl) activeCtrl = null;
    }
    if (mySeq !== seq) return; // the user started a new chat meanwhile
    thinking.remove();
    (draft as HTMLElement | null)?.remove(); // replaced by the formatted answer (or the error)
    const reply = body as ChatResponse | null;
    if (failed || !reply) {
      history.pop(); // keep user/assistant alternation for the next try
      addBubble("error", h("p", {}, failed ?? "The chat returned no answer. Try again."));
      if (changes.length) log.append(h("li", { class: "chat-meta chat-changed" }, `Changed: ${changes.join("; ")}`));
    } else {
      const answer = (reply.answer ?? "").trim() || "No answer was given. Try asking in a different way.";
      history.push({ role: "assistant", content: answer.slice(0, MAX_CHARS) });
      if (history.length > MAX_MESSAGES) history = history.slice(-MAX_MESSAGES);
      const li = addBubble("assistant", renderAnswer(answer));
      const tools = (reply.tools ?? []).map((t) => t.name).filter(Boolean);
      if (tools.length) li.append(h("p", { class: "chat-meta chat-tools" }, `used: ${[...new Set(tools)].join(", ")}`));
      for (const action of (reply.actions ?? []).slice(applied)) await applyAction(action);
      if (changes.length) li.append(h("p", { class: "chat-meta chat-changed" }, `Changed: ${changes.join("; ")}`));
      scrollDown();
    }
    setBusy(false);
    if (isOpen()) input.focus();
  }

  function newChat() {
    seq++;
    activeCtrl?.abort();
    activeCtrl = null;
    history = [];
    setBusy(false);
    renderEmpty();
    input.value = "";
    delete input.dataset.autoDraft;
    input.focus();
  }

  // Auto-select pre-filled region draft on focus so typing immediately replaces it in one keystroke.
  input.addEventListener("focus", () => {
    if (input.dataset.autoDraft === "1" && input.value) input.select();
  });
  input.addEventListener("input", () => {
    delete input.dataset.autoDraft;
  });

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    if (busy) return; // keep the draft; Send is enabled again when the answer arrives
    const q = input.value;
    input.value = "";
    void ask(q);
  });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      if (e.isComposing || e.keyCode === 229) return;
      e.preventDefault();
      form.requestSubmit();
    }
  });
  panel.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      e.preventDefault();
      setOpen(false);
    }
  });
  // Ask always opens and focuses the box: on wide screens the chat is already open, and a toggle
  // would close it on someone (or an agent) who clicks "Ask" to ask something. Close button and Esc close.
  askBtn.addEventListener("click", () => setOpen(true));
  showChatBtn.addEventListener("click", () => setOpen(true));
  closeChatBtn.addEventListener("click", () => setOpen(false));
  byId("chat-new").addEventListener("click", newChat);
  syncChatButtons(isOpen());
  renderEmpty();

  // A hint when the server says the chat cannot run (no model call).
  void fetch(`/api/chat/status?vw=${window.innerWidth}x${window.innerHeight}`, {
    headers: { Accept: "application/json" },
  })
    .then(async (r) => (r.ok ? ((await r.json()) as { available?: boolean }) : { available: false }))
    .catch(() => ({ available: false }))
    .then((s) => {
      status.hidden = s.available !== false;
      status.textContent =
        s.available === false
          ? "The chat may be unavailable right now. You can still try; the map and filters work as usual."
          : "";
    });

  return { ask, setOpen, isOpen };
}
