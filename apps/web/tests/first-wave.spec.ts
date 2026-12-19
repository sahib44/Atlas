import { randomUUID } from "node:crypto";
import { test, expect } from "@playwright/test";
import { approveNomination, readJson, writeJson } from "./recruitment-helpers";

test("Ask Atlas only prepares eligible first-wave invites until explicit save", async ({page, playwright, baseURL}) => {
  const lead = await playwright.request.newContext({baseURL});
  try {
    await writeJson(lead, "/auth/login", {email: "lead@example.com", password: "lead"});
    await writeJson(page.request, "/auth/login", {email: "gch@example.com", password: "gch"});
    const id = randomUUID().slice(0,8);
    const name = "Avery Film " + id;
    const catalog = await readJson(lead, "/competitions?event_year=2027&page_size=100");
    const film = catalog.items.find((row: {name:string}) => row.name === "Short Film");
    await approveNomination(lead, await writeJson(page.request, "/recruitment", {
      name, email: id + "@example.org", competition_id: film.id, qualifications: "Fictional reviewer",
    }));
    await page.goto("/recruitment?event_year=2027");
    const writes: string[] = [];
    page.on("request", req => { if (req.method() === "POST") writes.push(new URL(req.url()).pathname); });
    const launcher = page.getByRole("button", {name:"Ask Atlas"});
    const panel = page.getByRole("dialog", {name:"Ask Atlas"});
    for (const [width, height] of [[1440, 900], [390, 780]]) {
      await page.setViewportSize({width, height});
      await launcher.click();
      await expect(panel).toBeVisible();
      const button = (await launcher.boundingBox())!;
      const box = (await panel.boundingBox())!;
      expect(button.width).toBe(button.height);
      expect(button.x).toBeGreaterThan(width - 90);
      expect(box.x).toBeGreaterThanOrEqual(0);
      expect(box.x + box.width).toBeLessThanOrEqual(width);
      expect(box.y + box.height).toBeLessThan(button.y);
      await page.keyboard.press("Escape");
      await expect(launcher).toBeFocused();
    }
    await launcher.click();
    await page.getByLabel("Ask about your workspace").fill("Invite all eligible judges for Short Film tomorrow at 5 pm");
    await panel.getByRole("button",{name:"Ask", exact:true}).click();
    await expect(panel.getByText(name, {exact:true})).toBeVisible();
    await expect(panel.getByText(/tomorrow at 5 pm.*Nothing has been scheduled/)).toBeVisible();
    await page.getByLabel("Ask about your workspace").fill(`I’m looking to send first-wave emails to ${name} and Missing Person for Short Film, can you bring up the template?`);
    await panel.getByRole("button",{ name:"Ask", exact:true }).click();
    await page.getByText("Open campaign").click();
    await expect(page.locator(".recipient-chip")).toHaveCount(1);
    await expect(page.locator(".recipient-chip")).toContainText(name);
    await expect(page.getByText(/Needs review · Missing/)).toBeVisible();
    const save = page.getByText("Save draft & review");
    await expect(save).toBeDisabled();
    const body = page.getByLabel("Email body");
    await expect(body).toHaveValue(/judged asynchronously/);
    await body.fill((await body.inputValue()).replace(/{{verify_\w+}}/g, "fixture"));
    expect(writes).toEqual(["/api/recruitment/ask", "/api/recruitment/ask", "/api/recruitment/first-wave"]);
    await save.click();
    await expect(page.getByText("Draft saved")).toBeVisible();
    expect(writes).toEqual(["/api/recruitment/ask", "/api/recruitment/ask", "/api/recruitment/first-wave", "/api/campaigns"]);
  } finally { await lead.dispose(); }
});

test("Ask Atlas waits for delayed tournament metadata before accepting the first question", async ({ page }) => {
  await writeJson(page.request, "/auth/login", {email: "gch@example.com", password: "gch"});
  const own = await readJson(page.request, "/submissions?page_size=1");
  let release!: () => void;
  const gate = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/api/competitions/tournaments", async route => {
    await gate;
    await route.continue();
  });
  const launcher = page.getByRole("button", {name: "Ask Atlas"});
  try {
    await page.goto("/dashboard");
    await expect(launcher).toBeVisible();
    await expect(launcher).toBeDisabled();
  } finally {
    release();
  }
  await launcher.click();
  const panel = page.getByRole("dialog", {name: "Ask Atlas"});
  const question = "What is awaiting my review?";
  await panel.getByLabel("Ask about your workspace").fill(question);
  await panel.getByRole("button", {name: "Ask", exact: true}).click();
  await expect(panel).toContainText(`You have ${own.pending_count} submission`);
  await expect(panel).toContainText(question);
  await expect(panel).toContainText("MIST workspace · 2027");
});

