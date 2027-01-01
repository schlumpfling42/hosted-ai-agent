import { expect, test } from "vitest";
import { fit, photoName } from "./photo.ts";

test("scales down to fit, and never up", () => {
  expect(fit(4000, 3000)).toEqual({ width: 2048, height: 1536 });
  expect(fit(3000, 4000)).toEqual({ width: 1536, height: 2048 });
  expect(fit(640, 480)).toEqual({ width: 640, height: 480 });
});

test("names a photo after the time", () => {
  expect(photoName(new Date(2027, 0, 2, 9, 5, 7))).toBe("Photo 2027-01-02 09.05.07.jpg");
});
