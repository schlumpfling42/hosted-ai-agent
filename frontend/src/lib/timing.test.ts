import { expect, test } from "vitest";
import { soon } from "./format.ts";
import { describeTiming, only, repeatOf } from "./timing.ts";

const daily = { times: ["06:00"], days: [], day_of_month: null, date: null };

test("says when a task runs", () => {
  // Some systems put a narrow space before AM.
  const text = (part: object) => describeTiming({ ...daily, ...part }).replace(/\s/g, " ");
  expect(text({})).toBe("Every day at 6:00 AM");
  expect(text({ times: ["06:00", "18:30"], days: ["mon", "fri"] })).toBe(
    "Every Monday and Friday at 6:00 AM and 6:30 PM",
  );
  expect(text({ days: ["mon", "tue", "wed", "thu", "fri"] })).toBe("Every weekday at 6:00 AM");
  expect(text({ day_of_month: 31 })).toBe("Every month on day 31 at 6:00 AM");
  expect(text({ date: "2027-01-02" })).toBe("Once, on Jan 2, 2027 at 6:00 AM");
});

test("drops what belongs to another way to repeat", () => {
  const mixed = { times: ["06:00"], days: ["mon" as const], day_of_month: 3, date: null };
  expect(repeatOf(only(mixed, "weekly"))).toBe("weekly");
  expect(only(mixed, "daily")).toEqual(daily);
});

test("names days that are near", () => {
  const now = new Date(2026, 11, 31, 22);
  const at = (days: number) => soon(new Date(2026, 11, 31 + days, 6).toISOString(), now).split(",")[0];
  expect([at(0), at(1), at(3), at(7)]).toEqual(["today", "tomorrow", "Sunday", "Jan 7"]);
});
