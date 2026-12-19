import { expect, test } from "vitest";
import { initialSelection, isInvitationQuestion, invitation } from "./FirstWave";

test("invitation requests go to Atlas while workspace lookups stay separate", () => {
  expect(isInvitationQuestion("First-wave emails to Lee Ray, Sam Hill and Jo Kim for Business Venture")).toBe(true);
  expect(isInvitationQuestion("Invite all eligible judges for Short Film tomorrow at 5 pm")).toBe(true);
  expect(isInvitationQuestion("What does the rulebook say?")).toBe(false);
  expect(isInvitationQuestion("Approve campaign")).toBe(false);
});

test("templates stay in season and keep distinct schedules with unverified fields", () => {
  expect(invitation("Short Film", 2028)).toBeUndefined();
  expect(invitation("Photography", 2027)).toBeUndefined();
  expect(invitation("Short Film", 2027)?.body).toContain("{{verify_interview_dates}}");
  expect(invitation("Business Venture", 2027)?.body).toContain("not be required to judge both days");
});


test("a first wave never silently truncates the choices to fit the available seats", () => {
  const matched = ["A", "B", "C"].map(id => ({id, name: id}));
  for (const available_slots of [0, 1, 2]) expect(initialSelection({matched, available_slots})).toEqual([]);
  expect(initialSelection({matched, available_slots: 3})).toEqual(["A", "B", "C"]);
  expect(initialSelection({matched: [], available_slots: 3})).toEqual([]);
});
