import { expect, test } from "@playwright/test";
import { writeJson } from "./recruitment-helpers";

if (process.env.ATLAS_CHROME_CHANNEL) test.use({channel: process.env.ATLAS_CHROME_CHANNEL});

test("a missing competition retains first-wave recipients and timing without sending", async ({page, baseURL}) => {
  test.skip(baseURL !== "http://127.0.0.1:15225", "Requires the disposable combined-wave mock");
  await writeJson(page.request, "/auth/login", {email: "chair@example.com", password: "fictionalDemoAtlas42"});
  await page.goto("/dashboard");
  const writes: string[] = [];
  page.on("request", request => {
    if (["POST", "PATCH", "PUT", "DELETE"].includes(request.method())) writes.push(new URL(request.url()).pathname);
  });
  await page.getByRole("button", {name: "Ask Atlas", exact: true}).click();
  const panel = page.getByRole("dialog", {name: "Ask Atlas"});
  const input = panel.getByLabel("Ask about your workspace");
  const ask = panel.getByRole("button", {name: "Ask", exact: true});
  await input.fill("send first waves to current approved judges for 3pm tomorrow");
  await ask.click();
  await expect(panel).toContainText("Which competition? I’ll keep the audience and timing you asked for.");
  await panel.getByRole("button", {name: "Short Film", exact: true}).click();
  await ask.click();
  const preview = panel.getByRole("region", {name: "Review first-wave invite"});
  await expect(preview.getByRole("checkbox", {name: "Jo Sample"})).toBeChecked();
  await expect(preview.getByRole("checkbox", {name: "Sam Sample"})).toBeChecked();
  await expect(preview).toContainText("3pm tomorrow (3:00 p.m. ET)");
  expect(writes).toEqual(Array(2).fill("/api/recruitment/ask"));
});
