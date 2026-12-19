import { randomUUID } from "node:crypto";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { selectAppearance } from "./appearance-helpers";
import { mutationHeaders, readJson, writeJson } from "./recruitment-helpers";

const mainHeading = (page: Page, name: string) => page.getByRole("heading", { name, exact: true, level: 1 });
const records = (page: Page) => page.getByRole("region", { name: /^(Approval|Submission) records$/ });
const preview = (page: Page) => page.getByRole("region", { name: /^Selected (approval record|submission)$/ });
const row = (page: Page, title: string) => records(page).getByRole("button").filter({ hasText: title });
const filters = (page: Page) => records(page).getByRole("group", { name: "Approval filters" });
const bell = (page: Page) => page.getByRole("button", { name: /^Notifications/ });
const drawer = (page: Page) => page.getByRole("dialog", { name: "Notifications", exact: true });

async function signIn(page: Page, email: string, password: string) {
  await page.goto("/login");
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(mainHeading(page, "Operations overview")).toBeVisible();
}

async function submitNomination(request: APIRequestContext, competition: string, name: string, email: string) {
  return writeJson(request, "/recruitment", {
    competition_id: competition,
    name,
    email,
    qualifications: "Documentary editor and returning judge.",
  });
}

test("Lead reviews and Heads track live submissions while notification reads stay independent", async ({
  page: lead, browser, playwright, baseURL,
}, testInfo) => {
  const headContext = await browser.newContext({ baseURL, viewport: { width: 1440, height: 1000 } });
  const otherOrganizer = await playwright.request.newContext({ baseURL });
  const head = await headContext.newPage();
  try {
    await Promise.all([
      signIn(lead, "lead@example.com", "lead"),
      signIn(head, "gch@example.com", "gch"),
    ]);
    const otherPassword = process.env.SEED_PASSWORD;
    if (!otherPassword) throw new Error("SEED_PASSWORD is required");
    await writeJson(otherOrganizer, "/auth/login", { email: "competitions@example.com", password: otherPassword });

    const year = (await readJson(head.request, "/competitions/tournaments")).default_year;
    const groupProjects = await readJson(head.request, `/competitions?category_slug=group-projects&event_year=${year}`);
    const arts = await readJson(head.request, `/competitions?category_slug=arts&event_year=${year}`);
    const shortFilm = groupProjects.items.find((item: { name: string }) => item.name === "Short Film");
    const photography = arts.items.find((item: { name: string }) => item.name === "Photography");
    expect(shortFilm).toBeDefined();
    expect(photography).toBeDefined();

    const fixture = randomUUID().slice(0, 6);
    const groupJudge = `Avery Bell ${fixture}`;
    const artsJudge = `Jordan Rivera ${fixture}`;
    const campaignName = `Short Film invitation campaign ${fixture}`;
    const ticketSubject = `Submission deadline ${fixture}`;
    const privateNote = "Private organizer note about a scheduling concern.";
    const replyDraft = "Please submit your production notes as a PDF by Friday.";
    const pendingBefore = (await readJson(lead.request, "/approvals")).pending_count;

    await submitNomination(otherOrganizer, photography.id, artsJudge, `photography-${fixture}@example.org`);
    const nomination = await submitNomination(head.request, shortFilm.id, groupJudge, `short-film-${fixture}@example.org`);
    const campaign = await writeJson(head.request, "/campaigns", {
      name: campaignName,
      subject_template: "Short Film judge invitation",
      body_template: "Hello, would you be available to judge Short Film at MIST?",
      pilot_competition_id: shortFilm.id,
      recipients: [{ email: `outreach-${fixture}@example.org`, name: "Fictional Outreach Recipient" }],
    });
    await writeJson(head.request, `/campaigns/${campaign.id}/submit`);
    const campaignPath = `/campaigns/${campaign.id}`;
    const ticket = await writeJson(head.request, "/tickets", {
      requester_name: "Fictional Short Film Captain",
      requester_email: `captain-${fixture}@example.org`,
      subject: ticketSubject,
      body: "When are our production notes due?",
    });
    const ticketPath = `/tickets/${ticket.id}`;
    await writeJson(head.request, ticketPath + "/notes", { body: privateNote, request_id: randomUUID() });
    const currentTicket = await readJson(head.request, ticketPath);
    const ticketDraft = await writeJson(head.request, ticketPath + "/drafts", {
      kind: "messages", body: replyDraft, expected_version: currentTicket.version, request_id: randomUUID(),
    });
    const ticketDraftPath = `${ticketPath}?draft=${ticketDraft.id}`;

    await expect(head.getByRole("link", { name: "Approvals", exact: true })).toHaveCount(0);
    expect((await head.request.get("/api/approvals")).status()).toBe(403);
    expect((await head.request.post(`/api/recruitment/${nomination.id}/review`, {
      headers: mutationHeaders, data: { decision: "approved", version: nomination.updated_at },
    })).status()).toBe(403);
    expect((await head.request.post(`/api${campaignPath}/approve`, { headers: mutationHeaders })).status()).toBe(403);
    expect((await head.request.post(`/api${ticketPath}/drafts/${ticketDraft.id}/approve`, { headers: mutationHeaders })).status()).toBe(403);
    await head.goto("/approvals");
    await expect(mainHeading(head, "Access restricted")).toBeVisible();
    await expect(mainHeading(head, "Approvals")).toHaveCount(0);
    await head.getByRole("link", { name: "My submissions", exact: true }).click();
    await expect(mainHeading(head, "My submissions")).toBeVisible();
    for (const title of [groupJudge, campaignName, ticketSubject]) {
      await expect(row(head, title)).toHaveCount(1);
      await expect(row(head, title)).toContainText("Awaiting Lead");
    }
    await expect(row(head, artsJudge)).toHaveCount(0);
    await filters(head).getByRole("button", { name: "Judges", exact: true }).click();
    await expect(row(head, groupJudge)).toHaveCount(1);
    await expect(row(head, campaignName)).toHaveCount(0);
    await filters(head).getByRole("button", { name: "Campaigns", exact: true }).click();
    await expect(row(head, campaignName)).toHaveCount(1);
    await expect(row(head, groupJudge)).toHaveCount(0);
    await filters(head).getByRole("button", { name: /^All/ }).click();
    await row(head, ticketSubject).click();
    await expect(preview(head).getByRole("link", { name: "Open ticket" })).toHaveAttribute("href", ticketDraftPath);
    await expect(preview(head).getByRole("button", { name: /Approve|Reject|Send/ })).toHaveCount(0);

    await lead.getByRole("link", { name: "Approvals", exact: true }).click();
    await expect(mainHeading(lead, "Approvals")).toBeVisible();
    await expect(lead.getByRole("link", { name: "My submissions", exact: true })).toHaveCount(0);
    const pending = (await readJson(lead.request, "/approvals")).pending_count;
    expect(pending).toBe(pendingBefore + 4);
    const countFilter = (count: number) => filters(lead).getByRole("button", { name: `All · ${count}`, exact: true });
    await expect(countFilter(pending)).toBeVisible();
    for (const title of [groupJudge, artsJudge, campaignName, ticketSubject]) {
      await expect(row(lead, title)).toHaveCount(1);
      await expect(row(lead, title)).toContainText("Pending review");
    }
    await expect(preview(lead).getByRole("link", { name: /Open/ })).toBeVisible();

    const selectFilter = (name: string) => filters(lead).getByRole("button", { name, exact: true });
    await selectFilter("Judges").focus();
    await lead.keyboard.press("Enter");
    await expect(selectFilter("Judges")).toHaveAttribute("aria-pressed", "true");
    await expect(row(lead, campaignName)).toHaveCount(0);
    await row(lead, groupJudge).click();
    await expect(preview(lead)).toContainText(groupJudge);
    await expect(preview(lead)).toContainText("Group Projects");
    await expect(preview(lead).getByRole("button", { name: /Approve|Reject|Send/ })).toHaveCount(0);
    const nominationLink = preview(lead).getByRole("link", { name: "Open nomination" });
    const recruitmentURL = new URL((await nominationLink.getAttribute("href"))!, baseURL);
    expect(recruitmentURL.pathname).toBe("/recruitment");
    expect(recruitmentURL.searchParams.get("candidate")).toBe(nomination.id);
    expect(recruitmentURL.searchParams.get("event_year")).toBe(String(year));
    await selectFilter("Campaigns").click();
    await expect(row(lead, groupJudge)).toHaveCount(0);
    await row(lead, campaignName).click();
    await expect(preview(lead).getByRole("link", { name: "Open campaign" })).toHaveAttribute("href", campaignPath);
    await countFilter(pending).click();
    await row(lead, groupJudge).click();
    await expect(preview(lead)).toContainText(groupJudge);
    await lead.screenshot({ path: testInfo.outputPath("lead-approvals-nomination.png") });
    await row(lead, campaignName).click();
    await expect(preview(lead)).toContainText(campaignName);
    await lead.screenshot({ path: testInfo.outputPath("lead-approvals-campaign.png") });
    await selectAppearance(lead, "Dark");
    await expect(lead.locator("html")).toHaveAttribute("data-theme", "dark");
    await lead.screenshot({ path: testInfo.outputPath("lead-approvals-dark.png") });
    await selectAppearance(lead, "Purple Dark");
    await expect(lead.locator("html")).toHaveAttribute("data-theme", "purple-dark");
    await lead.screenshot({ path: testInfo.outputPath("lead-approvals-purple-dark.png") });
    await selectAppearance(lead, "Light");

    await bell(lead).focus();
    await lead.keyboard.press("Enter");
    await expect(drawer(lead)).toBeVisible();
    const campaignAlert = drawer(lead).getByRole("button").filter({ hasText: campaignName });
    await expect(campaignAlert).toContainText("Campaign submitted");
    await expect(campaignAlert).toHaveClass(/\bunread\b/);
    await expect(drawer(lead)).toContainText(groupJudge);
    const nominationAlert = drawer(lead).getByRole("button").filter({ hasText: groupJudge });
    expect(await nominationAlert.locator("small").evaluate(node => node.scrollWidth <= node.clientWidth)).toBe(true);
    await lead.screenshot({ path: testInfo.outputPath("lead-notifications.png") });
    await lead.keyboard.press("Escape");
    await expect(drawer(lead)).toHaveCount(0);
    await expect(bell(lead)).toBeFocused();
    await bell(lead).click();
    await mainHeading(lead, "Approvals").click();
    await expect(drawer(lead)).toHaveCount(0);
    await selectFilter("Campaigns").click();
    await row(lead, campaignName).click();
    await bell(lead).click();
    await campaignAlert.click();
    await expect(lead).toHaveURL(campaignPath);
    await expect(mainHeading(lead, campaignName)).toBeVisible();
    await expect(drawer(lead)).toHaveCount(0);

    await lead.goBack();
    await expect(selectFilter("Campaigns")).toHaveAttribute("aria-pressed", "true");
    await expect(preview(lead)).toContainText(campaignName);
    await bell(lead).click();
    await expect(campaignAlert).not.toHaveClass(/\bunread\b/);
    const sharedAlert = (await readJson(head.request, "/notifications")).items
      .find((item: { ticket_id: string; kind: string }) => item.ticket_id === ticket.id && item.kind === "ticket");
    expect(sharedAlert.read_at).toBeNull();
    await drawer(lead).getByRole("button", { name: "Mark all as read", exact: true }).click();
    await expect(bell(lead)).toHaveAccessibleName("Notifications (0 unread)");
    await expect(countFilter(pending)).toBeVisible();
    const sameAlert = (await readJson(head.request, "/notifications")).items.find((item: { id: string }) => item.id === sharedAlert.id);
    expect(sameAlert.read_at).toBeNull();
    await bell(lead).click();
    await expect(drawer(lead)).toHaveCount(0);

    await selectFilter("Judges").click();
    await row(lead, groupJudge).click();
    await nominationLink.click();
    await expect(lead).toHaveURL(recruitmentURL.href);
    await expect(lead.getByRole("heading", { name: groupJudge, exact: true, level: 2 })).toBeVisible();
    await lead.getByRole("button", { name: "Approve request", exact: true }).click();
    await expect(row(head, groupJudge)).toContainText("Approved");
    await lead.goBack();
    await expect(selectFilter("Judges")).toHaveAttribute("aria-pressed", "true");
    await expect(row(lead, groupJudge)).toHaveCount(0);
    await expect(countFilter(pending - 1)).toBeVisible();
    await expect(preview(lead)).toContainText(artsJudge);

    await selectFilter("Campaigns").click();
    await row(lead, campaignName).click();
    await preview(lead).getByRole("link", { name: "Open campaign" }).click();
    lead.once("dialog", dialog => dialog.accept());
    await lead.getByRole("button", { name: "Approve campaign", exact: true }).click();
    await expect(row(head, campaignName)).toContainText("Approved");
    expect((await readJson(lead.request, campaignPath)).status).toBe("approved");
    expect((await readJson(lead.request, `/outbox?campaign_id=${campaign.id}`)).total).toBe(0);
    await lead.goBack();
    await expect(row(lead, campaignName)).toHaveCount(0);
    await expect(countFilter(pending - 2)).toBeVisible();

    await row(head, groupJudge).click();
    await expect(preview(head)).toContainText("Approved");
    await expect(row(head, ticketSubject)).toContainText("Awaiting Lead");
    await head.screenshot({ path: testInfo.outputPath("head-my-submissions.png") });
    await bell(head).click();
    await expect(drawer(head)).toContainText("Campaign approved");
    await expect(drawer(head)).not.toContainText(artsJudge);
    await expect(drawer(head)).not.toContainText("Campaign submitted");
    await drawer(head).getByRole("button", { name: "Mark all as read", exact: true }).click();
    await expect(bell(head)).toHaveAccessibleName("Notifications (0 unread)");
    await expect(row(head, ticketSubject)).toContainText("Awaiting Lead");
    await head.keyboard.press("Escape");

    await selectFilter("Tickets").click();
    await expect(row(lead, artsJudge)).toHaveCount(0);
    await row(lead, ticketSubject).click();
    await expect(preview(lead)).not.toContainText(privateNote);
    await expect(preview(lead).getByRole("link", { name: "Open ticket" })).toHaveAttribute("href", ticketDraftPath);
    await preview(lead).getByRole("link", { name: "Open ticket" }).click();
    await expect(lead).toHaveURL(ticketDraftPath);
    await expect(lead.locator(`#draft-${ticketDraft.id}`)).toContainText(replyDraft);
    await lead.getByRole("button", { name: "Approve draft", exact: true }).click();
    await expect(row(head, ticketSubject)).toContainText("Approved");
    expect((await readJson(lead.request, `/outbox?ticket_id=${ticket.id}`)).total).toBe(0);
    await lead.goBack();
    await expect(countFilter(pending - 3)).toBeVisible();
    await expect(row(lead, ticketSubject)).toHaveCount(0);

    // An incoming request appears in the open Lead queue and leaving its pending state clears the selection.
    const stale = await writeJson(head.request, ticketPath + "/drafts", {
      kind: "messages", body: "A second draft about an unrelated deadline.",
      expected_version: currentTicket.version, request_id: randomUUID(),
    });
    await expect(row(lead, ticketSubject)).toBeVisible();
    await row(lead, ticketSubject).click();
    await expect(preview(lead).getByRole("link", { name: "Open ticket" })).toHaveAttribute("href", `${ticketPath}?draft=${stale.id}`);
    await writeJson(head.request, ticketPath + "/status", {
      status: "in_progress", expected_version: currentTicket.version, request_id: randomUUID(),
    });
    await expect(row(lead, ticketSubject)).toHaveCount(0);
    await expect(preview(lead).locator(`a[href="${ticketPath}?draft=${stale.id}"]`)).toHaveCount(0);
    await expect(countFilter(pending - 3)).toBeVisible();

    await head.setViewportSize({ width: 390, height: 844 });
    await filters(head).getByRole("button", { name: "Tickets", exact: true }).click();
    await row(head, ticketSubject).first().click();
    await expect(preview(head).getByRole("link", { name: "Open ticket" })).toBeVisible();
    await expect.poll(() => head.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await preview(head).getByRole("link", { name: "Open ticket" }).click();
    await expect(head).toHaveURL(new RegExp(`${ticketPath}\\?draft=`));
    await head.goto("/competitions/arts");
    await expect(head.getByRole("heading", { name: "Arts", exact: true })).toBeVisible();
  } finally {
    await otherOrganizer.dispose();
    await headContext.close();
  }
});