test("Atlas answers scoped workspace questions without actions", async ({ page }) => {
  const launcher = page.getByRole("button", { name: "Ask Atlas" });
  const panel = page.getByRole("dialog", {name:"Ask Atlas"});
  await page.goto("/login");
  await expect(page.getByLabel("Email",{exact:true})).toBeVisible();
  await expect(launcher).toHaveCount(0);
  await writeJson(page.request, "/auth/login", {email:"gch@example.com", password:"gch"});
  expect((await page.request.get("/api/approvals")).status()).toBe(403);
  const own = await readJson(page.request, "/submissions?page_size=1");
  await page.goto("/dashboard");
  const ask = async (question:string) => {
    await panel.getByLabel("Ask about your workspace").fill(question);
    await panel.getByRole("button",{name:"Ask", exact:true}).click();
  };
  await launcher.click();
  await ask("What is awaiting my review?");
  await expect(panel).toContainText(`You have ${own.pending_count} submission`);
  await panel.getByRole("link",{name:"My submissions"}).click();
  await expect(page).toHaveURL(/my-submissions/);
  await page.setViewportSize({width:390,height:780});
  await launcher.click();
  await ask("Coverage for Short Film in 2026");
  await expect(panel).toContainText("requires the active tournament");
  await ask("Judge slots for Missing Competition");
  await expect(panel).toContainText("No unique active competition");
  await ask("Show rulebook page 115");
  await expect(panel).toContainText("aren’t available");
  const film = (await readJson(page.request,"/competitions?event_year=2027&page_size=100")).items.find((i:{name:string})=>i.name==="Short Film");
  await ask("Judge coverage for Short Film?");
  await expect(panel).toContainText(`${film.confirmed_count} of ${film.required_count} judges confirmed`);
  await panel.getByText("Open competition").click();
  await expect(page).toHaveURL(new RegExp(film.id));
  await writeJson(page.request,"/auth/login",{email:"lead@example.com",password:"lead"});
  const queue = await readJson(page.request,"/approvals?page_size=1");
  await page.goto("/campaigns");
  await launcher.click();
  await ask("Pending approvals");
  await expect(panel).toContainText(`${queue.pending_count} pending review`);
  await panel.getByRole("link",{name:"Approvals"}).click();
  await expect(page).toHaveURL(/\/approvals/);
});

test("a second invitation requires confirmation before replacing the open composer", async ({page}) => {
  await writeJson(page.request, "/auth/login", {email: "lead@example.com", password: "lead"});
  const catalog = await readJson(page.request, "/competitions?event_year=2027&page_size=100");
  const names = ["Jo", "Sam"].map(name => name + " " + randomUUID().slice(0, 8));
  const competitions = ["Short Film", "Business Venture"];
  for (const [i, name] of names.entries()) {
    const competition = catalog.items.find((row: {name:string}) => row.name === competitions[i]);
    await approveNomination(page.request, await writeJson(page.request, "/recruitment", {
      name, email: randomUUID() + "@example.org", competition_id: competition.id, qualifications: "Demo reviewer",
    }));
  }
  await page.goto("/recruitment?event_year=2027");
  const panel = page.getByRole("dialog", {name: "Ask Atlas"});
  const open = panel.getByRole("button", {name: "Open campaign"});
  const recipients = page.locator(".recipient-chip");
  const body = page.getByLabel("Email body");
  for (const [i, name] of names.entries()) {
    await page.getByRole("button", {name: "Ask Atlas"}).click();
    await panel.getByLabel("Ask about your workspace").fill(`Invite ${name} for ${competitions[i]} tomorrow at 4 pm`);
    await panel.getByRole("button", {name: "Ask", exact: true}).click();
    if (i === 1) {
      page.once("dialog", dialog => dialog.dismiss());
      await open.click();
      await expect(body).toHaveValue("Unsaved demo text");
      await expect(recipients).toContainText(names[0]);
      page.once("dialog", dialog => dialog.accept());
    }
    await open.click();
    await expect(panel).toHaveCount(0);
    await expect(recipients).toHaveCount(1);
    await expect(recipients).toContainText(name);
    await expect(body).toHaveValue(new RegExp(competitions[i]));
    await expect(page.getByText(/tomorrow at 4 pm.*Nothing has been scheduled/)).toBeVisible();
    if (!i) await body.fill("Unsaved demo text");
  }
});

