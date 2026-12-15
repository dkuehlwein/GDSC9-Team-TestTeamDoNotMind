// A short, polite confirmation on the map after an action (filter applied, layer on/off, place
// picked, link copied, file downloaded). One live region (#toast in index.html), one message at
// a time; it fades after a few seconds. Screen readers hear it through role="status".
import { byId } from "./dom";

let timer: ReturnType<typeof setTimeout> | undefined;

export function toast(message: string, ms = 3500) {
  const el = byId("toast");
  clearTimeout(timer);
  // Clear first so the same text twice in a row is announced again.
  el.textContent = "";
  requestAnimationFrame(() => {
    el.textContent = message;
  });
  timer = setTimeout(() => {
    el.textContent = "";
  }, ms);
}
