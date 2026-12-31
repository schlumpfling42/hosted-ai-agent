import { DAYS, type Day, type Timing } from "./api.ts";

export type Repeat = "daily" | "weekly" | "monthly" | "once";

export const repeatOf = (t: Timing): Repeat =>
  t.date ? "once" : t.day_of_month ? "monthly" : t.days.length ? "weekly" : "daily";

/** Keeps only what belongs to the way that it repeats. */
export const only = (t: Timing, repeat: Repeat): Timing => ({
  times: t.times,
  days: repeat === "weekly" ? t.days : [],
  day_of_month: repeat === "monthly" ? t.day_of_month : null,
  date: repeat === "once" ? t.date : null,
});

/** The name of a weekday. January 5, 2026 was a Monday. */
export const dayName = (day: Day, weekday: "long" | "short" = "long") =>
  new Date(2026, 0, 5 + DAYS.indexOf(day)).toLocaleDateString([], { weekday });

const list = (words: string[]) => new Intl.ListFormat("en", { type: "conjunction" }).format(words);

const clock = (time: string) => {
  const [hours, minutes] = time.split(":").map(Number);
  return new Date(2026, 0, 5, hours, minutes).toLocaleTimeString([], { timeStyle: "short" });
};

/** "Every Monday and Friday at 6:00 AM" */
export function describeTiming(timing: Timing) {
  const { days, day_of_month, date } = timing;
  const at = `at ${list(timing.times.map(clock))}`;
  if (date) {
    const [year, month, day] = date.split("-").map(Number);
    return `Once, on ${new Date(year, month - 1, day).toLocaleDateString([], { dateStyle: "medium" })} ${at}`;
  }
  if (day_of_month) return `Every month on day ${day_of_month} ${at}`;
  if (days.join() === "mon,tue,wed,thu,fri") return `Every weekday ${at}`;
  return `Every ${days.length ? list(days.map((d) => dayName(d))) : "day"} ${at}`;
}
