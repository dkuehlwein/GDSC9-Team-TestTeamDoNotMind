// Small DOM pieces shared by the v2 pages (text only through textContent, via dom.h).
import { h } from "../dom";
import { statusHelp, statusLabel } from "./format";
import type { Status } from "./api";
import { svgIcon } from "./pillars";

export { h };

/** A status chip: "Not applicable", "No data", ... */
export function statusPill(status: Status | null | undefined, text?: string) {
  const s = status ?? "unknown";
  return h(
    "span",
    { class: `pill pill-${s.replace(/_/g, "-")}`, title: statusHelp(s) || undefined },
    text ?? statusLabel(s),
  );
}

export function originPill(origin: string) {
  return origin === "v2"
    ? h("span", { class: "pill pill-new" }, "New")
    : h("span", { class: "pill pill-core" }, "Core");
}

export function swatch(color: string, shape = "poly") {
  return h("span", { class: `swatch swatch-${shape}`, style: `--sw:${color}`, "aria-hidden": "true" });
}

/** A labelled horizontal bar 0..100 (share of a goal, percentile). */
export function bar(pct: number, opts: { goal?: number; label: string; tone?: string }) {
  const w = Math.max(0, Math.min(100, pct));
  return h(
    "div",
    {
      class: `bar ${opts.tone ? `bar-${opts.tone}` : ""}`,
      role: "img",
      "aria-label": opts.label,
    },
    h("span", { class: "bar-fill", style: `width:${w}%` }),
    opts.goal !== undefined ? h("span", { class: "bar-goal", style: `left:${opts.goal}%` }) : null,
  );
}

export function loading(text = "Loading…") {
  return h("p", { class: "loading", role: "status" }, h("span", { class: "spinner", "aria-hidden": "true" }), text);
}

export function errorBox(text: string) {
  return h("p", { class: "error-box", role: "alert" }, text);
}

export function emptyBox(text: string) {
  return h("p", { class: "empty-box" }, text);
}

/** A <details> disclosure with a summary line. */
export function disclosure(summary: string, ...children: (Node | null)[]) {
  return h("details", { class: "more" }, h("summary", {}, summary), ...children);
}

export function download(name: string, text: string, type = "text/csv;charset=utf-8") {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = h("a", { href: url, download: name });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** The entry point to /methods (/map place details): a soft accent button with a
 *  book icon, styled like the other v2 buttons instead of a bare underlined link. It stays an
 *  <a href="/methods"> so it opens in a new tab and reads as a link to screen readers. */
export function methodsButton(label: string, go: () => void, small = false) {
  return h(
    "a",
    {
      href: "/methods",
      class: `btn btn-soft${small ? " btn-sm" : ""}`,
      "data-methods-link": "",
      onclick: (e: Event) => {
        const me = e as MouseEvent;
        if (me.ctrlKey || me.metaKey || me.shiftKey || me.button === 1) return;
        e.preventDefault();
        go();
      },
    },
    svgIcon("methods", small ? "ui-icon ui-icon-sm" : "ui-icon"),
    label,
  );
}
