// Evidence slots of the open Ocean Case Files case (/play). Kept apart from play.ts so the details
// drawer can add "Use as clue" buttons without importing the whole game. Which clue is a good
// one is decided by the server when the player submits (POST /api/v2/cases/{id}/score).
import { h } from "./ui";

export type SlotKey = "wildlife" | "human" | "governance";
export const SLOT_KEYS: SlotKey[] = ["wildlife", "human", "governance"];
/** Details-drawer card key → evidence slot (same three pillars as product-vision.md §1). */
export const CARD_SLOT: Record<string, SlotKey> = {
  ecological_value: "wildlife",
  use_pressure: "human",
  governance: "governance",
};

export interface SlotPick {
  metric_id: string;
  label: string;
  value: string;
}

export const caseSlots: { caseId: string | null; picks: Partial<Record<SlotKey, SlotPick>> } = {
  caseId: null,
  picks: {},
};

type Listener = () => void;
const listeners: Listener[] = [];
export const onSlotsChange = (fn: Listener) => listeners.push(fn);

function storageKey(id: string) {
  return `gdsc-case-${id}-slots`;
}

/** Called by play.ts when a case opens or closes (null). Restores the picks of this browser tab. */
export function setCaseForSlots(id: string | null) {
  caseSlots.caseId = id;
  caseSlots.picks = {};
  if (id) {
    try {
      caseSlots.picks = JSON.parse(sessionStorage.getItem(storageKey(id)) ?? "{}") as typeof caseSlots.picks;
    } catch {
      caseSlots.picks = {};
    }
  }
  syncSlotButtons();
}

export function setSlot(slot: SlotKey, pick: SlotPick | null) {
  if (pick) caseSlots.picks[slot] = pick;
  else delete caseSlots.picks[slot];
  if (caseSlots.caseId)
    try {
      sessionStorage.setItem(storageKey(caseSlots.caseId), JSON.stringify(caseSlots.picks));
    } catch {
      /* private mode: picks live for this page only */
    }
  syncSlotButtons();
  for (const fn of listeners) fn();
}

const SLOT_NAMES: Record<SlotKey, string> = {
  wildlife: "Why here?",
  human: "What's the trade-off?",
  governance: "Will it actually work?",
};

/** "Use as clue" button for a metric row, or null when no case is open or the card has no slot. */
export function clueButton(cardKey: string, metric: { metric_id: string }, label: string, value: string) {
  const slot = CARD_SLOT[cardKey];
  if (!caseSlots.caseId || !slot) return null;
  const b = h("button", {
    type: "button",
    class: "clue-btn",
    "data-clue": metric.metric_id,
    "data-slot": slot,
    onclick: () => {
      const on = caseSlots.picks[slot]?.metric_id === metric.metric_id;
      setSlot(slot, on ? null : { metric_id: metric.metric_id, label, value });
    },
  });
  paint(b as HTMLButtonElement, label);
  return b;
}

function paint(b: HTMLButtonElement, label = b.dataset.label ?? "") {
  const slot = b.dataset.slot as SlotKey;
  const on = caseSlots.picks[slot]?.metric_id === b.dataset.clue;
  b.dataset.label = label;
  b.textContent = on ? `✓ Clue for "${SLOT_NAMES[slot]}"` : `Use as clue: "${SLOT_NAMES[slot]}"`;
  b.setAttribute("aria-pressed", String(on));
  b.setAttribute(
    "aria-label",
    on ? `Remove ${label} from the slot "${SLOT_NAMES[slot]}"` : `Use ${label} as the clue for "${SLOT_NAMES[slot]}"`,
  );
}

function syncSlotButtons() {
  for (const b of document.querySelectorAll<HTMLButtonElement>(".clue-btn")) {
    if (!caseSlots.caseId) b.remove();
    else paint(b);
  }
}
