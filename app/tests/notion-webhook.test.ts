import { test } from "node:test";
import assert from "node:assert/strict";
import { createHmac } from "node:crypto";
import { isPageChange, validSignature } from "../src/lib/notion/webhook.ts";

const secret = "secret_test";
const body = JSON.stringify({ type: "page.created", entity: { id: "p1", type: "page" } });
const sign = (b: string, s = secret) => `sha256=${createHmac("sha256", s).update(b).digest("hex")}`;

test("accepts Notion's signature over the exact body", () => {
  assert.equal(validSignature(body, sign(body), secret), true);
});

test("rejects a missing, wrong or tampered signature", () => {
  assert.equal(validSignature(body, null, secret), false);
  assert.equal(validSignature(body, sign(body, "other"), secret), false);
  assert.equal(validSignature(body + " ", sign(body), secret), false);
  assert.equal(validSignature(body, "sha256=short", secret), false);
});

test("only page events start a sync", () => {
  assert.equal(isPageChange({ type: "page.created" }), true);
  assert.equal(isPageChange({ type: "page.properties_updated" }), true);
  assert.equal(isPageChange({ type: "comment.created" }), false);
  assert.equal(isPageChange({}), false);
});
