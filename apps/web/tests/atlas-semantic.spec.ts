import { expect, test } from "@playwright/test";
import { writeJson } from "./recruitment-helpers";

test("synthetic chat sends literal turns and checked candidate aliases to the isolated mock", async ({page, baseURL}) => {
  test.skip(baseURL !== "http://127.0.0.1:15210", "Requires the dedicated semantic mock");
  await writeJson(page.request, "/auth/login", {email: "chair@example.com", password: "fictionalDemoAtlas42"});
  await page.goto("/dashboard");
  const endpoint = "/api/recruitment/ask";
  const writes: string[] = [];
  page.on("request", request => {
    if (["POST", "PATCH", "PUT", "DELETE"].includes(request.method())) writes.push(new URL(request.url()).pathname);
  });
  await page.getByRole("button", {name: "Ask Atlas", exact: true}).click();
  const panel = page.getByRole("dialog", {name: "Ask Atlas"});
  const preview = panel.getByRole("region", {name: "Review first-wave invite"});
  const input = panel.getByLabel("Ask about your workspace");
  const choices = preview.getByRole("checkbox");
  const open = preview.getByRole("button", {name: "Open campaign"});
  await expect(input).toHaveAccessibleDescription(/Synthetic demo only.*fictional.*Gemini/);
  async function ask(question: string, competition?: string, candidates: string[] = [], pending = false) {
    await input.fill(question);
    const reply = page.waitForResponse(response => new URL(response.url()).pathname === endpoint);
    await panel.getByRole("button", {name: "Ask", exact: true}).click();
    const response = await reply;
    const body = response.request().postDataJSON();
    expect(body.question).toBe(question);
    expect(body.context_competition).toBe(competition);
    expect([...body.context_candidates].sort()).toEqual(candidates);
    expect(body.pending_morning).toBe(pending);
    expect(response.ok()).toBe(true);
    await expect(input).toBeEditable();
  }

  await ask("lemme send some short film first waves");
  await expect(preview).toContainText("Email outreach / Short Film");
  await expect(open).toBeDisabled();
  await panel.getByRole("button", {name: "New chat"}).click();
  await ask("lets send some short film first waves");
  await expect(panel).toContainText("Who do you want to send it to?");
  await ask("current approved nominations", "Short Film");
  await expect(choices).toHaveCount(2);
  await expect(preview.getByRole("checkbox", {name: "Sam Sample"})).toBeChecked();
  await expect(preview.getByRole("checkbox", {name: "Jo Sample"})).toBeChecked();
  await ask("actually just Jo Sample", "Short Film", ["candidate_a", "candidate_b"]);
  await expect(choices).toHaveCount(1);
  await expect(choices).toHaveAccessibleName("Jo Sample");
  await ask("make it 3", "Short Film", ["candidate_b"]);
  await expect(panel).toContainText("Did you mean AM or PM?");
  await ask("PM", "Short Film", ["candidate_b"]);
  await expect(panel).toContainText("Which day should I use");
  await ask("tomorrow", "Short Film", ["candidate_b"]);
  await expect(preview).toContainText("3pm tomorrow");
  await ask("nah make it 9pm tonight", "Short Film", ["candidate_b"]);
  await expect(panel.getByRole("button", {name: "Use tomorrow at 8 a.m. ET"})).toBeVisible();
  await expect(open).toBeDisabled();
  await ask("yeah 8 am works", "Short Film", ["candidate_b"], true);
  await expect(preview).toContainText(/Requested timing.*tomorrow at 8 a\.m\. ET/);
  await expect(open).toBeEnabled();
  await ask("switch to Business Venture", "Short Film", ["candidate_b"]);
  await expect(preview).toContainText("Email outreach / Business Venture");
  await expect(choices).toHaveCount(0);
  await expect(open).toBeDisabled();
  await ask("current approved nominations", "Business Venture");
  await expect(preview.getByRole("checkbox", {name: "Rae Sample"})).toBeChecked();
  await ask("current approved nominations", "Business Venture", ["candidate_c"]);
  await choices.uncheck();
  await ask("Review Business Venture judges?", "Business Venture");
  expect(writes).toEqual(Array(13).fill(endpoint));
});
