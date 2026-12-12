import { test, expect } from "@playwright/test";
import { addApprovedNomination, writeJson } from "./recruitment-helpers";

test("shared heads receive judge alerts and chair clears judges only after backup and password", async ({ page, playwright, baseURL }) => {
  page.on("dialog", dialog => dialog.accept());
  const password = process.env.SEED_PASSWORD;
  if (!password) throw new Error("SEED_PASSWORD is required");
  const login = async (email: string) => {
    await page.goto("/login");
    await page.getByLabel("Email", { exact: true }).fill(email);
    await page.getByLabel("Password", { exact: true }).fill(password);
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Operations overview" })).toBeVisible();
  };
  const logout = async () => { await page.getByRole("button", { name: "Sign out" }).click(); await expect(page.getByLabel("Email", { exact: true })).toBeVisible(); };
  await login("competitions@example.com");
  await page.goto("/judges");
  await expect(page.getByRole("button", { name: "Clear all judges", exact: true })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Saved lists", exact: true })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Contact tools", exact: true })).toHaveCount(0);
  await page.goto("/competitions/brackets");
  await page.locator(".pilot-card").filter({ hasText: "Brother's Improv" }).click();
  const competitionUrl = page.url();
  await expect(page.getByRole("button", { name: "Delete pilot" })).toHaveCount(0);
  const approver = await playwright.request.newContext({ baseURL });
  try {
    await writeJson(approver, "/auth/login", { email: "chair@example.com", password });
    for (const [name, email] of [["Inbox First Judge", "inbox-first@example.org"], ["Inbox Second Judge", "inbox-second@example.org"]]) {
      await addApprovedNomination(page, competitionUrl.split("/").at(-1)!, name, email, approver);
    }
  } finally { await approver.dispose(); }
  await page.getByLabel("Select visible judges").check();
  await page.getByRole("button", { name: "Email selected (2)" }).click();
  await expect(page.getByRole("button", { name: "Remove Inbox First Judge", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Remove Inbox Second Judge", exact: true }).click();
  await page.getByLabel("Search judges", { exact: true }).fill("Inbox Second");
  await page.locator(".recipient-options").getByRole("button", { name: /Inbox Second Judge/ }).click();
  await page.getByRole("button", { name: "One-off email" }).click();
  await page.getByLabel("Recipient email", { exact: true }).fill("registration-extra@example.org");
  await page.getByLabel("Recipient name (optional)").fill("Registration Team");
  await expect(page.getByLabel("Save this person as a contact")).not.toBeChecked();
  await page.getByRole("button", { name: "Add registration-extra@example.org", exact: true }).click();
  await expect(page.getByRole("button", { name: "Remove Registration Team", exact: true })).toBeVisible();
  await page.getByLabel("Campaign name", { exact: true }).fill("Inbox workflow campaign");
  await page.getByLabel("Subject", { exact: true }).fill("Invitation to judge");
  await page.getByLabel("Email body").fill("Hello {{first_name}}, please join us as a judge.");
  await page.getByRole("button", { name: "Save draft & review" }).click();
  await expect(page.getByRole("heading", { name: "Inbox workflow campaign" })).toBeVisible();
  await page.getByRole("button", { name: "Submit for approval" }).click();
  await expect(page.getByText("Awaiting approval", { exact: true }).first()).toBeVisible();
  const campaignId = page.url().split("/campaigns/")[1];
  const chair = await playwright.request.newContext({ baseURL });
  try {
    await writeJson(chair, "/auth/login", { email: "chair@example.com", password });
    await writeJson(chair, `/campaigns/${campaignId}/approve`);
  } finally {
    await chair.dispose();
  }
  await page.getByRole("button", { name: "Queue sandbox delivery" }).click();
  await expect.poll(async () => (await (await page.request.get(`/api/campaigns/${campaignId}`)).json()).status).toBe("completed");
  await page.goto("/campaigns");
  await page.getByLabel("Search outreach campaigns").fill("registration-extra@example.org");
  await expect(page.getByRole("row").filter({ hasText: "Inbox workflow campaign" })).toBeVisible();
  await page.getByRole("link", { name: "Judge Conversations", exact: true }).click();
  await page.getByRole("button", { name: "Simulate incoming email" }).click();
  await page.getByLabel("Sender name", { exact: true }).fill("Inbox First Judge");
  await page.getByLabel("Sender email", { exact: true }).fill("inbox-first@example.org");
  await page.getByLabel("Subject", { exact: true }).fill("Yes, I can judge");
  await page.getByLabel("Message", { exact: true }).fill("Thanks for inviting me.");
  await page.getByRole("button", { name: "Receive sandbox email" }).click();
  await expect(page.getByRole("row", { name: /Inbox First Judge/ })).toContainText(/1 unread/);
  await page.goto("/competitions");
  await expect(page.locator(".pilot-card").filter({ hasText: "Brackets" }).getByLabel("1 unread reply", { exact: true })).toBeVisible();
  await page.locator(".pilot-card").filter({ hasText: "Brackets" }).click();
  await expect(page.locator(".pilot-card").filter({ hasText: "Brother's Improv" }).getByLabel("1 unread reply", { exact: true })).toBeVisible();
  await page.goto(competitionUrl);
  await expect(page.locator(".pilot-judge").first()).toContainText("Inbox First Judge");
  await expect(page.locator(".pilot-judge").first().getByLabel("1 unread reply", { exact: true })).toBeVisible();
  await page.getByRole("link", { name: "Inbox First Judge", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Inbox First Judge", exact: true })).toBeVisible();
  await expect(page.getByText("Thanks for inviting me.")).toBeVisible();
  await page.goto("/competitions");
  await expect(page.locator(".pilot-card").filter({ hasText: "Brackets" }).locator(".unread-marker")).toHaveCount(0);
  await page.goto("/campaigns?view=conversations");
  await page.getByRole("button", { name: "Simulate incoming email" }).click();
  await page.getByLabel("Sender name", { exact: true }).fill("A New Sender");
  await page.getByLabel("Sender email", { exact: true }).fill("new-ticket@example.org");
  await page.getByLabel("Subject", { exact: true }).fill("General competitions question");
  await page.getByLabel("Message", { exact: true }).fill("I need help with a registration question.");
  await page.getByRole("button", { name: "Receive sandbox email" }).click();
  await expect(page.getByRole("heading", { name: "General competitions question", exact: true })).toBeVisible();
  await page.goto("/dashboard");
  const sidebar = page.locator(".sidebar");
  const sidebarGeometry = () => sidebar.evaluate(node => {
    const bounds = (element: Element) => {
      const { x, y, width, height } = element.getBoundingClientRect();
      return { x, y, width, height };
    };
    return [node, ...node.querySelectorAll(".brand, .nav-group a, .workspace-account")].map(bounds);
  });
  for (const width of [1440, 1024]) {
    await page.setViewportSize({ width, height: 900 });
    const overviewGeometry = await sidebarGeometry();
    for (const [label, path] of [["Judge Recruitment", "/recruitment"], ["Judge Directory", "/judges"], ["Overview", "/dashboard"]]) {
      await sidebar.getByRole("link", { name: label, exact: true }).click();
      await expect(page).toHaveURL(path);
      expect(await sidebarGeometry()).toEqual(overviewGeometry);
    }
  }
  await page.locator(".topbar").getByRole("button", { name: /Notifications/ }).click();
  await expect(page.getByRole("dialog")).toContainText("Ticket email: A New Sender");
  const markRead = page.getByRole("button", { name: "Mark all as read" });
  await markRead.click();
  await expect(markRead).toBeDisabled();
  await expect(page.locator(".notification-item.unread")).toHaveCount(0);
  await page.getByRole("button", { name: "Close dialog" }).click();
  await logout();
  await login("chair@example.com");
  await page.goto("/judges");
  const confirmedDownload = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export CSV", exact: true }).click();
  expect((await confirmedDownload).suggestedFilename()).toBe("mist-atlas-confirmed-2027.csv");
  await page.getByRole("button", { name: "More filters", exact: true }).click();
  await page.getByRole("button", { name: "Clear all judges", exact: true }).click();
  await page.getByRole("button", { name: "Yes, continue", exact: true }).click();
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Save backup and continue", exact: true }).click();
  expect((await download).suggestedFilename()).toBe("mist-atlas-judges-backup.csv");
  await page.getByLabel("Chair or director password").fill("incorrect-password");
  await page.getByRole("dialog").getByRole("button", { name: "Clear all judges", exact: true }).click();
  await expect(page.getByRole("dialog")).toContainText("Your password is incorrect.");
  await page.getByLabel("Chair or director password").fill(password);
  await page.getByRole("dialog").getByRole("button", { name: "Clear all judges", exact: true }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByText("No confirmed judges match these filters.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Download the saved backup" })).toBeVisible();
  await page.screenshot({ path: "test-results/chair-clear-directory.png", fullPage: true });
});
