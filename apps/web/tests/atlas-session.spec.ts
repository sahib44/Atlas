import { expect, test } from "@playwright/test";
import { writeJson } from "./recruitment-helpers";

test("Ask Atlas keeps the draft across workspace navigation and clears it at session boundaries", async ({page, baseURL}) => {
  test.skip(baseURL !== "http://127.0.0.1:15190", "Requires the dedicated Atlas session mock");
  const chair = {email: "chair@example.com", password: "fictionalDemoAtlas42"};
  await writeJson(page.request, "/auth/login", chair);
  await page.goto("/dashboard");

  const writes: string[] = [];
  const endpoint = "/api/recruitment/ask";
  page.on("request", request => {
    if (["POST", "PUT", "PATCH", "DELETE"].includes(request.method())) {
      writes.push(new URL(request.url()).pathname);
    }
  });
  const launcher = page.getByRole("button", {name: "Ask Atlas", exact: true});
  const panel = page.getByRole("dialog", {name: "Ask Atlas"});
  const input = panel.getByLabel("Ask about your workspace");
  const open = panel.getByRole("button", {name: "Open campaign"});
  const close = panel.getByRole("button", {name: "Close dialog"});
  const jo = panel.getByRole("checkbox", {name: "Jo Sample"});
  async function submit(text: string) {
    await input.fill(text);
    await panel.getByRole("button", {name: "Ask", exact: true}).click();
  }
  async function ask(text: string, timingOnly = false) {
    const pending = page.waitForResponse(r => new URL(r.url()).pathname === endpoint);
    await submit(text);
    const response = await pending;
    expect(response.ok()).toBe(true);
    const wave = await response.json();
    if (timingOnly) {
      expect(wave.timing_only).toBe(true);
      expect(wave).not.toHaveProperty("outreach_planner");
    } else {
      expect(wave.outreach_planner).toBe("mock");
    }
    await expect(input).toBeEditable();
  }
  async function expectEmptySession() {
    await expect(input).toHaveValue("");
    await expect(panel).not.toContainText(/Sam Sample|Jo Sample|Requested timing|Mock demo/);
    await expect(open).toHaveCount(0);
  }

  await launcher.click();
  await ask("Let’s prep a first wave for Sam Sample for Short Film.");
  await expect(panel.getByRole("checkbox", {name: "Sam Sample"})).toBeChecked();
  await page.setViewportSize({width: 390, height: 780});
  await input.fill("Actually, just Jo Sample");
  await close.click();
  await expect(panel).toBeHidden();
  await launcher.click();
  await expect(panel.getByRole("checkbox", {name: "Sam Sample"})).toBeChecked();
  await expect(input).toHaveValue("Actually, just Jo Sample");
  await page.setViewportSize({width: 1440, height: 900});
  await ask("Actually, just Jo Sample");
  await expect(panel.getByRole("list", {name: "Earlier messages"})).toContainText("Sam Sample");
  await expect(panel.getByRole("checkbox")).toHaveCount(1);
  await expect(jo).toBeChecked();

  await page.getByRole("link", {name: "Judge Recruitment", exact: true}).click();
  await expect(page).toHaveURL(/\/recruitment(\?|$)/);
  await expect(jo).toBeChecked();
  await ask("Can we schedule that for 9 PM?", true);
  await expect(panel).toContainText("tomorrow at 8 a.m. ET");
  await expect(panel).not.toContainText("Requested timing");
  await expect(open).toBeDisabled();
  await submit("yes");
  await expect(panel).toContainText(/Requested timing.*tomorrow at 8 a\.m\. ET/);
  await expect(open).toBeEnabled();
  await ask("Can we schedule that for 4 PM?", true);
  await expect(panel).toContainText("Which day should I use for that time?");
  await expect(open).toBeDisabled();
  await ask("tomorrow", true);
  await expect(panel).toContainText(/Requested timing.*4:00 p\.m\. ET/);
  await expect(panel).toContainText("Nothing has been scheduled");
  await expect(jo).toBeChecked();
  await expect(open).toBeEnabled();
  await panel.getByRole("button", {name: "New chat"}).click();
  await expectEmptySession();
  expect(writes).toEqual(Array(5).fill(endpoint));

  // Sign out with a populated draft. Reuse the same account without a page reload.
  await ask("Invite Sam Sample for Short Film");
  await expect(panel.getByRole("checkbox", {name: "Sam Sample"})).toBeChecked();
  await page.getByRole("button", {name: "Sign out"}).click();
  await expect(panel).toBeHidden();
  await page.getByLabel("Email", {exact: true}).fill(chair.email);
  await page.getByLabel("Password", {exact: true}).fill(chair.password);
  await page.getByRole("button", {name: "Sign in", exact: true}).click();
  await launcher.click();
  await expectEmptySession();
  expect(writes).toEqual([...Array(6).fill(endpoint), "/api/auth/logout", "/api/auth/login"]);
});

