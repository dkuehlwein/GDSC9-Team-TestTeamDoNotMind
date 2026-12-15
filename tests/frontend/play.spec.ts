// Ocean Case Files, the /play game (product-vision.md "/play", docs/wiki/v2-app.md "Ocean Case Files").
// Runs against the contract mock (frontend/mock/v2.ts), which serves the real case files from
// ocean_core/play_cases and scores with a simple stand-in; the real scoring is tested in
// tests/backend/test_cases.py.
import { expect, test, type Page } from "./fixtures";

async function open(page: Page, path = "/") {
  await page.goto(path);
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true", {
    timeout: 30_000,
  });
}

const param = (page: Page, key: string) =>
  new URL(page.url()).searchParams.get(key);

async function drawTriangle(page: Page) {
  await page
    .locator("#case-sec")
    .getByRole("button", { name: /^Draw (area|again)$/ })
    .click();
  const box = (await page.locator("#map").boundingBox())!;
  const cx = box.x + box.width / 2;
  const cy = box.y + box.height / 2;
  for (const [dx, dy] of [
    [-40, -30],
    [40, -30],
    [0, 40],
  ])
    await page.mouse.click(cx + dx, cy + dy);
  await page.locator("#draw-finish").click();
}

test.describe("Ocean Case Files (/play)", () => {
  test(
    "Play is in the top nav and lists the cases in plain words",
    { tag: "@smoke" },
    async ({ page }) => {
      await open(page, "/");
      const nav = page.getByRole("navigation", { name: /main/i });
      await nav.getByRole("link", { name: "Play" }).click();
      await expect(page).toHaveURL(/\/play$/);
      const play = page.locator("#page-play");
      await expect(play.getByRole("heading", { level: 1 })).toHaveText(
        "Ocean Case Files",
      );
      const heroImg = play.locator("img.home-hero-img");
      await expect(heroImg).toBeVisible();
      await expect
        .poll(() => heroImg.evaluate((el: HTMLImageElement) => el.complete && el.naturalWidth > 0))
        .toBe(true);
      await expect(play.locator("#play-start-first")).toBeVisible();
      await expect(play.locator(".play-steps li")).toHaveCount(4);
      await expect(play).toContainText(/The places and numbers are real/);
      for (let i = 0; i < 4; i++) {
        const caseImg = play.locator(".case-card img.story-img").nth(i);
        await caseImg.scrollIntoViewIfNeeded();
        await expect
          .poll(() => caseImg.evaluate((el: HTMLImageElement) => el.complete && el.naturalWidth > 0))
          .toBe(true);
      }
      // Cases appear above "How a case works"
      const casesBox = (await play.locator("#case-list").boundingBox())!;
      const howBox = (await play.locator(".play-how").boundingBox())!;
      expect(casesBox.y).toBeLessThan(howBox.y);
      const card = play.locator('[data-case="fiji-next-park"]');
      await expect(card).toContainText("Fiji's next marine park");
      await expect(card).toContainText(/about 5 minutes/);
    },
  );

  test("Starting a case opens the map with the case panel, no Ask the map and no ISRA", async ({
    page,
  }) => {
    await open(page, "/play");
    await page
      .locator('[data-case="fiji-next-park"]')
      .getByRole("button", { name: "Start case" })
      .click();
    await expect(page).toHaveURL(/\/map\?/);
    expect(param(page, "case")).toBe("fiji-next-park");
    expect(param(page, "place")).toBe("country:FJI");
    expect(param(page, "layers")?.split(",")).not.toContain("isra");

    const panel = page.locator("#case-sec");
    await expect(panel).toBeVisible();
    await expect(panel.getByRole("heading", { level: 2 })).toHaveText(
      "Fiji's next marine park",
    );
    await expect(panel).toContainText("Your goal:");
    await expect(panel.locator(".case-progress .case-prog-pill")).toHaveCount(4);
    await expect(panel.locator(".case-next-hint")).toBeVisible();
    await expect(panel.locator(".case-cands li")).toHaveCount(4);
    await expect(panel.locator(".case-pings")).toHaveCount(0);
    await expect(panel.locator(".case-slots")).toHaveCount(0);
    await expect(panel.locator("#case-submit")).toHaveCount(0);
    await expect(
      panel.getByRole("button", { name: "Fly to East Kadavu Passage" }),
    ).toBeVisible();
    // Single-step wizard: Next advances to Step 2 and Back returns to Step 1.
    await panel.locator("#case-step-next").click();
    await expect(panel.locator(".case-pings")).toBeVisible();
    await expect(panel.locator(".case-cands")).toHaveCount(0);
    await panel.locator("#case-step-prev").click();
    await expect(panel.locator(".case-cands li")).toHaveCount(4);
    // Number placeholders are filled in, never shown raw.
    await expect(panel).not.toContainText("{num:");
    await expect(page.locator("#chat-toggle")).toBeHidden();
    // Case drawer docks on the right, leaving Layer Studio visible on the left and decluttering unrelated chrome.
    await expect(page.locator("#studio")).toBeVisible();
    await expect(page.locator("#resizer-case")).toBeVisible();
    await expect(page.locator(".map-search")).toBeHidden();
    await expect(page.locator("#map-upload-btn")).toBeHidden();
    const mapBox = (await page.locator("#map").boundingBox())!;
    const caseBox = (await panel.boundingBox())!;
    expect(caseBox.x).toBeGreaterThanOrEqual(mapBox.x + mapBox.width - 2);

    // Leaving the case removes the panel and brings Ask the map & search back.
    await panel.getByRole("button", { name: "Leave case" }).click();
    await expect(panel).toBeHidden();
    expect(param(page, "case")).toBeNull();
    await expect(page.locator("#chat-toggle")).toBeVisible();
    await expect(page.locator(".map-search")).toBeVisible();
    await expect(page.locator("#map-upload-btn")).toBeVisible();
  });

  test("Questions are limited, and their answers stay open after a reload", async ({
    page,
  }) => {
    await open(page, "/map?case=fiji-next-park&place=country:FJI");
    const panel = page.locator("#case-sec");
    await panel.locator("#case-step-next").click();
    const asks = panel.locator(".ping-btn");
    await expect(asks).toHaveCount(5);
    await expect(panel).toContainText("You can ask 2 more questions");
    await asks.nth(0).click();
    await expect(panel).toContainText("You can ask 1 more question.");
    await panel.locator(".ping-btn").nth(0).click();
    await expect(panel).toContainText("You have used all your questions.");
    await expect(panel.locator(".ping-a")).toHaveCount(2);
    await expect(panel.locator(".ping-btn:disabled")).toHaveCount(3);
    await expect(panel.locator(".ping-a").first()).not.toContainText("{num:");

    await page.reload();
    await expect(page.locator("#case-sec .ping-a")).toHaveCount(2);
  });

  test("A measure in Full context fills an evidence slot", async ({ page }) => {
    await open(page, "/map?case=fiji-next-park&place=country:FJI&tab=context");
    const slot = page.locator('#case-sec .case-slot[data-slot="governance"]');
    // Starts on Step 1; picking a clue in Full context automatically opens Step 3.
    await expect(slot).toHaveCount(0);
    const clue = page.locator('[data-card="governance"] .clue-btn').first();
    await expect(clue).toBeVisible();
    await clue.click();
    await expect(clue).toHaveAttribute("aria-pressed", "true");
    await expect(slot).toBeVisible();
    await expect(slot).toHaveClass(/is-filled/);
    // Wildlife clues go to "Why here?", not to the governance slot.
    await expect(
      page.locator('[data-card="ecological_value"] .clue-btn').first(),
    ).toHaveAttribute("data-slot", "wildlife");

    await slot.getByRole("button", { name: /Remove the clue/ }).click();
    await expect(slot).not.toHaveClass(/is-filled/);
    await expect(clue).toHaveAttribute("aria-pressed", "false");
  });

  test("No clue buttons appear outside a case", async ({ page }) => {
    await open(page, "/map?place=country:FJI&tab=context");
    await expect(page.locator('[data-card="governance"]')).toBeVisible();
    await expect(page.locator(".clue-btn")).toHaveCount(0);
  });

  test("Drawing and submitting a park shows three stars and the expert's answer", async ({
    page,
  }) => {
    await open(page, "/map?case=fiji-next-park&place=country:FJI");
    const panel = page.locator("#case-sec");
    await panel.getByRole("button", { name: /4\. Park/ }).click();
    await expect(panel.locator("#case-submit")).toBeDisabled();
    await drawTriangle(page);
    await expect(panel.locator(".case-live")).toContainText(
      /Your park covers about/,
    );
    await panel.locator("#case-submit").click();
    const result = panel.locator("#case-result");
    await expect(result).toBeVisible();
    await expect(result.getByRole("heading", { level: 3 })).toContainText(
      /of 3 stars/,
    );
    await expect(result.locator(".case-stars li")).toHaveCount(3);
    await expect(result).toContainText("Protects what matters");
    await expect(result).toContainText("Fair to fishers");
    await expect(result).toContainText("Strong evidence");
    await expect(result).not.toContainText("{num:");
    await expect(result.locator(".case-expert")).toContainText(/East Kadavu/);
  });

  test("All four cases are listed in order, each with its own stars", async ({
    page,
  }) => {
    await open(page, "/play");
    const titles = page.locator("#page-play .case-card h3");
    await expect(titles).toHaveText([
      "Fiji's next marine park",
      "The mountains under the sea",
      "The park far away",
      "The claim",
    ]);
    await page
      .locator('[data-case="park-far-away"]')
      .getByRole("button", { name: "Start case" })
      .click();
    const panel = page.locator("#case-sec");
    await expect(panel.locator(".case-star-labels")).toContainText(
      "Patrols can reach it",
    );
    await expect(panel.locator(".case-cands li")).toHaveCount(4);
    await expect(panel).not.toContainText("{num:");
    expect(param(page, "layers")?.split(",")).toContain("ports");
  });

  test("On the high seas the governance clue is 'no single country is in charge'", async ({
    page,
  }) => {
    await open(
      page,
      "/map?case=mountains-under-the-sea&place=highseas:south-pacific-ocean&tab=context",
    );
    const clue = page.locator('[data-card="governance"] .clue-btn');
    await expect(clue).toHaveAttribute(
      "data-clue",
      "governance.international_waters",
    );
    await clue.click();
    await expect(
      page.locator('#case-sec .case-slot[data-slot="governance"]'),
    ).toHaveClass(/is-filled/);
    await expect(page.locator("#case-sec .case-star-labels")).toContainText(
      "Protects the seamounts",
    );
  });
});
