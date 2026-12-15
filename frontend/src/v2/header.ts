// The top bar folds by what fits, not by fixed widths (UX review 2026-12-14: French at 1280-1440 px
// and English at 125 % text overlapped, because the breakpoints were sized for English at 100 %).
// Levels, each keeping the ones before: 1 hides the utility buttons' labels (icons and their
// titles stay), 2 hides the site name beside the logo, 3 tightens the nav links. Phones
// (≤ 900 px) keep their menu button, set in CSS.

const LEVELS = ["hdr-compact-1", "hdr-compact-2", "hdr-compact-3"] as const;
const GAP = 8; // px kept free between the nav and the utility buttons

export function setupHeaderFit() {
  const bar = document.querySelector<HTMLElement>("header.topbar");
  const nav = document.getElementById("main-nav");
  const right = bar?.querySelector<HTMLElement>(".topbar-right");
  if (!bar || !nav || !right) return;

  const overflows = () => {
    // The nav is out of the row on phones (a dropdown), so only the right group can overflow.
    const navOut = getComputedStyle(nav).position === "absolute";
    const navRight = navOut ? 0 : nav.getBoundingClientRect().right;
    const r = right.getBoundingClientRect();
    return navRight + GAP > r.left || r.right > bar.getBoundingClientRect().right + 1;
  };

  let raf = 0;
  const fit = () => {
    cancelAnimationFrame(raf);
    raf = requestAnimationFrame(() => {
      bar.classList.remove(...LEVELS);
      for (const level of LEVELS) {
        if (!overflows()) break;
        bar.classList.add(level);
      }
    });
  };
  const ro = new ResizeObserver(fit);
  ro.observe(bar);
  ro.observe(nav);
  ro.observe(right);
  fit();
}