test("leaving a pending handoff cancels navigation and a tournament change resets chat", async ({page, baseURL}) => {
  test.skip(baseURL !== "http://127.0.0.1:15190", "Requires the dedicated Atlas session mock");
  await writeJson(page.request, "/auth/login", {email: "chair@example.com", password: "fictionalDemoAtlas42"});
  await page.route("**/api/competitions/tournaments", route =>
    route.fulfill({json: {years: [2027, 2026], default_year: 2027}}));
  await page.goto("/dashboard");
  const launcher = page.getByRole("button", {name: "Ask Atlas", exact: true});
  const panel = page.getByRole("dialog", {name: "Ask Atlas"});
  await launcher.click();
  await panel.getByLabel("Ask about your workspace").fill("Invite Sam Sample for Short Film");
  await panel.getByRole("button", {name: "Ask", exact: true}).click();
  const open = panel.getByRole("button", {name: "Open campaign"});
  await expect(open).toBeEnabled();
  for (const action of ["close", "navigate"]) {
    let release!: () => void;
    const gate = new Promise<void>(resolve => { release = resolve; });
    const path = "**/api/recruitment/first-wave";
    await page.route(path, async route => {
      const response = await route.fetch();
      await gate;
      await route.fulfill({response});
    }, {times: 1});
    const pending = page.waitForRequest(path);
    await open.click();
    await pending;
    if (action === "close") {
      await panel.getByRole("button", {name: "Close dialog"}).click();
      await launcher.click();
    } else {
      await page.getByRole("link", {name: "Judge Recruitment", exact: true}).click();
      await expect(page).toHaveURL(/\/recruitment/);
    }
    release();
    await expect(open).toBeEnabled();
    await expect(panel.getByRole("checkbox", {name: "Sam Sample"})).toBeChecked();
  }
  await page.getByRole("combobox", {name: "Tournament", exact: true}).selectOption("2026");
  await expect(panel).toContainText("MIST workspace · 2026");
  await expect(panel).not.toContainText("Sam Sample");
  await expect(open).toHaveCount(0);
});

test("current approved nominations selects the eligible Short Film group", async ({page, baseURL}) => {
  test.skip(baseURL !== "http://127.0.0.1:15190", "Requires the dedicated Atlas session mock");
  await writeJson(page.request, "/auth/login", {email: "chair@example.com", password: "fictionalDemoAtlas42"});
  await page.goto("/dashboard");
  await page.getByRole("button", {name: "Ask Atlas"}).click();
  const panel = page.getByRole("dialog", {name: "Ask Atlas"});
  const ask = async (text: string) => {
    await panel.getByLabel("Ask about your workspace").fill(text);
    await panel.getByRole("button", {name: "Ask", exact: true}).click();
  };
  await ask("Let's send some Short Film first waves");
  await expect(panel).toContainText("Who do you want to send it to?");
  await ask("current approved nominations");
  await expect(panel.getByRole("checkbox")).toHaveCount(2);
  for (const name of ["Sam Sample", "Jo Sample"]) {
    await expect(panel.getByRole("checkbox", {name})).toBeChecked();
  }
  await expect(panel).toContainText("Email outreach / Short Film");
  await expect(panel).not.toContainText("Excluded · needs review");
  await expect(panel.getByRole("button", {name: "Open campaign"})).toBeEnabled();
});
