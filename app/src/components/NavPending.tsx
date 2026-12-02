"use client";

import { useLinkStatus } from "next/link";

/** A small pulse on the nav link you just clicked, until its page arrives. */
export function NavPending() {
  const { pending } = useLinkStatus();
  return (
    <span
      aria-hidden
      className={`ml-1.5 inline-block h-1.5 w-1.5 rounded-full bg-violet-500 align-middle transition-opacity ${
        pending ? "animate-pulse opacity-100" : "opacity-0"
      }`}
    />
  );
}
