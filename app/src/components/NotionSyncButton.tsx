"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, useTransition } from "react";
import { getNotionSync, syncNotion } from "@/app/runs/run-actions";

const time = (iso: string) =>
  new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "Europe/Sarajevo" });

/** Syncs the Notion Applications database (and screens saved jobs) without a full run. */
export function NotionSyncButton({ disabled }: { disabled?: boolean }) {
  const router = useRouter();
  const [pending, start] = useTransition();
  const [syncing, setSyncing] = useState(false);
  const [message, setMessage] = useState("");
  const before = useRef<number | null>(null); // id of the last sync before ours
  const startedAt = useRef(0);

  // While syncing, check every 4 seconds until a newer sync has finished.
  useEffect(() => {
    if (!syncing) return;
    const id = setInterval(async () => {
      const r = await getNotionSync();
      if (!r.ok) {
        setSyncing(false);
        return setMessage(r.error);
      }
      const s = r.sync;
      if (s && s.id !== before.current && !s.active) {
        setSyncing(false);
        setMessage(s.conclusion === "success" ? `Notion synced at ${time(s.finishedAt ?? new Date().toISOString())}` : `Notion sync ${s.conclusion ?? "failed"}`);
        router.refresh();
      } else if (Date.now() - startedAt.current > 5 * 60_000) {
        setSyncing(false);
        setMessage("Still going after 5 minutes: check GitHub.");
      }
    }, 4_000);
    return () => clearInterval(id);
  }, [syncing, router]);

  return (
    <span className="flex items-center gap-2">
      {message && !syncing && <span className="text-xs text-zinc-500">{message}</span>}
      <button
        type="button"
        className="btn-ghost text-sm"
        title="Read your Notion Applications database and screen newly saved jobs. About a minute; no collection."
        disabled={disabled || pending || syncing}
        onClick={() =>
          start(async () => {
            setMessage("");
            const last = await getNotionSync();
            before.current = last.ok && last.sync ? last.sync.id : null;
            const r = await syncNotion();
            if (!r.ok) return setMessage(r.error);
            startedAt.current = Date.now();
            setSyncing(true);
          })
        }
      >
        {syncing ? "Syncing Notion…" : "Sync Notion"}
      </button>
    </span>
  );
}
