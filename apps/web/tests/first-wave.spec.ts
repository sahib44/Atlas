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
    expect(writes).toEqual(["/api/recruitment/ask", "/api/recruitment/ask"]);
    await save.click();
    await expect(page.getByText("Draft saved")).toBeVisible();
    expect(writes).toEqual(["/api/recruitment/ask", "/api/recruitment/ask", "/api/campaigns"]);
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
