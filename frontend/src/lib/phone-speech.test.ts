import { expect, test } from "vitest";
import { PhoneUnavailable, variant } from "./phone-speech.ts";

test("prefers the variant of the language that the person uses", () => {
  expect(variant("en", ["de-DE", "en-GB", "en-US"])).toBe("en-GB");
  expect(variant("en", ["de-DE"])).toBe("en");
  expect(variant("", ["de-DE", "en-US"])).toBe("de-DE");
});

test("remembers only problems that stay", () => {
  expect(new PhoneUnavailable("service-not-allowed").lasting).toBe(true);
  expect(new PhoneUnavailable("network").lasting).toBe(false);
});
