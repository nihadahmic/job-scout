"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useTransition } from "react";

const TYPING_DELAY_MS = 350;

/**
 * A GET form that applies itself: chips, checkboxes and selects at once, the search box
 * as you type (after a short pause). Results update in place: the current list stays on
 * screen, slightly faded, with a thin progress bar until the new one arrives.
 */
export function AutoSubmitForm({ children, className }: { children: React.ReactNode; className?: string }) {
  const router = useRouter();
  const pathname = usePathname();
  const [pending, startTransition] = useTransition();
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(
    () => () => {
      if (timer.current) clearTimeout(timer.current);
    },
    [],
  );

  function apply(form: HTMLFormElement) {
    if (timer.current) clearTimeout(timer.current);
    const params = new URLSearchParams();
    for (const [key, value] of new FormData(form)) {
      // Empty values ("any time", an empty search) are the defaults; keep URLs short.
      if (typeof value === "string" && value.trim() !== "") params.append(key, value.trim());
    }
    const qs = params.toString();
    startTransition(() => {
      router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
    });
  }

  return (
    <>
      <div
        aria-hidden
        className={`pointer-events-none fixed inset-x-0 top-0 z-50 h-0.5 origin-left bg-violet-500 transition-transform duration-700 ease-out ${
          pending ? "scale-x-75" : "scale-x-0"
        }`}
      />
      <form
        className={className}
        data-pending={pending || undefined}
        onSubmit={(e) => {
          e.preventDefault();
          apply(e.currentTarget);
        }}
        onChange={(e) => {
          const target = e.target as unknown as HTMLInputElement;
          if (target.type === "text" || target.type === "search") return; // handled as you type
          apply(e.currentTarget);
        }}
        onInput={(e) => {
          const target = e.target as unknown as HTMLInputElement;
          if (target.type !== "text" && target.type !== "search") return;
          const form = e.currentTarget;
          const length = target.value.trim().length;
          if (timer.current) clearTimeout(timer.current);
          // One or two letters match almost everything; wait for a third (or an empty box).
          if (length > 0 && length < 3) return;
          timer.current = setTimeout(() => apply(form), TYPING_DELAY_MS);
        }}
      >
        {children}
      </form>
    </>
  );
}
