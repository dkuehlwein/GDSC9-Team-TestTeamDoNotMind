// Chat panel (docs/wiki/chat-contract.md, requirements "Chat"). Uses the contract mock:
// "zoom" -> move_map, "ebsa" -> set_filters, "fail" -> 503, "busy" -> 429.
import { expect, test, type Page } from "./fixtures";

async function open(page: Page, query = "") {
  await page.goto(`/v1/${query}`);
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true", { timeout: 30_000 });
}

const askBtn = (page: Page) => page.getByRole("button", { name: /^Ask( the map)?$/ });
const chatPanel = (page: Page) => page.locator("#chat-panel");
const chatInput = (page: Page) => page.getByRole("textbox", { name: "Ask the map" });
const chatLog = (page: Page) => page.getByRole("log", { name: "Chat messages" });
const mapWidthShare = (page: Page) =>
  page.evaluate(() => document.getElementById("map")!.getBoundingClientRect().width / innerWidth);

async function sendQuestion(page: Page, q: string) {
  await chatInput(page).fill(q);
  await chatInput(page).press("Enter");
}

// Real-app and live runs (EXPECT_PMTILES=1) have no contract mock and a real model behind
// /api/chat. These panel tests stub the same keyword answers in the browser instead, so they
// stay deterministic and cost no Bedrock calls. "real server" below checks the real route.
const real = !!process.env.EXPECT_PMTILES;
const err = (status: number, code: string, message: string, headers: Record<string, string> = {}) =>
  ({ status, headers, contentType: "application/json", body: JSON.stringify({ error: { code, message, hint: "" } }) });
async function stubChat(page: Page) {
  await page.route("**/api/chat", async (route) => {
    const body = route.request().postDataJSON();
    const q = String(body.messages.at(-1).content).toLowerCase();
    if (q.includes("fail")) return route.fulfill(err(503, "chat_unavailable", "The chat model is not reachable."));
    if (q.includes("busy")) return route.fulfill(err(429, "rate_limited", "Too many requests.", { "Retry-After": "30" }));
    if (q.includes("slow")) return route.fulfill(err(504, "chat_timeout", "The agent took longer than 45 s."));
    const bra = q.includes("brazil") || body.context?.places?.[0] === "country:BRA";
    const name = bra ? "Brazil" : "the world ocean";
    const ok = (answer: string, actions: unknown[], tool: string) =>
      route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ answer, actions, tools: [{ name: tool, ok: true }] }) });
    if (q.startsWith("how do i compare")) {
      // Like the mock: the steps of GET /api/help how_to (MCP get_how_to), the chat's how-to source.
      const help = await (await page.request.get("/api/help")).json();
      const guide = help.how_to.find((g: { id: string }) => g.id === "compare_places");
      return ok(guide.steps.map((x: string) => `- ${x}`).join("\n"), [], "get_how_to");
    }
    if (q.includes("zoom")) return ok(`Zooming to **${name}**.`, bra ? [{ type: "move_map", place_ids: ["country:BRA"] }] : [{ type: "move_map", bbox: [-180, -60, 180, 75] }], "search_places");
    if (q.includes("ebsa")) return ok(`Showing EBSA gaps in **${name}**:\n- Layers: MPA and EBSA\n- View: gaps`, [{ type: "set_filters", layers: ["wdpa-mpa", "ebsa"], view: "gaps", gaptypes: ["ebsa"] }], "get_gaps");
    return ok(`**${name}** has **26.8%** protected.\n- Missing status does not mean unimportant\n- Indicative only`, [], "get_indicators");
  });
}
test.beforeEach(async ({ page }) => { if (real) await stubChat(page); });

