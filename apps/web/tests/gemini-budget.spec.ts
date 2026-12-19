import { test, expect } from "@playwright/test";
import { writeJson } from "./recruitment-helpers";

test("Gemini limits leave the local Ask Atlas preview usable", async ({page, baseURL}) => {
  const demo = process.env.ATLAS_MOCK_DEMO === "1";
  if (demo) expect(baseURL).toBe("http://127.0.0.1:15188");
  await writeJson(page.request, "/auth/login", demo
    ? {email: "chair@example.com", password: "fictionalDemoAtlas42"}
    : {email: "gch@example.com", password: "gch"});
  const attempts = {used: 7, limit: 20, minute_used: 2, minute_limit: 4, reset_at: "2027-03-15T07:00:00Z"};
  const turns = [
    {mode: "mock", reason: null},
    {mode: "live", reason: null},
    // The API converts an upstream 429 to a successful local preview.
    {mode: "fallback", reason: "provider"},
    {mode: "fallback", reason: "minute", minute_used: 4},
    {mode: "fallback", reason: "daily", used: 20},
    {mode: "fallback", reason: "unavailable", reset_at: null},
    {mode: "mock", reason: "unavailable", reset_at: null},
  ];
  const writes: string[] = [];
  await page.route("**/api/recruitment/ask", async route => {
    const {mode, ...usage} = turns.shift()!;
    const first = mode === "mock" && !usage.reason;
    await route.fulfill({json: {
      competition: "Short Film", competition_id: "fixture-film", event_year: 2027,
      matched: first ? [] : [{name: "Fictional Judge", id: "fixture-judge"}],
      unresolved: [], excluded_count: 0, available_slots: 3, reserved_count: 0, confirmed_count: 0,
      needs_audience: first, continuation: !first, timing: null, requested_time: null,
      outreach_planner: mode, gemini_usage: {...attempts, ...usage},
    }});
  });
  await page.goto("/dashboard");
  page.on("request", request => {
    if (request.method() === "POST" && !request.url().endsWith("/recruitment/ask")) writes.push(request.url());
  });
  await page.getByRole("button", {name: "Ask Atlas"}).click();
  const panel = page.getByRole("dialog", {name: "Ask Atlas"});
  const open = panel.getByRole("button", {name: "Open campaign"});
  async function ask(text: string) {
    await panel.getByLabel("Ask about your workspace").fill(text);
    await panel.getByRole("button", {name: "Ask", exact: true}).click();
  }
  await ask("Send Short Film first waves");
  await expect(panel).toContainText("Mock demo");
  await expect(panel).toContainText("7/20 today · 2/4 in the last 60 seconds");
  await expect(panel).toContainText("midnight Pacific on Mar 15");
  await expect(panel).toContainText("Excludes requests outside Atlas");
  await expect(open).toBeDisabled();
  await ask("Fictional Judge");
  await expect(panel).toContainText("Gemini demo");
  for (const message of ["Atlas paused requests until midnight Pacific", "4/4 in the last 60 seconds", "20/20 today", "Gemini usage is unavailable"]) {
    await ask("Fictional Judge");
    await expect(panel).toContainText(message);
    await expect(panel).toContainText("Atlas checked this preview locally");
    await expect(panel.getByRole("checkbox", {name: "Fictional Judge"})).toBeChecked();
    await expect(open).toBeEnabled();
  }
  await expect(panel).not.toContainText("request attempts");
  await ask("Fictional Judge");
  await expect(panel).toContainText("Mock demo");
  await expect(panel).toContainText("Gemini usage is unavailable");
  await expect(panel).not.toContainText("request attempts");
  expect(turns).toHaveLength(0);
  expect(writes).toEqual([]);
});

test("isolated mock demo shows usage and keeps Sam Sample in preview", async ({page, baseURL}) => {
  test.skip(process.env.ATLAS_MOCK_DEMO !== "1", "Requires the isolated mock demo");
  expect(baseURL).toBe("http://127.0.0.1:15188");
  await writeJson(page.request, "/auth/login", {email: "chair@example.com", password: "fictionalDemoAtlas42"});
  await page.goto("/dashboard");
  await page.getByRole("button", {name: "Ask Atlas"}).click();
  const panel = page.getByRole("dialog", {name: "Ask Atlas"});
  for (const text of ["Send Short Film first waves", "Sam Sample"]) {
    await panel.getByLabel("Ask about your workspace").fill(text);
    const response = page.waitForResponse(r => r.url().endsWith("/recruitment/ask"));
    await panel.getByRole("button", {name: "Ask", exact: true}).click();
    const wave = await (await response).json();
    expect(wave.outreach_planner).toBe("mock");
    if (process.env.MIST_GEMINI_DAILY) expect(wave.gemini_usage.limit).toBe(Number(process.env.MIST_GEMINI_DAILY));
    if (process.env.MIST_GEMINI_RPM) expect(wave.gemini_usage.minute_limit).toBe(Number(process.env.MIST_GEMINI_RPM));
    await expect(panel).toContainText("Mock demo");
    await expect(panel).toContainText(`${wave.gemini_usage.used}/${wave.gemini_usage.limit} today`);
    await expect(panel).toContainText("midnight Pacific");
  }
  await expect(panel.getByRole("checkbox", {name: "Sam Sample"})).toBeChecked();
  await expect(panel.getByRole("button", {name: "Open campaign"})).toBeEnabled();
});
