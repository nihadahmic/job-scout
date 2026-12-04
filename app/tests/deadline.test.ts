import assert from "node:assert/strict";
import { test } from "node:test";
import { deadlineLabel } from "../src/lib/labels.ts";

const day = (offset: number) => {
  const d = new Date(new Date().toLocaleDateString("en-CA", { timeZone: "Europe/Sarajevo" }));
  d.setUTCDate(d.getUTCDate() + offset);
  return d.toISOString().slice(0, 10);
};

test("deadline labels count days in Sarajevo time", () => {
  assert.equal(deadlineLabel(day(0)), "Closes today");
  assert.equal(deadlineLabel(day(1)), "Closes tomorrow");
  assert.equal(deadlineLabel(day(5)), "Closes in 5 days");
  assert.equal(deadlineLabel(day(5), true), "Closes in ~5 days");
  assert.equal(deadlineLabel(day(-1)), "Closed yesterday");
  assert.equal(deadlineLabel(day(-3)), "Closed 3 days ago");
  assert.equal(deadlineLabel(null), "");
});
