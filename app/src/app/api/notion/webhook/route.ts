import { NextResponse, type NextRequest } from "next/server";
import { dispatchRun, githubConfigured } from "@/lib/github";
import { isPageChange, validSignature } from "@/lib/notion/webhook";

/**
 * Notion webhook: a page in your Applications database was added or changed, so start the
 * quick Notion-only workflow (notion.yml). It syncs in about a minute; the daily run syncs
 * Notion too, as a safety net.
 *
 * Setup, once: Notion sends {"verification_token": "..."} when you add the subscription.
 * Until NOTION_WEBHOOK_SECRET is set, that token is written to the Vercel log so you can
 * paste it into Notion's "Verify" box and into NOTION_WEBHOOK_SECRET. After that, every
 * request must carry a valid signature and nothing is logged.
 */
export const dynamic = "force-dynamic";

export async function POST(request: NextRequest) {
  const body = await request.text();
  let payload: Record<string, unknown>;
  try {
    payload = JSON.parse(body);
  } catch {
    return NextResponse.json({ error: "bad request" }, { status: 400 });
  }

  const secret = process.env.NOTION_WEBHOOK_SECRET;
  if (!secret) {
    if (typeof payload.verification_token === "string") {
      console.log(
        `Notion webhook verification token (paste into Notion's Verify box and into the ` +
          `NOTION_WEBHOOK_SECRET env var, then redeploy): ${payload.verification_token}`,
      );
      return NextResponse.json({ ok: true });
    }
    // Not set up yet: accept nothing else.
    return NextResponse.json({ error: "not configured" }, { status: 503 });
  }

  if (!validSignature(body, request.headers.get("x-notion-signature"), secret)) {
    return NextResponse.json({ error: "unauthorized" }, { status: 401 });
  }
  if (!isPageChange(payload)) return NextResponse.json({ ok: true, ignored: true });
  if (!githubConfigured()) return NextResponse.json({ error: "GITHUB_TOKEN is not set" }, { status: 500 });

  try {
    await dispatchRun("notion.yml");
    return NextResponse.json({ ok: true, started: true });
  } catch (e) {
    // Notion retries failed deliveries; the daily run catches anything missed.
    return NextResponse.json({ error: e instanceof Error ? e.message : "failed" }, { status: 502 });
  }
}
