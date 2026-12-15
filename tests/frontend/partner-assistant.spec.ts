// Partner theme 5, "An assistant that fits real work" (docs/wiki/partner-themes.md PT-5.1–5.3):
// the v2 "Ask the map" drawer sends the drawn area, names the data tools used (with /methods
// links), is kept in the browser with a confirmed Clear, can undo its last map change and can be
// stopped. /api/chat is stubbed in the browser (mock and real app alike), so no Bedrock calls.
import { expect, test, type Page, type Route } from "./fixtures";

const real = !!process.env.EXPECT_PMTILES;

async function open(page: Page, path = "/map") {
  await page.goto(path);
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true", {
    timeout: 30_000,
  });
}

const param = (page: Page, key: string) =>
  new URL(page.url()).searchParams.get(key);

interface ChatBody {
  messages: { role: string; content: string }[];
  context?: {
    places?: string[];
    area?: { name?: string; bbox?: number[]; geojson?: { type?: string } };
  };
}

/** Keyword answers like the contract mock; every request body is kept in `bodies`. */
async function stubChat(page: Page) {
  const bodies: ChatBody[] = [];
  await page.route("**/api/chat", async (route: Route) => {
    const body = route.request().postDataJSON() as ChatBody;
    bodies.push(body);
    const q = body.messages.at(-1)!.content.toLowerCase();
    const json = (b: unknown) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(b),
      });
    if (q.includes("wait")) {
      // Held until the page stops it (Stop button); answered late if it never does.
      await new Promise((r) => setTimeout(r, 15_000));
      return route
        .fulfill({ status: 200, contentType: "application/json", body: "{}" })
        .catch(() => {});
    }
    if (q.includes("zoom to fiji"))
      return json({
        answer: "Zoomed to **Fiji**.",
        actions: [{ type: "move_map", place_ids: ["country:FJI"] }],
        tools: [{ name: "search_places", ok: true }],
      });
    if (q.includes("stream ebsa")) {
      // The streamed reply (chat-contract.md "Streamed reply"): the action line comes first.
      const lines = [
        { type: "step", text: "Finding gaps…" },
        { type: "action", action: { type: "set_filters", layers: ["ebsa"] } },
        {
          type: "done",
          answer: "Showing EBSAs.",
          actions: [{ type: "set_filters", layers: ["ebsa"] }],
          tools: [{ name: "get_gaps", ok: true }],
        },
      ];
      return route.fulfill({
        status: 200,
        contentType: "application/x-ndjson",
        body: lines.map((l) => JSON.stringify(l)).join("\n") + "\n",
      });
    }
    if (q.includes("since 2010"))
      return json({
        answer: "**Portugal**: +3.8 points since 2010.",
        actions: [],
        tools: [
          { name: "protection_progress", ok: true },
          { name: "country_drivers", ok: true },
          { name: "rank_priorities", ok: true },
          { name: "species_in_area", ok: true },
        ],
      });
    if (q.includes("area"))
      return json({
        answer: body.context?.area?.geojson
          ? `Your area **${body.context.area.name}**.`
          : "No area.",
        actions: [],
        tools: [{ name: "analyze_area", ok: true }],
      });
    return json({
      answer: "**Fiji** has **1.2%** protected.",
      actions: [],
      tools: [
        { name: "search_places", ok: true },
        { name: "get_indicators", ok: true },
        { name: "get_gaps", ok: false },
      ],
    });
  });
  return bodies;
}

async function openChat(page: Page) {
  await page.locator("#chat-toggle").click();
  await expect(page.locator("#chat-drawer")).toBeVisible();
}

async function ask(page: Page, q: string) {
  await page.locator("#chat-input").fill(q);
  await page.locator("#chat-input").press("Enter");
}

const bubbles = (page: Page) => page.locator("#chat-log > li.msg");