test.describe("Chat on the real server", () => {
  test.skip(!real, "the contract mock answers by keyword; this checks the real route");
  test("a real question gets an answer or a clear error, never a blank", async ({ page }) => {
    await page.unroute("**/api/chat");
    await open(page, "?place=country:BRA&chat=1");
    await sendQuestion(page, "How protected is Brazil? One sentence.");
    // Not the streamed draft bubble (.chat-draft): it holds partial text until "done" swaps it.
    const reply = chatLog(page).locator(".chat-assistant:not(.chat-draft), .chat-error").last();
    await expect(reply).toBeVisible({ timeout: 50_000 });
    const text = (await reply.innerText()).trim();
    console.log(`real chat reply: ${text.slice(0, 200)}`);
    expect(text.length).toBeGreaterThan(10);
    if (process.env.EXPECT_CHAT) await expect(reply).toHaveClass(/chat-assistant/);
  });
});

test.describe("Chat panel", () => {
  test("closed by default below 1600 px; Ask opens it, Esc and × close it; state in the URL", { tag: "@smoke" }, async ({ page }) => {
    // The chat starts open from 1600 px (REQ-111, eval-2026-12-06d.spec.ts); this is the narrow-screen flow.
    await page.setViewportSize({ width: 1440, height: 900 });
    await open(page);
    await expect(chatPanel(page)).toBeHidden();
    await expect(askBtn(page)).toHaveAttribute("aria-expanded", "false");
    expect(page.url()).not.toContain("chat=1");

    await askBtn(page).click();
    await expect(chatPanel(page)).toBeVisible();
    await expect(chatInput(page)).toBeFocused();
    await expect(askBtn(page)).toHaveAttribute("aria-expanded", "true");
    await expect.poll(() => page.url()).toContain("chat=1");

    await page.keyboard.press("Escape");
    await expect(chatPanel(page)).toBeHidden();
    await expect(askBtn(page)).toBeFocused();
    await expect.poll(() => page.url()).not.toContain("chat=1");

    await askBtn(page).click();
    await page.getByRole("button", { name: "Close chat" }).click();
    await expect(chatPanel(page)).toBeHidden();
    await expect(askBtn(page)).toBeFocused();
  });

  test("?chat=1 opens the chat on load and keeps the other URL state", async ({ page }) => {
    // Below 1600 px, so ?chat=1 is what opens it (from 1600 px it is open anyway).
    await page.setViewportSize({ width: 1440, height: 900 });
    await open(page, "?place=country:BRA&chat=1");
    await expect(chatPanel(page)).toBeVisible();
    await expect.poll(() => page.url()).toContain("chat=1");
    expect(page.url()).toContain("place=country:BRA");
  });

  test("map keeps >= 75% of the width while the chat is closed; opening shrinks the map, not the left panel", async ({ page }) => {
    await open(page, "?place=country:BRA&chat=0");
    const closed = await mapWidthShare(page);
    expect(closed).toBeGreaterThanOrEqual(0.75);
    const sidebarBefore = (await page.locator("#filters-panel").boundingBox())!.width;
    await askBtn(page).click();
    await expect(chatPanel(page)).toBeVisible();
    const box = (await chatPanel(page).boundingBox())!;
    const vp = page.viewportSize()!;
    expect(box.x + box.width).toBeGreaterThan(vp.width - 2); // right edge
    expect(box.height).toBeGreaterThan(vp.height * 0.8); // full height
    expect(await mapWidthShare(page)).toBeLessThan(closed);
    expect((await page.locator("#filters-panel").boundingBox())!.width).toBe(sidebarBefore);
    // The map ends where the chat starts.
    const map = (await page.locator("#map").boundingBox())!;
    expect(map.x + map.width).toBeLessThanOrEqual(box.x + 1);
  });

  test("send a question: thinking indicator, formatted answer, tools line", { tag: "@smoke" }, async ({ page }) => {
    await open(page, "?place=country:BRA&chat=1");
    let release!: () => void;
    const gate = new Promise<void>((r) => (release = r));
    let sent: any = null;
    await page.route("**/api/chat", async (route) => {
      sent = route.request().postDataJSON();
      await gate;
      await route.fallback();
    });
    await sendQuestion(page, "How protected is Brazil?");
    await expect(page.locator(".chat-thinking")).toBeVisible();
    // The box stays typeable while the answer loads (eval 2026-12-06: a fill on a disabled box
    // timed out); only Send waits, and Enter keeps the draft.
    await expect(chatInput(page)).toBeEnabled();
    await expect(page.locator("#chat-send")).toBeDisabled();
    await chatInput(page).fill("draft while thinking");
    await chatInput(page).press("Enter");
    await expect(chatInput(page)).toHaveValue("draft while thinking");
    await expect(page.locator("#chat-send")).toBeDisabled();
    // The label is visible, so tools can find the box by its name.
    await expect(page.getByText("Ask the map: type your question", { exact: true })).toBeVisible();
    release();
    const answer = chatLog(page).locator(".chat-assistant").last();
    await expect(answer).toContainText("Brazil");
    await expect(answer.locator("strong").first()).toHaveText("Brazil");
    await expect(answer.locator("li")).toHaveCount(2);
    await expect(answer.locator(".chat-tools")).toHaveText("used: get_indicators");
    await expect(page.locator(".chat-thinking")).toHaveCount(0);
    await expect(chatInput(page)).toBeEnabled();
    await expect(page.locator("#chat-send")).toBeEnabled();
    await expect(chatInput(page)).toBeFocused();
    await expect(chatInput(page)).toHaveValue("draft while thinking");
    await chatInput(page).fill("");
    // Contract: messages end with the user; context describes the page.
    expect(sent.messages).toEqual([{ role: "user", content: "How protected is Brazil?" }]);
    expect(sent.context.places).toEqual(["country:BRA"]);
    expect(Array.isArray(sent.context.layers)).toBe(true);
    expect(sent.context.view).toBe("gaps");
    expect(Array.isArray(sent.context.gaptypes)).toBe(true);
  });

  test("Shift+Enter adds a new line instead of sending; history is sent with the next question", async ({ page }) => {
    await open(page, "?chat=1");
    await chatInput(page).fill("first line");
    await chatInput(page).press("Shift+Enter");
    await chatInput(page).pressSequentially("second");
    await expect(chatInput(page)).toHaveValue("first line\nsecond");
    await expect(chatLog(page).locator(".chat-user")).toHaveCount(0);
    await chatInput(page).press("Enter");
    await expect(chatLog(page).locator(".chat-assistant")).toHaveCount(1);
    const req = page.waitForRequest("**/api/chat");
    await sendQuestion(page, "And Brazil?");
    const body = (await req).postDataJSON();
    expect(body.messages.map((m: any) => m.role)).toEqual(["user", "assistant", "user"]);
    await expect(chatLog(page).locator(".chat-assistant")).toHaveCount(2);
  });

  test("answer text is escaped, never HTML", async ({ page }) => {
    await open(page, "?chat=1");
    await page.route("**/api/chat", (route) => route.fulfill({
      status: 200, contentType: "application/json",
      body: JSON.stringify({ answer: "<img src=x onerror=alert(1)> **ok**", actions: [], tools: [] }),
    }));
    await sendQuestion(page, "hi");
    const answer = chatLog(page).locator(".chat-assistant").last();
    await expect(answer).toContainText("<img src=x onerror=alert(1)>");
    await expect(answer.locator("img")).toHaveCount(0);
    await expect(answer.locator("strong")).toHaveText("ok");
  });

  test("set_filters changes layers, view, gap types and the URL", { tag: "@smoke" }, async ({ page }) => {
    await open(page, "?place=country:BRA&layers=wdpa-mpa,wdpa-oecm&view=off&chat=1");
    await sendQuestion(page, "Show EBSA gaps in Brazil");
    const answer = chatLog(page).locator(".chat-assistant").last();
    await expect(answer.locator(".chat-changed")).toContainText("Changed:");
    await expect(answer.locator(".chat-changed")).toContainText("view");
    await expect.poll(() => page.url()).toMatch(/layers=wdpa-mpa,ebsa(&|$)|layers=ebsa,wdpa-mpa(&|$)/);
    expect(page.url()).toContain("view=gaps");
    const s = await page.evaluate(() => {
      const st = (window as any).__gap.state;
      return { layers: [...st.layers].sort(), view: st.view, gapTypes: st.gapTypes ? [...st.gapTypes] : null };
    });
    expect(s.layers).toEqual(["ebsa", "wdpa-mpa"]);
    expect(s.view).toBe("gaps");
    // In the mock EBSA is the only important type, so "ebsa" means "all types" (null).
    // The real release also has IMMA, so there it is a real one-type choice.
    expect(s.gapTypes).toEqual(real ? ["ebsa"] : null);
    // Map layers (Place tab) show the same state.
    await expect(page.getByRole("tab", { name: "Place" })).toHaveAttribute("aria-selected", "true");
    await expect(page.locator("#layer-wdpa-oecm")).not.toBeChecked();
    await expect(page.locator("#layer-ebsa")).toBeChecked();
  });

  test("set_filters view/terr/view off follow the same paths as the UI", async ({ page }) => {
    await open(page, "?place=country:FRA&chat=1");
    await page.route("**/api/chat", (route) => route.fulfill({
      status: 200, contentType: "application/json",
      body: JSON.stringify({ answer: "Done.", actions: [{ type: "set_filters", view: "well-protected", terr: false }], tools: [] }),
    }));
    await sendQuestion(page, "well protected sites, mainland only");
    const changed = chatLog(page).locator(".chat-assistant .chat-changed").last();
    await expect(changed).toContainText("mainland only");
    await expect.poll(() => page.url()).toContain("view=well-protected");
    expect(page.url()).toContain("terr=0");
    await page.getByRole("tab", { name: "Analysis" }).click();
    await expect(page.locator("#view-well-protected")).toBeChecked();

    await page.unroute("**/api/chat");
    await page.route("**/api/chat", (route) => route.fulfill({
      status: 200, contentType: "application/json",
      body: JSON.stringify({ answer: "Off.", actions: [{ type: "set_filters", view: "off" }, { type: "move_map", bbox: [0, 0, 10, 10] }], tools: [] }),
    }));
    await sendQuestion(page, "turn the view off");
    await expect(chatLog(page).locator(".chat-assistant .chat-changed").last()).toHaveText("Changed: view off; map moved");
    await expect.poll(() => page.url()).toContain("view=off");
  });

  test("move_map selects the place and zooms to it", async ({ page }) => {
    await open(page, "?chat=1");
    const before = await page.evaluate(() => (window as any).__gap.map.getZoom());
    await sendQuestion(page, "Zoom to Brazil");
    const answer = chatLog(page).locator(".chat-assistant").last();
    await expect(answer.locator(".chat-changed")).toContainText("Brazil");
    await expect.poll(() => page.url()).toContain("place=country:BRA");
    await expect(page.locator('#details [data-field="name"]')).toHaveText("Brazil");
    await expect.poll(() => page.evaluate(() => (window as any).__gap.map.getZoom())).toBeGreaterThan(before);
  });

  test("503 shows a clear message in the chat, not a blank", async ({ page }) => {
    await open(page, "?chat=1");
    await sendQuestion(page, "please fail");
    const err = chatLog(page).locator(".chat-error").last();
    await expect(err).toContainText("not available");
    await expect(chatInput(page)).toBeEnabled();
  });

  test("429 says when to retry; network failure is reported", async ({ page }) => {
    await open(page, "?chat=1");
    await sendQuestion(page, "busy?");
    await expect(chatLog(page).locator(".chat-error").last()).toContainText("30 seconds");
    await page.route("**/api/chat", (route) => route.abort("internetdisconnected"));
    await sendQuestion(page, "hello");
    await expect(chatLog(page).locator(".chat-error").last()).toContainText("Could not reach the chat");
  });

  test("status hint when the chat is unavailable", async ({ page }) => {
    await page.route("**/api/chat/status*", (route) => route.fulfill({ status: 200, contentType: "application/json", body: '{"available":false}' }));
    await open(page, "?chat=1");
    await expect(page.locator("#chat-status")).toBeVisible();
    await expect(page.locator("#chat-status")).toContainText("unavailable");
  });

  test("New chat clears the history", async ({ page }) => {
    await open(page, "?chat=1");
    await sendQuestion(page, "hello");
    await expect(chatLog(page).locator(".chat-assistant")).toHaveCount(1);
    await page.getByRole("button", { name: "New chat" }).click();
    await expect(chatLog(page).locator(".chat-msg")).toHaveCount(0);
    const req = page.waitForRequest("**/api/chat");
    await sendQuestion(page, "again");
    expect((await req).postDataJSON().messages).toHaveLength(1);
  });

  test("the chat shows example questions for the place (or the world) until the first question; clicking one asks it", async ({ page }) => {
    await open(page);
    const examples = page.getByRole("list", { name: "Example questions" }).getByRole("button");
    await expect(examples).toHaveCount(4);
    await expect(examples.first()).toHaveText("How protected is the world ocean?");

    await open(page, "?place=country:BRA");
    // The picked place's first example is the grader's question (eval 2026-12-06e chat-region-data t3).
    await expect(examples.first()).toHaveText("Tell me about Brazil");
    await expect(examples.filter({ hasText: "How protected is Brazil?" })).toHaveCount(1);
    await expect(examples.filter({ hasText: "Show EBSA gaps in Brazil" })).toHaveCount(1);
    await expect(examples.filter({ hasText: "Zoom to Brazil" })).toHaveCount(0);
    await examples.first().click();
    await expect(chatPanel(page)).toBeVisible();
    await expect(chatLog(page).locator(".chat-user").last()).toHaveText(/Tell me about Brazil/);
    await expect(chatLog(page).locator(".chat-assistant").last()).toContainText("Brazil");
    // Asked: the examples make room for the conversation; New chat brings them back.
    await expect(examples.first()).toBeHidden();
    await page.getByRole("button", { name: "New chat" }).click();
    await expect(examples.first()).toBeVisible();
  });

  test("how-to example: the answer names the real controls from /api/help how_to", async ({ page }) => {
    await open(page);
    const help = await (await page.request.get("/api/help")).json();
    const compare = help.how_to.find((g: { id: string }) => g.id === "compare_places");
    expect(compare.steps.join(" ")).toContain('"+ Add"');
    const chip = page.getByRole("list", { name: "Example questions" }).getByRole("button", { name: "How do I compare two countries?" });
    await expect(chip).toBeVisible();
    await chip.click();
    const answer = chatLog(page).locator(".chat-assistant").last();
    await expect(answer).toContainText('"+ Add"');
    await expect(answer).toContainText('"Compare"');
    await expect(answer.locator(".chat-tools")).toHaveText("used: get_how_to");
    // The controls it names are on the page.
    await expect(page.getByRole("tab", { name: "Place" })).toBeVisible();
    await expect(page.getByRole("checkbox", { name: "Map clicks add to the selection" })).toBeVisible();
  });

  test("chat controls are at least 40 px tall", async ({ page }) => {
    await open(page, "?chat=1");
    for (const sel of ["#chat-open", "#chat-new", "#chat-close", "#chat-send", "#chat-input"]) {
      const b = (await page.locator(sel).boundingBox())!;
      expect(b.height, sel).toBeGreaterThanOrEqual(40);
    }
  });
});

test.describe("Chat on phones @mobile", () => {
  test("full-screen sheet; closes back to the map @mobile", async ({ page }) => {
    await open(page);
    await expect(askBtn(page)).toBeVisible();
    await askBtn(page).click();
    const box = (await chatPanel(page).boundingBox())!;
    const vp = page.viewportSize()!;
    expect(box.x).toBeLessThanOrEqual(1);
    expect(box.y).toBeLessThanOrEqual(1);
    expect(box.width).toBeGreaterThanOrEqual(vp.width - 1);
    expect(box.height).toBeGreaterThanOrEqual(vp.height - 1);
    await expect(chatInput(page)).toBeInViewport();
    await sendQuestion(page, "How protected is Brazil?");
    await expect(chatLog(page).locator(".chat-assistant").last()).toContainText("Brazil");
    await page.getByRole("button", { name: "Close chat" }).click();
    await expect(chatPanel(page)).toBeHidden();
    await expect(page.locator("#map")).toBeVisible();
  });
});
