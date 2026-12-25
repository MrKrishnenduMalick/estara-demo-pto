import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ApiError } from "@/lib/api";
import { beds, money } from "@/lib/format";
import { safeNext } from "./auth";
import { requirementText } from "./property";
import { cell, RecordForm } from "./records";
import { Toasts } from "./ui";

afterEach(cleanup);
beforeEach(() => vi.restoreAllMocks());

test("after sign-in, people are only ever sent to this site", () => {
  expect(safeNext("/leads?x=1")).toBe("/leads?x=1");
  for (const bad of ["https://evil.example", "//evil.example", "/\\evil.example", "javascript:alert(1)", null]) expect(safeNext(bad)).toBe("/");
});

test("a form sends only what changed, hides what does not apply, and shows the server's words", async () => {
  const save = vi.fn().mockRejectedValueOnce(new ApiError("That already exists", 409, ["name"])).mockResolvedValue({});
  render(<Toasts><RecordForm submit="Save" initial={{ id: "1", name: "Old", kind: "a", price: 5 }} onSave={save} fields={[{ key: "name", label: "Name", required: true }, { key: "kind", label: "Kind", type: "select", options: ["a", "b"], required: true }, { key: "why", label: "Why", when: (v) => v.kind === "b" }, { key: "price", label: "Price", type: "money" }]} /></Toasts>);
  expect(screen.queryByLabelText(/Why/)).toBeNull();
  await userEvent.selectOptions(screen.getByLabelText(/Kind/), "b");
  await userEvent.type(screen.getByLabelText(/Why/), "because");
  await userEvent.click(screen.getByText("Save"));
  expect(save).toHaveBeenCalledWith({ kind: "b", why: "because" });
  expect((await screen.findByRole("alert")).textContent).toBe("That already exists");
});

test("deleting asks first", async () => {
  const del = vi.fn().mockResolvedValue({});
  render(<Toasts><RecordForm submit="Save" initial={{ id: "1" }} fields={[]} onSave={vi.fn()} onDelete={del} /></Toasts>);
  await userEvent.click(screen.getByText("Delete"));
  expect(del).not.toHaveBeenCalled();
  await userEvent.click(screen.getByText("Delete"));
  expect(del).toHaveBeenCalledOnce();
});

test("homes are described the way each country does", () => {
  expect(beds(3, "INR")).toBe("3 BHK"); expect(beds(3, "USD")).toBe("3 bedrooms"); expect(beds(1, "GBP")).toBe("1 bedroom");
  expect(money(8500000, "INR", true)).toBe("₹85 lakh"); expect(money(1200000, "USD", true)).toBe("$1,200,000");
});
test("a requirement reads as a sentence", () => {
  expect(requirementText({ id: "1", listing: "sale", bedrooms: 3, cities: ["Kolkata"], localities: ["New Town"], budget: 9000000, budget_type: "flexible", stretch_pct: 5 }, "INR")).toBe("To buy, 3 BHK, in New Town, Kolkata, up to ₹90 lakh (can stretch 5%)");
  expect(requirementText({}, "INR")).toBe("");
});
test("empty values are shown as empty, never as zero", () => {
  render(<>{cell({ key: "price", label: "", as: "money" }, { price: null })}</>);
  expect(screen.getByText("–")).toBeTruthy();
});
