import { expect, test } from "@playwright/test";
import { writeJson } from "./recruitment-helpers";

test("mock timing edits keep Jo and Short Film in preview until explicit confirmation", async ({page, baseURL}) => {
  test.skip(baseURL !== "http://127.0.0.1:15190", "Requires the isolated Atlas session mock");
  await writeJson(page.request, "/auth/login", {email: "chair@example.com", password: "fictionalDemoAtlas42"});
  await page.goto("/dashboard");
  const endpoint = "/api/recruitment/ask";
  const writes: string[] = [];
  page.on("request", request => {
    if (["POST", "PUT", "PATCH", "DELETE"].includes(request.method())) {
      writes.push(new URL(request.url()).pathname);
    }
  });
  await page.getByRole("button", {name: "Ask Atlas", exact: true}).click();
  const panel = page.getByRole("dialog", {name: "Ask Atlas"});
  const preview = panel.getByRole("region", {name: "Review first-wave invite"});
  const open = preview.getByRole("button", {name: "Open campaign"});
  const proposal = panel.getByRole("button", {name: "Use tomorrow at 8 a.m. ET"});
  const input = panel.getByLabel("Ask about your workspace");
  async function checkDraft() {
    await expect(preview).toContainText("Email outreach / Short Film");
    await expect(preview.getByRole("checkbox")).toHaveCount(1);
    await expect(preview.getByRole("checkbox", {name: "Jo Sample"})).toBeChecked();
  }
  async function ask(text: string) {
    const pending = page.waitForResponse(response => new URL(response.url()).pathname === endpoint);
    await input.fill(text);
    await panel.getByRole("button", {name: "Ask", exact: true}).click();
    const response = await pending;
    expect(response.ok()).toBe(true);
    await expect(input).toBeEditable();
    await checkDraft();
    return response.json();
  }

  const initial = await ask("Could we put together a first wave for Jo Sample in Short Film?");
  expect(initial.outreach_planner).toBe("mock");
  for (const text of ["schedule for 3pm", "make it 3 pm instead"]) {
    expect((await ask(text)).timing.status).toBe("needs_date");
    await expect(panel).toContainText("Which day should I use for that time?");
    await expect(preview).not.toContainText("Requested timing");
    await expect(open).toBeDisabled();
  }
  await ask("tomorrow");
  await expect(preview).toContainText(/Requested timing.*tomorrow.*3:00 p\.m\. ET/i);
  await expect(open).toBeEnabled();
  for (const text of ["make it 3pm or 4pm", "Don't schedule for 9 pm"]) {
    expect((await ask(text)).clarify_only).toBe(true);
    await expect(panel).toContainText("What would you like to change in the preview?");
    await expect(preview).toContainText(/Requested timing.*tomorrow.*3:00 p\.m\. ET/i);
    await expect(proposal).toHaveCount(0);
  }
  for (const confirmation of ["reply", "button"]) {
    await ask("Can we schedule that for 9 PM?");
    await expect(proposal).toBeVisible();
    await expect(open).toBeDisabled();
    await expect(preview).not.toContainText("Requested timing");
    if (confirmation === "reply") {
      expect((await ask("Yes, 8 AM works")).accept_proposal).toBe(true);
    } else {
      await proposal.click();
    }
    await expect(proposal).toHaveCount(0);
    await expect(preview).toContainText(/Requested timing.*tomorrow at 8 a\.m\. ET/);
    await expect(preview).toContainText("Nothing has been scheduled");
    await expect(open).toBeEnabled();
    await checkDraft();
  }
  expect(writes).toEqual(Array(9).fill(endpoint));
});
