import { randomUUID } from "node:crypto";
import { expect, test } from "@playwright/test";
import { approveNomination, readJson, writeJson } from "./recruitment-helpers";

test("Recruitment checkboxes select independently of profile and pass only checked judges to outreach", async ({page}) => {
  await writeJson(page.request, "/auth/login", {email:"lead@example.com",password:"lead"});
  const catalog = await readJson(page.request, "/competitions?event_year=2027&page_size=100");
  const film = catalog.items.find((item: {name:string}) => item.name === "Short Film");
  const key = randomUUID().slice(0,8);
  const names = ["Avery", "Jordan", "Morgan"].map(name => name + " " + key);
  for (const name of names) {
    await approveNomination(page.request, await writeJson(page.request, "/recruitment", {
      competition_id: film.id, name, email: name.replace(" ", "-") + "@example.org", qualifications:"Film reviewer",
    }));
  }
  await page.goto("/recruitment?event_year=2027&q=" + key);
  const [a,b] = names.map(name => page.getByRole("checkbox", {name:"Select " + name}));
  const checkedRows = page.locator("tr.judge-selected");
  const secondPosition = await b.boundingBox();
  await a.check();
  expect((await b.boundingBox())?.y).toBe(secondPosition?.y);
  await b.press("Space");
  await expect(a).toBeChecked();
  await expect(b).toBeChecked();
  await expect(checkedRows).toHaveCount(2);
  await expect(page.getByText("2 selected",{exact:true})).toBeVisible();
  await expect(page).not.toHaveURL(/candidate=/);
  await expect(page.locator(".judge-detail")).toHaveCount(0);
  await page.getByRole("button", {name:names[2],exact:true}).click();
  await expect(page.locator(".judge-detail h2")).toHaveText(names[2]);
  await expect(checkedRows).toHaveCount(2);
  await a.uncheck();
  await expect(page.locator(".judge-detail h2")).toHaveText(names[2]);
  await expect(checkedRows).toHaveCount(1);
  await expect(checkedRows).toContainText(names[1]);
  await expect(b).toBeChecked();
  await expect(page.getByText("1 selected",{exact:true})).toBeVisible();
  await page.getByLabel("Close details").click();
  await a.check();
  await page.getByRole("button", {name:"Email selected (2)"}).click();
  await expect(page).toHaveURL(/campaigns\/new/);
  const chips = page.locator(".recipient-chip");
  await expect(chips).toHaveCount(2);
  for (const name of names.slice(0,2)) await expect(chips.filter({hasText:name})).toHaveCount(1);
});