test("first-wave conversation keeps the preview and checks seats across tabs", async ({page, playwright, baseURL}) => {
  const lead = await playwright.request.newContext({baseURL});
  const confirmed: string[] = [];
  let draft: string | undefined;
  try {
    await writeJson(lead, "/auth/login", {email: "lead@example.com", password: "lead"});
    await writeJson(page.request, "/auth/login", {email: "gch@example.com", password: "gch"});
    const catalog = await readJson(lead, "/competitions?event_year=2027&page_size=100");
    const venture = catalog.items.find((r:{name:string}) => r.name === "Business Venture");
    const group = randomUUID().slice(0, 8);
    const people = [];
    for (const label of ["A", "B", "C", "D", "E"]) {
      const name = `Fixture ${label} ${group}`;
      const candidate = await writeJson(page.request, "/recruitment", {
        name, email: randomUUID() + "@example.org", competition_id: venture.id, qualifications: "Demo reviewer",
      });
      await approveNomination(lead, candidate);
      people.push({...candidate, name});
    }
    const names = people.map(p => p.name);
    await page.goto("/dashboard");
    await page.getByRole("button", {name:"Ask Atlas"}).click();
    const panel = page.getByRole("dialog", {name:"Ask Atlas"});
    const ask = async (question: string) => {
      await panel.getByLabel("Ask about your workspace").fill(question);
      const response = page.waitForResponse(r => r.url().endsWith("/recruitment/ask"));
      await panel.getByRole("button", {name:"Ask", exact:true}).click();
      expect((await response).ok()).toBe(true);
      await expect(panel.getByLabel("Ask about your workspace")).toBeEditable();
    };
    const open = panel.getByRole("button", {name:"Open campaign"});
    const choices = panel.getByRole("checkbox");
    await ask("Let's send some Short Film first waves");
    await expect(panel).toContainText("Who do you want to send it to?");
    await expect(panel).toContainText("You have been nominated to judge Short Film");
    await expect(panel).not.toContainText("Requested timing");
    await expect(choices).toHaveCount(0);
    await expect(open).toBeDisabled();
    await ask("the ones approved for Short Film");
    await expect(panel).not.toContainText("Who do you want");
    await ask("load up emails for short film judges. trynna send first waves for 8am tmrw");
    await expect(panel).toContainText("8:00 a.m. ET");
    await expect(panel).toContainText("Who do you want");
    await expect(open).toBeDisabled();
    await ask("prepare Group Projects first waves");
    await expect(panel).toContainText("Which competition?");
    await expect(open).toHaveCount(0);
    await ask("Short Film");
    await expect(panel).toContainText("Who do you want");
    await expect(panel).toContainText("You have been nominated to judge Short Film");
    await ask("Send Short Film reminders");
    await expect(panel).toContainText("No approved template");
    await ask("Send first waves to " + names[0] + " at 9 pm");
    await expect(panel).toContainText("Which competition?");
    await ask("Business Venture");
    await expect(choices).toHaveCount(1);
    await expect(panel).toContainText(names[0]);
    await expect(panel).toContainText("tomorrow at 8 a.m. ET");
    await expect(open).toBeDisabled();
    await ask("Actually, just " + names[1]);
    await expect(choices).toHaveCount(1);
    await expect(choices.first()).toHaveAccessibleName(names[1]);
    await expect(open).toBeDisabled();
    await ask("Load up emails for Business Venture judges");
    await expect(panel).toContainText("Which email type");
    await ask("first waves");
    await expect(panel).toContainText("Who do you want");
    await ask(names.slice(0, 4).join(", "));
    await expect(choices).toHaveCount(4);
    await expect(panel).toContainText("Choose up to 3");
    await expect(panel.locator("input:checked")).toHaveCount(0);
    await choices.nth(2).check();
    await ask("9 p.m.");
    await expect(panel).toContainText("tomorrow at 8 a.m. ET");
    await expect(open).toBeDisabled();
    await ask(names[2]);
    await expect(open).toBeDisabled();
    await panel.getByRole("button", {name:"Use tomorrow at 8 a.m. ET"}).click();
    await expect(open).toBeEnabled();
    await ask("3 tmrw");
    await expect(panel).toContainText("AM or PM");
    await expect(open).toBeDisabled();
    await ask("PM");
    await expect(panel).toContainText("3:00 p.m. ET");
    await ask("5:01 p.m.");
    await expect(open).toBeDisabled();
    await ask("8 tmrw");
    await expect(panel).toContainText("8:00 a.m. ET");
    await expect(open).toBeEnabled();

    for (const candidate of people.slice(0, 2)) {
      await writeJson(lead, `/recruitment/${candidate.id}/response`, {status:"accepted"});
      confirmed.push((await writeJson(lead, `/recruitment/${candidate.id}/confirm`)).id);
    }
    await ask(names.slice(2).join(", "));
    await expect(choices).toHaveCount(3);
    await expect(panel).toContainText("Choose up to 1");
    await choices.first().check();
    await expect(choices.last()).toBeDisabled();
    const reserve = async () => (await writeJson(lead, "/campaigns", {
      name: "Outstanding demo", subject_template: "Demo", body_template: "Demo",
      judge_ids: [people[4].judge_id], first_wave_names:[names[4]], pilot_competition_id: venture.id,
    })).id;
    draft = await reserve();
    await writeJson(lead, `/campaigns/${draft}/submit`);
    await ask("the ones approved for Business Venture");
    await expect(panel).toContainText("1 open · 2 confirmed");
    await expect(panel).toContainText(names[4]);
    await writeJson(lead, `/campaigns/${draft}/cancel`);
    draft = undefined;

    // Inject only the synthetic delivery history. No worker or delivery is needed.
    await page.route("**/api/recruitment/ask", async route => {
      const response = await route.fetch();
      const wave = await response.json();
      await route.fulfill({response, json: {...wave, outstanding_invitations: [
        {name: names[3], judge_id: people[3].judge_id, status: "sent", age_days: 3, unanswered: true},
      ]}});
    });
    await ask(names[2]);
    await expect(panel).toContainText("3 days ago");
    await expect(panel).toContainText("Continue with this draft?");
    const writesAfterWarning: string[] = [];
    page.on("request", r => {
      if (r.method() === "POST" && !r.url().endsWith("/recruitment/ask")) writesAfterWarning.push(r.url());
    });
    await panel.getByLabel("Ask about your workspace").fill("yes");
    await panel.getByRole("button", {name:"Ask", exact:true}).click();
    await expect(panel).toContainText("Review the recipients before opening the campaign.");
    await expect(choices).toHaveCount(1);
    await expect(choices.first()).toHaveAccessibleName(names[2]);
    expect(writesAfterWarning).toEqual([]);
    await open.click();
    await expect(page.locator(".recipient-chip")).toHaveCount(1);
    await expect(page.locator(".recipient-chip")).toContainText(names[2]);
    await writeJson(lead, `/recruitment/${people[4].id}/response`, {status:"accepted"});
    confirmed.push((await writeJson(lead, `/recruitment/${people[4].id}/confirm`)).id);
    const body = page.getByLabel("Email body");
    await body.fill((await body.inputValue()).replace(/{{verify_\w+}}/g, "fixture"));
    await page.getByText("Save draft & review").click();
    await expect(page.getByText(/open judge slots/i)).toBeVisible();
    await page.reload();
    await expect(page.getByText(/invitation preview has expired/)).toBeVisible();
    await expect(page.locator(".recipient-chip")).toHaveCount(0);
  } finally {
    if (draft) await writeJson(lead, `/campaigns/${draft}/cancel`);
    for (const id of confirmed) await writeJson(lead, `/recruitment/assignments/${id}/withdraw`);
    await lead.dispose();
  }
});
