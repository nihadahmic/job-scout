import { createHmac, timingSafeEqual } from "node:crypto";

/** Notion signs each webhook body with the subscription's verification token (HMAC-SHA256). */
export function validSignature(body: string, header: string | null, secret: string): boolean {
  if (!header) return false;
  const expected = `sha256=${createHmac("sha256", secret).update(body).digest("hex")}`;
  const a = Buffer.from(expected);
  const b = Buffer.from(header);
  return a.length === b.length && timingSafeEqual(a, b);
}

/** Events that mean a page in the Applications database was added or changed. */
export function isPageChange(event: { type?: unknown }): boolean {
  return typeof event.type === "string" && event.type.startsWith("page.");
}
