import { randomUUID } from "node:crypto";
import { expect, test, type Page } from "@playwright/test";
import { approveNomination, mutationHeaders, readJson, writeJson } from "./recruitment-helpers";

async function pauseBrowserClock(page: Page) {
  const now = await page.evaluate(() => Date.now());
  await page.clock.pauseAt(now + 1_000);
}

test("confirmed and declined responses require an explicit action and send one sandbox thank-you", async ({
  page, playwright, baseURL,
}) => {
  const lead = await playwright.request.newContext({ baseURL });
  const fixture = randomUUID().slice(0, 8);
  const accepted = { name: `Avery Film ${fixture}`, email: `accepted-${fixture}@example.org` };
  const declined = { name: `Jordan Film ${fixture}`, email: `declined-${fixture}@example.org` };
  try {
    await writeJson(lead, "/auth/login", { email: "lead@example.com", password: "lead" });
    await page.goto("/login");
    await page.getByLabel("Email", { exact: true }).fill("gch@example.com");
    await page.getByLabel("Password", { exact: true }).fill("gch");
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Operations overview" })).toBeVisible();

    const year = (await readJson(lead, "/competitions/tournaments")).default_year;
    const pilot = await lead.post("/api/competitions", {
      headers: mutationHeaders,
      multipart: { name: `Response acknowledgements ${fixture}`, event_year: String(year), category_slug: "group-projects" },
    });
    expect(pilot.ok(), await pilot.text()).toBe(true);
    const competition = await pilot.json();
    const submit = async (judge: typeof accepted) => {
      const nomination = await writeJson(page.request, "/recruitment", {
        ...judge, competition_id: competition.id, qualifications: "Experienced fictional film reviewer.",
      });
      await approveNomination(lead, nomination);
      return { ...judge, id: nomination.id };
    };
    const yes = await submit(accepted);
    const no = await submit(declined);
    const outbox = (email: string) => readJson(page.request, `/outbox?q=${encodeURIComponent(email)}`);
    const assertUnsaved = async (judge: typeof yes) => {
      const nomination = await readJson(page.request, `/recruitment/${judge.id}`);
      expect(nomination.status).toBe("to_contact");
      expect((await outbox(judge.email)).total).toBe(0);
    };
    const response = (judge: typeof yes) =>
      page.getByRole("complementary", { name: `Details for ${judge.name}` }).getByLabel("Response", { exact: true });
    const confirm = page.getByRole("button", { name: "Confirm as Judge", exact: true });
    const saveDecline = page.getByRole("button", { name: "Save decline", exact: true });
    const confirmBar = confirm.locator(".judge-response-countdown");
    const declineBar = saveDecline.locator(".judge-response-countdown");
    const row = (judge: typeof yes) => page.getByRole("button", { name: judge.name, exact: true });
    const finalize = (judge: typeof yes) => `/recruitment/${judge.id}/finalize-response`;

    await page.goto(`/recruitment?event_year=${year}&competition_id=${competition.id}&candidate=${yes.id}`);
    await expect(response(yes)).toHaveValue("to_contact");
    await page.clock.install();
    await pauseBrowserClock(page);

    await response(yes).selectOption("accepted");
    await expect(confirm).toBeDisabled();
    await expect(confirmBar).toHaveCSS("animation-name", "judge-response-drain");
    await expect(confirmBar).toHaveCSS("animation-duration", "3s");
    await confirm.click({ force: true });
    await assertUnsaved(yes);
    await page.clock.runFor(2_000);
    await response(yes).selectOption("declined");
    await page.clock.runFor(1_000);
    await expect(saveDecline).toBeDisabled();
    await expect(declineBar).toHaveCSS("animation-name", "judge-response-drain");

    await page.clock.resume();
    await row(no).click();
    await expect(response(no)).toHaveValue("to_contact");
    await pauseBrowserClock(page);
    await response(no).selectOption("declined");
    await page.clock.runFor(2_999);
    await expect(saveDecline).toBeDisabled();
    await saveDecline.press("Enter");
    await assertUnsaved(no);
    await page.clock.runFor(1);
    await expect(saveDecline).toBeEnabled();
    await expect(declineBar).toHaveCount(0);
    await assertUnsaved(no);
    await assertUnsaved(yes);
    await page.clock.resume();
    const declineRequest = page.waitForRequest(request => request.url().endsWith(finalize(no)) && request.method() === "POST");
    await saveDecline.click();
    const declinePayload = (await declineRequest).postDataJSON();
    await expect(page).toHaveURL(/view=archive/);
    await expect(page.getByRole("row").filter({ hasText: no.name })).toContainText("Declined");
    expect((await readJson(page.request, `/recruitment/${no.id}`)).status).toBe("declined");

    await page.getByRole("button", { name: "Pipeline", exact: true }).click();
    await row(yes).click();
    await expect(response(yes)).toHaveValue("to_contact");
    await pauseBrowserClock(page);
    await response(yes).selectOption("accepted");
    await page.clock.runFor(2_999);
    await expect(confirm).toBeDisabled();
    await page.clock.runFor(1);
    await expect(confirm).toBeEnabled();
    await expect(confirmBar).toHaveCount(0);
    await assertUnsaved(yes);
    await page.clock.resume();
    const confirmRequest = page.waitForRequest(request => request.url().endsWith(finalize(yes)) && request.method() === "POST");
    await confirm.press("Enter");
    const confirmPayload = (await confirmRequest).postDataJSON();
    await expect(row(yes)).toHaveCount(0);
    expect(await readJson(page.request, `/recruitment/${yes.id}`)).toMatchObject({ status: "accepted", stage: "confirmed" });

    // A lost response can cause the browser to retry the same mutation payload.
    await writeJson(page.request, finalize(no), declinePayload);
    await writeJson(page.request, finalize(yes), confirmPayload);
    for (const [judge, copy] of [
      [yes, [/thank you for agreeing/i, /next steps/i]],
      [no, [/thank you for replying/i, /considering/i]],
    ] as const) {
      await expect.poll(async () => (await outbox(judge.email)).items.map((item: { status: string }) => item.status)).toEqual(["sent"]);
      const result = await outbox(judge.email);
      expect(result.total).toBe(1);
      expect(result.items[0]).toMatchObject({ recipient_email: judge.email, provider: "mock" });
      for (const fragment of copy) expect(result.items[0].body_text).toMatch(fragment);
    }

    await page.goto(`/judges?event_year=${year}&competition_id=${competition.id}`);
    await expect(row(yes)).toBeVisible();
    await expect(row(no)).toHaveCount(0);
  } finally {
    await lead.dispose();
  }
});