test.describe("Partner theme 5: Ask the map in v2", () => {
  test("PT-5.2: the answer names the data tools used, with links to /methods", async ({
    page,
  }) => {
    await stubChat(page);
    await open(page);
    await openChat(page);
    await ask(page, "How protected is Fiji?");
    const tools = bubbles(page).last().locator(".msg-tools");
    await expect(tools).toHaveText(
      "Used: place search, protection figures, gap list (failed)",
    );
    const link = tools.getByRole("link", { name: "protection figures" });
    await expect(link).toHaveAttribute("href", "/methods#m-protected");
    await expect(link).toHaveAttribute("target", "_blank");
    await expect(
      tools.getByRole("link", { name: "gap list (failed)" }),
    ).toHaveAttribute("href", "/methods#m-important");
    await expect(tools.getByRole("link", { name: "place search" })).toHaveCount(
      0,
    ); // a lookup has no method
  });

  test("PT-5.2: the analytical tools have plain names and /methods links", async ({
    page,
  }) => {
    await stubChat(page);
    await open(page);
    await openChat(page);
    await ask(page, "How has Portugal changed since 2010?");
    const tools = bubbles(page).last().locator(".msg-tools");
    await expect(tools).toHaveText(
      "Used: protection over the years, what holds it back, priority screening, wildlife records",
    );
    for (const [name, href] of [
      ["protection over the years", "/methods#m-protected"],
      ["what holds it back", "/methods#m-wiring"],
      ["priority screening", "/methods#m-missing"],
      ["wildlife records", "/methods#m-species"],
    ])
      await expect(tools.getByRole("link", { name })).toHaveAttribute(
        "href",
        href,
      );
  });

  test("PT-5.1: the drawer points to MCP for own documents", async ({
    page,
  }) => {
    await open(page);
    await openChat(page);
    const link = page
      .locator("#chat-mcp")
      .getByRole("link", { name: /MCP server/ });
    await expect(link).toHaveAttribute("href", "/data#api");
    await expect(page.locator("#chat-mcp")).toContainText("stay on your side");
  });

  test("PT-5.3: the chat and the unsent draft survive a reload", async ({
    page,
  }) => {
    const bodies = await stubChat(page);
    await open(page);
    await openChat(page);
    await ask(page, "How protected is Fiji?");
    await expect(bubbles(page)).toHaveCount(2);
    // Wait for the answer itself: a reload while it is still pending aborts the request.
    await expect(bubbles(page).last()).toContainText("1.2%");
    await page.locator("#chat-input").fill("half a quest");
    await page.reload();
    await expect(page.locator("body")).toHaveAttribute("data-ready", "true", {
      timeout: 30_000,
    });
    await openChat(page);
    await expect(bubbles(page)).toHaveCount(2);
    await expect(bubbles(page).last()).toContainText("1.2%");
    await expect(bubbles(page).last().locator(".msg-tools")).toBeVisible();
    await expect(page.locator("#chat-examples")).toBeHidden();
    await expect(page.locator("#chat-input")).toHaveValue("half a quest");
    await page.locator("#chat-input").fill("And its gaps?");
    await page.locator("#chat-input").press("Enter");
    await expect(bubbles(page)).toHaveCount(4);
    // The kept answer goes back as conversation history.
    expect(bodies.at(-1)!.messages.map((m) => m.role)).toEqual([
      "user",
      "assistant",
      "user",
    ]);
  });

  test("PT-5.3: Clear asks first, then empties the chat and the browser copy", async ({
    page,
  }) => {
    await stubChat(page);
    await open(page);
    await openChat(page);
    await expect(page.locator("#chat-clear")).toBeHidden(); // nothing to clear yet
    await ask(page, "How protected is Fiji?");
    await expect(bubbles(page)).toHaveCount(2);
    await page.locator("#chat-clear").click();
    await expect(page.locator("#chat-confirm")).toBeVisible();
    await page.locator("#chat-clear-no").click();
    await expect(page.locator("#chat-confirm")).toBeHidden();
    await expect(bubbles(page)).toHaveCount(2);
    await page.locator("#chat-clear").click();
    await page.locator("#chat-clear-yes").click();
    await expect(bubbles(page)).toHaveCount(0);
    await expect(page.locator("#chat-examples")).toBeVisible();
    await expect(page.locator("#chat-clear")).toBeHidden();
    expect(
      await page.evaluate(() => localStorage.getItem("gdsc-v2-chat")),
    ).toBeNull();
  });

  test("PT-5.3: Undo puts the map back as it was before the chat's change", async ({
    page,
  }) => {
    await stubChat(page);
    await open(page, "/map?at=10,20,2");
    await openChat(page);
    await ask(page, "Zoom to Fiji");
    await expect.poll(() => param(page, "place")).toBe("country:FJI");
    const undo = bubbles(page)
      .last()
      .getByRole("button", { name: "Undo map change" });
    await expect(undo).toBeVisible();
    await undo.click();
    await expect.poll(() => param(page, "place")).toBeNull();
    await expect(page.locator(".chat-undo")).toHaveCount(0);
    // The camera is back at the start view too.
    await expect
      .poll(() => param(page, "at")?.split(",").map(Number)[2])
      .toBeLessThan(3);
  });

  test("PT-5.3: a streamed layer change is applied once and can be undone", async ({
    page,
  }) => {
    await stubChat(page);
    await open(page);
    await openChat(page);
    const before = param(page, "layers");
    await ask(page, "stream ebsa");
    await expect(bubbles(page).last()).toContainText("Showing EBSAs.");
    await expect.poll(() => param(page, "layers")).toBe("ebsa");
    await expect(bubbles(page).last().locator(".msg-done")).toHaveText(
      "Map: changed the layers",
    );
    await bubbles(page)
      .last()
      .getByRole("button", { name: "Undo map change" })
      .click();
    await expect.poll(() => param(page, "layers")).toBe(before);
  });

  test("PT-5.3: Stop cancels a running answer", async ({ page }) => {
    await stubChat(page);
    await open(page);
    await openChat(page);
    const aborted = page.waitForEvent("requestfailed", (r) =>
      r.url().endsWith("/api/chat"),
    );
    await ask(page, "Please wait for this one");
    await expect(page.locator("#chat-stop")).toBeVisible();
    await expect(page.locator("#chat-send")).toBeHidden();
    await page.locator("#chat-stop").click();
    await aborted;
    await expect(bubbles(page).last()).toHaveText(
      "Stopped. This question was not answered.",
    );
    await expect(page.locator("#chat-send")).toBeVisible();
    await expect(page.locator("#chat-stop")).toBeHidden();
    // A stopped question is not sent again as history.
    const bodies: ChatBody[] = [];
    page.on("request", (r) => {
      if (r.url().endsWith("/api/chat"))
        bodies.push(r.postDataJSON() as ChatBody);
    });
    await ask(page, "How protected is Fiji?");
    await expect(bubbles(page)).toHaveCount(4);
    expect(bodies[0].messages).toHaveLength(1);
  });

  test("PT-5.1: a drawn area goes to the chat with its shape", async ({
    page,
  }) => {
    const bodies = await stubChat(page);
    await open(page, "/map?at=10,20,2");
    await page.locator("#details-toggle").click();
    await page.locator("#draw-btn").click();
    const box = (await page.locator("#map").boundingBox())!;
    const cx = box.x + box.width / 2;
    const cy = box.y + box.height / 3;
    for (const [dx, dy] of [
      [-60, -30],
      [60, -30],
      [0, 50],
    ])
      await page.mouse.click(cx + dx, cy + dy);
    await page.locator("#draw-finish").click();
    await expect.poll(() => param(page, "place")).toBe("drawn");
    await openChat(page);
    const example = page
      .locator("#chat-examples")
      .getByRole("button", {
        name: "What would protecting my drawn area add?",
      });
    await expect(example).toBeVisible();
    await example.click();
    await expect(bubbles(page).last()).toContainText("Your area");
    const ctx = bodies.at(-1)!.context!;
    expect(ctx.places).toEqual([]);
    expect(ctx.area?.name).toBeTruthy();
    expect(ctx.area?.bbox).toHaveLength(4);
    expect(ctx.area?.geojson?.type).toBe("FeatureCollection");
    await expect(
      bubbles(page).last().getByRole("link", { name: "drawn-area analysis" }),
    ).toHaveAttribute("href", "/methods#m-drawn");
  });

  test("PT-5.1: the contract mock answers a drawn-area question from the shape", async ({
    page,
  }) => {
    test.skip(real, "checks the contract mock's area answer");
    const r = await page.request.post("/api/chat", {
      data: {
        messages: [{ role: "user", content: "What about my area?" }],
        context: {
          area: {
            name: "Reef plan",
            geojson: { type: "Polygon", coordinates: [] },
          },
        },
      },
    });
    expect(await r.json()).toMatchObject({
      tools: [{ name: "analyze_area", ok: true }],
    });
    expect((await r.json()).answer).toContain("Reef plan");
  });

  test("/v1/ chat has none of the v2 controls (frozen for the grader)", async ({
    page,
  }) => {
    await page.goto("/v1/");
    await expect(page.locator("body")).toHaveAttribute("data-ready", "true", {
      timeout: 30_000,
    });
    await expect(
      page.locator("#chat-stop, #chat-clear, #chat-mcp, #chat-confirm"),
    ).toHaveCount(0);
  });
});
