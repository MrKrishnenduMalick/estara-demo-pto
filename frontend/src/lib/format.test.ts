import { expect, test } from "vitest";
import { fromLocalInput, money, setZone, toLocalInput, words } from "./format";

test("money reads the way people say it", () => {
  expect(money(8500000, "INR", true)).toBe("₹85 lakh");
  expect(money(12500000, "INR", true)).toBe("₹1.25 crore");
  expect(money(5060)).toBe("₹5,060");
  expect(money(null)).toBe("–");
});
test("date-time boxes use the workspace's time zone, not the computer's", () => {
  setZone("Asia/Kolkata");
  expect(fromLocalInput("2026-12-25T10:00")).toBe("2026-12-25T04:30:00.000Z");
  expect(toLocalInput("2026-12-25T04:30:00Z")).toBe("2026-12-25T10:00");
  setZone("America/New_York");
  expect(toLocalInput(fromLocalInput("2026-07-01T09:15")!)).toBe("2026-07-01T09:15");
});
test("codes become words", () => expect(words("reschedule_requested")).toBe("Reschedule requested"));