test("Select all follows the competition filter across pages and supports partial selection", async ({page}) => {
  await page.setViewportSize({width: 674, height: 832});
  await writeJson(page.request, "/auth/login", {email: "lead@example.com", password: "lead"});
  const catalog = await readJson(page.request, "/competitions?event_year=2027&page_size=100");
  const film = catalog.items.find((row: {name:string}) => row.name === "Short Film");
  const venture = catalog.items.find((row: {name:string}) => row.name === "Business Venture");
  const key = randomUUID().slice(0, 8);
  const filmNames = ["Alex", "Lee", "Ari", "Dana", "Morgan", "Chris", "Emery", "Jo", "Mel", "Robin", "Jules"];
  for (const name of [...filmNames, "Kai"]) {
    await approveNomination(page.request, await writeJson(page.request, "/recruitment", {
      competition_id: name === "Kai" ? venture.id : film.id, name: name + " " + key,
      email: name + key + "@example.org", qualifications: "Fictional reviewer",
    }));
  }
  await page.goto("/recruitment?event_year=2027&q=" + key);
  const all = page.getByRole("checkbox", {name: "Select all matching candidates"});
  const competition = page.getByRole("combobox", {name: "Competition", exact: true});
  await expect(page.getByText(/of 12 candidates/)).toBeVisible();
  await expect(page.getByRole("combobox", {name: "Stage"})).toHaveCount(0);
  await competition.selectOption(film.id);
  await expect(page.getByText(/of 11 candidates/)).toBeVisible();
  const rows = page.locator("tbody tr");
  const firstPage = await rows.count();
  expect(firstPage).toBeGreaterThan(5);
  expect(firstPage).toBeLessThan(filmNames.length);
  const pagination = page.locator(".judge-pagination");
  const remaining = await pagination.evaluate(el => innerHeight - el.getBoundingClientRect().bottom);
  expect(remaining).toBeGreaterThanOrEqual(0);
  expect(remaining).toBeLessThan(70);
  await all.press("Space");
  await expect(page.getByText("11 selected", {exact:true})).toBeVisible();
  await expect(all).toBeChecked();
  await expect(page.locator("tr.judge-selected")).toHaveCount(firstPage);
  await page.getByRole("button", {name:"Next page"}).click();
  await expect(page.locator("tr.judge-selected")).toHaveCount(filmNames.length - firstPage);
  await page.locator("tbody input").first().uncheck();
  await expect(all).toHaveJSProperty("indeterminate", true);
  await expect(page.getByText("10 selected", {exact:true})).toBeVisible();
  await page.setViewportSize({width: 674, height: 1100});
  await expect(rows).toHaveCount(filmNames.length);
  await expect(page.locator("tr.judge-selected")).toHaveCount(10);
  await expect(page.getByRole("button", {name:"Next page"})).toBeDisabled();
  await page.setViewportSize({width: 674, height: 832});
  await expect(rows).toHaveCount(firstPage);
  await all.click();
  await expect(all).toBeChecked();
  await all.uncheck();
  await expect(page.getByRole("group", {name:"Selected candidates"})).toHaveCount(0);
  await all.click();
  await expect(all).toBeChecked();
  await competition.selectOption(venture.id);
  await expect(page.getByText(/of 1 candidates/)).toBeVisible();
  await expect(all).not.toBeChecked();
  await all.check();
  await expect(page.getByText("1 selected", {exact:true})).toBeVisible();
  await page.getByRole("button", {name:/Contacted$/}).click();
  await expect(all).toBeDisabled();
  await expect(page.locator(".judge-detail")).toHaveCount(0);
  await page.getByRole("button", {name:/Contacted$/}).click();
  await expect(page.getByRole("button", {name:/Contacted$/})).toHaveAttribute("aria-pressed", "false");
  await competition.selectOption(film.id);
  await expect(page.getByText(/of 11 candidates/)).toBeVisible();
  await all.click();
  await page.getByRole("button", {name:"Email selected (11)"}).click();
  await expect(page.locator(".recipient-chip")).toHaveCount(11);
  await expect(page.locator(".recipient-chip").filter({hasText:"Kai " + key})).toHaveCount(0);
});

test("Recruitment metrics and header replace the view tabs on compact screens", async ({page}) => {
  await page.setViewportSize({width: 674, height: 832});
  await writeJson(page.request, "/auth/login", {email: "lead@example.com", password: "lead"});
  await page.goto("/recruitment?event_year=2027");
  const heading = page.locator(".judge-heading");
  const tournament = heading.getByRole("combobox", {name: "Tournament"});
  const archive = heading.getByRole("button", {name: "Archive"});
  const total = page.getByRole("button", {name: /Total Candidates/});
  await expect(tournament).toHaveValue("2027");
  await expect(page.getByRole("navigation", {name: "Recruitment views"})).toHaveCount(0);
  await expect(page.getByLabel("Recruitment pipeline")).toHaveCount(0);
  await expect(total).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", {name: /New Requests/}).click();
  await expect(page).toHaveURL(/view=requests/);
  const approved = page.getByRole("button", {name: /Approved$/});
  await approved.click();
  await expect(page).toHaveURL(/recruitment\?event_year=2027&stage=approved$/);
  await expect(approved).toHaveAttribute("aria-pressed", "true");
  await expect(total).toHaveAttribute("aria-pressed", "false");
  await approved.press("Space");
  await expect(total).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", {name: /Contacted$/}).click();
  await expect(page).toHaveURL(/stage=contacted/);
  await archive.press("Enter");
  await expect(archive).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("columnheader", {name: "Outcome"})).toBeVisible();
  await page.setViewportSize({width: 390, height: 780});
  await expect(tournament).toBeInViewport();
  await expect(heading.getByRole("button", {name: "Add Candidate"})).toBeInViewport();
  expect(await heading.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true);
  await archive.click();
  await expect(total).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("columnheader", {name: "Stage"})).toBeVisible();
  await expect(page).toHaveURL(/recruitment\?event_year=2027$/);
  await page.setViewportSize({width: 320, height: 780});
  expect(await page.locator(".recruitment-metrics").evaluate(row =>
    row.scrollWidth <= row.clientWidth && Array.from(row.children).every(button => button.scrollWidth <= button.clientWidth)
  )).toBe(true);
  await page.getByRole("button", {name: /Confirmed$/}).click();
  await expect(page).toHaveURL(/\/judges\?event_year=2027$/);
  await expect(page.getByRole("heading", {name: "Judge Directory"})).toBeVisible();
});

