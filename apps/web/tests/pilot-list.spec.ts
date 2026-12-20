import { expect, test } from "@playwright/test";
import { writeJson } from "./recruitment-helpers";

test("creating pilots keeps the original Arts catalog across navigation and reload", async ({page}) => {
  const fixtures = new Map<string, string>();
  await writeJson(page.request, "/auth/login", {email: "chair@example.com", password: process.env.SEED_PASSWORD});
  await page.goto("/competitions?event_year=2027");
  await page.locator(".pilot-card").filter({hasText: "Arts"}).click();
  const cards = page.locator(".pilot-card");
  await expect(cards.filter({hasText: "2D Art"})).toHaveCount(1);
  const links = () => cards.evaluateAll(nodes => nodes.map(node => node.getAttribute("href")).sort());
  const original = await links();
  const title = "Pilot QA " + Date.now();
  const tournament = page.getByRole("combobox", {name: "Tournament"});
  async function create(name: string, year?: string) {
    await page.getByRole("button", {name: "Add pilot competition"}).click();
    await expect(page.getByLabel("Event year")).toHaveValue("2027");
    await page.getByLabel("Competition name").fill(name);
    if (year) await page.getByLabel("Event year").fill(year);
    await page.getByRole("button", {name: "Create pilot"}).click();
    await expect(page.getByRole("heading", {name, exact: true})).toBeVisible();
    const link = new URL(page.url()).pathname;
    fixtures.set(link, name);
    await page.locator("a.back").click();
    return link;
  }
  try {
    const current = await create(title);
    async function checkOriginal() {
      await expect(tournament).toHaveValue("2027");
      await expect(cards).toHaveCount(original.length + 1);
      expect(await links()).toEqual([...original, current].sort());
    }
    await checkOriginal();
    await page.reload();
    await checkOriginal();

    // A future pilot must not silently switch the current catalog.
    const future = await create(title + " future", "2099");
    await checkOriginal();
    await page.goto("/competitions");
    await expect(tournament).toHaveValue("2027");
    await page.locator(".pilot-card").filter({hasText: "Arts"}).click();
    await checkOriginal();
    await tournament.selectOption("2099");
    await expect(page.locator(`a[href="${future}"]`)).toHaveCount(1);
    await page.reload();
    await expect(page.locator(`a[href="${future}"]`)).toHaveCount(1);
    await expect(page.locator(`a[href="${current}"]`)).toHaveCount(0);
  } finally {
    // Do not leave a future tournament as the default for subsequent E2E tests.
    for (const [link, name] of fixtures) {
      await writeJson(page.request, "/competitions/" + link.split("/").at(-1),
        {confirmed_first: true, confirmed_second: true, exact_name: name}, "DELETE");
    }
  }
});
