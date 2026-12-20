import { expect, test, type Page } from "@playwright/test";
import { writeJson } from "./recruitment-helpers";

const endpoint = "/api/recruitment/ask";

async function launch(page: Page) {
  await writeJson(page.request, "/auth/login", {email: "chair@example.com", password: "fictionalDemoAtlas42"});
  await page.goto("/dashboard");
  const writes: string[] = [];
  page.on("request", request => {
    if (["POST", "PATCH", "PUT", "DELETE"].includes(request.method())) writes.push(new URL(request.url()).pathname);
  });
  await page.getByRole("button", {name: "Ask Atlas", exact: true}).click();
  const panel = page.getByRole("dialog", {name: "Ask Atlas"});
  const preview = panel.getByRole("region", {name: "Review first-wave invite"});
  const input = panel.getByLabel("Ask about your workspace");
  async function ask(question: string) {
    const pending = page.waitForResponse(r => new URL(r.url()).pathname === endpoint);
    await input.fill(question);
    await panel.getByRole("button", {name: "Ask", exact: true}).click();
    const response = await pending;
    expect(response.ok()).toBe(true);
    await expect(input).toBeEditable();
    return response.json();
  }
  return {panel, preview, ask, writes};
}

test.beforeEach(({baseURL}) => {
  test.skip(baseURL !== "http://127.0.0.1:15194", "Requires the isolated actions-mock demo");
});

test("mock dialogue changes time and competition without reusing the previous roster", async ({page}) => {
  const {panel, preview, ask, writes} = await launch(page);
  const open = preview.getByRole("button", {name: "Open campaign"});
  const choices = preview.getByRole("checkbox");
  expect((await ask("Let's send some Short Film first waves")).outreach_planner).toBe("mock");
  await expect(preview).toContainText("Email outreach / Short Film");
  await expect(choices).toHaveCount(0);
  await ask("current approved nominations");
  await expect(choices).toHaveCount(2);
  for (const name of ["Jo Sample", "Sam Sample"]) {
    await expect(preview.getByRole("checkbox", {name})).toBeChecked();
  }
  await ask("actually make it 10 tomorrow");
  await expect(preview).toContainText(/Requested timing.*10:00 a\.m\. ET/);
  await expect(open).toBeEnabled();
  await ask("Can we schedule that for 9 PM?");
  await expect(panel.getByRole("button", {name: "Use tomorrow at 8 a.m. ET"})).toBeVisible();
  await expect(open).toBeDisabled();
  await ask("8 AM is fine");
  await expect(preview).toContainText(/Requested timing.*tomorrow at 8 a\.m\. ET/);
  await expect(open).toBeEnabled();
  await ask("Switch to Business Venture");
  await expect(preview).toContainText("Email outreach / Business Venture");
  await expect(choices).toHaveCount(0);
  await expect(open).toBeDisabled();
  await ask("current approved nominations");
  await expect(choices).toHaveCount(1);
  await expect(preview.getByRole("checkbox", {name: "Rae Sample"})).toBeChecked();
  await expect(preview).not.toContainText(/Jo Sample|Sam Sample/);
  await expect(panel.getByRole("list", {name: "Earlier messages"})).toContainText("Short Film");
  await expect(open).toBeEnabled();
  expect(writes).toEqual(Array(7).fill(endpoint));
});

test("partial replies refresh planner usage without replacing the preview", async ({page}) => {
  const {panel, preview, ask, writes} = await launch(page);
  await ask("Invite Jo Sample for Short Film");
  const replies = [
    {timing_only: true, timing: {status: "late", proposal: "tomorrow at 8 a.m. ET"}, requested_time: "9 PM"},
    {accept_proposal: true},
    {clarify_only: true},
  ];
  let used = 0;
  await page.route("**/api/recruitment/ask", route => route.fulfill({json: {
    ...replies.shift(), outreach_planner: "fallback",
    gemini_usage: {used: ++used, limit: 15, minute_used: used, minute_limit: 4,
      reset_at: "2027-03-15T07:00:00Z", reason: "provider"},
  }}));
  for (const question of ["Can we schedule that for 9 PM?", "8 AM is fine", "make it 3pm or 4pm"]) {
    await ask(question);
    await expect(panel.getByRole("status")).toContainText(`${used}/15 today`);
    await expect(panel.getByRole("status")).toContainText("429");
    await expect(preview.getByRole("checkbox", {name: "Jo Sample"})).toBeChecked();
  }
  await expect(preview).toContainText(/Requested timing.*tomorrow at 8 a\.m\. ET/);
  expect(writes).toEqual(Array(4).fill(endpoint));
});

test("a delivered first wave shows history without offering a duplicate", async ({page}) => {
  const {panel, preview, ask, writes} = await launch(page);
  const sent = {name: "Jo Sample", judge_id: "fictional", age_days: 3, status: "sent", unanswered: true};
  await page.route("**/api/recruitment/ask", async route => {
    const response = await route.fetch();
    await route.fulfill({response, json: {...await response.json(), matched: [], unresolved: [sent.name],
      contacted_recipients: [sent], outstanding_invitations: [sent]}});
  }, {times: 1});
  await ask("Invite Jo Sample for Short Film");
  await expect(panel).toContainText("sent 3 days ago");
  await expect(panel).toContainText("No follow-up template is available.");
  await expect(preview.getByRole("button", {name: "Open campaign"})).toBeDisabled();
  await ask("Send Short Film follow-ups");
  await expect(panel).toContainText("No approved template is available for that email type.");
  expect(writes).toEqual([endpoint, endpoint]);
});

test("casual evening edits keep Jo and only confirm a pending proposal", async ({page}) => {
  const {panel, preview, ask, writes} = await launch(page);
  await ask("Invite Sam Sample for Short Film");
  await ask("Actually, just Jo Sample");
  const open = preview.getByRole("button", {name: "Open campaign"});
  await ask("yeah 8 am works");
  await expect(panel).toContainText("no proposed time to confirm");
  await expect(preview).not.toContainText("Requested timing");
  for (const edit of ["nah make it 9pm tonight", "make it 9 PM tonight"]) {
    expect((await ask(edit)).timing.status).toBe("late");
    await expect(open).toBeDisabled();
    await expect(panel.getByRole("button", {name: "Use tomorrow at 8 a.m. ET"})).toBeVisible();
    await expect(preview).not.toContainText("Requested timing");
    await ask("yeah 8 am works");
    await expect(preview).toContainText(/Requested timing.*tomorrow at 8 a\.m\. ET/);
    await expect(preview).toContainText("Nothing has been scheduled");
    await expect(preview.getByRole("checkbox")).toHaveCount(1);
    await expect(preview.getByRole("checkbox", {name: "Jo Sample"})).toBeChecked();
    await expect(open).toBeEnabled();
  }
  expect(writes).toEqual(Array(7).fill(endpoint));
});