test("Directory fits confirmed judges to the viewport and highlights checked rows", async ({page}) => {
  await page.setViewportSize({width: 674, height: 832});
  await writeJson(page.request, "/auth/login", {email: "lead@example.com", password: "lead"});
  const judges = Array.from({length: 16}, (_, i) => ({
    id: randomUUID(), judge_id: randomUUID(), name: `Fictional Reviewer ${i + 1}`,
    competition: "Short Film", category: "Group Projects", competition_id: randomUUID(),
    category_slug: "group-projects", slot_number: 1, email: `fictional-reviewer-${i}@example.org`,
    phone: "(201) 555-0134", created_at: "2026-12-11T10:00:00Z",
  }));
  await page.route(/\/api\/judge-directory\?/, async route => {
    const params = new URL(route.request().url()).searchParams;
    const number = Number(params.get("page"));
    const size = Number(params.get("page_size") ?? 5);
    await route.fulfill({json: {
      items: judges.slice((number - 1) * size, number * size), page: number, page_size: size, total: judges.length,
    }});
  });
  await page.goto("/judges?event_year=2027");
  const rows = page.locator(".judge-table tbody tr");
  await expect(rows.first()).toBeVisible();
  const count = await rows.count();
  expect(count).toBeGreaterThan(5);
  expect(await page.locator(".judge-table-wrap").evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
  await expect(page.getByRole("button", {name: "Next page"})).toBeInViewport({ratio: 1});
  const first = rows.first().getByRole("checkbox");
  const second = rows.nth(1).getByRole("checkbox");
  await first.check();
  await second.press("Space");
  await expect(page.locator("tr.judge-selected")).toHaveCount(2);
  await expect(page.locator(".judge-detail")).toHaveCount(0);
  await expect(page).not.toHaveURL(/profile=/);
  await first.uncheck();
  await expect(second).toBeChecked();
  await page.getByLabel("Select visible judges").check();
  await expect(page.locator("tr.judge-selected")).toHaveCount(count);
  await page.getByRole("button", {name: "Clear selection"}).click();
  await page.getByRole("button", {name: "Next page"}).click();
  await expect(rows.first()).toContainText(judges[count].name);
  await page.setViewportSize({width: 390, height: 780});
  await expect(page.getByRole("button", {name: "Export CSV"})).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);

  await page.setViewportSize({width: 1440, height: 900});
  await page.route(`**/api/judge-directory/assignments/${judges[0].id}`, route =>
    route.fulfill({json: {...judges[0], event_year: 2027}}));
  await page.goto("/judges?event_year=2027");
  await page.getByRole("button", {name: judges[0].name, exact: true}).click();
  const profile = page.locator(".judge-detail h2");
  await expect(profile).toHaveText(judges[0].name);
  await second.check();
  await expect(profile).toHaveText(judges[0].name);
  await second.uncheck();
  await expect(profile).toHaveText(judges[0].name);
});
